# -*- coding: utf-8 -*-
"""Fetch and cache the original article title/excerpt for GDELT cross-checks."""
from __future__ import annotations

import html as html_lib
import ipaddress
import re
import socket
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from . import db, fetch
from .textutil import now_iso, strip_html, truncate

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
OG_TITLE_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:title|twitter:title)["\'][^>]*'
    r'content=["\'](.*?)["\']', re.I | re.S)
DESC_RE = re.compile(
    r'<meta[^>]+(?:name|property)=["\'](?:description|og:description|twitter:description)["\'][^>]*'
    r'content=["\'](.*?)["\']', re.I | re.S)
DESC_RE_REV = re.compile(
    r'<meta[^>]+content=["\'](.*?)["\'][^>]*'
    r'(?:name|property)=["\'](?:description|og:description|twitter:description)["\']',
    re.I | re.S)
P_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
SCRIPT_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)
OK_TTL = timedelta(days=7)
ERR_TTL = timedelta(hours=1)


def _clean(value: str | None) -> str:
    return truncate(strip_html(html_lib.unescape(value or "")), 700)


def extract(html_text: str) -> dict:
    title = ""
    m = TITLE_RE.search(html_text)
    if m:
        title = _clean(m.group(1))
    if not title:
        m = OG_TITLE_RE.search(html_text)
        if m:
            title = _clean(m.group(1))
    excerpt = ""
    for pattern in (DESC_RE, DESC_RE_REV):
        m = pattern.search(html_text)
        if m:
            excerpt = _clean(m.group(1))
            if len(excerpt) >= 30:
                break
    if len(excerpt) < 30:
        body = SCRIPT_RE.sub(" ", html_text)
        for m in P_RE.finditer(body):
            text = _clean(m.group(1))
            if len(text) >= 40:
                excerpt = text
                break
    if not excerpt:
        body = SCRIPT_RE.sub(" ", html_text)
        excerpt = truncate(strip_html(body), 500)
    return {"title": title, "excerpt": excerpt}


def _safe_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("只允许 http/https")
    host = parts.hostname
    if not host:
        raise ValueError("URL 缺少主机名")
    if host.lower() in ("localhost",) or host.lower().endswith(".local"):
        raise ValueError("不允许内网主机")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"DNS 解析失败：{exc}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError("不允许访问内网地址")
    return url


def _cache_get(url: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT title,excerpt,status,error,fetched_at FROM article_cache WHERE url=?",
            (url,),
        ).fetchone()
    if not row:
        return None
    try:
        fetched = datetime.fromisoformat(str(row["fetched_at"]).replace("Z", "+00:00"))
    except ValueError:
        return None
    age = datetime.now(timezone.utc) - fetched
    ttl = OK_TTL if row["status"] == "ok" else ERR_TTL
    if age > ttl:
        return None
    if row["status"] == "ok":
        return {"ok": True, "url": url, "title": row["title"] or "",
                "excerpt": row["excerpt"] or "", "cached": True,
                "fetched_at": row["fetched_at"]}
    return {"ok": False, "url": url, "error": row["error"] or "抓取失败",
            "cached": True, "fetched_at": row["fetched_at"]}


def _cache_put(url: str, title: str, excerpt: str, status: str, error: str) -> None:
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO article_cache (url,title,excerpt,status,error,fetched_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(url) DO UPDATE SET
                 title=excluded.title, excerpt=excluded.excerpt,
                 status=excluded.status, error=excluded.error,
                 fetched_at=excluded.fetched_at""",
            (url, title, excerpt, status, error[:500], now_iso()),
        )
        conn.commit()


def fetch_article(url: str) -> dict:
    url = (url or "").strip()
    if not url:
        return {"ok": False, "error": "缺少 URL"}
    cached = _cache_get(url)
    if cached:
        return cached
    try:
        _safe_url(url)
        # Re-check every redirect target: a public URL can 302 to localhost,
        # cloud metadata, or a private LAN service.
        html_text = fetch.fetch_text(url, timeout=20, redirect_validator=_safe_url)
        data = extract(html_text)
        if not data["title"] and not data["excerpt"]:
            raise ValueError("页面没有可提取的标题/正文")
        _cache_put(url, data["title"], data["excerpt"], "ok", "")
        return {"ok": True, "url": url, **data, "cached": False, "fetched_at": now_iso()}
    except Exception as exc:
        message = str(exc)[:300]
        _cache_put(url, "", "", "error", message)
        return {"ok": False, "url": url, "error": message, "cached": False,
                "fetched_at": now_iso()}
