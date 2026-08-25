"""
Скрипт для GitHub Actions: генерирует 10 новых английских слов через OpenAI
и отправляет их в Telegram одним сообщением. Запускается по расписанию (cron)
или вручную — никакого постоянно работающего процесса не требуется.

Переменные окружения (задаются как GitHub Secrets):
    TELEGRAM_BOT_TOKEN
    OPENAI_API_KEY
    CHAT_ID
"""

import json
import os
import sys
from pathlib import Path

import requests
from openai import OpenAI

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
CHAT_ID = os.environ["CHAT_ID"]

WORDS_PER_DAY = 10
LEVEL = "B1-B2 (intermediate)"
MAX_ATTEMPTS = 4  # сколько раз переспрашивать модель, если она всё же повторилась

HISTORY_FILE = Path(__file__).parent / "words_history.json"

client = OpenAI(api_key=OPENAI_API_KEY)


def load_history() -> list[str]:
    if HISTORY_FILE.exists():
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_history(words: list[str]) -> None:
    history = load_history()
    history.extend(words)
    history = history[-500:]  # держим только последние 500
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def extract_words(text: str) -> list[str]:
    words = []
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("<b>") and ". " in line:
            try:
                after_dot = line.split(". ", 1)[1]
                word = after_dot.split("</b>")[0].strip()
                words.append(word)
            except IndexError:
                continue
    return words


def build_prompt(exclude_list: str) -> str:
    return f"""Ты — помощник для изучения английского языка. Сгенерируй ровно {WORDS_PER_DAY} новых английских слов уровня {LEVEL}.

Требования:
- Слова должны быть полезными для повседневного и делового общения
- НЕ используй эти слова (уже отправлялись ранее, это строго обязательно): {exclude_list}
- Разные части речи (существительные, глаголы, прилагательные) вперемешку
- Для каждого слова дай: слово, транскрипцию (IPA), перевод на русский, пример предложения на английском с переводом примера на русский

Формат ответа СТРОГО такой (без нумерации markdown, без лишнего текста до/после), используй HTML-теги <b> и <i> так как они будут отправлены в Telegram с parse_mode HTML:

<b>1. word</b> /trænˈskrɪpʃn/ — перевод
<i>Example sentence in English.</i>
Перевод примера на русский.

(и так далее для всех {WORDS_PER_DAY} слов, раздели их пустой строкой)

Ответь только этим списком, никаких вступлений и заключений."""


def generate_words() -> str:
    history = load_history()
    history_lower = {w.lower() for w in history}

    text = ""
    new_words: list[str] = []
    exclude_pool = list(history)  # будем пополнять при повторных попытках

    for attempt in range(1, MAX_ATTEMPTS + 1):
        exclude_list = ", ".join(exclude_pool[-300:]) if exclude_pool else "(пока пусто)"

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": build_prompt(exclude_list)}],
            temperature=0.9 + 0.05 * attempt,  # чуть повышаем разнообразие с каждой попыткой
        )

        text = response.choices[0].message.content.strip()
        candidate_words = extract_words(text)

        duplicates = [w for w in candidate_words if w.lower() in history_lower]

        if not duplicates:
            new_words = candidate_words
            break

        print(
            f"Попытка {attempt}: найдены повторы {duplicates}, переспрашиваю модель заново.",
            file=sys.stderr,
        )
        exclude_pool.extend(candidate_words)  # чтобы точно исключить их в следующей попытке
    else:
        # Все попытки исчерпаны — на всякий случай убираем дубли вручную,
        # чтобы в истории они хотя бы не задваивались.
        new_words = [w for w in candidate_words if w.lower() not in history_lower]
        print(
            "Не удалось получить полностью уникальный набор слов за "
            f"{MAX_ATTEMPTS} попыток, использую последний ответ как есть.",
            file=sys.stderr,
        )

    if new_words:
        save_history(new_words)

    return text


def send_telegram_message(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=30,
    )
    resp.raise_for_status()


def main() -> None:
    try:
        text = generate_words()
        send_telegram_message(text)
        print("Слова успешно сгенерированы и отправлены.")
    except Exception as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
