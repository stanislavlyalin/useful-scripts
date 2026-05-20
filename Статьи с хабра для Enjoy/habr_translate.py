#!/usr/bin/env python3
import os
import re
import sys
import argparse
import math
import json
from html import escape
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from openai import OpenAI


DASHSCOPE_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
MODEL = "qwen-mt-lite"
# A general chat model is better suited for summarization than a translation-only model.
# Can be overridden via env var SUMMARY_MODEL.
SUMMARY_MODEL = os.getenv("SUMMARY_MODEL", "qwen-plus")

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


def is_nested_content_block(tag) -> bool:
    content_tags = {"h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "img"}

    parent = tag.parent
    while parent is not None:
        if getattr(parent, "name", None) in content_tags:
            return True
        parent = parent.parent

    return False


def image_source(img_tag, base_url: str = "https://habr.com") -> str | None:
    for attr in ("src", "data-src", "data-original", "data-lazy-src"):
        value = img_tag.get(attr)
        if value:
            return urljoin(base_url, value.strip())

    srcset = img_tag.get("srcset") or img_tag.get("data-srcset")
    if not srcset:
        return None

    candidates = []
    for item in srcset.split(","):
        parts = item.strip().split()
        if parts:
            candidates.append(parts[0])

    if not candidates:
        return None

    return urljoin(base_url, candidates[-1])


def image_html(img_tag, base_url: str = "https://habr.com") -> str | None:
    src = image_source(img_tag, base_url)
    if not src:
        return None

    attrs = [f'src="{escape(src, quote=True)}"']
    alt = clean_text(img_tag.get("alt", ""))
    if alt:
        attrs.append(f'alt="{escape(alt, quote=True)}"')

    return f"<img {' '.join(attrs)}>"


def is_image_marker(text: str) -> bool:
    return bool(re.fullmatch(r"<img\b[^>]*>", text.strip(), flags=re.IGNORECASE))


def extract_habr_article(html: str, page_url: str = "https://habr.com") -> tuple[str, str]:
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

    parts = []
    seen = set()
    seen_images = set()

    def append_image(marker: str) -> None:
        if marker not in seen_images:
            seen_images.add(marker)
            parts.append(marker)

    readable_tags = ["h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote"]
    content_tags = readable_tags + ["img"]

    for tag in article.find_all(content_tags):
        # Не берём вложенный p/img внутри li/blockquote/figure и т.п.,
        # чтобы не получить один и тот же текст дважды.
        if is_nested_content_block(tag):
            continue

        if tag.name == "img":
            marker = image_html(tag, page_url)
            if marker:
                append_image(marker)
            continue

        images = [image_html(img, page_url) for img in tag.find_all("img")]
        images = [marker for marker in images if marker]

        text = tag.get_text(" ", strip=True)
        text = clean_text(text)

        if not text:
            for marker in images:
                append_image(marker)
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
            for marker in images:
                append_image(marker)
            continue

        key = normalize_for_dedup(text)

        # Точное удаление дублей
        if key in seen:
            for marker in images:
                append_image(marker)
            continue

        # Удаление случаев, когда один абзац уже был частью более длинного
        if any(key and key in existing for existing in seen):
            for marker in images:
                append_image(marker)
            continue

        seen.add(key)
        parts.append(text)
        for marker in images:
            append_image(marker)

    body = "\n\n".join(parts)
    body = clean_text(body)

    if not body:
        raise RuntimeError("Текст статьи оказался пустым после очистки.")

    return title, body


def clean_comment_html(message_html: str) -> str:
    message_html = re.sub(r"(?m)^\s*>.*(?:\n|$)", "", message_html)
    soup = BeautifulSoup(message_html, "lxml")

    for tag in soup.select("blockquote, q, cite, pre, script, style, noscript"):
        tag.decompose()

    return clean_text(soup.get_text(" ", strip=True))


def extract_pinia_state(html: str) -> dict | None:
    marker = "window.__PINIA_STATE__="
    start = html.find(marker)
    if start < 0:
        return None

    payload = html[start + len(marker):]
    try:
        state, _ = json.JSONDecoder().raw_decode(payload)
    except json.JSONDecodeError:
        return None

    return state if isinstance(state, dict) else None


def get_article_id_from_state(state: dict) -> str | None:
    post_id = state.get("pageArticleComments", {}).get("postId")
    if post_id is not None:
        return str(post_id)

    articles = state.get("articlesList", {}).get("articlesList", {})
    if isinstance(articles, dict) and articles:
        return str(next(iter(articles.keys())))

    return None


def extract_article_id_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    match = re.search(r"/articles/(\d+)/?", parsed.path)
    if match:
        return match.group(1)
    return None


def extract_article_id_from_html(html: str) -> str | None:
    state = extract_pinia_state(html)
    if state is not None:
        article_id = get_article_id_from_state(state)
        if article_id is not None:
            return article_id

    soup = BeautifulSoup(html, "lxml")
    canonical = soup.find("link", rel="canonical")
    if canonical is not None:
        href = canonical.get("href")
        if href:
            article_id = extract_article_id_from_url(href)
            if article_id is not None:
                return article_id

    for attr in ("data-article-id", "data-post-id", "data-id"):
        tag = soup.find(attrs={attr: True})
        if tag is not None:
            value = tag.get(attr)
            if value and str(value).isdigit():
                return str(value)

    match = re.search(r"/articles/(\d+)/?", html)
    if match:
        return match.group(1)

    return None


def collect_comments_from_refs(refs: dict, max_comments: int, root: list | None = None) -> list[str]:
    if not isinstance(refs, dict):
        return []

    ordered_ids: list[str] = []
    if isinstance(root, list):
        ordered_ids.extend(str(comment_id) for comment_id in root)

    ordered_ids.extend(comment_id for comment_id in refs.keys() if comment_id not in ordered_ids)

    comments: list[str] = []
    seen = set()

    for comment_id in ordered_ids:
        if len(comments) >= max_comments:
            break

        comment = refs.get(str(comment_id))
        if not isinstance(comment, dict) or comment.get("status") != "published":
            continue

        message = comment.get("message")
        if not isinstance(message, str):
            continue

        text = clean_comment_html(message)
        if not text or len(text) < 20:
            continue

        key = normalize_for_dedup(text)
        if key in seen:
            continue
        seen.add(key)
        comments.append(text)

    return comments


def extract_habr_comments_from_state(html: str, max_comments: int) -> list[str]:
    state = extract_pinia_state(html)
    if state is None:
        return []

    article_id = get_article_id_from_state(state)
    if article_id is None:
        return []

    article_comments = (
        state.get("comments", {})
        .get("articleComments", {})
        .get(article_id, {})
    )

    return collect_comments_from_refs(
        article_comments.get("refs", {}),
        max_comments,
        article_comments.get("root", []),
    )


def extract_habr_comments_from_dom(html: str, max_comments: int) -> list[str]:
    soup = BeautifulSoup(html, "lxml")

    comment_articles = soup.select("article.tm-comment-thread__comment")
    if comment_articles:
        candidates = []
        for article in comment_articles:
            body = article.select_one("div[data-comment-body] div.tm-comment div.tm-comment__body-content")
            if body is not None:
                candidates.append(body)
    else:
        candidates = soup.select("div.tm-comment__body-content")
        if not candidates:
            candidates = soup.select("div.comment__message, div.comments__message")

    comments: list[str] = []
    seen = set()

    for block in candidates:
        if len(comments) >= max_comments:
            break

        text = clean_comment_html(str(block))
        if not text or len(text) < 20:
            continue

        key = normalize_for_dedup(text)
        if key in seen:
            continue
        seen.add(key)
        comments.append(text)

    return comments


def extract_habr_comments(html: str, max_comments: int = 500) -> list[str]:
    comments = extract_habr_comments_from_state(html, max_comments)
    if comments:
        return comments

    return extract_habr_comments_from_dom(html, max_comments)


def fetch_habr_comments(article_id: str, max_comments: int = 500) -> list[str]:
    url = f"https://habr.com/kek/v2/articles/{article_id}/comments/?fl=ru&hl=ru"
    response = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=30)
    response.raise_for_status()
    data = response.json()

    refs = data.get("comments", {})
    if not isinstance(refs, dict):
        return []

    return collect_comments_from_refs(refs, max_comments)


def split_text_by_paragraphs(text: str, max_chars: int = 3500) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = ""

    for paragraph in paragraphs:
        if is_image_marker(paragraph):
            if current.strip():
                chunks.append(current.strip())
                current = ""
            chunks.append(paragraph)
            continue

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


def summarize_comments(client: OpenAI, comments: list[str]) -> str:
    if not comments:
        return ""

    # Keep the payload bounded; very long threads are noisy and expensive.
    joined = "\n\n".join(comments)

    # First stage: if too long, summarize chunks into short digests.
    if len(joined) > 12000:
        digests: list[str] = []
        chunks = split_text_by_paragraphs(joined, max_chars=6000)
        for i, chunk in enumerate(chunks, start=1):
            print(f"Summarizing comments chunk {i}/{len(chunks)}...", file=sys.stderr)
            resp = client.chat.completions.create(
                model=SUMMARY_MODEL,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "Ниже приведены комментарии к статье. Суммируй смысл этих комментариев в 4-6 предложениях "
                            "без цитирования пользователей, без списков и без Markdown. Сфокусируйся на ключевых тезисах, "
                            "возражениях и повторяющихся темах.\n\n"
                            f"{chunk}"
                        ),
                    }
                ],
            )
            digests.append(resp.choices[0].message.content.strip())

        joined = clean_text("\n\n".join(digests))

    # Second stage: final summary 15-20 sentences.
    resp = client.chat.completions.create(
        model=SUMMARY_MODEL,
        messages=[
            {
                "role": "user",
                "content": (
                    "Ниже приведены комментарии к статье. Суммируй смысл комментариев примерно в 15-20 предложений. "
                    "Без Markdown, без списков, без цитирования ников. "
                    "Передай общий консенсус, спорные места, сильные аргументы обеих сторон и практические выводы, "
                    "если они встречаются.\n\n"
                    f"{joined}"
                ),
            }
        ],
    )
    return clean_text(resp.choices[0].message.content.strip())


def translate_article(client: OpenAI, text: str) -> str:
    chunks = split_text_by_paragraphs(text)

    translated_chunks = []
    total = len(chunks)

    for i, chunk in enumerate(chunks, start=1):
        if is_image_marker(chunk):
            print(f"Keeping image {i}/{total}...", file=sys.stderr)
            translated_chunks.append(chunk)
        else:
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
    original_title, original_body = extract_habr_article(html, url)
    comments = extract_habr_comments(html)
    if not comments:
        article_id = extract_article_id_from_url(url) or extract_article_id_from_html(html)
        if article_id is not None:
            print(f"No comments found in article HTML. Fetching comments via Habr API for article {article_id}...", file=sys.stderr)
            try:
                comments = fetch_habr_comments(article_id)
            except (requests.RequestException, ValueError) as e:
                print(f"Could not fetch comments via Habr API: {e}", file=sys.stderr)
        else:
            print("Could not determine article ID for comments API fallback.", file=sys.stderr)

    client = make_client()

    print("Translating title...", file=sys.stderr)
    translated_title = translate_text(client, original_title)
    translated_title = clean_text(translated_title)

    combined_body = original_body
    if comments:
        print(f"Found {len(comments)} comments. Summarizing...", file=sys.stderr)
        comments_summary = summarize_comments(client, comments)
        if comments_summary:
            combined_body = clean_text(f"{original_body}\n\nComments\n\n{comments_summary}")
            print("Comments summary added to article body.", file=sys.stderr)
        else:
            print("Comments summary is empty. Article will be translated without comments.", file=sys.stderr)
    else:
        print("No comments found in article HTML or Habr API.", file=sys.stderr)

    print("Translating article body...", file=sys.stderr)
    translated_body = translate_article(client, combined_body)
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
