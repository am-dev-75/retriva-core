# SPDX-License-Identifier: Apache-2.0
"""``python -m retriva.chat_history verify`` (Spec 042 Phase 1.5)."""

from __future__ import annotations

import json
import sys


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["verify"]:
        print("usage: python -m retriva.chat_history verify",
              file=sys.stderr)
        return 2
    from retriva.chat_history.verify import verify_chat_store
    from retriva.infrastructure.postgres.config import get_platform_settings
    result = verify_chat_store(get_platform_settings())
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
