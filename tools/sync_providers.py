#!/usr/bin/env python3
"""Copy assets/providers.json into the editor page; --check only reports a difference."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "skills" / "alethe" / "assets"
CATALOG = ASSETS / "providers.json"
PAGE = ASSETS / "editor.html"
BLOCK = re.compile(r'(<script type="application/json" id="provider-catalog">)(.*?)(</script>)', re.S)


def synced(page: str, catalog: str) -> str:
    if len(BLOCK.findall(page)) != 1:
        raise ValueError(f"{PAGE} must have exactly one provider-catalog block")
    if "</script" in catalog.lower():
        raise ValueError(f"{CATALOG} cannot contain </script: it would end the page block")
    return BLOCK.sub(lambda match: match.group(1) + "\n" + catalog + match.group(3), page)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 when the page differs from the catalog")
    args = parser.parse_args()
    page = PAGE.read_bytes().decode("utf-8")
    try:
        updated = synced(page, CATALOG.read_bytes().decode("utf-8"))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    if updated == page:
        print("editor page matches providers.json")
        return 0
    if args.check:
        print("editor page differs from providers.json; run python3 tools/sync_providers.py", file=sys.stderr)
        return 1
    PAGE.write_bytes(updated.encode("utf-8"))
    print(f"updated {PAGE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
