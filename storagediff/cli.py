"""Command line entry point for storagediff."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from .diff import Change, compare, summary
from .layout import Layout, LayoutError, load

EXIT_SAME = 0
EXIT_CHANGED = 1
EXIT_USAGE = 2


def render(old: Layout, new: Layout, changes: List[Change]) -> str:
    total, breaking = summary(changes)
    out = [f"storagediff {__version__}",
           f"  old: {old.contract} ({len(old.slots)} variables)",
           f"  new: {new.contract} ({len(new.slots)} variables)",
           ""]
    if not changes:
        out.append("IDENTICAL")
        out.append("  every variable is at the same slot, offset and type")
        return "\n".join(out)
    out.append("CHANGES")
    for change in changes:
        out.append("  " + change.describe())
    out.append("")
    out.append("SUMMARY")
    out.append(f"  {total} change(s), {breaking} breaking")
    if breaking:
        out.append("  an upgrade applied on top of these layouts can corrupt storage")
    return "\n".join(out)


def as_json(old: Layout, new: Layout, changes: List[Change]) -> dict:
    total, breaking = summary(changes)
    return {
        "tool": "storagediff",
        "version": __version__,
        "old": {"contract": old.contract, "variables": len(old.slots)},
        "new": {"contract": new.contract, "variables": len(new.slots)},
        "changes": [
            {"kind": c.kind, "label": c.label, "detail": c.detail, "breaking": c.breaking}
            for c in changes
        ],
        "total": total,
        "breaking": breaking,
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="storagediff",
        description="Compare the storage layout of two compiled contracts.",
        epilog="Examples:\n"
               "  storagediff old.json new.json\n"
               "  storagediff old.json new.json --contract Vault\n"
               "  storagediff old.json new.json --json\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("old", metavar="OLD_JSON", help="artifact with a storageLayout (old build)")
    p.add_argument("new", metavar="NEW_JSON", help="artifact with a storageLayout (new build)")
    p.add_argument("--contract", metavar="NAME",
                   help="contract name, when the file holds more than one")
    p.add_argument("--json", action="store_true", help="machine readable output")
    args = p.parse_args(argv)

    try:
        old = load(args.old, args.contract)
        new = load(args.new, args.contract)
    except LayoutError as exc:
        print(f"storagediff: {exc}", file=sys.stderr)
        return EXIT_USAGE

    changes = compare(old, new)
    if args.json:
        print(json.dumps(as_json(old, new, changes), indent=2))
    else:
        print(render(old, new, changes))
    return EXIT_CHANGED if changes else EXIT_SAME


if __name__ == "__main__":
    raise SystemExit(main())
