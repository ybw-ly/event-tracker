# -*- coding: utf-8 -*-
"""GDELT 2.0 15-minute event export connector.

Consumes the newest available `.export.CSV.zip` listed in lastupdate.txt, with
short fallback to earlier time slices when the newest file is not yet uploaded.
We keep only root events (one row per event, not per mention) and map CAMEO
root codes to our five-domain taxonomy.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta

from .. import fetch
from ..taxonomy import type_label
from ..textutil import detect_language, parse_datetime, safe_float, safe_int, truncate
from .base import RawItem

# GDELT ActionGeo_CountryCode uses FIPS 10-4, not ISO 3166.
FIPS_TO_ISO = {
    "AF": "AF", "AM": "AM", "AJ": "AZ", "AS": "AU", "AU": "AT", "BE": "BE",
    "BG": "BD", "BM": "MM", "BR": "BR", "BU": "BG", "BY": "BY", "CA": "CA",
    "CE": "LK", "CG": "CD", "CH": "CN", "CO": "CO", "DA": "DK", "EG": "EG",
    "EZ": "CZ", "FI": "FI", "FR": "FR", "GB": "GB", "GG": "GE", "GM": "DE",
    "GR": "GR", "GZ": "PS", "HA": "HT", "HU": "HU", "ID": "ID", "IN": "IN",
    "IR": "IR", "IS": "IL", "IT": "IT", "IZ": "IQ", "JA": "JP", "KN": "KP",
    "KS": "KR", "KZ": "KZ", "LE": "LB", "LY": "LY", "ML": "ML", "MX": "MX",
    "NG": "NE", "NI": "NG", "NL": "NL", "NO": "NO", "OD": "SS", "PK": "PK",
    "PL": "PL", "PO": "PT", "RP": "PH", "RS": "RU", "SO": "SO", "SP": "ES",
    "SU": "SD", "SW": "SE", "SY": "SY", "SZ": "CH", "TH": "TH", "TU": "TR",
    "TW": "TW", "UP": "UA", "UV": "BF", "UZ": "UZ", "VE": "VE", "VM": "VN",
    "WE": "PS", "YM": "YE",
}

COUNTRY_ALIASES = {
    "united states": "US", "united states of america": "US", "usa": "US",
    "united kingdom": "GB", "britain": "GB", "russia": "RU",
    "russian federation": "RU", "ukraine": "UA", "israel": "IL",
    "palestinian territories": "PS", "palestine": "PS", "west bank": "PS",
    "gaza": "PS", "gaza strip": "PS", "syria": "SY", "yemen": "YE",
    "libya": "LY", "sudan": "SD", "south sudan": "SS", "myanmar": "MM",
    "burma": "MM", "democratic republic of the congo": "CD", "dr congo": "CD",
    "congo": "CG", "republic of the congo": "CG", "ivory coast": "CI",
    "cote d'ivoire": "CI", "turkey": "TR", "türkiye": "TR", "iran": "IR",
    "iraq": "IQ", "lebanon": "LB", "afghanistan": "AF", "pakistan": "PK",
    "india": "IN", "china": "CN", "taiwan": "TW", "north korea": "KP",
    "south korea": "KR", "japan": "JP", "philippines": "PH", "indonesia": "ID",
    "thailand": "TH", "vietnam": "VN", "mexico": "MX", "colombia": "CO",
    "venezuela": "VE", "haiti": "HT", "brazil": "BR", "nigeria": "NG",
    "mali": "ML", "burkina faso": "BF", "niger": "NE", "somalia": "SO",
    "ethiopia": "ET", "kenya": "KE", "egypt": "EG", "saudi arabia": "SA",
    "united arab emirates": "AE", "qatar": "QA", "kuwait": "KW", "jordan": "JO",
    "poland": "PL", "germany": "DE", "france": "FR", "italy": "IT",
    "spain": "ES", "portugal": "PT", "netherlands": "NL", "belgium": "BE",
    "sweden": "SE", "finland": "FI", "norway": "NO", "denmark": "DK",
    "greece": "GR", "romania": "RO", "bulgaria": "BG", "hungary": "HU",
    "czechia": "CZ", "czech republic": "CZ", "slovakia": "SK", "austria": "AT",
    "switzerland": "CH", "belarus": "BY", "georgia": "GE", "armenia": "AM",
    "azerbaijan": "AZ", "kazakhstan": "KZ", "uzbekistan": "UZ",
    "australia": "AU", "canada": "CA",
}

ROOT_TO_TYPE = {
    "14": "protest",
    "15": "mobilization",
    "16": "diplomatic_pressure",
    "17": "coercion",
    "18": "armed_clash",
    "19": "armed_clash",
    "20": "mass_violence",
}

BASE_TO_TYPE = {
    "195": "strike", "194": "armed_clash", "193": "armed_clash",
    "192": "territorial_change", "191": "coercion", "196": "ceasefire",
    "200": "mass_violence", "201": "mass_violence", "202": "mass_violence",
    "203": "mass_violence", "180": "armed_clash", "181": "armed_clash",
    "182": "armed_clash", "183": "armed_clash", "184": "mass_violence",
    "185": "mass_violence", "186": "mass_violence",
}

GENERIC_ACTORS = {
    "POLICE OFFICER", "POLICE", "FIREFIGHTER", "FARMER", "FARMERS", "MEDIA",
    "JOURNALIST", "RESIDENT", "CITIZEN", "CIVILIAN", "PROTESTER", "STUDENT",
    "WORKER", "TEACHER", "DOCTOR", "NURSE", "DRIVER", "BUSINESSMAN",
    "LAWYER", "JUDGE", "PRISONER", "REFUGEE", "IMMIGRANT", "CONSTITUENT",
    "OFFICIAL", "SPOKESMAN", "SPOKESWOMAN", "TOURIST", "VISITOR", "PASSENGER",
    "COMMUTER", "CIVIL SERVANT",
}


def _country_from_row(row: list[str]) -> tuple[str | None, str | None]:
    fips = row[53].strip().upper() if len(row) > 53 else ""
    iso = FIPS_TO_ISO.get(fips)
    fullname = row[52].strip() if len(row) > 52 else ""
    city = fullname.split(",")[0].strip() if fullname else None
    if iso:
        return iso, city
    parts = [p.strip() for p in fullname.split(",") if p.strip()]
    if parts:
        name = parts[-1].lower()
        return COUNTRY_ALIASES.get(name), city
    return None, city


def _geo_precision(row: list[str]) -> str:
    try:
        t = int(row[51])
    except (IndexError, ValueError):
        return "unknown"
    return {0: "unknown", 1: "country", 2: "admin1", 3: "admin1", 4: "city", 5: "city"}.get(t, "unknown")


def _event_type(row: list[str]) -> str:
    base = row[27].strip() if len(row) > 27 else ""
    root = row[28].strip() if len(row) > 28 else ""
    if base in BASE_TO_TYPE:
        return BASE_TO_TYPE[base]
    if root in ROOT_TO_TYPE:
        return ROOT_TO_TYPE[root]
    if root in ("06", "07"):
        names = ((row[6] if len(row) > 6 else "") + " " + (row[16] if len(row) > 16 else "")).lower()
        if "arm" in names or "military" in names or "defen" in names:
            return "arms_transfer"
    return "other"


def _display_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        return ""
    return name.title() if name.isupper() else name


def _summary(row: list[str], event_type: str) -> str:
    a1 = _display_name(row[6] if len(row) > 6 else "") or "未知行为体"
    a2 = _display_name(row[16] if len(row) > 16 else "") or "未知对象"
    code = (row[26] if len(row) > 26 else "").strip()
    place = (row[52] if len(row) > 52 else "").strip()
    label = type_label("war", event_type)
    return truncate(f"{a1} → {a2} · {label} · CAMEO {code} · {place}", 260)


def parse_export(data: bytes, source: dict) -> list[RawItem]:
    cfg = source.get("config") or {}
    include_roots = set(str(x) for x in cfg.get("include_roots", ["18", "19", "20"]))
    include_quad4 = bool(cfg.get("include_quad4", True))
    min_mentions = int(cfg.get("min_mentions", 3))
    max_events = int(cfg.get("max_events", 600))
    focus = set(cfg.get("focus_countries") or [])
    _name, raw = fetch.open_zip_member(data, ".csv")
    text = raw.decode("utf-8", "replace")
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    picked: list[tuple[int, list[str]]] = []
    for row in reader:
        if len(row) < 61:
            continue
        if row[25].strip() != "1":  # IsRootEvent
            continue
        root = row[28].strip()
        quad = row[29].strip()
        if root not in include_roots and not (include_quad4 and quad == "4"):
            continue
        mentions = safe_int(row[31])
        if mentions < min_mentions:
            continue
        if focus:
            country, _city = _country_from_row(row)
            if country not in focus:
                continue
        a1 = (row[6] if len(row) > 6 else "").strip().upper()
        a2 = (row[16] if len(row) > 16 else "").strip().upper()
        if not a2:
            continue
        if a1 == "POLICE" or a2 == "POLICE":
            continue
        if a1 in GENERIC_ACTORS and a2 in GENERIC_ACTORS:
            continue
        base = row[27].strip() if len(row) > 27 else ""
        if (a1 in GENERIC_ACTORS or a2 in GENERIC_ACTORS) and base not in (
                "193", "194", "195", "200", "201", "202", "203"):
            continue
        picked.append((mentions, row))
    picked.sort(key=lambda x: -x[0])
    picked = picked[:max_events]
    out: list[RawItem] = []
    for _mentions, row in picked:
        event_type = _event_type(row)
        country, city = _country_from_row(row)
        occurred = parse_datetime(row[59]) or parse_datetime(row[1])
        url = (row[60] or "").strip() or "https://www.gdeltproject.org/"
        summary = _summary(row, event_type)
        magnitude = {
            "mentions": safe_int(row[31]),
            "sources": safe_int(row[32]),
            "articles": safe_int(row[33]),
            "goldstein": safe_float(row[30]),
            "tone": safe_float(row[34]),
        }
        out.append(RawItem(
            external_id="gdelt:" + row[0].strip(),
            url=url,
            title=summary,
            body=summary,
            published_at=occurred,
            publisher="GDELT",
            publisher_country="US",
            source_tier="dataset",
            domain_hint="war",
            language="en",
            payload={
                "global_event_id": row[0], "event_code": row[26], "root_code": row[28],
                "quad_class": row[29], "actor1": row[6], "actor2": row[16],
                "action_geo": row[52], "source_url": row[60],
            },
            event_hint={
                "domain": "war",
                "event_type": event_type,
                "occurred_at": occurred,
                "time_precision": "minute" if occurred and len(str(occurred)) >= 16 else "day",
                "country": country,
                "city": city,
                "place_name": row[52].strip(),
                "lat": safe_float(row[56], None) if row[56].strip() else None,
                "lon": safe_float(row[57], None) if row[57].strip() else None,
                "geo_precision": _geo_precision(row),
                "summary": summary,
                "magnitude": magnitude,
                "status": "reported",
                "actors": [row[6].strip(), row[16].strip()],
                "language": "en",
            },
            quote=summary,
        ))
    return out


def _previous_export_url(url: str, steps: int = 1) -> str | None:
    match = re.search(r"\d{14}(?=\.export\.CSV\.zip(?:$|\?))", url)
    if not match:
        return None
    stamp = datetime.strptime(match.group(0), "%Y%m%d%H%M%S")
    previous = stamp - timedelta(minutes=15 * max(1, int(steps)))
    return url[:match.start()] + previous.strftime("%Y%m%d%H%M%S") + url[match.end():]


def fetch_events(source: dict, state: dict | None = None) -> tuple[list[RawItem], dict]:
    state = state or {}
    listing = fetch.fetch_text(source["url"])
    export_url = None
    for line in listing.splitlines():
        if ".export.CSV.zip" in line:
            export_url = line.strip().split()[-1]
            break
    if not export_url:
        raise fetch.FetchError("GDELT lastupdate has no export file")

    # lastupdate occasionally points at a time slice that has not reached the
    # download host yet. Try up to one hour of earlier slices before degrading
    # the source health instead of getting stuck on the same 404.
    data = None
    version = export_url.rsplit("/", 1)[-1]
    for attempt in range(5):
        candidate = export_url if attempt == 0 else _previous_export_url(export_url, attempt)
        if not candidate:
            break
        candidate_version = candidate.rsplit("/", 1)[-1]
        if state.get("dataset_version") == candidate_version:
            return [], {}
        try:
            data = fetch.fetch_bytes(candidate, timeout=60)
            version = candidate_version
            break
        except fetch.FetchError as exc:
            if exc.status != 404 or attempt == 4:
                raise
    if data is None:
        raise fetch.FetchError("GDELT export is unavailable", 404)
    items = parse_export(data, source)
    return items, {"dataset_version": version, "cursor": version}
