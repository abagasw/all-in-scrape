import argparse
import hashlib
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

import pandas as pd
import requests


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape TikTok comments/replies from an Apify TikTok posts CSV using abagasw/tiktok-comment-scrapper."
    )
    parser.add_argument("--input", required=True, help="TikTok posts CSV containing webVideoUrl.")
    parser.add_argument("--outdir", required=True, help="Output directory for JSONL and manifest.")
    parser.add_argument("--max-posts", type=int, default=20, help="Maximum videos to process.")
    parser.add_argument("--offset", type=int, default=0, help="Skip this many videos after sorting/filtering.")
    parser.add_argument("--min-comments", type=int, default=1, help="Skip videos below this commentCount.")
    parser.add_argument("--comments-per-post", type=int, default=50, help="Maximum top-level comments per video.")
    parser.add_argument("--max-replies-per-post", type=int, default=100, help="Maximum replies per video.")
    parser.add_argument("--request-timeout", type=float, default=20.0, help="HTTP timeout per TikTok API request.")
    parser.add_argument("--sort-by-comments", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--sleep-seconds", type=float, default=0.0, help="Optional pause between videos.")
    parser.add_argument("--dry-run", action="store_true", help="Only print selected videos.")
    return parser.parse_args()


def video_id_from_url(url: str) -> str:
    if re.fullmatch(r"\d+", url):
        return url
    parts = url.split("?")[0].rstrip("/").split("/")
    if "video" in parts:
        return parts[parts.index("video") + 1]
    raise ValueError(f"Cannot extract TikTok video id from {url}")


def stable_id(*parts: Any) -> str:
    raw = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def to_int(value: Any) -> int:
    if value is None or pd.isna(value):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def format_date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return str(value)
    if value > 10_000_000_000:
        value = value / 1000
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()


def load_posts(path: Path, min_comments: int, sort_by_comments: bool, offset: int, max_posts: int) -> List[Dict[str, Any]]:
    df = pd.read_csv(path)
    if "webVideoUrl" not in df.columns:
        raise SystemExit("Input CSV must contain webVideoUrl")

    df = df[df["webVideoUrl"].notna()].copy()
    df["commentCount"] = pd.to_numeric(df.get("commentCount", 0), errors="coerce").fillna(0).astype(int)
    df = df[df["commentCount"] >= min_comments]
    df = df.drop_duplicates(subset=["webVideoUrl"])
    if sort_by_comments:
        df = df.sort_values("commentCount", ascending=False)
    selected = df.iloc[offset : offset + max_posts]

    rows = []
    for _, row in selected.iterrows():
        url = str(row["webVideoUrl"])
        rows.append(
            {
                "video_url": url,
                "video_id": video_id_from_url(url),
                "post_text": row.get("text"),
                "author": row.get("authorMeta/name") or row.get("authorMeta/nickName"),
                "search_query": row.get("searchQuery"),
                "comment_count": to_int(row.get("commentCount")),
                "digg_count": to_int(row.get("diggCount")),
                "share_count": to_int(row.get("shareCount")),
                "create_time": row.get("createTimeISO") or row.get("createTime"),
            }
        )
    return rows


def request_json(session: requests.Session, url: str, timeout: float) -> Dict[str, Any]:
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    return response.json()


def fetch_replies(
    session: requests.Session,
    video_id: str,
    comment_id: str,
    remaining_limit: int,
    timeout: float,
) -> List[Dict[str, Any]]:
    if remaining_limit <= 0:
        return []

    replies: List[Dict[str, Any]] = []
    cursor = 0
    while len(replies) < remaining_limit:
        count = min(20, remaining_limit - len(replies))
        url = (
            "https://www.tiktok.com/api/comment/list/reply/"
            f"?aid=1988&comment_id={comment_id}&item_id={video_id}&count={count}&cursor={cursor}"
        )
        data = request_json(session, url, timeout)
        raw_replies = data.get("comments") or []
        if not raw_replies:
            break
        replies.extend(raw_replies[:count])
        cursor += len(raw_replies)
        if not data.get("has_more"):
            break
    return replies[:remaining_limit]


def normalize_reply(reply: Dict[str, Any]) -> Dict[str, Any]:
    user = reply.get("user") or {}
    avatar = ((user.get("avatar_thumb") or {}).get("url_list") or [None])[0]
    return {
        "reply_to_nickname": reply.get("reply_to_nickname"),
        "reply_to_reply_id": reply.get("reply_to_reply_id"),
        "reply_to_userid": reply.get("reply_to_userid"),
        "reply_to_username": reply.get("reply_to_username"),
        "text": reply.get("text", ""),
        "likes": reply.get("digg_count", 0),
        "create_time": format_date(reply.get("create_time")),
        "username": user.get("unique_id"),
        "nickname": user.get("nickname"),
        "avatar": avatar,
    }


def normalize_comment(comment: Dict[str, Any]) -> Dict[str, Any]:
    user = comment.get("user") or {}
    avatar = ((user.get("avatar_thumb") or {}).get("url_list") or [None])[0]
    return {
        "cid": comment.get("cid"),
        "username": user.get("unique_id"),
        "nickname": user.get("nickname"),
        "comment": comment.get("text", ""),
        "create_time": format_date(comment.get("create_time")),
        "likes": comment.get("digg_count", 0),
        "total_reply": comment.get("reply_comment_total", 0),
        "avatar": avatar,
    }


def scrape_video(
    video: Dict[str, Any],
    comments_per_post: int,
    max_replies_per_post: int,
    request_timeout: float,
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
            "Referer": video["video_url"],
        }
    )
    all_comments: List[Dict[str, Any]] = []
    seen_comments = set()

    page_count = max(1, math.ceil(comments_per_post / 20))
    for page_index in range(page_count):
        cursor = page_index * 20
        url = (
            "https://www.tiktok.com/api/comment/list/"
            f"?aid=1988&aweme_id={video['video_id']}&count=20&cursor={cursor}"
        )
        data = request_json(session, url, request_timeout)
        if data.get("status_code", 0) not in (0, None):
            break
        comments = data.get("comments", []) if data else []
        if not comments:
            break

        for comment in comments:
            normalized = normalize_comment(comment)
            comment_key = stable_id(
                video["video_id"],
                normalized.get("cid"),
                normalized.get("username"),
                normalized.get("comment"),
                normalized.get("create_time"),
            )
            if comment_key in seen_comments:
                continue
            if not str(normalized.get("comment") or "").strip():
                continue
            seen_comments.add(comment_key)
            if max_replies_per_post > 0 and normalized.get("cid") and normalized.get("total_reply", 0) > 0:
                remaining = max_replies_per_post - sum(len(item.get("replies", [])) for item in all_comments)
                raw_replies = fetch_replies(
                    session,
                    video_id=video["video_id"],
                    comment_id=str(normalized["cid"]),
                    remaining_limit=remaining,
                    timeout=request_timeout,
                )
                normalized["replies"] = [normalize_reply(reply) for reply in raw_replies]
            else:
                normalized["replies"] = []
            all_comments.append(normalized)
            if len(all_comments) >= comments_per_post:
                break
        if len(all_comments) >= comments_per_post:
            break

    top_level_rows: List[Dict[str, Any]] = []
    reply_rows: List[Dict[str, Any]] = []
    captured_at = datetime.now(timezone.utc).isoformat()
    reply_count = 0

    for comment_index, comment in enumerate(all_comments):
        comment_id = stable_id(
            video["video_id"],
            comment_index,
            comment.get("cid"),
            comment.get("username"),
            comment.get("comment"),
            comment.get("create_time"),
        )
        base = {
            "collection_platform": "tiktok",
            "source_type": "comment",
            "source_post_url": video["video_url"],
            "source_post_id": video["video_id"],
            "source_keyword": video.get("search_query"),
            "source_post_comments_count": video.get("comment_count"),
            "source_post_text": video.get("post_text"),
            "captured_at_utc": captured_at,
            "comment_id": comment_id,
            "text": comment.get("comment"),
            "date": comment.get("create_time"),
            "likesCount": comment.get("likes", 0),
            "profileName": comment.get("nickname"),
            "username": comment.get("username"),
            "threadingDepth": 0,
            "reply_count": comment.get("total_reply", 0),
        }
        top_level_rows.append(base)

        for reply_index, reply in enumerate(comment.get("replies", []) or []):
            if reply_count >= max_replies_per_post:
                break
            if not str(reply.get("text") or "").strip():
                continue
            reply_rows.append(
                {
                    "collection_platform": "tiktok",
                    "source_type": "reply",
                    "source_post_url": video["video_url"],
                    "source_post_id": video["video_id"],
                    "source_keyword": video.get("search_query"),
                    "source_post_comments_count": video.get("comment_count"),
                    "source_post_text": video.get("post_text"),
                    "captured_at_utc": captured_at,
                    "comment_id": comment_id,
                    "raw_comment_id": comment.get("cid"),
                    "reply_id": stable_id(comment_id, reply_index, reply.get("username"), reply.get("text")),
                    "text": reply.get("text"),
                    "date": reply.get("create_time"),
                    "likesCount": reply.get("likes", 0),
                    "profileName": reply.get("nickname"),
                    "username": reply.get("username"),
                    "reply_to_username": reply.get("reply_to_username"),
                    "reply_to_nickname": reply.get("reply_to_nickname"),
                    "threadingDepth": 1,
                }
            )
            reply_count += 1
        if reply_count >= max_replies_per_post:
            break

    return top_level_rows, reply_rows


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    count = 0
    with path.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def main() -> None:
    args = parse_args()
    input_path = Path(args.input)
    outdir = Path(args.outdir)
    videos = load_posts(
        input_path,
        min_comments=args.min_comments,
        sort_by_comments=args.sort_by_comments,
        offset=args.offset,
        max_posts=args.max_posts,
    )

    print(f"Selected {len(videos)} TikTok videos")
    if args.dry_run:
        for video in videos:
            print(f"{video['comment_count']:>7} comments | {video['search_query']} | {video['video_url']}")
        return

    outdir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    comments_path = outdir / f"dataset_tiktok-comments_{timestamp}.jsonl"
    replies_path = outdir / f"dataset_tiktok-replies_{timestamp}.jsonl"
    manifest_path = outdir / f"dataset_tiktok-comments-replies_{timestamp}.manifest.json"

    all_comments: List[Dict[str, Any]] = []
    all_replies: List[Dict[str, Any]] = []
    manifest = {
        "input": str(input_path),
        "offset": args.offset,
        "max_posts": args.max_posts,
        "min_comments": args.min_comments,
        "comments_per_post": args.comments_per_post,
        "max_replies_per_post": args.max_replies_per_post,
        "videos": [],
    }

    for index, video in enumerate(videos, start=1):
        print(f"[{index}/{len(videos)}] {video['video_id']} comments={video['comment_count']}")
        try:
            comments, replies = scrape_video(
                video,
                comments_per_post=args.comments_per_post,
                max_replies_per_post=args.max_replies_per_post,
                request_timeout=args.request_timeout,
            )
            all_comments.extend(comments)
            all_replies.extend(replies)
            manifest["videos"].append(
                {
                    **video,
                    "scraped_comments": len(comments),
                    "scraped_replies": len(replies),
                    "status": "succeeded",
                }
            )
            print(f"  collected comments={len(comments)} replies={len(replies)}")
        except Exception as exc:
            manifest["videos"].append({**video, "status": "failed", "error": str(exc)})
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
            "created_at": datetime.now().isoformat(),
        }
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Saved comments: {comments_path} ({comment_count})")
    print(f"Saved replies: {replies_path} ({reply_count})")
    print(f"Saved manifest: {manifest_path}")


if __name__ == "__main__":
    main()
