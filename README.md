# All-in Scrape Router

Local BYOK scraping router for collecting public social-media data through Apify actors used in this project.

This router is designed for quota-aware credential management. Add only API tokens you are authorized to use, set a daily run limit per token, and keep collection within provider terms and public/consented data boundaries.

Scraping starts from manual input first. The router does not ship built-in umbrella query presets; enter the keyword, Boolean query, URL, username, or ID you want to collect.

## Run

```powershell
py -3.14 -m pip install -r requirements.txt
py -3.14 run_router.py
```

Open:

```text
http://127.0.0.1:8787
```

## Supported Connectors

| Connector | Actor ID | Main Input | Usage Price |
|---|---:|---|---:|
| TikTok Posts | `GdWCkxBtKWOsKjdch` | keywords, hashtags, usernames, post URLs | $3.70 / 1,000 results |
| Threads Posts | `lct1dlYksEDIG9If9` | keywords or usernames | $4.00 / 1,000 results |
| Threads Replies | `BLCIl3gRrBQEx6DFs` | post URLs, session ID when required | $4.00 / 1,000 results |
| Facebook Posts | `5WFSjgBncmr2hnRGl` | keywords or URLs | $2.00 / 1,000 result items + $0.0025 initialize event |
| Facebook Comments + Replies | `us5srxAYnsrkgUv2v` | post URLs | $2.50 / 1,000 comments |
| X / Twitter Complete | `CJdippxWmn9uRfooo` | search terms, raw query, usernames, tweet IDs, tweet URLs | $0.25 / 1,000 tweets |
| YouTube Videos | `h7sDV53CddomktSi5` | search queries or video URLs | $4.00 / 1,000 videos |
| Google News | `hgakoKNTlAojlmIn4` | keyword | $5.00 / 1,000 results |

## Keyword Sweep

Use `Keyword Sweep` in the local UI to enter one keyword/query once and create jobs across multiple keyword-capable platforms:

Default discovery priority:

1. X / Twitter Complete
2. Facebook Posts
3. TikTok Posts
4. Threads Posts
5. YouTube Videos
6. Google News

URL-based connectors such as Facebook Comments and Threads Replies still use `Create Scrape Job`, because they need post URLs and sometimes session ID/cookie reference.

## Time Range & Actor Settings

Use the UI time controls instead of remembering each actor's date format:

- `Time Range Preset`: custom, today, yesterday, last 24 hours, last 7 days, or last 30 days.
- `Start Date/Time` and `End Date/Time`: local date/time input for custom ranges.
- X / Twitter receives UTC search timestamps like `2026-06-09_03:00:00_UTC` and the same range is appended to search terms as `since:` / `until:`.
- Facebook, TikTok, Threads, and YouTube date-only fields receive `YYYY-MM-DD`.
- YouTube can also receive `dateFilter`, video type, length filter, subtitle settings, and shorts/streams limits from the UI.
- Facebook comments can set `viewOption`; Threads replies can send `session_id`; X / Twitter can set media/link/reply filters and minimum engagement.

`Advanced Actor JSON` still wins last, so you can override any generated actor field when an actor changes or exposes a setting not yet in the UI.

## Cost & Account Planner

Use `Cost & Account Planner` to estimate how much Apify credit is needed before running a scrape. Enter:

- keyword/query
- selected discovery platforms
- target rows per discovery platform
- selected comment/reply connectors
- target comments/replies per connector
- free credit per Apify account, default `$5.00`

The planner returns a priority-ordered scrape plan, estimated total rows, estimated cost, and the number of Apify accounts/API keys needed. Estimates are based on the usage prices listed above; final billing still follows each Apify actor's real metering.

The planner also shows a token allocation preview. It assigns planned jobs to active tokens using the current remaining daily run limit and remaining monthly credit limit.

## Token Controls

Each Apify token can be edited from the local UI:

- update name, daily run limit, monthly credit limit, and notes
- pause or resume a token
- reset today's run/credit usage
- delete a token

The runner chooses an active token with enough remaining daily runs and enough estimated credit for the job.

## Job Details & URL Extraction

Click a job ID to open its detail page. The detail page shows actor input, token, estimated cost, result count, manifest, error details, and output paths.

For completed discovery jobs, use `Extract URLs` to read the JSONL output and save grouped URLs for the next phase:

- Facebook post URLs
- Threads post URLs
- YouTube video URLs
- TikTok video URLs
- X/Twitter tweet URLs
- other URLs

## Connector Validation

The router validates required inputs before creating a job. Examples:

- Facebook Comments requires post URLs.
- Threads Replies requires post URLs and can send session ID when filled.
- Google News requires a keyword.
- X / Twitter requires a query, tweet ID, tweet URL, username, or raw query.

The `Advanced Actor JSON` field on the job form is merged into the generated actor input. Use it to pass actor-specific options that are not exposed as first-class form fields, for example:

```json
{"filter:media": true, "min_faves": 10}
```

## Local YouTube Comments

YouTube comments/replies are collected locally instead of through an Apify actor:

```powershell
py -3.14 scripts/scrape_youtube_comments_local.py `
  --url "https://www.youtube.com/watch?v=dQw4w9WgXcQ" `
  --outdir "raw data/youtube_comments" `
  --comments-per-video 100 `
  --max-replies-per-video 100
```

You can also pass an input file with one URL or video ID per line:

```powershell
py -3.14 scripts/scrape_youtube_comments_local.py --input videos.txt --outdir "raw data/youtube_comments"
```

## Outputs

Job outputs are written as JSONL plus manifest files:

```text
raw data/router_runs/
```

Router state is stored locally:

```text
router_data/router.sqlite
```

The SQLite database stores Apify API tokens for local use. Treat it as sensitive and do not commit or share it.

## Notes

- The `Session ID / Cookie Reference` field is stored with the job. For Threads Replies, it is also sent to Apify as `session_id` when filled. Other connectors only receive it if they explicitly map it or you pass it through `Advanced Actor JSON`.
- The token pool selects an active token with remaining `daily_run_limit`.
- This is not a limit-bypass system. It is a local orchestration layer for authorized credentials, quota tracking, and repeatable collection.
