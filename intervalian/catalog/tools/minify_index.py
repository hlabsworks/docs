#!/usr/bin/env python3
"""Rewrite a catalog's index.json in place without indentation or line breaks.

The deploy job (.github/workflows/pages.yml) runs this on its own checkout
right before publishing. The repository's index.json stays pretty-printed so
its diffs can be reviewed, which is why the directory has no default: a bare
run must not rewrite the tracked file.

lint_catalog.py applies the app's size limit to `minified()`, so the lint and
the deploy job agree on the published size.

Usage (stdlib only, Python 3.9+):
  python3 intervalian/catalog/tools/minify_index.py path/to/v1
"""
import argparse
import json
import sys
from pathlib import Path


def minified(data) -> bytes:
    """`ensure_ascii=False` keeps the text as UTF-8: a \\uXXXX escape takes 6
    bytes where a Japanese character takes 3.

    Raises ValueError for data that cannot be written as strict JSON in UTF-8
    (a lone surrogate, a number that overflowed to infinity).
    """
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return text.encode("utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Rewrite index.json without indentation or line breaks.")
    parser.add_argument("root", type=Path, help="catalog directory holding index.json; the file is overwritten")
    path = parser.parse_args(argv).root / "index.json"
    before = path.read_bytes()
    after = minified(json.loads(before.decode("utf-8")))
    path.write_bytes(after)
    print(f"{path}: {len(before)} -> {len(after)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
