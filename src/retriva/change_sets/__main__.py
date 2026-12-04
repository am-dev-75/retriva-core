# SPDX-License-Identifier: Apache-2.0
"""``python -m retriva.change_sets expire [--every SECONDS]`` — close OPEN
change sets past their expiry (Spec 052 §6, OP-4).

Expiry is also enforced whenever a change set is read; this command lets
the operator close stale sets on a schedule.  Without ``--every`` it runs
once; with it, it runs at that interval until stopped (the deployment's
long-running expiry service).  It prints a count only, never content; a
failed run prints the error class and the schedule continues.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Callable, List, Optional

MIN_INTERVAL_SECONDS = 60


def _run_once(store) -> dict:
    from datetime import datetime, timezone
    try:
        return {"expired": store.expire_due(datetime.now(timezone.utc))}
    except Exception as exc:  # noqa: BLE001 — reported, schedule continues
        return {"expired": None, "error": type(exc).__name__}


def main(argv: Optional[List[str]] = None, *, store=None,
         sleep: Callable[[float], None] = time.sleep,
         max_runs: Optional[int] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m retriva.change_sets")
    sub = parser.add_subparsers(dest="command", required=True)
    expire = sub.add_parser("expire", help="expire OPEN change sets past "
                                           "their deadline (all tenants)")
    expire.add_argument("--every", type=int, default=None, metavar="SECONDS",
                        help=f"repeat at this interval (at least "
                             f"{MIN_INTERVAL_SECONDS} s) until stopped")
    args = parser.parse_args(argv)
    if args.command != "expire":
        return 2
    if args.every is not None and args.every < MIN_INTERVAL_SECONDS:
        parser.error(f"--every must be at least {MIN_INTERVAL_SECONDS}")
    if store is None:
        from retriva.change_sets.postgres import PostgresChangeSetStore
        from retriva.infrastructure.postgres.config import (
            get_platform_settings)
        store = PostgresChangeSetStore(get_platform_settings())
    runs = 0
    while True:
        outcome = _run_once(store)
        print(json.dumps(outcome), flush=True)
        runs += 1
        if args.every is None:
            return 0 if "error" not in outcome else 1
        if max_runs is not None and runs >= max_runs:
            return 0
        sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
