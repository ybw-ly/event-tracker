# -*- coding: utf-8 -*-
"""Quick health check for config/feeds.json. Prints one line per feed."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 EventTracker/0.2")


def check(feed):
    last_err = ""
    for attempt in range(2):
        req = urllib.request.Request(feed["url"], headers={
            "User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
            "Accept-Encoding": "identity",
        })
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read(4_000_000)
            root = ET.fromstring(raw)
            items = root.findall(".//item")
            if not items:
                items = [e for e in root.iter() if e.tag.endswith("entry")]
            first = ""
            if items:
                for tag in ("title", "{http://www.w3.org/2005/Atom}title"):
                    node = items[0].find(tag)
                    if node is not None and node.text:
                        first = node.text.strip()[:80]
                        break
            return feed["id"], len(items), first, ""
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {str(exc)[:100]}"
            if attempt == 0:
                time.sleep(1.5)
    return feed["id"], 0, "", last_err


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    with open(os.path.join(HERE, "config", "feeds.json"), encoding="utf-8") as f:
        feeds = json.load(f)["feeds"]
    ok, bad = [], []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(check, f): f for f in feeds}
        for fut in as_completed(futures):
            fid, n, first, err = fut.result()
            if n:
                ok.append(fid)
                print(f"OK   {fid:24} {n:3}  {first}")
            else:
                bad.append(fid)
                print(f"FAIL {fid:24}   -  {err}")
            sys.stdout.flush()
    print(f"\n{len(ok)} ok, {len(bad)} failed")
    if bad:
        print("failed:", ", ".join(sorted(bad)))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
