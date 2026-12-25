# -*- coding: utf-8 -*-
"""IMF PortWatch chokepoint connector.

Turns week-over-week chokepoint transit anomalies into logistics events.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timezone
from urllib.parse import urlencode

from .. import fetch
from ..textutil import safe_float
from .base import RawItem

CHOKEPOINTS = {
    "suez canal": ("苏伊士运河", "EG", 30.5852, 32.2654),
    "panama canal": ("巴拿马运河", "PA", 9.0800, -79.6800),
    "strait of hormuz": ("霍尔木兹海峡", "IR", 26.5667, 56.2500),
    "hormuz": ("霍尔木兹海峡", "IR", 26.5667, 56.2500),
    "malacca": ("马六甲海峡", "MY", 1.8000, 102.5000),
    "bab el-mandeb": ("曼德海峡", "YE", 12.5833, 43.3333),
    "bosporus": ("博斯普鲁斯海峡", "TR", 41.1194, 29.0730),
    "dardanelles": ("达达尼尔海峡", "TR", 40.2000, 26.4000),
    "gibraltar": ("直布罗陀海峡", "ES", 35.9500, -5.6000),
    "cape of good hope": ("好望角", "ZA", -34.3568, 18.4740),
    "danish strait": ("丹麦海峡", "DK", 55.5000, 11.0000),
    "oresund": ("厄勒海峡", "DK", 55.7500, 12.7500),
    "dover": ("多佛海峡", "GB", 51.0000, 1.4000),
    "kerch": ("刻赤海峡", "UA", 45.2500, 36.5000),
    "taiwan strait": ("台湾海峡", "TW", 24.5000, 119.5000),
    "korea strait": ("朝鲜海峡", "KR", 34.0000, 129.0000),
    "lombok": ("龙目海峡", "ID", -8.5000, 115.7000),
    "sunda": ("巽他海峡", "ID", -6.0000, 105.5000),
    "makassar": ("望加锡海峡", "ID", -2.0000, 118.0000),
    "bering": ("白令海峡", "US", 65.0000, -169.0000),
    "palk": ("保克海峡", "IN", 9.0000, 79.5000),
    "mozambique": ("莫桑比克海峡", "MZ", -18.0000, 41.0000),
    "gulf of aden": ("亚丁湾", "YE", 12.5000, 47.5000),
    "red sea": ("红海", "EG", 20.0000, 38.0000),
    "english channel": ("英吉利海峡", "GB", 50.2000, 0.0000),
}


def _info(name: str) -> tuple[str, str | None, float | None, float | None]:
    low = (name or "").lower()
    for key, value in CHOKEPOINTS.items():
        if key in low:
            return value
    return name, None, None, None


def _avg(values: list[float]) -> float:
    return statistics.fmean(values) if values else 0.0


def parse_records(features: list[dict], source: dict) -> list[RawItem]:
    cfg = source.get("config") or {}
    window = int(cfg.get("window", 7))
    baseline = int(cfg.get("baseline", 28))
    threshold = float(cfg.get("threshold_pct", 25)) / 100.0
    min_baseline = float(cfg.get("min_baseline", 10))
    min_baseline_capacity = float(cfg.get("min_baseline_capacity", 10000))
    by_port: dict[str, list[dict]] = {}
    for f in features:
        a = f.get("attributes") or {}
        if not a.get("date") or not a.get("portid"):
            continue
        by_port.setdefault(a["portid"], []).append(a)
    out: list[RawItem] = []
    for portid, rows in by_port.items():
        rows.sort(key=lambda x: x["date"])
        if len(rows) < window + max(7, baseline // 2):
            continue
        latest = rows[-window:]
        prior = rows[-(window + baseline):-window]
        if not prior:
            continue
        latest_date = latest[-1]["date"]
        portname = latest[-1].get("portname") or portid
        name_zh, country, lat, lon = _info(portname)
        for metric in ("n_total", "capacity"):
            latest_avg = _avg([safe_float(r.get(metric)) for r in latest])
            base_avg = _avg([safe_float(r.get(metric)) for r in prior])
            floor = min_baseline if metric == "n_total" else min_baseline_capacity
            if base_avg < floor:
                continue
            # A zero latest window usually means a reporting gap, not an event.
            if latest_avg <= 0:
                continue
            change = (latest_avg - base_avg) / base_avg
            if abs(change) < threshold:
                continue
            event_type = "chokepoint_disruption" if change < 0 else "trade_flow_shift"
            direction = "下降" if change < 0 else "上升"
            unit = "艘/日" if metric == "n_total" else "载重吨/日"
            summary = (
                f"{name_zh} {window} 日均{'通航量' if metric == 'n_total' else '载重吨'}"
                f"较 {baseline} 日基线{direction} {abs(change) * 100:.0f}%"
                f"（{latest_avg:,.0f} vs {base_avg:,.0f} {unit}）"
            )
            occurred = latest_date + "T00:00:00+00:00"
            out.append(RawItem(
                external_id=f"portwatch:{portid}:{latest_date}:{metric}",
                url="https://portwatch.imf.org/pages/port-monitor",
                title=summary,
                body=summary,
                published_at=occurred,
                publisher="IMF PortWatch",
                publisher_country="US",
                source_tier="dataset",
                domain_hint="logistics",
                language="zh",
                payload={
                    "portid": portid, "portname": portname, "metric": metric,
                    "latest_avg": latest_avg, "baseline_avg": base_avg,
                    "change_pct": round(change * 100, 1), "date": latest_date,
                },
                event_hint={
                    "domain": "logistics",
                    "event_type": event_type,
                    "occurred_at": occurred,
                    "time_precision": "day",
                    "country": country,
                    "city": name_zh,
                    "place_name": name_zh,
                    "lat": lat,
                    "lon": lon,
                    "geo_precision": "exact" if lat is not None else "country",
                    "summary": summary,
                    "magnitude": {
                        "metric": metric,
                        "latest_avg": round(latest_avg, 1),
                        "baseline_avg": round(base_avg, 1),
                        "change_pct": round(change * 100, 1),
                        "window_days": window,
                        "baseline_days": baseline,
                    },
                    "status": "reported",
                    "actors": [portname],
                    "language": "zh",
                },
                quote=summary,
            ))
    out.sort(key=lambda x: abs(float(x.event_hint.get("magnitude", {}).get("change_pct", 0))), reverse=True)
    return out


def fetch_events(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    params = {
        "where": "1=1",
        "outFields": "date,portid,portname,n_total,n_cargo,n_tanker,capacity",
        "orderByFields": "date DESC",
        "resultRecordCount": "4000",
        "f": "json",
    }
    url = source["url"] + "?" + urlencode(params)
    data = fetch.fetch_json(url, timeout=45)
    features = data.get("features") or []
    items = parse_records(features, source)
    latest = max((f.get("attributes", {}).get("date", "") for f in features), default="")
    return items, {"dataset_version": latest, "cursor": latest}
