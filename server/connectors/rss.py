# -*- coding: utf-8 -*-
"""RSS 2.0 / Atom connector."""
from __future__ import annotations

import re
from hashlib import sha256
import xml.etree.ElementTree as ET

from .. import fetch
from ..textutil import clean_url, detect_language, parse_datetime, strip_html, truncate
from .base import RawItem, tier_from_ownership


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(elem, names: tuple[str, ...]):
    for child in list(elem):
        if _local(child.tag) in names:
            return child
    return None


def _children(elem, names: tuple[str, ...]):
    return [c for c in list(elem) if _local(c.tag) in names]


def _text(elem) -> str:
    if elem is None:
        return ""
    return "".join(elem.itertext()).strip()


def _atom_link(elem) -> str | None:
    links = _children(elem, ("link",))
    fallback = None
    for link in links:
        href = link.get("href") or _text(link)
        rel = (link.get("rel") or "alternate").lower()
        if href and rel == "alternate":
            return href
        if href and not fallback:
            fallback = href
    return fallback


def _entry_link(elem) -> str | None:
    link = _child(elem, ("link",))
    if link is not None:
        if link.get("href"):
            return link.get("href")
        if _text(link):
            return _text(link)
    guid = _child(elem, ("guid", "id"))
    text = _text(guid)
    return text if text.startswith("http") else None


def parse_feed(xml_text: str, source: dict) -> list[RawItem]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        # Some feeds prepend whitespace/BOM or have stray control chars.
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", xml_text).lstrip("﻿ \r\n\t")
        root = ET.fromstring(cleaned)
    kind = _local(root.tag)
    if kind not in ("rss", "rdf", "feed") or (kind == "rss" and _child(root, ("channel",)) is None):
        raise ValueError("Unexpected feed document")
    items = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
    out: list[RawItem] = []
    for elem in items[: int(source.get("max_items", 40))]:
        title = strip_html(_text(_child(elem, ("title",))))
        link = clean_url(_entry_link(elem))
        body_raw = ""
        for name in ("encoded", "content", "description", "summary"):
            node = _child(elem, (name,))
            if node is not None:
                body_raw = _text(node) or "".join(node.itertext())
                if body_raw:
                    break
        body = truncate(strip_html(body_raw), 4000)
        published = None
        for name in ("pubdate", "published", "updated", "date", "created"):
            node = _child(elem, (name,))
            if node is not None:
                published = parse_datetime(_text(node))
                if published:
                    break
        guid = _text(_child(elem, ("guid", "id")))
        publisher = source.get("publisher") or source.get("name") or ""
        # Google News-style aggregator: the real outlet is in <source>.
        src_node = _child(elem, ("source",))
        if src_node is not None and source.get("kind") == "aggregator":
            real = strip_html(_text(src_node))
            if real:
                publisher = real
        cats = [strip_html(_text(c)) for c in _children(elem, ("category",))]
        if not title or not link:
            continue
        domain_hint = source.get("domain_hint")
        if not domain_hint:
            domain_hint = {
                "military": "war", "economy": "logistics", "politics": None,
            }.get(source.get("category_hint") or "", None)
        out.append(RawItem(
            external_id=guid or link,
            url=link,
            title=title,
            body=body,
            published_at=published,
            publisher=publisher or source.get("name", ""),
            publisher_country=source.get("country"),
            source_tier=tier_from_ownership(source.get("ownership"), source.get("tier")),
            domain_hint=domain_hint,
            language=source.get("language") or detect_language(title),
            payload={"categories": cats, "feed_id": source.get("id")},
            quote=truncate(body, 300),
        ))
    return out


def fetch_feed(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    # Some Cloudflare-fronted feeds (SpaceNews, SemiAnalysis) reject the
    # generic */* request but serve the feed to a normal RSS Accept header.
    version = "rss:" + sha256(source["url"].encode()).hexdigest()
    previous = state if state and state.get("dataset_version") == version else {}
    result = fetch.http_get(source["url"], etag=previous.get("etag"),
                            last_modified=previous.get("last_modified"), headers={
        "Accept": ("application/rss+xml, application/atom+xml, application/xml, "
                   "text/xml;q=0.9, */*;q=0.8"),
        "Accept-Encoding": "identity",
    })
    unchanged = result.not_modified or result.status == 304
    if unchanged and not (previous.get("etag") or previous.get("last_modified")):
        raise ValueError("Unexpected unconditional 304")
    validators = {k.lower(): v for k, v in result.headers.items()}
    update = {"dataset_version": version,
              "etag": validators.get("etag", previous.get("etag") if unchanged else None),
              "last_modified": validators.get("last-modified", previous.get("last_modified") if unchanged else None)}
    if unchanged:
        return [], dict(update, _not_modified=True)
    return parse_feed(fetch.decode_text(result), source), update
