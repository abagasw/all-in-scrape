from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
import json
import re
from typing import Any, Callable, Dict
from zoneinfo import ZoneInfo


InputBuilder = Callable[[Dict[str, Any]], Dict[str, Any]]
LOCAL_TIMEZONE = ZoneInfo("Asia/Jakarta")


@dataclass(frozen=True)
class Connector:
    key: str
    label: str
    actor_id: str
    input_builder: InputBuilder
    primary_input: str
    usage_price: str
    usage_note: str = ""
    keyword_sweep: bool = False
    price_per_1000: float = 0.0
    initialize_cost: float = 0.0
    stage: str = "discovery"
    priority: int = 100


def lines(value: str | None) -> list[str]:
    if not value:
        return []
    return [line.strip() for line in value.splitlines() if line.strip()]


def csv_or_lines(value: str | None) -> list[str]:
    if not value:
        return []
    normalized = value.replace(",", "\n")
    return lines(normalized)


def advanced_input(payload: Dict[str, Any]) -> Dict[str, Any]:
    value = payload.get("advanced_json")
    if not value:
        return {}
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("Advanced Actor JSON must be a JSON object.")
    return parsed


def merge_advanced(base: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    merged.update(advanced_input(payload))
    return merged


def tweet_ids_from_inputs(*values: str | None) -> list[str]:
    tweet_ids: list[str] = []
    for value in values:
        for item in csv_or_lines(value):
            match = re.search(r"/status/(\d+)", item)
            if match:
                tweet_ids.append(match.group(1))
            elif re.fullmatch(r"\d+", item):
                tweet_ids.append(item)
    return tweet_ids


def int_value(payload: Dict[str, Any], key: str, default: int) -> int:
    value = payload.get(key)
    if value in (None, ""):
        return default
    return int(value)


def bool_value(payload: Dict[str, Any], key: str, default: bool = False) -> bool:
    value = payload.get(key)
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    return str(value).lower() in {"1", "true", "yes", "on"}


def raw_time_range(payload: Dict[str, Any]) -> tuple[str | None, str | None]:
    start = payload.get("start_date") or None
    end = payload.get("end_date") or None
    preset = payload.get("date_preset") or "custom"
    if preset == "custom":
        return start, end

    now = datetime.now(LOCAL_TIMEZONE).replace(microsecond=0)
    if preset == "today":
        return datetime.combine(now.date(), time.min, LOCAL_TIMEZONE).isoformat(timespec="minutes"), now.isoformat(timespec="minutes")
    if preset == "yesterday":
        day = now.date() - timedelta(days=1)
        return (
            datetime.combine(day, time.min, LOCAL_TIMEZONE).isoformat(timespec="minutes"),
            datetime.combine(day, time.max, LOCAL_TIMEZONE).replace(microsecond=0).isoformat(timespec="minutes"),
        )
    if preset == "last_24h":
        return (now - timedelta(hours=24)).isoformat(timespec="minutes"), now.isoformat(timespec="minutes")
    if preset == "last_7d":
        return (now - timedelta(days=7)).isoformat(timespec="minutes"), now.isoformat(timespec="minutes")
    if preset == "last_30d":
        return (now - timedelta(days=30)).isoformat(timespec="minutes"), now.isoformat(timespec="minutes")
    return start, end


def parse_local_datetime(value: str | None, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    if not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        parsed_date = datetime.strptime(value, "%Y-%m-%d").date()
        parsed_time = time.max if end_of_day else time.min
        return datetime.combine(parsed_date, parsed_time, LOCAL_TIMEZONE).replace(microsecond=0)
    normalized = value.replace(" ", "T")
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LOCAL_TIMEZONE)
    return parsed.replace(microsecond=0)


def actor_date(payload: Dict[str, Any], key: str) -> str | None:
    start, end = raw_time_range(payload)
    value = start if key == "start_date" else end
    parsed = parse_local_datetime(value, key == "end_date")
    return parsed.date().isoformat() if parsed else None


def actor_twitter_time(payload: Dict[str, Any], key: str) -> str:
    start, end = raw_time_range(payload)
    value = start if key == "start_date" else end
    parsed = parse_local_datetime(value, key == "end_date")
    if not parsed:
        return ""
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d_%H:%M:%S_UTC")


def youtube_date_filter(payload: Dict[str, Any]) -> str:
    explicit = payload.get("youtube_date_filter")
    if explicit:
        return str(explicit)
    preset = payload.get("date_preset") or "custom"
    return {
        "today": "today",
        "yesterday": "today",
        "last_24h": "today",
        "last_7d": "week",
        "last_30d": "month",
    }.get(str(preset), "")


def add_x_time_to_query(query: str, since_time: str, until_time: str) -> str:
    if since_time and "since:" not in query:
        query = f"{query} since:{since_time}"
    if until_time and "until:" not in query:
        query = f"{query} until:{until_time}"
    return query


def build_tiktok_posts(payload: Dict[str, Any]) -> Dict[str, Any]:
    keywords = csv_or_lines(payload.get("keywords"))
    hashtags = csv_or_lines(payload.get("hashtags"))
    profiles = csv_or_lines(payload.get("usernames"))
    post_urls = csv_or_lines(payload.get("urls"))

    return merge_advanced({
        "hashtags": hashtags or None,
        "resultsPerPage": int_value(payload, "limit", 100),
        "profiles": profiles or None,
        "profileScrapeSections": ["videos"],
        "profileSorting": "latest",
        "excludePinnedPosts": False,
        "oldestPostDateUnified": actor_date(payload, "start_date"),
        "newestPostDate": actor_date(payload, "end_date"),
        "mostDiggs": None,
        "leastDiggs": None,
        "maxFollowersPerProfile": 0,
        "maxFollowingPerProfile": 0,
        "searchQueries": keywords or None,
        "searchSection": "",
        "maxProfilesPerQuery": 10,
        "videoSearchSorting": payload.get("search_filter") or "MOST_RELEVANT",
        "videoSearchDateFilter": payload.get("tiktok_date_filter") or "ALL_TIME",
        "postURLs": post_urls or None,
        "scrapeRelatedVideos": False,
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
        "shouldDownloadSlideshowImages": False,
        "shouldDownloadAvatars": False,
        "shouldDownloadMusicCovers": False,
        "videoKvStoreIdOrName": None,
        "downloadSubtitlesOptions": "NEVER_DOWNLOAD_SUBTITLES",
        "commentsPerPost": 0,
        "topLevelCommentsPerPost": 0,
        "maxRepliesPerComment": 0,
        "proxyCountryCode": "None",
    }, payload)


def build_threads_posts(payload: Dict[str, Any]) -> Dict[str, Any]:
    usernames = csv_or_lines(payload.get("usernames"))
    keywords = csv_or_lines(payload.get("keywords"))
    mode = "keyword" if keywords else "user"
    return merge_advanced({
        "mode": payload.get("mode") or mode,
        "usernames": usernames or None,
        "keywords": keywords or None,
        "max_posts": int_value(payload, "limit", 200),
        "search_filter": payload.get("search_filter") or "top",
        "start_date": actor_date(payload, "start_date"),
        "end_date": actor_date(payload, "end_date"),
    }, payload)


def build_threads_replies(payload: Dict[str, Any]) -> Dict[str, Any]:
    actor_input = {
        "post_urls": [{"url": url} for url in csv_or_lines(payload.get("urls"))],
        "max_replies": int_value(payload, "limit", 50),
        "include_nested_replies": bool(payload.get("include_nested")),
    }
    if payload.get("session_id"):
        actor_input["session_id"] = payload["session_id"]
    return merge_advanced(actor_input, payload)


def build_facebook_posts(payload: Dict[str, Any]) -> Dict[str, Any]:
    urls = "\n".join(csv_or_lines(payload.get("urls"))) or None
    keywords = "\n".join(csv_or_lines(payload.get("keywords"))) or None
    ids = "\n".join(csv_or_lines(payload.get("ids"))) or None
    endpoint = "posts_by_keyword" if keywords else "details_by_url"
    actor_input = {
        "endpoint": payload.get("endpoint") or endpoint,
        "urls_text": urls,
        "ids_text": ids,
        "keywords_text": keywords,
        "max_posts": int_value(payload, "limit", 100),
        "start_date": actor_date(payload, "start_date"),
        "end_date": actor_date(payload, "end_date"),
    }
    if payload.get("location"):
        actor_input["location"] = payload["location"]
    return merge_advanced(actor_input, payload)


def build_facebook_comments(payload: Dict[str, Any]) -> Dict[str, Any]:
    actor_input = {
        "startUrls": [{"url": url} for url in csv_or_lines(payload.get("urls"))],
        "resultsLimit": int_value(payload, "limit", 50),
        "includeNestedComments": bool(payload.get("include_nested")),
        "viewOption": payload.get("view_option") or "RANKED_UNFILTERED",
    }
    start_date = actor_date(payload, "start_date")
    if start_date:
        actor_input["onlyCommentsNewerThan"] = start_date
    return merge_advanced(actor_input, payload)


def build_x_twitter(payload: Dict[str, Any]) -> Dict[str, Any]:
    usernames = csv_or_lines(payload.get("usernames"))
    since_time = actor_twitter_time(payload, "start_date")
    until_time = actor_twitter_time(payload, "end_date")
    keywords = [
        add_x_time_to_query(keyword, since_time, until_time)
        for keyword in csv_or_lines(payload.get("keywords"))
    ]
    tweet_ids = tweet_ids_from_inputs(payload.get("ids"), payload.get("urls"))
    twitter_content = payload.get("twitter_content") or ""
    if twitter_content:
        twitter_content = add_x_time_to_query(str(twitter_content), since_time, until_time)
    actor_input = {
        "tweetIDs": tweet_ids,
        "twitterContent": twitter_content,
        "searchTerms": keywords,
        "maxItems": int_value(payload, "limit", 200),
        "queryType": payload.get("x_query_type") or payload.get("search_filter") or "Latest",
        "lang": payload.get("lang") or "",
        "from": usernames[0] if usernames else "",
        "to": "",
        "@": "",
        "list": "",
        "filter:blue_verified": bool_value(payload, "x_filter_blue_verified"),
        "near": payload.get("near") or payload.get("location") or "",
        "within": payload.get("within") or "",
        "geocode": payload.get("geocode") or "",
        "since_time": since_time,
        "until_time": until_time,
        "since_id": "",
        "max_id": "",
        "filter:nativeretweets": bool_value(payload, "x_filter_nativeretweets"),
        "include:nativeretweets": bool_value(payload, "x_include_nativeretweets"),
        "filter:replies": bool_value(payload, "x_filter_replies"),
        "conversation_id": "",
        "filter:quote": bool_value(payload, "x_filter_quote"),
        "quoted_tweet_id": "",
        "quoted_user_id": "",
        "card_name": "",
        "filter:has_engagement": False,
        "min_retweets": int_value(payload, "x_min_retweets", 0),
        "min_faves": int_value(payload, "x_min_faves", 0),
        "min_replies": int_value(payload, "x_min_replies", 0),
        "-min_retweets": 0,
        "-min_faves": 0,
        "-min_replies": 0,
        "filter:media": bool_value(payload, "x_filter_media"),
        "filter:twimg": False,
        "filter:images": bool_value(payload, "x_filter_images"),
        "filter:videos": bool_value(payload, "x_filter_videos"),
        "filter:native_video": False,
        "filter:vine": False,
        "filter:consumer_video": False,
        "filter:pro_video": False,
        "filter:spaces": False,
        "filter:links": bool_value(payload, "x_filter_links"),
        "filter:mentions": bool_value(payload, "x_filter_mentions"),
        "filter:news": bool_value(payload, "x_filter_news"),
        "filter:safe": bool_value(payload, "x_filter_safe"),
        "filter:hashtags": bool_value(payload, "x_filter_hashtags"),
        "url": csv_or_lines(payload.get("urls"))[0] if csv_or_lines(payload.get("urls")) else "",
    }
    return merge_advanced(actor_input, payload)


def build_youtube_videos(payload: Dict[str, Any]) -> Dict[str, Any]:
    actor_input = {
        "searchQueries": csv_or_lines(payload.get("keywords")),
        "maxResults": int_value(payload, "limit", 10),
        "maxResultsShorts": int_value(payload, "youtube_max_shorts", 5),
        "maxResultStreams": int_value(payload, "youtube_max_streams", 0),
        "startUrls": [{"url": url} for url in csv_or_lines(payload.get("urls"))],
        "downloadSubtitles": bool_value(payload, "youtube_download_subtitles"),
        "subtitlesLanguage": payload.get("lang") or "en",
        "subtitlesFormat": payload.get("youtube_subtitles_format") or "srt",
        "sortingOrder": payload.get("youtube_sorting_order") or payload.get("search_filter") or "relevance",
        "dateFilter": youtube_date_filter(payload),
        "videoType": payload.get("youtube_video_type") or "video",
        "lengthFilter": payload.get("youtube_length_filter") or "",
        "isHD": None,
        "hasSubtitles": None,
        "hasCC": None,
        "is3D": None,
        "isLive": None,
        "isBought": None,
        "is4K": None,
        "is360": None,
        "hasLocation": None,
        "isHDR": None,
        "isVR180": None,
        "oldestPostDate": actor_date(payload, "start_date"),
        "sortVideosBy": payload.get("youtube_sort_videos_by") or "NEWEST",
        "saveSubsToKVS": bool_value(payload, "youtube_save_subs_to_kvs"),
        "preferAutoGeneratedSubtitles": bool_value(payload, "youtube_prefer_auto_subtitles"),
    }
    return merge_advanced(actor_input, payload)


def build_google_news(payload: Dict[str, Any]) -> Dict[str, Any]:
    keywords = csv_or_lines(payload.get("keywords"))
    actor_input = {
        "keyword": keywords[0] if keywords else "",
        "numberOfResults": int_value(payload, "limit", 50),
    }
    return merge_advanced(actor_input, payload)


def estimate_cost(connector: Connector, target_items: int) -> float:
    if target_items <= 0:
        return 0.0
    return connector.initialize_cost + (target_items / 1000) * connector.price_per_1000


def estimate_payload_cost(connector: Connector, payload: Dict[str, Any]) -> float:
    target_items = int_value(payload, "limit", 0)
    if connector.key == "youtube_videos":
        target_items += int_value(payload, "youtube_max_shorts", 0)
        target_items += int_value(payload, "youtube_max_streams", 0)
    return estimate_cost(connector, target_items)


def validate_connector_payload(connector_key: str, payload: Dict[str, Any]) -> list[str]:
    errors: list[str] = []
    keywords = csv_or_lines(payload.get("keywords"))
    urls = csv_or_lines(payload.get("urls"))
    ids = csv_or_lines(payload.get("ids"))
    usernames = csv_or_lines(payload.get("usernames"))
    hashtags = csv_or_lines(payload.get("hashtags"))
    twitter_content = str(payload.get("twitter_content") or "").strip()

    try:
        advanced_input(payload)
    except ValueError as exc:
        errors.append(str(exc))

    if int_value(payload, "limit", 0) <= 0:
        errors.append("Limit must be greater than 0.")

    if connector_key == "google_news" and not keywords:
        errors.append("Google News requires at least one keyword.")
    elif connector_key == "facebook_comments" and not urls:
        errors.append("Facebook Comments requires at least one Facebook post URL.")
    elif connector_key == "threads_replies" and not urls:
        errors.append("Threads Replies requires at least one Threads post URL.")
    elif connector_key == "facebook_posts" and not (keywords or urls or ids):
        errors.append("Facebook Posts requires keyword, URL, or ID input.")
    elif connector_key == "threads_posts" and not (keywords or usernames):
        errors.append("Threads Posts requires keyword or username input.")
    elif connector_key == "tiktok_posts" and not (keywords or hashtags or usernames or urls):
        errors.append("TikTok Posts requires keyword, hashtag, username, or post URL input.")
    elif connector_key == "youtube_videos" and not (keywords or urls):
        errors.append("YouTube Videos requires keyword or video/channel URL input.")
    elif connector_key == "x_twitter" and not (keywords or urls or ids or usernames or twitter_content):
        errors.append("X / Twitter requires query, tweet ID, tweet URL, username, or raw query input.")

    return errors


CONNECTORS: dict[str, Connector] = {
    "tiktok_posts": Connector(
        key="tiktok_posts",
        label="TikTok Posts",
        actor_id="GdWCkxBtKWOsKjdch",
        input_builder=build_tiktok_posts,
        primary_input="keywords/hashtags/usernames/urls",
        usage_price="$3.70 / 1,000 results",
        keyword_sweep=True,
        price_per_1000=3.70,
        priority=3,
    ),
    "threads_posts": Connector(
        key="threads_posts",
        label="Threads Posts",
        actor_id="lct1dlYksEDIG9If9",
        input_builder=build_threads_posts,
        primary_input="keywords/usernames",
        usage_price="$4.00 / 1,000 results",
        keyword_sweep=True,
        price_per_1000=4.00,
        priority=4,
    ),
    "threads_replies": Connector(
        key="threads_replies",
        label="Threads Replies",
        actor_id="BLCIl3gRrBQEx6DFs",
        input_builder=build_threads_replies,
        primary_input="urls",
        usage_price="$4.00 / 1,000 results",
        usage_note="Needs post URLs; session_id is sent when filled.",
        price_per_1000=4.00,
        stage="comments",
        priority=20,
    ),
    "facebook_posts": Connector(
        key="facebook_posts",
        label="Facebook Posts",
        actor_id="5WFSjgBncmr2hnRGl",
        input_builder=build_facebook_posts,
        primary_input="keywords/urls",
        usage_price="$2.00 / 1,000 result items + $0.0025 initialize event",
        usage_note="Location setting costs $2.00 / 1,000 when used.",
        keyword_sweep=True,
        price_per_1000=2.00,
        initialize_cost=0.0025,
        priority=2,
    ),
    "facebook_comments": Connector(
        key="facebook_comments",
        label="Facebook Comments + Replies",
        actor_id="us5srxAYnsrkgUv2v",
        input_builder=build_facebook_comments,
        primary_input="urls",
        usage_price="$2.50 / 1,000 comments",
        usage_note="Needs post URLs.",
        price_per_1000=2.50,
        stage="comments",
        priority=10,
    ),
    "x_twitter": Connector(
        key="x_twitter",
        label="X / Twitter Complete",
        actor_id="CJdippxWmn9uRfooo",
        input_builder=build_x_twitter,
        primary_input="keywords/usernames/tweet IDs/urls",
        usage_price="$0.25 / 1,000 tweets",
        usage_note="Pay per result; no actor rate limit per your pricing note.",
        keyword_sweep=True,
        price_per_1000=0.25,
        priority=1,
    ),
    "youtube_videos": Connector(
        key="youtube_videos",
        label="YouTube Videos",
        actor_id="h7sDV53CddomktSi5",
        input_builder=build_youtube_videos,
        primary_input="keywords/urls",
        usage_price="$4.00 / 1,000 videos",
        keyword_sweep=True,
        price_per_1000=4.00,
        priority=5,
    ),
    "google_news": Connector(
        key="google_news",
        label="Google News",
        actor_id="hgakoKNTlAojlmIn4",
        input_builder=build_google_news,
        primary_input="keywords",
        usage_price="$5.00 / 1,000 results",
        keyword_sweep=True,
        price_per_1000=5.00,
        priority=6,
    ),
}
