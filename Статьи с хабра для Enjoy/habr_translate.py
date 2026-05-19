#!/usr/bin/env python3
import os
import re
import sys
import argparse
import math
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from openai import OpenAI


DASHSCOPE_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
MODEL = "qwen-mt-lite"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36"
    )
}


def fetch_html(url: str) -> str:
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response.text


def clean_text(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize_for_dedup(text: str) -> str:
    text = text.lower()
    text = text.replace("“", '"').replace("”", '"').replace("’", "'")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"[^\w\s]", "", text)
    return text.strip()


def is_nested_readable_block(tag) -> bool:
    readable_tags = {"h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote"}

    parent = tag.parent
    while parent is not None:
        if getattr(parent, "name", None) in readable_tags:
            return True
        parent = parent.parent

    return False


def extract_habr_article(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "lxml")

    # Заголовок
    title_tag = (
        soup.select_one("h1.tm-title")
        or soup.select_one("h1")
        or soup.find("meta", property="og:title")
    )

    if title_tag is None:
        title = "Untitled Habr Article"
    elif title_tag.name == "meta":
        title = title_tag.get("content", "Untitled Habr Article")
    else:
        title = title_tag.get_text(" ", strip=True)

    title = re.sub(r"\s*/\s*Хабр\s*$", "", title).strip()

    # Основной текст статьи
    article = (
        soup.select_one("div.tm-article-body")
        or soup.select_one("article")
        or soup.select_one("main")
    )

    if article is None:
        raise RuntimeError("Не удалось найти тело статьи. Возможно, структура Хабра изменилась.")

    # Удаляем блоки кода и явный мусор
    for tag in article.select(
        "pre, "
        "div.highlight, "
        "div.code, "
        "div.sourceCode, "
        "script, style, noscript, "
        "iframe, svg, canvas, "
        "form, button"
    ):
        tag.decompose()

    # Inline-code оставляем как обычный текст, потому что это часто термины:
    # API, имена библиотек, команды, короткие идентификаторы.
    for tag in article.select("code"):
        tag.unwrap()

    # Удаляем картинки, но подписи figure иногда содержат мусор — убираем целиком
    for tag in article.select("figure"):
        tag.decompose()

    parts = []
    seen = set()

    readable_tags = ["h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote"]

    for tag in article.find_all(readable_tags):
        # Не берём вложенный p внутри li/blockquote и т.п.,
        # чтобы не получить один и тот же текст дважды.
        if is_nested_readable_block(tag):
            continue

        text = tag.get_text(" ", strip=True)
        text = clean_text(text)

        if not text:
            continue

        lowered = text.lower()

        # Сервисные и мусорные блоки
        skip_phrases = [
            "what else you can read",
            "beeline cloud is a secure cloud provider",
            "beeline cloud company blog",
            "popular science",
            "research and forecasts in it",
            "lifehacks for geeks",
        ]

        if any(phrase in lowered for phrase in skip_phrases):
            continue

        # Слишком короткие теги/категории в конце статьи
        if len(text) < 25 and not tag.name.startswith("h"):
            continue

        key = normalize_for_dedup(text)

        # Точное удаление дублей
        if key in seen:
            continue

        # Удаление случаев, когда один абзац уже был частью более длинного
        if any(key and key in existing for existing in seen):
            continue

        seen.add(key)
        parts.append(text)

    body = "\n\n".join(parts)
    body = clean_text(body)

    if not body:
        raise RuntimeError("Текст статьи оказался пустым после очистки.")

    return title, body


def split_text_by_paragraphs(text: str, max_chars: int = 3500) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = ""

    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            # На случай очень длинного абзаца
            sentences = re.split(r"(?<=[.!?。！？])\s+", paragraph)
            for sentence in sentences:
                if len(current) + len(sentence) + 2 > max_chars:
                    if current.strip():
                        chunks.append(current.strip())
                    current = sentence
                else:
                    current += ("\n\n" if current else "") + sentence
            continue

        if len(current) + len(paragraph) + 2 > max_chars:
            if current.strip():
                chunks.append(current.strip())
            current = paragraph
        else:
            current += ("\n\n" if current else "") + paragraph

    if current.strip():
        chunks.append(current.strip())

    return chunks


def make_client() -> OpenAI:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Не найдена переменная окружения DASHSCOPE_API_KEY.\n"
            "Пример:\n"
            "  export DASHSCOPE_API_KEY='sk-...'"
        )

    return OpenAI(
        api_key=api_key,
        base_url=os.getenv("DASHSCOPE_BASE_URL", DASHSCOPE_BASE_URL),
    )


def translate_text(client: OpenAI, text: str) -> str:
    completion = client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "user",
                "content": text,
            }
        ],
        extra_body={
            "translation_options": {
                "source_lang": "auto",
                "target_lang": "English",
            }
        },
    )

    return completion.choices[0].message.content.strip()


def translate_article(client: OpenAI, text: str) -> str:
    chunks = split_text_by_paragraphs(text)

    translated_chunks = []
    total = len(chunks)

    for i, chunk in enumerate(chunks, start=1):
        print(f"Translating chunk {i}/{total}...", file=sys.stderr)
        translated = translate_text(client, chunk)
        translated_chunks.append(translated)

    return clean_text("\n\n".join(translated_chunks))


def deduplicate_paragraphs(text: str) -> str:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    result = []
    seen = set()

    for paragraph in paragraphs:
        key = normalize_for_dedup(paragraph)

        if key in seen:
            continue

        if any(key and key in existing for existing in seen):
            continue

        seen.add(key)
        result.append(paragraph)

    return "\n\n".join(result)


def safe_filename(name: str, max_len: int = 120) -> str:
    name = name.strip()
    name = re.sub(r"[\\/:*?\"<>|]", "", name)
    name = re.sub(r"\s+", " ", name)
    name = name.strip(". ")

    if not name:
        name = "translated_habr_article"

    if len(name) > max_len:
        name = name[:max_len].rstrip(". ")

    return name + ".txt"


def estimate_reading_time_minutes(text: str, words_per_minute: int = 150) -> int:
    # Rough reading-time estimate. We count "word-like" tokens.
    words = re.findall(r"\b[\w']+\b", text, flags=re.UNICODE)
    count = len(words)
    if count <= 0:
        return 1
    return max(1, int(math.ceil(count / float(words_per_minute))))


def main():
    parser = argparse.ArgumentParser(
        description="Download a Habr article, remove code/formatting, translate it to English via qwen-mt-lite, and save as TXT."
    )
    parser.add_argument("url", nargs="?", help="Habr article URL")
    parser.add_argument(
        "-o",
        "--output-dir",
        default=".",
        help="Directory for the resulting TXT file. Default: current directory.",
    )
    args = parser.parse_args()

    url = args.url or input("Habr article URL: ").strip()

    if not url:
        raise RuntimeError("URL не указан.")

    parsed = urlparse(url)
    if not parsed.scheme.startswith("http"):
        raise RuntimeError("URL должен начинаться с http:// или https://")

    print("Downloading article...", file=sys.stderr)
    html = fetch_html(url)

    print("Extracting and cleaning text...", file=sys.stderr)
    original_title, original_body = extract_habr_article(html)

    client = make_client()

    print("Translating title...", file=sys.stderr)
    translated_title = translate_text(client, original_title)
    translated_title = clean_text(translated_title)

    print("Translating article body...", file=sys.stderr)
    translated_body = translate_article(client, original_body)
    translated_body = deduplicate_paragraphs(translated_body)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    reading_minutes = estimate_reading_time_minutes(translated_body)

    filename = safe_filename(f"[{reading_minutes} min] {translated_title}")
    output_path = output_dir / filename

    final_text = (
        f"{translated_title}\n\n"
        f"Reading time: ~{reading_minutes} min\n"
        f"Original on Habr: {url}\n\n"
        f"{translated_body}\n"
    )
    output_path.write_text(final_text, encoding="utf-8")

    print(f"Saved: {output_path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
