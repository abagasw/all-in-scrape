from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


URL_FIELDS = (
    "url",
    "postUrl",
    "post_url",
    "facebookUrl",
    "webVideoUrl",
    "videoUrl",
    "video_url",
    "link",
    "tweetUrl",
    "twitterUrl",
    "permalink",
)


def iter_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                rows.append(item)
    return rows


def walk(value: Any) -> list[Any]:
    values = [value]
    if isinstance(value, dict):
        for child in value.values():
            values.extend(walk(child))
    elif isinstance(value, list):
        for child in value:
            values.extend(walk(child))
    return values


def normalize_url(url: str) -> str:
    return url.strip().rstrip(").,;\"'")


def classify_url(url: str) -> str | None:
    lowered = url.lower()
    if "facebook.com" in lowered or "fb.watch" in lowered:
        return "facebook_post_urls"
    if "threads.net" in lowered:
        return "threads_post_urls"
    if "youtube.com" in lowered or "youtu.be" in lowered:
        return "youtube_video_urls"
    if "tiktok.com" in lowered:
        return "tiktok_video_urls"
    if "twitter.com" in lowered or "x.com" in lowered:
        return "tweet_urls"
    return None


def urls_from_item(item: dict[str, Any]) -> set[str]:
    urls: set[str] = set()
    for field in URL_FIELDS:
        value = item.get(field)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            urls.add(normalize_url(value))

    for value in walk(item):
        if not isinstance(value, str):
            continue
        for match in re.findall(r"https?://[^\s<>\"]+", value):
            urls.add(normalize_url(match))

    return urls


def extract_urls(input_path: Path, output_path: Path) -> dict[str, Any]:
    buckets: dict[str, set[str]] = {
        "facebook_post_urls": set(),
        "threads_post_urls": set(),
        "youtube_video_urls": set(),
        "tiktok_video_urls": set(),
        "tweet_urls": set(),
        "other_urls": set(),
    }

    row_count = 0
    for item in iter_jsonl(input_path):
        row_count += 1
        for url in urls_from_item(item):
            bucket = classify_url(url) or "other_urls"
            buckets[bucket].add(url)

    result = {
        "input_path": str(input_path),
        "row_count": row_count,
        "counts": {key: len(value) for key, value in buckets.items()},
        "urls": {key: sorted(value) for key, value in buckets.items()},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
