# -*- coding: utf-8 -*-
"""Public Telegram channel preview connector (t.me/s/<channel>)."""
from __future__ import annotations

import re

from .. import fetch
from ..textutil import detect_language, parse_datetime, strip_html, truncate
from .base import RawItem

POST_RE = re.compile(r'data-post="([^"]+)"')
TIME_RE = re.compile(r'<time[^>]+datetime="([^"]+)"', re.I)
TEXT_MARK = "tgme_widget_message_text js-message_text"


def _text_block(chunk: str) -> str:
    idx = chunk.find(TEXT_MARK)
    if idx < 0:
        return ""
    start = chunk.find(">", idx)
    if start < 0:
        return ""
    i = start + 1
    depth = 1
    buf = []
    while i < len(chunk) and depth > 0:
        next_open = chunk.find("<div", i)
        next_close = chunk.find("</div>", i)
        if next_close < 0:
            break
        if next_open >= 0 and next_open < next_close:
            depth += 1
            buf.append(chunk[i:next_open + 4])
            i = next_open + 4
        else:
            depth -= 1
            buf.append(chunk[i:next_close])
            i = next_close + 6
    return "".join(buf)


def parse_channel(html_text: str, source: dict) -> list[RawItem]:
    cfg = source.get("config") or {}
    min_chars = int(cfg.get("min_chars", 60))
    max_items = int(cfg.get("max_items", 30))
    chunks = html_text.split("tgme_widget_message_wrap js-widget_message_wrap")[1:]
    out: list[RawItem] = []
    channel = source.get("url", "").rstrip("/").split("/")[-1]
    for chunk in reversed(chunks[-max_items:]):
        post = POST_RE.search(chunk)
        if not post:
            continue
        post_id = post.group(1).strip()
        time_m = TIME_RE.search(chunk)
        published = parse_datetime(time_m.group(1)) if time_m else None
        raw_text = _text_block(chunk)
        raw_text = raw_text.replace("<br/>", "\n").replace("<br>", "\n")
        text = strip_html(raw_text)
        if len(text) < min_chars:
            continue
        title = truncate(text.split("\n")[0], 160)
        url = f"https://t.me/{post_id}"
        out.append(RawItem(
            external_id=post_id,
            url=url,
            title=title,
            body=truncate(text, 4000),
            published_at=published,
            publisher=source.get("name") or channel,
            publisher_country=source.get("country"),
            source_tier="social",
            domain_hint=source.get("domain"),
            language=source.get("language") or detect_language(text),
            payload={"channel": channel, "post_id": post_id},
            quote=truncate(text, 300),
        ))
    return out


def fetch_events(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    html_text = fetch.fetch_text(source["url"])
    return parse_channel(html_text, source), {}
