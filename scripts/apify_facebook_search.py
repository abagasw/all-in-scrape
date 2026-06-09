import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from apify_client import ApifyClient


DEFAULT_ACTOR_ID = "4YfcIWyRtJHJ5Ha3a"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the Apify Facebook search actor with manually supplied queries."
    )
    parser.add_argument(
        "--query",
        action="append",
        required=True,
        help="Manual query. Can be passed more than once.",
    )
    parser.add_argument("--max-posts", type=int, default=100, help="Maximum posts per query run.")
    parser.add_argument("--actor-id", default=DEFAULT_ACTOR_ID, help="Apify actor ID.")
    parser.add_argument(
        "--search-url",
        default="",
        help="Optional Facebook search URL. Defaults to an empty string so the actor uses searchQuery.",
    )
    parser.add_argument(
        "--post-time-range",
        default=None,
        help="Optional actor-specific postTimeRange value, for example LAST_WEEK if supported by the actor.",
    )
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
    return parser.parse_args()


def get_queries(args: argparse.Namespace) -> List[Tuple[str, str]]:
    return [(f"manual_{index}", query) for index, query in enumerate(args.query, start=1)]


def require_token() -> str:
    token = os.getenv("APIFY_API_TOKEN") or os.getenv("APIFY_TOKEN")
    if not token:
        raise SystemExit(
            "Missing token. Set APIFY_API_TOKEN first, for example:\n"
            "PowerShell: $env:APIFY_API_TOKEN='your_token_here'"
        )
    return token


def flatten_for_csv(item: Dict[str, Any]) -> Dict[str, Any]:
    flattened = {}
    for key, value in item.items():
        if isinstance(value, (dict, list)):
            flattened[key] = json.dumps(value, ensure_ascii=False)
        else:
            flattened[key] = value
    return flattened


def get_run_field(run: Any, field_name: str, alias: str | None = None) -> Any:
    if isinstance(run, dict):
        return run.get(alias or field_name)
    return getattr(run, field_name)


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
    cluster: str,
    query: str,
    max_posts: int,
    search_url: str,
    post_time_range: str | None,
) -> List[Dict[str, Any]]:
    run_input = {
        "searchQuery": query,
        "searchUrl": search_url,
        "maxPosts": max_posts,
    }
    if post_time_range:
        run_input["postTimeRange"] = post_time_range

    run = client.actor(actor_id).call(run_input=run_input)
    captured_at = datetime.now(timezone.utc).isoformat()
    default_dataset_id = get_run_field(run, "default_dataset_id", "defaultDatasetId")
    run_id = get_run_field(run, "id")

    results = []
    for item in client.dataset(default_dataset_id).iterate_items():
        enriched = {
            "collection_platform": "facebook",
            "query_cluster": cluster,
            "query": query,
            "apify_actor_id": actor_id,
            "apify_run_id": run_id,
            "captured_at_utc": captured_at,
            **item,
        }
        results.append(enriched)

    return results


def main() -> None:
    args = parse_args()
    token = require_token()
    client = ApifyClient(token)

    output_dir = Path(args.outdir)
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_path = output_dir / f"dataset_facebook-apify_{timestamp}.{args.format}"
    manifest_path = output_dir / f"dataset_facebook-apify_{timestamp}.manifest.json"

    all_items: List[Dict[str, Any]] = []
    manifest = {
        "actor_id": args.actor_id,
        "max_posts_per_query": args.max_posts,
        "post_time_range": args.post_time_range,
        "queries": [],
        "output": str(output_path),
    }

    for cluster, query in get_queries(args):
        print(f"Running {cluster}: maxPosts={args.max_posts}")
        items = run_actor(
            client=client,
            actor_id=args.actor_id,
            cluster=cluster,
            query=query,
            max_posts=args.max_posts,
            search_url=args.search_url,
            post_time_range=args.post_time_range,
        )
        all_items.extend(items)
        manifest["queries"].append(
            {
                "cluster": cluster,
                "query": query,
                "result_count": len(items),
            }
        )
        print(f"Collected {len(items)} items for {cluster}")

    if args.format == "jsonl":
        write_jsonl(output_path, all_items)
    else:
        write_csv(output_path, all_items)

    manifest["total_result_count"] = len(all_items)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Saved {len(all_items)} items to {output_path}")
    print(f"Saved manifest to {manifest_path}")


if __name__ == "__main__":
    main()
