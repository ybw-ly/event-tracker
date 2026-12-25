# -*- coding: utf-8 -*-
"""UK Police open crime data connector (data.police.uk, OGL).

Gives the crime domain a real structured feed instead of relying only on news.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .. import fetch
from .base import RawItem

CATEGORY_MAP = {
    "violent-crime": ("assault", "暴力犯罪"),
    "robbery": ("robbery", "抢劫"),
    "burglary": ("robbery", "入室盗窃"),
    "drugs": ("trafficking", "毒品"),
    "possession-of-weapons": ("trafficking", "持有武器"),
    "criminal-damage-arson": ("other", "刑事毁坏/纵火"),
    "vehicle-crime": ("robbery", "车辆犯罪"),
    "shoplifting": ("robbery", "商店盗窃"),
    "theft-from-the-person": ("robbery", "扒窃"),
    "public-order": ("other", "公共秩序"),
    "other-theft": ("robbery", "其他盗窃"),
}

CITY_ZH = {
    "London": "伦敦", "Manchester": "曼彻斯特", "Birmingham": "伯明翰",
    "Cardiff": "卡迪夫", "Leeds": "利兹", "Liverpool": "利物浦",
}


def _month_candidates(months_back: list[int]) -> list[str]:
    now = datetime.now(timezone.utc)
    out = []
    for back in months_back:
        y, m = now.year, now.month - back
        while m <= 0:
            m += 12
            y -= 1
        out.append(f"{y:04d}-{m:02d}")
    return out


def parse_crimes(crimes: list[dict], city: dict, month: str, source: dict) -> list[RawItem]:
    cfg = source.get("config") or {}
    max_per_city = int(cfg.get("max_per_city", 25))
    allowed = set(cfg.get("categories") or CATEGORY_MAP.keys())
    city_name = city.get("name") or "Unknown"
    city_zh = CITY_ZH.get(city_name, city_name)
    out: list[RawItem] = []
    for c in crimes:
        category = c.get("category") or ""
        if category not in allowed or category not in CATEGORY_MAP:
            continue
        event_type, cat_zh = CATEGORY_MAP[category]
        loc = c.get("location") or {}
        street = ((loc.get("street") or {}).get("name") or "").strip()
        lat = loc.get("latitude")
        lon = loc.get("longitude")
        summary = f"{city_zh} · {cat_zh}" + (f" · {street}" if street else "") + f"（{month}）"
        out.append(RawItem(
            external_id=f"ukpolice:{city_name}:{c.get('id')}",
            url="https://data.police.uk/data/",
            title=summary,
            body=summary,
            published_at=month + "-01T00:00:00+00:00",
            publisher="UK Police Data",
            publisher_country="GB",
            source_tier="dataset",
            domain_hint="crime",
            language="en",
            payload={"category": category, "month": month, "street": street,
                     "outcome": c.get("outcome_status")},
            event_hint={
                "domain": "crime",
                "event_type": event_type,
                "occurred_at": month + "-01T00:00:00+00:00",
                "time_precision": "month",
                "country": "GB",
                "city": city_zh,
                "place_name": street or city_zh,
                "lat": float(lat) if lat else city.get("lat"),
                "lon": float(lon) if lon else city.get("lon"),
                "geo_precision": "exact" if lat and lon else "city",
                "summary": summary,
                "magnitude": {"category": category, "month": month},
                "status": "reported",
                "actors": [city_zh],
                "language": "en",
            },
            quote=summary,
        ))
        if len(out) >= max_per_city:
            break
    return out


def fetch_events(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    cfg = source.get("config") or {}
    cities = cfg.get("cities") or []
    months = _month_candidates(cfg.get("months_back") or [1, 2])
    items: list[RawItem] = []
    for city in cities:
        for month in months:
            params = {"lat": city["lat"], "lng": city["lon"], "date": month}
            url = source["url"] + "?" + urlencode(params)
            try:
                data = fetch.fetch_json(url)
            except Exception:
                continue
            if not data:
                continue
            items.extend(parse_crimes(data, city, month, source))
            break  # first month with data
    return items, {"dataset_version": months[0] if months else ""}
