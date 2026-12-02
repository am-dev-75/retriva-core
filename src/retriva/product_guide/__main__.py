# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""``python -m retriva.product_guide`` — the operator command (Spec 051 §9).

Run inside the Core container.  Prints counts, actions and digests only,
never page or customer content.

    validate --edition DIR --version TAG --features FILE
    plan     --edition DIR --version TAG --features FILE (--collection C ... | --all-known)
    apply    --operator NAME [--tenant T] <plan arguments>
    status   (--collection C ... | --all-known) [--edition ... to compare]
    remove   --operator NAME (--collection C ... | --all-known)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from retriva.product_guide import provision
from retriva.product_guide.edition import (Edition, EditionError,
                                           build_edition, parse_features)


def _edition(args) -> Edition:
    features = parse_features(Path(args.features).read_text(encoding="utf-8"))
    return build_edition(Path(args.edition), features, args.version)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m retriva.product_guide")
    sub = parser.add_subparsers(dest="command", required=True)

    def edition_args(p, required=True):
        p.add_argument("--edition", required=required,
                       help="retriva-user-guide checkout (the release tag)")
        p.add_argument("--version", required=required,
                       help="the release tag, for example 1.10.0")
        p.add_argument("--features", required=required,
                       help="KEY=VALUE feature settings of the deployment")

    def target_args(p):
        p.add_argument("--collection", action="append", default=[])
        p.add_argument("--all-known", action="store_true")

    edition_args(sub.add_parser("validate"))
    p = sub.add_parser("plan"); edition_args(p); target_args(p)
    p = sub.add_parser("apply"); edition_args(p); target_args(p)
    p.add_argument("--operator", required=True)
    p.add_argument("--tenant", default=None)
    p = sub.add_parser("status"); edition_args(p, required=False)
    target_args(p)
    p = sub.add_parser("remove"); target_args(p)
    p.add_argument("--operator", required=True)
    return parser


def _print(obj) -> None:
    print(json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False))


def _report(report) -> None:
    _print({"run_id": report.run_id, "ok": report.ok,
            "collections": [r.__dict__ for r in report.results]})


def main(argv: Optional[List[str]] = None, *, ports=None) -> int:
    args = _parser().parse_args(argv)
    try:
        edition = None
        if getattr(args, "edition", None):
            edition = _edition(args)
    except EditionError as exc:
        _print({"valid": False, "errors": exc.errors})
        return 2
    if args.command == "validate":
        _print({"valid": True, "guide_version": edition.guide_version,
                "edition_digest": edition.digest,
                "pages": len(edition.pages),
                "stubs": sum(1 for p in edition.pages if p.stub)})
        return 0
    if ports is None:
        from retriva.product_guide.adapters import real_ports
        ports = real_ports()
    try:
        if args.command == "plan":
            report = provision.plan(ports, edition, args.collection,
                                    all_known=args.all_known)
            _report(report)
            return 0
        if args.command == "apply":
            tenant = args.tenant
            if tenant is None:
                from retriva.product_guide.adapters import default_tenant
                tenant = default_tenant()
            if not tenant:
                _print({"error": "--tenant is required: Core resolves "
                                 "tenants from the gateway header"})
                return 2
            report = provision.apply(ports, edition, args.collection,
                                     operator=args.operator,
                                     tenant_id=tenant,
                                     all_known=args.all_known)
            _report(report)
            return 0 if report.ok else 1
        if args.command == "status":
            _print(provision.status(ports, args.collection,
                                    all_known=args.all_known,
                                    edition=edition))
            return 0
        if args.command == "remove":
            report = provision.remove(ports, args.collection,
                                      operator=args.operator,
                                      all_known=args.all_known)
            _report(report)
            return 0 if report.ok else 1
    except ValueError as exc:
        _print({"error": str(exc)})
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
