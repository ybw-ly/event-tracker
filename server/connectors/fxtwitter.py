# -*- coding: utf-8 -*-
"""Public X/Twitter timeline connector via the FxTwitter API.

FxTwitter exposes the public profile timeline without an X developer token:
https://api.fxtwitter.com/2/profile/{handle}/statuses

It is a third-party bridge, not an official X API. Keep the refresh interval
conservative and treat failures as ordinary source errors.
"""
from __future__ import annotations

from urllib.parse import quote

from .. import fetch
from ..textutil import clean_url, detect_language, parse_datetime, truncate
from .base import RawItem


def _status_text(item: dict) -> str:
    text = str(item.get("text") or "").strip()
    quote_tweet = item.get("quote") or {}
    if isinstance(quote_tweet, dict) and quote_tweet.get("text"):
        text += "\n\n引用：\n" + str(quote_tweet["text"]).strip()
    return text


def parse_statuses(data: dict, source: dict) -> list[RawItem]:
    cfg = source.get("config") or {}
    handle = str(cfg.get("handle") or source.get("handle") or "Polymarket").lstrip("@")
    include_replies = bool(cfg.get("include_replies"))
    include_retweets = bool(cfg.get("include_retweets"))
    out: list[RawItem] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        text = _status_text(item)
        if not text:
            continue
        if item.get("replying_to") and not include_replies:
            continue
        if item.get("reposted_by") and not include_retweets:
            continue
        if text.startswith("RT @") and not include_retweets:
            continue
        tweet_id = str(item.get("id") or "")
        tweet_url = clean_url(item.get("url") or
                              f"https://x.com/{handle}/status/{tweet_id}")
        author = item.get("author") or {}
        publisher = author.get("name") or author.get("screen_name") or handle
        out.append(RawItem(
            external_id=tweet_id or tweet_url,
            url=tweet_url,
            title=truncate(text.replace("\n", " "), 400),
            body=truncate(text, 4000),
            published_at=parse_datetime(item.get("created_at")),
            publisher=publisher,
            publisher_country=source.get("country") or "US",
            source_tier=source.get("tier") or "social",
            domain_hint=cfg.get("domain_hint"),
            language=item.get("lang") or detect_language(text),
            payload={
                "tweet_id": tweet_id,
                "handle": author.get("screen_name") or handle,
                "likes": item.get("likes"),
                "reposts": item.get("reposts"),
                "replies": item.get("replies"),
                "quotes": item.get("quotes"),
                "views": item.get("views"),
                "url": tweet_url,
            },
            quote=truncate(text, 300),
        ))
    return out


def fetch_profile(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    cfg = source.get("config") or {}
    handle = str(cfg.get("handle") or source.get("handle") or "Polymarket").lstrip("@")
    count = min(max(int(cfg.get("count") or 40), 1), 100)
    url = f"https://api.fxtwitter.com/2/profile/{quote(handle)}/statuses?count={count}"
    if cfg.get("include_replies"):
        url += "&with_replies=1"
    data = fetch.fetch_json(url, headers={"Accept": "application/json"})
    if not isinstance(data, dict) or data.get("code") not in (None, 200):
        raise fetch.FetchError(f"FxTwitter error: {data!r}"[:300])
    return parse_statuses(data, source), {}
