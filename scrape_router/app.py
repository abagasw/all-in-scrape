from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Annotated

from fastapi import BackgroundTasks, FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse

from .actors import CONNECTORS, Connector, estimate_cost, estimate_payload_cost, validate_connector_payload
from .extractor import extract_urls
from .runner import run_job
from .storage import Store


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "router_data"
OUTPUT_DIR = ROOT / "raw data" / "router_runs"
STORE = Store(DATA_DIR / "router.sqlite")

app = FastAPI(title="All-in Scrape Router")

KEYWORD_SWEEP_CONNECTORS = [
    connector
    for connector in sorted(CONNECTORS.values(), key=lambda item: item.priority)
    if connector.keyword_sweep
]
COMMENT_CONNECTORS = [
    connector
    for connector in sorted(CONNECTORS.values(), key=lambda item: item.priority)
    if connector.stage == "comments"
]


def page(content: str) -> HTMLResponse:
    return HTMLResponse(
        f"""
        <!doctype html>
        <html lang="en">
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          <title>All-in Scrape Router</title>
          <style>
            body {{ font-family: Arial, sans-serif; margin: 0; background: #f7f7f4; color: #1f2933; }}
            main {{ max-width: 1180px; margin: 0 auto; padding: 24px; }}
            h1 {{ font-size: 28px; margin: 0 0 6px; }}
            h2 {{ font-size: 18px; margin-top: 28px; }}
            .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; align-items: start; }}
            .panel {{ background: white; border: 1px solid #ddd8ce; border-radius: 8px; padding: 18px; }}
            label {{ display: block; font-size: 13px; font-weight: 700; margin: 12px 0 6px; }}
            input, select, textarea {{ width: 100%; box-sizing: border-box; padding: 10px; border: 1px solid #c9c2b8; border-radius: 6px; font: inherit; }}
            textarea {{ min-height: 94px; resize: vertical; }}
            button {{ margin-top: 14px; padding: 10px 14px; border: 0; border-radius: 6px; background: #0f766e; color: white; font-weight: 700; cursor: pointer; }}
            .checkline {{ display: flex; gap: 8px; align-items: flex-start; font-weight: 400; }}
            .checkline input {{ width: auto; margin-top: 2px; }}
            pre {{ white-space: pre-wrap; word-break: break-word; background: white; border: 1px solid #ddd8ce; border-radius: 8px; padding: 14px; }}
            table {{ width: 100%; border-collapse: collapse; background: white; border: 1px solid #ddd8ce; }}
            th, td {{ text-align: left; border-bottom: 1px solid #eee8df; padding: 8px; font-size: 13px; vertical-align: top; }}
            th {{ background: #eee8df; }}
            .muted {{ color: #65727f; font-size: 13px; }}
            .status-succeeded {{ color: #147a36; font-weight: 700; }}
            .status-failed {{ color: #b42318; font-weight: 700; }}
            .status-running {{ color: #9a5b00; font-weight: 700; }}
            .note {{ background: #fff7ed; border: 1px solid #fed7aa; border-radius: 8px; padding: 12px; font-size: 13px; }}
            @media (max-width: 850px) {{ .grid {{ grid-template-columns: 1fr; }} }}
          </style>
        </head>
        <body><main>{content}</main></body>
        </html>
        """
    )


def build_payload(
    *,
    keywords: str = "",
    urls: str = "",
    ids: str = "",
    usernames: str = "",
    hashtags: str = "",
    twitter_content: str = "",
    limit: int = 50,
    search_filter: str = "",
    lang: str = "",
    date_preset: str = "custom",
    start_date: str = "",
    end_date: str = "",
    location: str = "",
    view_option: str = "",
    tiktok_date_filter: str = "",
    x_query_type: str = "",
    x_filter_blue_verified: bool = False,
    x_filter_nativeretweets: bool = False,
    x_include_nativeretweets: bool = False,
    x_filter_replies: bool = False,
    x_filter_quote: bool = False,
    x_filter_media: bool = False,
    x_filter_images: bool = False,
    x_filter_videos: bool = False,
    x_filter_links: bool = False,
    x_filter_mentions: bool = False,
    x_filter_news: bool = False,
    x_filter_safe: bool = False,
    x_filter_hashtags: bool = False,
    x_min_retweets: int = 0,
    x_min_faves: int = 0,
    x_min_replies: int = 0,
    youtube_date_filter: str = "",
    youtube_video_type: str = "video",
    youtube_length_filter: str = "",
    youtube_sorting_order: str = "",
    youtube_sort_videos_by: str = "NEWEST",
    youtube_max_shorts: int = 5,
    youtube_max_streams: int = 0,
    youtube_download_subtitles: bool = False,
    youtube_prefer_auto_subtitles: bool = False,
    youtube_save_subs_to_kvs: bool = False,
    youtube_subtitles_format: str = "srt",
    session_id: str = "",
    include_nested: bool = False,
    advanced_json: str = "",
) -> dict[str, object]:
    return {
        "keywords": keywords,
        "urls": urls,
        "ids": ids,
        "usernames": usernames,
        "hashtags": hashtags,
        "twitter_content": twitter_content,
        "limit": limit,
        "search_filter": search_filter,
        "lang": lang,
        "date_preset": date_preset,
        "start_date": start_date,
        "end_date": end_date,
        "location": location,
        "view_option": view_option,
        "tiktok_date_filter": tiktok_date_filter,
        "x_query_type": x_query_type,
        "x_filter_blue_verified": x_filter_blue_verified,
        "x_filter_nativeretweets": x_filter_nativeretweets,
        "x_include_nativeretweets": x_include_nativeretweets,
        "x_filter_replies": x_filter_replies,
        "x_filter_quote": x_filter_quote,
        "x_filter_media": x_filter_media,
        "x_filter_images": x_filter_images,
        "x_filter_videos": x_filter_videos,
        "x_filter_links": x_filter_links,
        "x_filter_mentions": x_filter_mentions,
        "x_filter_news": x_filter_news,
        "x_filter_safe": x_filter_safe,
        "x_filter_hashtags": x_filter_hashtags,
        "x_min_retweets": x_min_retweets,
        "x_min_faves": x_min_faves,
        "x_min_replies": x_min_replies,
        "youtube_date_filter": youtube_date_filter,
        "youtube_video_type": youtube_video_type,
        "youtube_length_filter": youtube_length_filter,
        "youtube_sorting_order": youtube_sorting_order,
        "youtube_sort_videos_by": youtube_sort_videos_by,
        "youtube_max_shorts": youtube_max_shorts,
        "youtube_max_streams": youtube_max_streams,
        "youtube_download_subtitles": youtube_download_subtitles,
        "youtube_prefer_auto_subtitles": youtube_prefer_auto_subtitles,
        "youtube_save_subs_to_kvs": youtube_save_subs_to_kvs,
        "youtube_subtitles_format": youtube_subtitles_format,
        "session_id": session_id,
        "include_nested": include_nested,
        "advanced_json": advanced_json,
    }


def create_scrape_job(
    background_tasks: BackgroundTasks,
    connector_key: str,
    payload: dict[str, object],
) -> int:
    connector = CONNECTORS[connector_key]
    estimated_cost = estimate_payload_cost(connector, payload)
    actor_input = connector.input_builder(payload)
    job_id = STORE.create_job(
        connector_key=connector.key,
        actor_id=connector.actor_id,
        input_payload=actor_input,
        session_id=str(payload.get("session_id") or ""),
        estimated_cost=estimated_cost,
    )
    background_tasks.add_task(run_job, STORE, job_id, OUTPUT_DIR)
    return job_id


def error_page(title: str, errors: list[str]) -> HTMLResponse:
    rows = "".join(f"<li>{html.escape(error)}</li>" for error in errors)
    return page(
        f"""
        <h1>{html.escape(title)}</h1>
        <div class="note"><ul>{rows}</ul></div>
        <p><a href="/">Back to router</a></p>
        """
    )


def read_json_file(path_value: str | None) -> str:
    if not path_value:
        return ""
    path = Path(path_value)
    if not path.exists():
        return ""
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return json.dumps(parsed, ensure_ascii=False, indent=2)
    except (OSError, json.JSONDecodeError):
        return path.read_text(encoding="utf-8", errors="replace")


def connector_by_keys(keys: list[str] | None, candidates: list[Connector]) -> list[Connector]:
    selected = set(keys or [])
    return [connector for connector in candidates if connector.key in selected]


def estimate_rows(
    connectors: list[Connector],
    target_per_connector: int,
) -> tuple[str, float, int]:
    rows = []
    total_cost = 0.0
    total_items = 0
    for index, connector in enumerate(connectors, start=1):
        cost = estimate_cost(connector, target_per_connector)
        total_cost += cost
        total_items += max(0, target_per_connector)
        rows.append(
            f"""
            <tr>
              <td>{index}</td>
              <td>{connector.label}</td>
              <td>{connector.stage}</td>
              <td>{target_per_connector}</td>
              <td>{connector.usage_price}</td>
              <td>${cost:.4f}</td>
            </tr>
            """
        )
    return "".join(rows), total_cost, total_items


def allocation_preview_rows(
    discovery_connectors: list[Connector],
    comment_connectors: list[Connector],
    discovery_target: int,
    comments_target: int,
) -> str:
    token_state = []
    for token in STORE.tokens():
        token_state.append(
            {
                "id": token["id"],
                "name": token["name"],
                "active": bool(token["active"]),
                "runs_left": int(token["daily_run_limit"]) - int(token["runs_today"]),
                "credit_left": float(token["monthly_credit_limit"]) - float(token["credit_used_month"]),
            }
        )

    planned = [
        *[(connector, discovery_target) for connector in discovery_connectors],
        *[(connector, comments_target) for connector in comment_connectors],
    ]

    rows = []
    for connector, target in planned:
        cost = estimate_cost(connector, target)
        selected = None
        for token in sorted(token_state, key=lambda item: (item["credit_left"], item["runs_left"])):
            if not token["active"]:
                continue
            if token["runs_left"] <= 0:
                continue
            if token["credit_left"] < cost:
                continue
            selected = token
            break

        if selected:
            selected["runs_left"] -= 1
            selected["credit_left"] -= cost
            token_label = f"{selected['name']} (#{selected['id']})"
            remaining = f"{selected['runs_left']} runs, ${selected['credit_left']:.4f}"
        else:
            token_label = "No token capacity"
            remaining = ""

        rows.append(
            f"""
            <tr>
              <td>{connector.label}</td>
              <td>${cost:.4f}</td>
              <td>{html.escape(token_label)}</td>
              <td>{html.escape(remaining)}</td>
            </tr>
            """
        )
    return "".join(rows) or '<tr><td colspan="4">No planned jobs.</td></tr>'


def plan_page(
    *,
    keywords: str,
    discovery_connectors: list[Connector],
    comment_connectors: list[Connector],
    discovery_target: int,
    comments_target: int,
    account_credit: float,
) -> HTMLResponse:
    discovery_rows, discovery_cost, discovery_items = estimate_rows(
        discovery_connectors,
        discovery_target,
    )


def job_detail_page(job_id: int) -> HTMLResponse:
    job = STORE.get_job(job_id)
    if not job:
        return error_page("Job Not Found", [f"Job {job_id} does not exist."])

    token = STORE.get_token(job["token_id"]) if job.get("token_id") else None
    try:
        input_text = json.dumps(json.loads(job["input_json"]), ensure_ascii=False, indent=2)
    except json.JSONDecodeError:
        input_text = job["input_json"]

    manifest_text = read_json_file(job.get("manifest_path"))
    extracted_text = read_json_file(job.get("extracted_urls_path"))
    token_label = f"{token['name']} ({token['token_masked']})" if token else ""
    extract_form = ""
    if job.get("output_path"):
        extract_form = f"""
        <form method="post" action="/jobs/{job_id}/extract-urls">
          <button type="submit">Extract URLs</button>
        </form>
        """

    return page(
        f"""
        <h1>Job #{job_id}</h1>
        <p><a href="/">Back to router</a></p>
        <table>
          <tbody>
            <tr><th>Connector</th><td>{html.escape(str(job['connector_key']))}</td></tr>
            <tr><th>Actor ID</th><td>{html.escape(str(job['actor_id']))}</td></tr>
            <tr><th>Status</th><td class="status-{html.escape(str(job['status']))}">{html.escape(str(job['status']))}</td></tr>
            <tr><th>Token</th><td>{html.escape(token_label)}</td></tr>
            <tr><th>Estimated Cost</th><td>${float(job.get('estimated_cost') or 0.0):.4f}</td></tr>
            <tr><th>Result Count</th><td>{job['result_count']}</td></tr>
            <tr><th>Apify Run</th><td>{html.escape(str(job.get('apify_run_id') or ''))}</td></tr>
            <tr><th>Output</th><td>{html.escape(str(job.get('output_path') or ''))}</td></tr>
            <tr><th>Manifest</th><td>{html.escape(str(job.get('manifest_path') or ''))}</td></tr>
            <tr><th>Extracted URLs</th><td>{html.escape(str(job.get('extracted_urls_path') or ''))}</td></tr>
            <tr><th>Error</th><td>{html.escape(str(job.get('error') or ''))}</td></tr>
          </tbody>
        </table>
        {extract_form}
        <h2>Actor Input</h2>
        <pre>{html.escape(input_text)}</pre>
        <h2>Manifest</h2>
        <pre>{html.escape(manifest_text)}</pre>
        <h2>Extracted URLs</h2>
        <pre>{html.escape(extracted_text)}</pre>
        """
    )
    comment_rows, comment_cost, comment_items = estimate_rows(
        comment_connectors,
        comments_target,
    )
    total_cost = discovery_cost + comment_cost
    accounts_needed = math.ceil(total_cost / account_credit) if total_cost > 0 and account_credit > 0 else 0
    total_items = discovery_items + comment_items
    escaped_keywords = html.escape(keywords)
    allocation_rows = allocation_preview_rows(
        discovery_connectors,
        comment_connectors,
        discovery_target,
        comments_target,
    )

    return page(
        f"""
        <h1>Scrape Plan</h1>
        <p class="muted">Estimasi kasar berbasis harga per 1.000 result. Biaya final tetap mengikuti billing Apify actor.</p>
        <div class="note">
          Query: <strong>{escaped_keywords}</strong><br />
          Target total: <strong>{total_items}</strong> rows &middot;
          Estimasi biaya: <strong>${total_cost:.4f}</strong> &middot;
          Akun Apify ${account_credit:.2f}: <strong>{accounts_needed}</strong>
        </div>

        <h2>Priority Order</h2>
        <table>
          <thead><tr><th>#</th><th>Connector</th><th>Stage</th><th>Target Rows</th><th>Usage Price</th><th>Estimated Cost</th></tr></thead>
          <tbody>{discovery_rows}{comment_rows}</tbody>
        </table>

        <h2>Token Allocation Preview</h2>
        <table>
          <thead><tr><th>Connector</th><th>Estimated Cost</th><th>Assigned Token</th><th>Remaining After Assignment</th></tr></thead>
          <tbody>{allocation_rows}</tbody>
        </table>

        <p class="muted">
          Jalankan discovery platform dulu untuk mengumpulkan post/video/tweet/news URL. Setelah URL terkumpul,
          jalankan connector komentar/reply sesuai platform yang relevan.
        </p>
        <p><a href="/">Back to router</a></p>
        """
    )


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    tokens = STORE.tokens()
    jobs = STORE.jobs()
    connector_options = "".join(
        f'<option value="{connector.key}">{connector.label}</option>'
        for connector in CONNECTORS.values()
    )
    sweep_options = "".join(
        f"""
        <label class="checkline">
          <input type="checkbox" name="connector_keys" value="{connector.key}" checked />
          <span>{connector.label} <span class="muted">({connector.usage_price})</span></span>
        </label>
        """
        for connector in KEYWORD_SWEEP_CONNECTORS
    )
    planner_discovery_options = "".join(
        f"""
        <label class="checkline">
          <input type="checkbox" name="discovery_keys" value="{connector.key}" checked />
          <span>{connector.priority}. {connector.label} <span class="muted">({connector.usage_price})</span></span>
        </label>
        """
        for connector in KEYWORD_SWEEP_CONNECTORS
    )
    planner_comment_options = "".join(
        f"""
        <label class="checkline">
          <input type="checkbox" name="comment_keys" value="{connector.key}" checked />
          <span>{connector.priority}. {connector.label} <span class="muted">({connector.usage_price})</span></span>
        </label>
        """
        for connector in COMMENT_CONNECTORS
    )
    usage_rows = "".join(
        f"""
        <tr>
          <td>{connector.label}</td>
          <td>{connector.actor_id}</td>
          <td>{connector.usage_price}</td>
          <td>{connector.primary_input}</td>
          <td>{connector.usage_note}</td>
        </tr>
        """
        for connector in CONNECTORS.values()
    )
    token_rows = "".join(
        f"""
        <tr>
          <td>{token['id']}</td>
          <td>
            <input form="edit-token-{token['id']}" name="name" value="{html.escape(str(token['name']))}" />
          </td>
          <td>{token['token_masked']}</td>
          <td>
            <input form="edit-token-{token['id']}" name="daily_run_limit" type="number" min="1" value="{token['daily_run_limit']}" />
            {token['runs_today']} used
          </td>
          <td>
            <input form="edit-token-{token['id']}" name="monthly_credit_limit" type="number" min="0.01" step="0.01" value="{token['monthly_credit_limit']}" />
            ${float(token['credit_used_month']):.4f} used this month
          </td>
          <td>
            <input form="edit-token-{token['id']}" name="notes" value="{html.escape(str(token['notes']))}" />
            <form id="edit-token-{token['id']}" method="post" action="/tokens/{token['id']}/edit">
              <button type="submit">Save</button>
            </form>
            <form method="post" action="/tokens/{token['id']}/{'pause' if token['active'] else 'resume'}">
              <button type="submit">{'Pause' if token['active'] else 'Resume'}</button>
            </form>
            <form method="post" action="/tokens/{token['id']}/reset">
              <button type="submit">Reset Usage</button>
            </form>
            <form method="post" action="/tokens/{token['id']}/delete">
              <button type="submit">Delete</button>
            </form>
          </td>
        </tr>
        """
        for token in tokens
    ) or '<tr><td colspan="5">No tokens yet.</td></tr>'

    job_rows = "".join(
        f"""
        <tr>
          <td><a href="/jobs/{job['id']}">{job['id']}</a></td>
          <td>{job['connector_key']}</td>
          <td class="status-{job['status']}">{job['status']}</td>
          <td>{job['result_count']}</td>
          <td>${float(job.get('estimated_cost') or 0.0):.4f}</td>
          <td>{job['output_path'] or ''}</td>
          <td>{job['error'] or ''}</td>
        </tr>
        """
        for job in jobs
    ) or '<tr><td colspan="6">No jobs yet.</td></tr>'

    return page(
        f"""
        <h1>All-in Scrape Router</h1>
        <p class="muted">Local BYOK router untuk Apify actors. Token dipakai sesuai daily quota yang Anda set.</p>
        <div class="note">
          Gunakan hanya credential resmi dan konten publik/berizin. Router ini tidak dibuat untuk menerobos limit provider.
        </div>

        <div class="grid">
          <section class="panel">
            <h2>Add API Token</h2>
            <form method="post" action="/tokens">
              <label>Name</label>
              <input name="name" placeholder="apify-main" required />
              <label>Apify API Token</label>
              <input name="token" placeholder="apify_api_..." required />
              <label>Daily Run Limit</label>
              <input name="daily_run_limit" type="number" min="1" value="20" required />
              <label>Monthly Credit Limit</label>
              <input name="monthly_credit_limit" type="number" min="0.01" step="0.01" value="5.00" required />
              <label>Notes</label>
              <input name="notes" placeholder="owner / package / purpose" />
              <button type="submit">Add Token</button>
            </form>
          </section>

          <section class="panel">
            <h2>Keyword Sweep</h2>
            <form method="post" action="/keyword-sweep">
              <label>Keyword / Query</label>
              <textarea name="keywords" placeholder="keyword 1&#10;keyword 2&#10;boolean query" required></textarea>
              <label>Platforms</label>
              {sweep_options}
              <label>Limit per Platform</label>
              <input name="limit" type="number" min="1" value="50" />
              <label>Search Filter / Sorting</label>
              <input name="search_filter" placeholder="Latest / top / relevance / MOST_RELEVANT" />
              <label>Language</label>
              <input name="lang" placeholder="id / en" />
              <label>Time Range Preset</label>
              <select name="date_preset">
                <option value="custom">Custom date/time</option>
                <option value="today">Today</option>
                <option value="yesterday">Yesterday</option>
                <option value="last_24h">Last 24 hours</option>
                <option value="last_7d">Last 7 days</option>
                <option value="last_30d">Last 30 days</option>
              </select>
              <label>Start Date/Time</label>
              <input name="start_date" type="datetime-local" />
              <label>End Date/Time</label>
              <input name="end_date" type="datetime-local" />
              <label>X / Twitter Query Type</label>
              <select name="x_query_type">
                <option value="">Default Latest</option>
                <option value="Latest">Latest</option>
                <option value="Top">Top</option>
              </select>
              <label>YouTube Date Filter</label>
              <select name="youtube_date_filter">
                <option value="">Auto from time range</option>
                <option value="hour">Hour</option>
                <option value="today">Today</option>
                <option value="week">Week</option>
                <option value="month">Month</option>
                <option value="year">Year</option>
              </select>
              <label>YouTube Video Type</label>
              <select name="youtube_video_type">
                <option value="video">Video</option>
                <option value="short">Short</option>
                <option value="stream">Stream</option>
              </select>
              <button type="submit">Run Keyword Sweep</button>
            </form>
          </section>

          <section class="panel">
            <h2>Cost & Account Planner</h2>
            <form method="post" action="/plan">
              <label>Keyword / Query</label>
              <textarea name="keywords" placeholder="keyword 1&#10;keyword 2&#10;boolean query" required></textarea>
              <label>Discovery Priority</label>
              {planner_discovery_options}
              <label>Target Rows per Discovery Platform</label>
              <input name="discovery_target" type="number" min="0" value="1000" />
              <label>Comment / Reply Phase</label>
              {planner_comment_options}
              <label>Target Comments/Replies per Connector</label>
              <input name="comments_target" type="number" min="0" value="1000" />
              <label>Free Credit per Apify Account</label>
              <input name="account_credit" type="number" min="0.01" step="0.01" value="5.00" />
              <button type="submit">Calculate Plan</button>
            </form>
          </section>

          <section class="panel">
            <h2>Create Scrape Job</h2>
            <form method="post" action="/jobs">
              <label>Connector</label>
              <select name="connector_key">{connector_options}</select>
              <label>Keywords, one per line</label>
              <textarea name="keywords" placeholder="keyword 1&#10;keyword 2&#10;boolean query"></textarea>
              <label>URLs, one per line</label>
              <textarea name="urls" placeholder="https://www.facebook.com/..."></textarea>
              <label>IDs / Tweet IDs, one per line</label>
              <textarea name="ids" placeholder="1846987139428634858&#10;facebook_post_id"></textarea>
              <label>Usernames / Profiles, one per line</label>
              <textarea name="usernames" placeholder="zuck&#10;bem_umm"></textarea>
              <label>Hashtags, one per line</label>
              <textarea name="hashtags" placeholder="fyp&#10;IndonesiaGelap"></textarea>
              <label>X / Twitter Raw Query</label>
              <textarea name="twitter_content" placeholder="from:elonmusk make -&quot;live laugh love&quot;"></textarea>
              <label>Limit</label>
              <input name="limit" type="number" min="1" value="50" />
              <label>Search Filter / Sorting</label>
              <input name="search_filter" placeholder="top / MOST_RELEVANT / Latest / relevance" />
              <label>Language</label>
              <input name="lang" placeholder="en / id" />
              <label>Time Range Preset</label>
              <select name="date_preset">
                <option value="custom">Custom date/time</option>
                <option value="today">Today</option>
                <option value="yesterday">Yesterday</option>
                <option value="last_24h">Last 24 hours</option>
                <option value="last_7d">Last 7 days</option>
                <option value="last_30d">Last 30 days</option>
              </select>
              <label>Start Date/Time</label>
              <input name="start_date" type="datetime-local" />
              <label>End Date/Time</label>
              <input name="end_date" type="datetime-local" />
              <label>Location / Near</label>
              <input name="location" placeholder="Facebook location or X near value" />
              <label>Facebook Comments View Option</label>
              <select name="view_option">
                <option value="RANKED_UNFILTERED">RANKED_UNFILTERED</option>
                <option value="RECENT_ACTIVITY">RECENT_ACTIVITY</option>
                <option value="TOPLEVEL">TOPLEVEL</option>
              </select>
              <label>TikTok Date Filter</label>
              <select name="tiktok_date_filter">
                <option value="ALL_TIME">ALL_TIME</option>
                <option value="YESTERDAY">YESTERDAY</option>
                <option value="THIS_WEEK">THIS_WEEK</option>
                <option value="THIS_MONTH">THIS_MONTH</option>
                <option value="LAST_3_MONTHS">LAST_3_MONTHS</option>
                <option value="LAST_6_MONTHS">LAST_6_MONTHS</option>
              </select>
              <label>X / Twitter Query Type</label>
              <select name="x_query_type">
                <option value="">Default Latest</option>
                <option value="Latest">Latest</option>
                <option value="Top">Top</option>
              </select>
              <label class="checkline"><input type="checkbox" name="x_filter_media" value="1" /> X media only</label>
              <label class="checkline"><input type="checkbox" name="x_filter_images" value="1" /> X images only</label>
              <label class="checkline"><input type="checkbox" name="x_filter_videos" value="1" /> X videos only</label>
              <label class="checkline"><input type="checkbox" name="x_filter_links" value="1" /> X links only</label>
              <label class="checkline"><input type="checkbox" name="x_filter_replies" value="1" /> X replies only</label>
              <label class="checkline"><input type="checkbox" name="x_include_nativeretweets" value="1" /> Include native retweets</label>
              <label>X Minimum Engagement</label>
              <input name="x_min_faves" type="number" min="0" value="0" placeholder="minimum likes" />
              <input name="x_min_retweets" type="number" min="0" value="0" placeholder="minimum retweets" />
              <input name="x_min_replies" type="number" min="0" value="0" placeholder="minimum replies" />
              <label>YouTube Date Filter</label>
              <select name="youtube_date_filter">
                <option value="">Auto from time range</option>
                <option value="hour">Hour</option>
                <option value="today">Today</option>
                <option value="week">Week</option>
                <option value="month">Month</option>
                <option value="year">Year</option>
              </select>
              <label>YouTube Sort / Type / Length</label>
              <select name="youtube_sorting_order">
                <option value="">Default relevance</option>
                <option value="relevance">Relevance</option>
                <option value="date">Upload date</option>
                <option value="viewCount">View count</option>
                <option value="rating">Rating</option>
              </select>
              <select name="youtube_video_type">
                <option value="video">Video</option>
                <option value="short">Short</option>
                <option value="stream">Stream</option>
              </select>
              <select name="youtube_length_filter">
                <option value="">Any length</option>
                <option value="short">Under 4 minutes</option>
                <option value="long">Over 20 minutes</option>
                <option value="between420">4-20 minutes</option>
              </select>
              <label>YouTube Additional Limits</label>
              <input name="youtube_max_shorts" type="number" min="0" value="5" placeholder="max shorts" />
              <input name="youtube_max_streams" type="number" min="0" value="0" placeholder="max streams" />
              <label class="checkline"><input type="checkbox" name="youtube_download_subtitles" value="1" /> Download subtitles</label>
              <label class="checkline"><input type="checkbox" name="youtube_prefer_auto_subtitles" value="1" /> Prefer auto subtitles</label>
              <label>Session ID / Cookie Reference</label>
              <input name="session_id" placeholder="required for Threads replies when the actor needs login/session access" />
              <label><input type="checkbox" name="include_nested" value="1" style="width:auto" /> Include nested replies/comments</label>
              <label>Advanced Actor JSON</label>
              <textarea name="advanced_json" placeholder='{"filter:media": true, "min_faves": 10}'></textarea>
              <button type="submit">Run Job</button>
            </form>
          </section>
        </div>

        <h2>Usage Cost Reference</h2>
        <table>
          <thead><tr><th>Connector</th><th>Actor ID</th><th>Usage Price</th><th>Main Input</th><th>Notes</th></tr></thead>
          <tbody>{usage_rows}</tbody>
        </table>

        <h2>Tokens</h2>
        <table>
          <thead><tr><th>ID</th><th>Name</th><th>Token</th><th>Runs Today</th><th>Credit This Month</th><th>Actions</th></tr></thead>
          <tbody>{token_rows}</tbody>
        </table>

        <h2>Jobs</h2>
        <table>
          <thead><tr><th>ID</th><th>Connector</th><th>Status</th><th>Rows</th><th>Est. Cost</th><th>Output</th><th>Error</th></tr></thead>
          <tbody>{job_rows}</tbody>
        </table>
        """
    )


@app.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(job_id: int) -> HTMLResponse:
    return job_detail_page(job_id)


@app.post("/jobs/{job_id}/extract-urls")
def extract_job_urls(job_id: int) -> RedirectResponse | HTMLResponse:
    job = STORE.get_job(job_id)
    if not job:
        return error_page("Job Not Found", [f"Job {job_id} does not exist."])
    if not job.get("output_path"):
        return error_page("Cannot Extract URLs", ["This job does not have an output file yet."])

    input_path = Path(job["output_path"])
    if not input_path.exists():
        return error_page("Cannot Extract URLs", [f"Output file does not exist: {input_path}"])

    output_path = input_path.with_suffix(".extracted_urls.json")
    extract_urls(input_path, output_path)
    STORE.update_job(job_id, extracted_urls_path=str(output_path))
    return RedirectResponse(f"/jobs/{job_id}", status_code=303)


@app.post("/tokens")
def add_token(
    name: Annotated[str, Form()],
    token: Annotated[str, Form()],
    daily_run_limit: Annotated[int, Form()],
    monthly_credit_limit: Annotated[float, Form()] = 5.0,
    notes: Annotated[str, Form()] = "",
) -> RedirectResponse | HTMLResponse:
    STORE.add_token(
        name=name,
        token=token,
        daily_run_limit=daily_run_limit,
        monthly_credit_limit=monthly_credit_limit,
        notes=notes,
    )
    return RedirectResponse("/", status_code=303)


@app.post("/tokens/{token_id}/edit")
def edit_token(
    token_id: int,
    name: Annotated[str, Form()],
    daily_run_limit: Annotated[int, Form()],
    monthly_credit_limit: Annotated[float, Form()],
    notes: Annotated[str, Form()] = "",
) -> RedirectResponse:
    STORE.update_token(
        token_id,
        name=name,
        daily_run_limit=daily_run_limit,
        monthly_credit_limit=monthly_credit_limit,
        notes=notes,
    )
    return RedirectResponse("/", status_code=303)


@app.post("/tokens/{token_id}/pause")
def pause_token(token_id: int) -> RedirectResponse:
    STORE.set_token_active(token_id, False)
    return RedirectResponse("/", status_code=303)


@app.post("/tokens/{token_id}/resume")
def resume_token(token_id: int) -> RedirectResponse:
    STORE.set_token_active(token_id, True)
    return RedirectResponse("/", status_code=303)


@app.post("/tokens/{token_id}/reset")
def reset_token(token_id: int) -> RedirectResponse:
    STORE.reset_token_usage(token_id)
    return RedirectResponse("/", status_code=303)


@app.post("/tokens/{token_id}/delete")
def delete_token(token_id: int) -> RedirectResponse:
    STORE.delete_token(token_id)
    return RedirectResponse("/", status_code=303)


@app.post("/jobs")
def create_job(
    background_tasks: BackgroundTasks,
    connector_key: Annotated[str, Form()],
    keywords: Annotated[str, Form()] = "",
    urls: Annotated[str, Form()] = "",
    ids: Annotated[str, Form()] = "",
    usernames: Annotated[str, Form()] = "",
    hashtags: Annotated[str, Form()] = "",
    twitter_content: Annotated[str, Form()] = "",
    limit: Annotated[int, Form()] = 50,
    search_filter: Annotated[str, Form()] = "",
    lang: Annotated[str, Form()] = "",
    date_preset: Annotated[str, Form()] = "custom",
    start_date: Annotated[str, Form()] = "",
    end_date: Annotated[str, Form()] = "",
    location: Annotated[str, Form()] = "",
    view_option: Annotated[str, Form()] = "",
    tiktok_date_filter: Annotated[str, Form()] = "",
    x_query_type: Annotated[str, Form()] = "",
    x_filter_blue_verified: Annotated[str | None, Form()] = None,
    x_filter_nativeretweets: Annotated[str | None, Form()] = None,
    x_include_nativeretweets: Annotated[str | None, Form()] = None,
    x_filter_replies: Annotated[str | None, Form()] = None,
    x_filter_quote: Annotated[str | None, Form()] = None,
    x_filter_media: Annotated[str | None, Form()] = None,
    x_filter_images: Annotated[str | None, Form()] = None,
    x_filter_videos: Annotated[str | None, Form()] = None,
    x_filter_links: Annotated[str | None, Form()] = None,
    x_filter_mentions: Annotated[str | None, Form()] = None,
    x_filter_news: Annotated[str | None, Form()] = None,
    x_filter_safe: Annotated[str | None, Form()] = None,
    x_filter_hashtags: Annotated[str | None, Form()] = None,
    x_min_retweets: Annotated[int, Form()] = 0,
    x_min_faves: Annotated[int, Form()] = 0,
    x_min_replies: Annotated[int, Form()] = 0,
    youtube_date_filter: Annotated[str, Form()] = "",
    youtube_video_type: Annotated[str, Form()] = "video",
    youtube_length_filter: Annotated[str, Form()] = "",
    youtube_sorting_order: Annotated[str, Form()] = "",
    youtube_sort_videos_by: Annotated[str, Form()] = "NEWEST",
    youtube_max_shorts: Annotated[int, Form()] = 5,
    youtube_max_streams: Annotated[int, Form()] = 0,
    youtube_download_subtitles: Annotated[str | None, Form()] = None,
    youtube_prefer_auto_subtitles: Annotated[str | None, Form()] = None,
    youtube_save_subs_to_kvs: Annotated[str | None, Form()] = None,
    youtube_subtitles_format: Annotated[str, Form()] = "srt",
    session_id: Annotated[str, Form()] = "",
    include_nested: Annotated[str | None, Form()] = None,
    advanced_json: Annotated[str, Form()] = "",
) -> RedirectResponse:
    payload = build_payload(
        keywords=keywords,
        urls=urls,
        ids=ids,
        usernames=usernames,
        hashtags=hashtags,
        twitter_content=twitter_content,
        limit=limit,
        search_filter=search_filter,
        lang=lang,
        date_preset=date_preset,
        start_date=start_date,
        end_date=end_date,
        location=location,
        view_option=view_option,
        tiktok_date_filter=tiktok_date_filter,
        x_query_type=x_query_type,
        x_filter_blue_verified=x_filter_blue_verified == "1",
        x_filter_nativeretweets=x_filter_nativeretweets == "1",
        x_include_nativeretweets=x_include_nativeretweets == "1",
        x_filter_replies=x_filter_replies == "1",
        x_filter_quote=x_filter_quote == "1",
        x_filter_media=x_filter_media == "1",
        x_filter_images=x_filter_images == "1",
        x_filter_videos=x_filter_videos == "1",
        x_filter_links=x_filter_links == "1",
        x_filter_mentions=x_filter_mentions == "1",
        x_filter_news=x_filter_news == "1",
        x_filter_safe=x_filter_safe == "1",
        x_filter_hashtags=x_filter_hashtags == "1",
        x_min_retweets=x_min_retweets,
        x_min_faves=x_min_faves,
        x_min_replies=x_min_replies,
        youtube_date_filter=youtube_date_filter,
        youtube_video_type=youtube_video_type,
        youtube_length_filter=youtube_length_filter,
        youtube_sorting_order=youtube_sorting_order,
        youtube_sort_videos_by=youtube_sort_videos_by,
        youtube_max_shorts=youtube_max_shorts,
        youtube_max_streams=youtube_max_streams,
        youtube_download_subtitles=youtube_download_subtitles == "1",
        youtube_prefer_auto_subtitles=youtube_prefer_auto_subtitles == "1",
        youtube_save_subs_to_kvs=youtube_save_subs_to_kvs == "1",
        youtube_subtitles_format=youtube_subtitles_format,
        session_id=session_id,
        include_nested=include_nested == "1",
        advanced_json=advanced_json,
    )
    errors = validate_connector_payload(connector_key, payload)
    if errors:
        return error_page("Cannot Create Job", errors)
    try:
        create_scrape_job(background_tasks, connector_key, payload)
    except ValueError as exc:
        return error_page("Cannot Create Job", [str(exc)])
    return RedirectResponse("/", status_code=303)


@app.post("/plan")
def create_plan(
    keywords: Annotated[str, Form()],
    discovery_keys: Annotated[list[str] | None, Form()] = None,
    comment_keys: Annotated[list[str] | None, Form()] = None,
    discovery_target: Annotated[int, Form()] = 1000,
    comments_target: Annotated[int, Form()] = 1000,
    account_credit: Annotated[float, Form()] = 5.0,
) -> HTMLResponse:
    return plan_page(
        keywords=keywords,
        discovery_connectors=connector_by_keys(discovery_keys, KEYWORD_SWEEP_CONNECTORS),
        comment_connectors=connector_by_keys(comment_keys, COMMENT_CONNECTORS),
        discovery_target=discovery_target,
        comments_target=comments_target,
        account_credit=account_credit,
    )


@app.post("/keyword-sweep")
def keyword_sweep(
    background_tasks: BackgroundTasks,
    connector_keys: Annotated[list[str] | None, Form()] = None,
    keywords: Annotated[str, Form()] = "",
    limit: Annotated[int, Form()] = 50,
    search_filter: Annotated[str, Form()] = "",
    lang: Annotated[str, Form()] = "",
    date_preset: Annotated[str, Form()] = "custom",
    start_date: Annotated[str, Form()] = "",
    end_date: Annotated[str, Form()] = "",
    x_query_type: Annotated[str, Form()] = "",
    youtube_date_filter: Annotated[str, Form()] = "",
    youtube_video_type: Annotated[str, Form()] = "video",
) -> RedirectResponse | HTMLResponse:
    payload = build_payload(
        keywords=keywords,
        limit=limit,
        search_filter=search_filter,
        lang=lang,
        date_preset=date_preset,
        start_date=start_date,
        end_date=end_date,
        x_query_type=x_query_type,
        youtube_date_filter=youtube_date_filter,
        youtube_video_type=youtube_video_type,
    )
    allowed_keys = {connector.key for connector in KEYWORD_SWEEP_CONNECTORS}
    selected_keys = [key for key in connector_keys or [] if key in allowed_keys]
    if not selected_keys:
        return error_page("Cannot Run Keyword Sweep", ["Select at least one platform."])
    all_errors: list[str] = []
    for connector in connector_by_keys(selected_keys, KEYWORD_SWEEP_CONNECTORS):
        errors = validate_connector_payload(connector.key, payload)
        if errors:
            all_errors.extend(f"{connector.label}: {error}" for error in errors)
    if all_errors:
        return error_page("Cannot Run Keyword Sweep", all_errors)
    for connector in connector_by_keys(selected_keys, KEYWORD_SWEEP_CONNECTORS):
        create_scrape_job(background_tasks, connector.key, payload)
    return RedirectResponse("/", status_code=303)
