# -*- coding: utf-8 -*-
"""Run one due-source sync and exit. Suitable for cron / Task Scheduler."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import config, db, ingest  # noqa: E402


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    ingest.bootstrap_sources()
    result = ingest.sync_due(force=False)
    print(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
