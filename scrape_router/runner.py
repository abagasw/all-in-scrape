from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from apify_client import ApifyClient

from .storage import Store, utc_now


def get_run_field(run: Any, field_name: str, alias: str | None = None) -> Any:
    if isinstance(run, dict):
        return run.get(alias or field_name)
    return getattr(run, field_name)


def write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as file:
        for item in items:
            file.write(json.dumps(item, ensure_ascii=False) + "\n")


def run_job(store: Store, job_id: int, output_dir: Path) -> None:
    job = store.get_job(job_id)
    if not job:
        return

    estimated_cost = float(job.get("estimated_cost") or 0.0)
    token_row = store.token_for_run(estimated_cost)
    if not token_row:
        store.update_job(
            job_id,
            status="failed",
            error="No active token with enough remaining daily run limit and estimated credit.",
            finished_at=utc_now(),
        )
        return

    store.update_job(
        job_id,
        status="running",
        token_id=token_row["id"],
        started_at=utc_now(),
    )

    try:
        client = ApifyClient(token_row["token"])
        run_input = json.loads(job["input_json"])
        run = client.actor(job["actor_id"]).call(run_input=run_input)
        store.mark_token_used(token_row["id"], estimated_cost)

        dataset_id = get_run_field(run, "default_dataset_id", "defaultDatasetId")
        apify_run_id = get_run_field(run, "id")

        items = []
        for item in client.dataset(dataset_id).iterate_items():
            items.append(
                {
                    "router_job_id": job_id,
                    "connector_key": job["connector_key"],
                    "actor_id": job["actor_id"],
                    "apify_run_id": apify_run_id,
                    "captured_at_utc": utc_now(),
                    **item,
                }
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        base = f"{job['connector_key']}_job-{job_id}_{timestamp}"
        output_path = output_dir / f"{base}.jsonl"
        manifest_path = output_dir / f"{base}.manifest.json"

        write_jsonl(output_path, items)
        manifest_path.write_text(
            json.dumps(
                {
                    "job_id": job_id,
                    "connector_key": job["connector_key"],
                    "actor_id": job["actor_id"],
                    "token_id": token_row["id"],
                    "estimated_cost": estimated_cost,
                    "apify_run_id": apify_run_id,
                    "result_count": len(items),
                    "output_path": str(output_path),
                    "input": run_input,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        store.update_job(
            job_id,
            status="succeeded",
            output_path=str(output_path),
            manifest_path=str(manifest_path),
            apify_run_id=apify_run_id,
            result_count=len(items),
            finished_at=utc_now(),
        )
    except Exception as exc:
        store.update_job(
            job_id,
            status="failed",
            error=str(exc),
            finished_at=utc_now(),
        )
