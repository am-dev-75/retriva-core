# SPDX-License-Identifier: Apache-2.0
"""``python -m retriva.change_sets expire`` — close OPEN change sets past
their expiry (Spec 052 §6, OP-4).

Expiry is also enforced whenever a change set is read; this command lets
the operator close stale sets on a schedule (for example hourly).  It
prints a count only, never content.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional


def main(argv: Optional[List[str]] = None, *, store=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m retriva.change_sets")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("expire", help="expire OPEN change sets past their "
                                  "deadline (all tenants)")
    args = parser.parse_args(argv)
    if args.command == "expire":
        from datetime import datetime, timezone
        if store is None:
            from retriva.change_sets.postgres import PostgresChangeSetStore
            from retriva.infrastructure.postgres.config import (
                get_platform_settings)
            store = PostgresChangeSetStore(get_platform_settings())
        count = store.expire_due(datetime.now(timezone.utc))
        print(json.dumps({"expired": count}))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
