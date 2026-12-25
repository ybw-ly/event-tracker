# -*- coding: utf-8 -*-
"""Mastodon public hashtag timeline connector."""
from __future__ import annotations

from urllib.parse import urlencode

from .. import fetch
from ..textutil import detect_language, parse_datetime, strip_html, truncate
from .base import RawItem


def parse_statuses(statuses: list[dict], source: dict) -> list[RawItem]:
    cfg = source.get("config") or {}
    min_chars = int(cfg.get("min_chars", 40))
    max_items = int(cfg.get("max_items", 40))
    out: list[RawItem] = []
    for st in statuses[:max_items]:
        text = strip_html(st.get("content") or "")
        if len(text) < min_chars:
            continue
        account = st.get("account") or {}
        publisher = account.get("acct") or account.get("display_name") or "mastodon"
        url = st.get("url") or st.get("uri")
        if not url:
            continue
        out.append(RawItem(
            external_id=str(st.get("id") or url),
            url=url,
            title=truncate(text, 160),
            body=truncate(text, 4000),
            published_at=parse_datetime(st.get("created_at")),
            publisher=publisher,
            publisher_country=source.get("country"),
            source_tier="social",
            domain_hint=source.get("domain"),
            language=st.get("language") or source.get("language") or detect_language(text),
            payload={
                "reblogs": st.get("reblogs_count"),
                "favourites": st.get("favourites_count"),
                "tags": [t.get("name") for t in (st.get("tags") or [])],
            },
            quote=truncate(text, 300),
        ))
    return out


def fetch_events(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    params = {"limit": str((source.get("config") or {}).get("max_items", 40))}
    url = source["url"] + ("&" if "?" in source["url"] else "?") + urlencode(params)
    data = fetch.fetch_json(url)
    return parse_statuses(data if isinstance(data, list) else [], source), {}
