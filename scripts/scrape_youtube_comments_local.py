import argparse
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import requests


YOUTUBE_WATCH = "https://www.youtube.com/watch?v={video_id}"
YOUTUBEI_NEXT = "https://www.youtube.com/youtubei/v1/next?key={api_key}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape public YouTube comments/replies locally from video URLs or IDs."
    )
    parser.add_argument("--url", action="append", help="YouTube video URL or video ID. Can be repeated.")
    parser.add_argument("--input", help="Optional text/CSV file containing video URLs or IDs.")
    parser.add_argument("--outdir", required=True, help="Output directory for JSONL and manifest files.")
    parser.add_argument("--max-videos", type=int, default=20, help="Maximum videos to process.")
    parser.add_argument("--comments-per-video", type=int, default=100, help="Maximum top-level comments per video.")
    parser.add_argument("--max-replies-per-video", type=int, default=100, help="Maximum replies per video.")
    parser.add_argument("--include-replies", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--sleep-seconds", type=float, default=0.0, help="Optional pause between videos.")
    parser.add_argument("--request-timeout", type=float, default=20.0)
    parser.add_argument("--dry-run", action="store_true", help="Print selected videos without scraping.")
    return parser.parse_args()


def stable_id(*parts: Any) -> str:
    raw = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def video_id_from_url(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"[\w-]{11}", value):
        return value
    patterns = [
        r"youtube\.com/watch\?v=([\w-]{11})",
        r"youtube\.com/shorts/([\w-]{11})",
        r"youtu\.be/([\w-]{11})",
        r"youtube\.com/embed/([\w-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, value)
        if match:
            return match.group(1)
    raise ValueError(f"Cannot extract YouTube video ID from {value}")


def load_video_ids(args: argparse.Namespace) -> List[str]:
    raw_values = list(args.url or [])
    if args.input:
        input_path = Path(args.input)
        text = input_path.read_text(encoding="utf-8-sig")
        raw_values.extend(
            item.strip()
            for item in re.split(r"[\n,]", text)
            if item.strip() and not item.strip().startswith("#")
        )

    seen = set()
    video_ids = []
    for value in raw_values:
        video_id = video_id_from_url(value)
        if video_id in seen:
            continue
        seen.add(video_id)
        video_ids.append(video_id)
    return video_ids[: args.max_videos]


def extract_json_object(text: str, marker: str | List[str]) -> Dict[str, Any]:
    markers = [marker] if isinstance(marker, str) else marker
    marker_index = -1
    found_marker = markers[0]
    for candidate in markers:
        marker_index = text.find(candidate)
        if marker_index >= 0:
            found_marker = candidate
            break
    if marker_index < 0:
        raise ValueError(f"Cannot find any of: {', '.join(markers)}")
    start = text.find("{", marker_index)
    if start < 0:
        raise ValueError(f"Cannot find JSON object after {found_marker}")

    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : index + 1])

    raise ValueError(f"Unterminated JSON object after {found_marker}")


def walk(value: Any) -> Iterable[Any]:
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def text_value(value: Any) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if "simpleText" in value:
            return str(value["simpleText"])
        runs = value.get("runs") or []
        return "".join(str(run.get("text", "")) for run in runs)
    return str(value)


def continuation_token(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    endpoint = value.get("continuationEndpoint") or value
    command = endpoint.get("continuationCommand") if isinstance(endpoint, dict) else None
    if isinstance(command, dict):
        return command.get("token")
    return None


def find_first_continuation(value: Any) -> str | None:
    for node in walk(value):
        token = continuation_token(node)
        if token:
            return token
    return None


def command_items(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for endpoint in response.get("onResponseReceivedEndpoints", []):
        for key in ("reloadContinuationItemsCommand", "appendContinuationItemsAction"):
            command = endpoint.get(key)
            if command:
                items.extend(command.get("continuationItems") or [])
    return items


def comment_renderer_to_row(
    renderer: Dict[str, Any],
    video_id: str,
    source_video_url: str,
    depth: int,
    parent_comment_id: str | None,
) -> Dict[str, Any]:
    author_endpoint = renderer.get("authorEndpoint") or {}
    browse_endpoint = author_endpoint.get("browseEndpoint") or {}
    thumbnails = ((renderer.get("authorThumbnail") or {}).get("thumbnails") or [{}])
    raw_comment_id = renderer.get("commentId")
    text = text_value(renderer.get("contentText"))
    comment_id = stable_id(video_id, raw_comment_id, renderer.get("authorText"), text)
    return {
        "collection_platform": "youtube",
        "source_type": "reply" if depth else "comment",
        "source_video_url": source_video_url,
        "source_video_id": video_id,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "comment_id": comment_id,
        "raw_comment_id": raw_comment_id,
        "parent_comment_id": parent_comment_id,
        "text": text,
        "date": text_value(renderer.get("publishedTimeText")),
        "likesCount": text_value(renderer.get("voteCount")),
        "profileName": text_value(renderer.get("authorText")),
        "username": browse_endpoint.get("canonicalBaseUrl", "").lstrip("/"),
        "author_channel_id": browse_endpoint.get("browseId"),
        "avatar": thumbnails[-1].get("url"),
        "threadingDepth": depth,
        "reply_count": renderer.get("replyCount", 0),
    }


def parse_comment_threads(
    items: List[Dict[str, Any]],
    video_id: str,
    source_video_url: str,
) -> Tuple[List[Dict[str, Any]], List[Tuple[str, str]]]:
    comments = []
    reply_continuations = []

    for node in walk(items):
        if not isinstance(node, dict) or "commentThreadRenderer" not in node:
            continue
        thread = node["commentThreadRenderer"]
        comment = ((thread.get("comment") or {}).get("commentRenderer") or {})
        if comment:
            row = comment_renderer_to_row(comment, video_id, source_video_url, 0, None)
            comments.append(row)
            parent_id = row["comment_id"]
            replies = ((thread.get("replies") or {}).get("commentRepliesRenderer") or {})
            for content in replies.get("contents") or []:
                token = continuation_token(content)
                if token:
                    reply_continuations.append((parent_id, token))

    return comments, reply_continuations


def parse_reply_rows(
    items: List[Dict[str, Any]],
    video_id: str,
    source_video_url: str,
    parent_comment_id: str,
) -> Tuple[List[Dict[str, Any]], str | None]:
    rows = []
    next_token = None
    for item in items:
        renderer = item.get("commentRenderer")
        if renderer:
            rows.append(comment_renderer_to_row(renderer, video_id, source_video_url, 1, parent_comment_id))
            continue
        token = continuation_token(item)
        if token:
            next_token = token
    return rows, next_token


def request_next(
    session: requests.Session,
    api_key: str,
    context: Dict[str, Any],
    continuation: str,
    timeout: float,
) -> Dict[str, Any]:
    response = session.post(
        YOUTUBEI_NEXT.format(api_key=api_key),
        json={"context": context, "continuation": continuation},
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()


def scrape_video(
    session: requests.Session,
    video_id: str,
    comments_per_video: int,
    max_replies_per_video: int,
    include_replies: bool,
    timeout: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    source_video_url = YOUTUBE_WATCH.format(video_id=video_id)
    response = session.get(source_video_url, timeout=timeout)
    response.raise_for_status()

    ytcfg = extract_json_object(response.text, "ytcfg.set(")
    initial_data = extract_json_object(response.text, ["var ytInitialData =", "ytInitialData ="])
    api_key = ytcfg["INNERTUBE_API_KEY"]
    context = ytcfg["INNERTUBE_CONTEXT"]
    continuation = find_first_continuation(initial_data)
    if not continuation:
        return [], [], {"status": "no_comments_continuation"}

    comments: List[Dict[str, Any]] = []
    replies: List[Dict[str, Any]] = []
    reply_continuations: List[Tuple[str, str]] = []
    next_token = continuation

    while next_token and len(comments) < comments_per_video:
        data = request_next(session, api_key, context, next_token, timeout)
        items = command_items(data)
        batch_comments, batch_reply_tokens = parse_comment_threads(items, video_id, source_video_url)
        comments.extend(batch_comments)
        reply_continuations.extend(batch_reply_tokens)
        next_token = None
        for item in reversed(items):
            token = continuation_token(item)
            if token:
                next_token = token
                break
        if not batch_comments and not next_token:
            break

    comments = comments[:comments_per_video]

    if include_replies and max_replies_per_video > 0:
        for parent_comment_id, reply_token in reply_continuations:
            token = reply_token
            while token and len(replies) < max_replies_per_video:
                data = request_next(session, api_key, context, token, timeout)
                rows, token = parse_reply_rows(command_items(data), video_id, source_video_url, parent_comment_id)
                replies.extend(rows)
                if not rows and not token:
                    break
            if len(replies) >= max_replies_per_video:
                break

    return comments, replies[:max_replies_per_video], {"status": "succeeded"}


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    count = 0
    with path.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def main() -> None:
    args = parse_args()
    video_ids = load_video_ids(args)
    print(f"Selected {len(video_ids)} YouTube videos")
    if args.dry_run:
        for video_id in video_ids:
            print(YOUTUBE_WATCH.format(video_id=video_id))
        return

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
    )

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    comments_path = outdir / f"dataset_youtube-comments_{timestamp}.jsonl"
    replies_path = outdir / f"dataset_youtube-replies_{timestamp}.jsonl"
    manifest_path = outdir / f"dataset_youtube-comments-replies_{timestamp}.manifest.json"

    all_comments: List[Dict[str, Any]] = []
    all_replies: List[Dict[str, Any]] = []
    manifest = {
        "max_videos": args.max_videos,
        "comments_per_video": args.comments_per_video,
        "max_replies_per_video": args.max_replies_per_video,
        "include_replies": args.include_replies,
        "videos": [],
    }

    for index, video_id in enumerate(video_ids, start=1):
        print(f"[{index}/{len(video_ids)}] {video_id}")
        try:
            comments, replies, status = scrape_video(
                session,
                video_id,
                comments_per_video=args.comments_per_video,
                max_replies_per_video=args.max_replies_per_video,
                include_replies=args.include_replies,
                timeout=args.request_timeout,
            )
            all_comments.extend(comments)
            all_replies.extend(replies)
            manifest["videos"].append(
                {
                    "video_id": video_id,
                    "video_url": YOUTUBE_WATCH.format(video_id=video_id),
                    **status,
                    "scraped_comments": len(comments),
                    "scraped_replies": len(replies),
                }
            )
            print(f"  collected comments={len(comments)} replies={len(replies)}")
        except Exception as exc:
            manifest["videos"].append(
                {
                    "video_id": video_id,
                    "video_url": YOUTUBE_WATCH.format(video_id=video_id),
                    "status": "failed",
                    "error": str(exc),
                }
            )
            print(f"  failed: {exc}")
        if args.sleep_seconds > 0:
            time.sleep(args.sleep_seconds)

    comment_count = write_jsonl(comments_path, all_comments)
    reply_count = write_jsonl(replies_path, all_replies)
    manifest.update(
        {
            "comments_output": str(comments_path),
            "replies_output": str(replies_path),
            "comment_rows": comment_count,
            "reply_rows": reply_count,
            "total_rows": comment_count + reply_count,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Saved comments: {comments_path} ({comment_count})")
    print(f"Saved replies: {replies_path} ({reply_count})")
    print(f"Saved manifest: {manifest_path}")


if __name__ == "__main__":
    main()
