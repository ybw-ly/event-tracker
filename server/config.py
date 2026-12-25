# -*- coding: utf-8 -*-
"""Configuration loading for Event Tracker."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = Path(os.environ.get("EVENT_DB", str(DATA_DIR / "events.db")))

_cache: dict[str, tuple[float, object]] = {}


def load_json(name: str, default=None):
    """Load a JSON file from config/ with mtime-based cache."""
    path = CONFIG_DIR / name
    if not path.exists():
        return default
    mtime = path.stat().st_mtime
    hit = _cache.get(name)
    if hit and hit[0] == mtime:
        return hit[1]
    with open(path, "r", encoding="utf-8") as f:
        value = json.load(f)
    _cache[name] = (mtime, value)
    return value


def save_json(name: str, value) -> None:
    path = CONFIG_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    _cache.pop(name, None)


def domains() -> dict:
    return load_json("domains.json", {"domains": {}})["domains"]


def domain_list() -> list[dict]:
    out = []
    for key, value in domains().items():
        item = dict(value)
        item["id"] = key
        out.append(item)
    return out


def gazetteer() -> dict:
    return load_json("gazetteer.json", {})


def gazetteer_extra() -> dict:
    return load_json("gazetteer_extra.json", {})


def keywords_i18n() -> dict:
    return load_json("keywords_i18n.json", {"languages": {}})


def sources_config() -> dict:
    return load_json("sources.json", {"settings": {}, "sources": [], "extra_feeds": []})


def feeds_config() -> dict:
    return load_json("feeds.json", {"settings": {}, "feeds": []})


def watchboards_config() -> list[dict]:
    return load_json("watchboards.json", {"watchboards": []}).get("watchboards", [])


def settings() -> dict:
    base = {
        "user_agent": "EventTracker/0.1",
        "timeout_seconds": 25,
        "max_items_per_source": 60,
        "retention_days": 180,
        "scheduler_tick_seconds": 30,
    }
    base.update(sources_config().get("settings", {}))
    # feeds.json carries the shared browser User-Agent and per-feed timeout;
    # it wins over the older sources.json defaults.
    base.update(feeds_config().get("settings", {}))
    return base


def country_meta() -> dict:
    return load_json("countries.json", {})


def ensure_dirs() -> None:
    for p in (DATA_DIR, RAW_DIR, DATA_DIR / "geo"):
        p.mkdir(parents=True, exist_ok=True)
