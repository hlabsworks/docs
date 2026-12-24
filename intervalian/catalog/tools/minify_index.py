#!/usr/bin/env python3
"""Rewrite index.json without indentation or line breaks, for publishing.

This repository keeps index.json pretty-printed so its diffs stay reviewable;
GitHub Pages serves the minified form, which is ~23% smaller. The deploy job
runs this on its own checkout (.github/workflows/pages.yml) — never on the
repository itself.

The app's size limit applies to the bytes it fetches, so lint_catalog.py
measures `minified()` from here instead of the file on disk: one
implementation, not two that can silently drift apart.

Usage (stdlib only, Python 3.9+):
  python3 intervalian/catalog/tools/minify_index.py [intervalian/catalog/v1]

Exit 0 = rewritten.
"""
import json
import sys
from pathlib import Path

DEFAULT_ROOT = "intervalian/catalog/v1"


def minified(data) -> bytes:
    """index.json's published bytes: no indentation, no line breaks, and the
    text kept as UTF-8 — escaping it to \\uXXXX would make every Japanese
    character 6 bytes instead of 3 and undo the saving."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def main(argv) -> int:
    path = Path(argv[1] if len(argv) > 1 else DEFAULT_ROOT) / "index.json"
    before = path.read_bytes()
    after = minified(json.loads(before.decode("utf-8")))
    path.write_bytes(after)
    print(f"minify_index: {path} {len(before)} -> {len(after)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
