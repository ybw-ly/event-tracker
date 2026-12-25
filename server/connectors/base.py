# -*- coding: utf-8 -*-
"""Connector base types."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RawItem:
    external_id: str | None
    url: str | None
    title: str
    body: str
    published_at: str | None
    publisher: str
    publisher_country: str | None = None
    source_tier: str = "unknown"
    domain_hint: str | None = None
    language: str | None = None
    payload: dict[str, Any] | None = None
    event_hint: dict[str, Any] | None = None
    quote: str | None = None


TIER_WEIGHTS = {
    "official": 1.0,
    "dataset": 0.88,
    "major_media": 0.82,
    "state_media": 0.65,
    "local_media": 0.6,
    "aggregator": 0.55,
    "social": 0.35,
    "unknown": 0.3,
}


TIER_LABELS = {
    "official": "官方",
    "dataset": "数据集",
    "major_media": "主流媒体",
    "state_media": "国有媒体",
    "local_media": "地方媒体",
    "aggregator": "聚合器",
    "social": "社交媒体",
    "unknown": "未知",
}


def tier_from_ownership(ownership: str | None, configured: str | None = None) -> str:
    if configured:
        return configured
    return {
        "state": "state_media",
        "state_funded": "state_media",
        "official": "official",
        "public": "major_media",
        "private": "major_media",
        "aggregator": "aggregator",
        "social": "social",
        "nonprofit": "major_media",
    }.get((ownership or "").lower(), "unknown")


def fetch_error_status(exc: Exception) -> str:
    status = getattr(exc, "status", None)
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "forbidden"
    if status == 404:
        return "not_found"
    return "error"
