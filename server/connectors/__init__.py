# -*- coding: utf-8 -*-
"""Connector registry."""
from __future__ import annotations

from . import fxtwitter, gdelt, mastodon, portwatch, rss, telegram, ukpolice
from .base import RawItem, TIER_LABELS, TIER_WEIGHTS, tier_from_ownership

CONNECTORS = {
    "rss": rss.fetch_feed,
    "fxtwitter": fxtwitter.fetch_profile,
    "gdelt": gdelt.fetch_events,
    "portwatch": portwatch.fetch_events,
    "telegram": telegram.fetch_events,
    "mastodon": mastodon.fetch_events,
    "ukpolice": ukpolice.fetch_events,
}


def fetch_source(source: dict, state: dict | None = None):
    kind = source.get("kind")
    fn = CONNECTORS.get(kind)
    if not fn:
        raise ValueError(f"unknown connector kind: {kind}")
    return fn(source, state or {})


__all__ = [
    "RawItem", "CONNECTORS", "fetch_source", "TIER_WEIGHTS", "TIER_LABELS",
    "tier_from_ownership",
]
