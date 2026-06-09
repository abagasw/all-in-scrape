import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

from apify_client import ApifyClient


DEFAULT_ACTOR_ID = "us5srxAYnsrkgUv2v"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape Facebook post comments from URLs collected in a Facebook posts dataset."
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Facebook posts JSON file containing post URLs.",
    )
    parser.add_argument(
        "--max-posts",
        type=int,
        default=50,
        help="Maximum unique post URLs to process, sorted by comments_count by default.",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Skip this many selected post URLs after sorting/filtering. Useful for continuing after a test batch.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Number of post URLs sent to the actor per run.",
    )
    parser.add_argument(
        "--results-limit",
        type=int,
        default=10,
        help="Actor resultsLimit value. Usually comments per run or per URL depending on actor behavior.",
    )
    parser.add_argument(
        "--min-comments",
        type=int,
        default=1,
        help="Skip posts whose comments_count is below this value.",
    )
    parser.add_argument(
        "--sort-by-comments",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Prioritize posts with the highest comments_count.",
    )
    parser.add_argument(
        "--include-nested-comments",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Include replies/nested comments when supported by the actor.",
    )
    parser.add_argument(
        "--view-option",
        default="RANKED_UNFILTERED",
        help="Actor viewOption value.",
    )
    parser.add_argument("--actor-id", default=DEFAULT_ACTOR_ID, help="Apify actor ID.")
    parser.add_argument(
        "--outdir",
        default="raw data",
        help="Output directory. Defaults to the existing raw data folder.",
    )
    parser.add_argument(
        "--format",
        choices=["jsonl", "csv"],
        default="jsonl",
        help="Output format. JSONL is safer because actor fields can vary.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only print selected URLs and write no Apify runs.",
    )
    return parser.parse_args()


def require_token() -> str:
    token = os.getenv("APIFY_API_TOKEN") or os.getenv("APIFY_TOKEN")
    if not token:
        raise SystemExit(
            "Missing token. Set APIFY_API_TOKEN first, for example:\n"
            "PowerShell: $env:APIFY_API_TOKEN='your_token_here'"
        )
    return token


def get_run_field(run: Any, field_name: str, alias: str | None = None) -> Any:
    if isinstance(run, dict):
        return run.get(alias or field_name)
    return getattr(run, field_name)


def to_int(value: Any) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def repair_text(value: str) -> str:
    if not any(marker in value for marker in ("â", "Ã", "Â")):
        return value
    try:
        return value.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return value


def repair_mojibake(value: Any) -> Any:
    if isinstance(value, str):
        return repair_text(value)
    if isinstance(value, list):
        return [repair_mojibake(item) for item in value]
    if isinstance(value, dict):
        return {key: repair_mojibake(item) for key, item in value.items()}
    return value


def load_posts(
    path: Path,
    min_comments: int,
    sort_by_comments: bool,
    max_posts: int,
    offset: int,
) -> List[Dict[str, Any]]:
    posts = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(posts, list):
        raise SystemExit(f"Expected a JSON array in {path}")

    by_url: Dict[str, Dict[str, Any]] = {}
    for item in posts:
        url = item.get("url")
        if not url:
            continue
        comments_count = to_int(item.get("comments_count") or item.get("commentsCount"))
        if comments_count < min_comments:
            continue

        existing = by_url.get(url)
        if existing and existing["comments_count"] >= comments_count:
            continue

        by_url[url] = {
            "url": url,
            "post_id": item.get("post_id") or item.get("postId"),
            "comments_count": comments_count,
            "reactions_count": to_int(item.get("reactions_count") or item.get("reactionsCount")),
            "shares_count": to_int(item.get("reshare_count") or item.get("sharesCount")),
            "source_keyword": item.get("keyword (search term)") or item.get("query"),
            "post_message": item.get("message") or item.get("postText"),
            "post_timestamp": item.get("timestamp"),
        }

    selected = list(by_url.values())
    if sort_by_comments:
        selected.sort(key=lambda item: item["comments_count"], reverse=True)

    return selected[offset : offset + max_posts]


def batched(items: List[Dict[str, Any]], batch_size: int) -> Iterable[List[Dict[str, Any]]]:
    for index in range(0, len(items), batch_size):
        yield items[index : index + batch_size]


def comment_identity(item: Dict[str, Any]) -> str:
    for key in ("id", "commentId", "comment_id", "url", "commentUrl"):
        value = item.get(key)
        if value:
            return str(value)
    return json.dumps(item, sort_keys=True, ensure_ascii=False)


def flatten_for_csv(item: Dict[str, Any]) -> Dict[str, Any]:
    flattened = {}
    for key, value in item.items():
        if isinstance(value, (dict, list)):
            flattened[key] = json.dumps(value, ensure_ascii=False)
        else:
            flattened[key] = value
    return flattened


def write_jsonl(path: Path, items: Iterable[Dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as file:
        for item in items:
            file.write(json.dumps(item, ensure_ascii=False) + "\n")


def write_csv(path: Path, items: List[Dict[str, Any]]) -> None:
    rows = [flatten_for_csv(item) for item in items]
    fieldnames = sorted({key for row in rows for key in row.keys()})
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def run_actor(
    client: ApifyClient,
    actor_id: str,
    posts: List[Dict[str, Any]],
    results_limit: int,
    include_nested_comments: bool,
    view_option: str,
) -> tuple[str, List[Dict[str, Any]]]:
    url_to_post = {post["url"]: post for post in posts}
    run_input = {
        "startUrls": [{"url": post["url"]} for post in posts],
        "resultsLimit": results_limit,
        "includeNestedComments": include_nested_comments,
        "viewOption": view_option,
    }

    run = client.actor(actor_id).call(run_input=run_input)
    captured_at = datetime.now(timezone.utc).isoformat()
    default_dataset_id = get_run_field(run, "default_dataset_id", "defaultDatasetId")
    run_id = get_run_field(run, "id")

    results = []
    for item in client.dataset(default_dataset_id).iterate_items():
        item = repair_mojibake(item)
        source_url = (
            item.get("postUrl")
            or item.get("post_url")
            or item.get("url")
            or item.get("facebookUrl")
        )
        source_post = url_to_post.get(source_url, {})
        results.append(
            {
                "collection_platform": "facebook",
                "source_type": "comment",
                "source_post_url": source_url,
                "source_post_id": source_post.get("post_id"),
                "source_post_comments_count": source_post.get("comments_count"),
                "source_keyword": source_post.get("source_keyword"),
                "apify_actor_id": actor_id,
                "apify_run_id": run_id,
                "captured_at_utc": captured_at,
                **item,
            }
        )

    return run_id, results


def main() -> None:
    args = parse_args()
    selected_posts = load_posts(
        path=Path(args.input),
        min_comments=args.min_comments,
        sort_by_comments=args.sort_by_comments,
        max_posts=args.max_posts,
        offset=args.offset,
    )

    print(f"Selected {len(selected_posts)} unique post URLs")
    if args.dry_run:
        for post in selected_posts:
            print(f"{post['comments_count']:>6} comments | {post['url']}")
        return

    client = ApifyClient(require_token())
    output_dir = Path(args.outdir)
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_path = output_dir / f"dataset_facebook-comments_{timestamp}.{args.format}"
    manifest_path = output_dir / f"dataset_facebook-comments_{timestamp}.manifest.json"

    all_items: List[Dict[str, Any]] = []
    seen = set()
    manifest = {
        "actor_id": args.actor_id,
        "input": args.input,
        "max_posts": args.max_posts,
        "offset": args.offset,
        "batch_size": args.batch_size,
        "results_limit": args.results_limit,
        "include_nested_comments": args.include_nested_comments,
        "view_option": args.view_option,
        "batches": [],
        "output": str(output_path),
    }

    for batch_index, batch in enumerate(batched(selected_posts, args.batch_size), start=1):
        print(f"Running batch {batch_index}: {len(batch)} post URLs")
        run_id, items = run_actor(
            client=client,
            actor_id=args.actor_id,
            posts=batch,
            results_limit=args.results_limit,
            include_nested_comments=args.include_nested_comments,
            view_option=args.view_option,
        )

        added_count = 0
        for item in items:
            identity = comment_identity(item)
            if identity in seen:
                continue
            seen.add(identity)
            all_items.append(item)
            added_count += 1

        manifest["batches"].append(
            {
                "batch_index": batch_index,
                "apify_run_id": run_id,
                "post_count": len(batch),
                "post_urls": [post["url"] for post in batch],
                "raw_result_count": len(items),
                "deduped_added_count": added_count,
            }
        )
        print(f"Collected {len(items)} raw comments, added {added_count} after dedupe")

    if args.format == "jsonl":
        write_jsonl(output_path, all_items)
    else:
        write_csv(output_path, all_items)

    manifest["total_result_count"] = len(all_items)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Saved {len(all_items)} deduped comments to {output_path}")
    print(f"Saved manifest to {manifest_path}")


if __name__ == "__main__":
    main()
