import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from apify_client import ApifyClient


DEFAULT_ACTOR_ID = "TMBawM4LZpKN15DZX"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run scraper_one/facebook-posts-search with manually supplied queries."
    )
    parser.add_argument(
        "--query",
        action="append",
        required=True,
        help="Manual query. Can be passed more than once.",
    )
    parser.add_argument("--results-count", type=int, default=10, help="Requested results per query.")
    parser.add_argument("--search-type", default="top", help="Actor searchType, e.g. top if supported.")
    parser.add_argument("--location", default="", help="Optional actor location value.")
    parser.add_argument("--start-date", default="", help="Optional actor startDate value.")
    parser.add_argument("--end-date", default="", help="Optional actor endDate value.")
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
    return parser.parse_args()


def require_token() -> str:
    token = os.getenv("APIFY_API_TOKEN") or os.getenv("APIFY_TOKEN")
    if not token:
        raise SystemExit(
            "Missing token. Set APIFY_API_TOKEN first, for example:\n"
            "PowerShell: $env:APIFY_API_TOKEN='your_token_here'"
        )
    return token


def get_queries(args: argparse.Namespace) -> List[Tuple[str, str]]:
    return [(f"manual_{index}", query) for index, query in enumerate(args.query, start=1)]


def get_run_field(run: Any, field_name: str, alias: str | None = None) -> Any:
    if isinstance(run, dict):
        return run.get(alias or field_name)
    return getattr(run, field_name)


def item_identity(item: Dict[str, Any]) -> str:
    for key in ("url", "postUrl", "post_url", "facebookUrl", "id", "postId"):
        value = item.get(key)
        if value:
            return str(value)
    return json.dumps(item, sort_keys=True, ensure_ascii=False)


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
    cluster: str,
    query: str,
    results_count: int,
    search_type: str,
    location: str,
    start_date: str,
    end_date: str,
) -> List[Dict[str, Any]]:
    run_input = {
        "query": query,
        "resultsCount": results_count,
        "searchType": search_type,
    }
    if location:
        run_input["location"] = location
    if start_date:
        run_input["startDate"] = start_date
    if end_date:
        run_input["endDate"] = end_date

    run = client.actor(actor_id).call(run_input=run_input)
    captured_at = datetime.now(timezone.utc).isoformat()
    default_dataset_id = get_run_field(run, "default_dataset_id", "defaultDatasetId")
    run_id = get_run_field(run, "id")

    results = []
    for item in client.dataset(default_dataset_id).iterate_items():
        item = repair_mojibake(item)
        results.append(
            {
                "collection_platform": "facebook",
                "query_cluster": cluster,
                "query": query,
                "apify_actor_id": actor_id,
                "apify_run_id": run_id,
                "captured_at_utc": captured_at,
                **item,
            }
        )

    return results


def main() -> None:
    args = parse_args()
    client = ApifyClient(require_token())

    output_dir = Path(args.outdir)
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_path = output_dir / f"dataset_facebook-posts-search_{timestamp}.{args.format}"
    manifest_path = output_dir / f"dataset_facebook-posts-search_{timestamp}.manifest.json"

    all_items: List[Dict[str, Any]] = []
    seen = set()
    manifest = {
        "actor_id": args.actor_id,
        "results_count_per_query": args.results_count,
        "search_type": args.search_type,
        "location": args.location,
        "start_date": args.start_date,
        "end_date": args.end_date,
        "queries": [],
        "output": str(output_path),
    }

    for cluster, query in get_queries(args):
        print(f"Running {cluster}: {query!r}, resultsCount={args.results_count}")
        items = run_actor(
            client=client,
            actor_id=args.actor_id,
            cluster=cluster,
            query=query,
            results_count=args.results_count,
            search_type=args.search_type,
            location=args.location,
            start_date=args.start_date,
            end_date=args.end_date,
        )

        added_count = 0
        for item in items:
            identity = item_identity(item)
            if identity in seen:
                continue
            seen.add(identity)
            all_items.append(item)
            added_count += 1

        manifest["queries"].append(
            {
                "cluster": cluster,
                "query": query,
                "raw_result_count": len(items),
                "deduped_added_count": added_count,
            }
        )
        print(f"Collected {len(items)} raw items, added {added_count} after dedupe")

    if args.format == "jsonl":
        write_jsonl(output_path, all_items)
    else:
        write_csv(output_path, all_items)

    manifest["total_result_count"] = len(all_items)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Saved {len(all_items)} deduped items to {output_path}")
    print(f"Saved manifest to {manifest_path}")


if __name__ == "__main__":
    main()
