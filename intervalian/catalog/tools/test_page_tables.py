"""Tests that the tables on the static pages cannot break a phone screen.

Every *.html in the repository that holds a <table> needs, inside a <style>
block, an @media (max-width: ...) rule still in force at 600px that gives both
th and td "overflow-wrap: anywhere" and a non-zero "min-width". Without the
first, a long word widens the page; without the second, its column can shrink
until the text reads one letter per line.

Run: python3 -m unittest discover -s intervalian/catalog/tools -p 'test_*.py' -v
"""
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
REPO_ROOT = Path(__file__).resolve().parents[3]
# A lower bound, so that a broken search cannot pass by checking nothing.
MIN_PAGES = 20
REQUIRED = ("overflow-wrap: anywhere", "min-width")
FIX = "copy the two @media blocks just before </style> in intervalian/privacy.html into this page's <style>"

STYLE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S)
COMMENT = re.compile(r"/\*.*?\*/", re.S)
MEDIA = re.compile(r"@media([^{]*)\{((?:[^{}]*\{[^{}]*\})*)\s*\}")
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
# Values of min-width that set no minimum, so the column can still shrink.
NO_MINIMUM = re.compile(r"(?:0*\.?0+(?:[a-z%]+)?|auto|initial|unset)(?:\s*!important)?")


def missing_rules(page: str) -> list:
    """What th and td lack on narrow screens; empty when the page is covered."""
    found = {"th": set(), "td": set()}
    for css in STYLE.findall(page):
        for condition, body in MEDIA.findall(COMMENT.sub("", css)):
            width = re.fullmatch(r"(?:screenand)?\(max-width:(\d+)px\)", "".join(condition.split()))
            if not width or int(width[1]) < 600:
                continue
            for selectors, block in RULE.findall(body):
                declarations = {
                    name.strip(): value.strip()
                    for name, _, value in (line.partition(":") for line in block.split(";"))
                }
                for cell in found.keys() & {s.strip() for s in selectors.split(",")}:
                    if declarations.get("overflow-wrap") == "anywhere":
                        found[cell].add("overflow-wrap: anywhere")
                    if not NO_MINIMUM.fullmatch(declarations.get("min-width", "0")):
                        found[cell].add("min-width")
    return [f"{cell} {rule}" for cell in found for rule in REQUIRED if rule not in found[cell]]


class PageTablesTest(unittest.TestCase):
    def test_every_page_with_a_table_has_the_narrow_screen_rules(self):
        pages = {}
        for path in sorted(REPO_ROOT.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            if "<table" in text:
                pages[path.relative_to(REPO_ROOT).as_posix()] = text
        self.assertGreaterEqual(len(pages), MIN_PAGES, "too few pages with a table were found")
        for name, text in pages.items():
            with self.subTest(page=name):
                self.assertEqual(missing_rules(text), [], f"to fix {name}, {FIX}")

    def test_checker_rejects_rules_that_do_not_protect_a_phone(self):
        rule = "th,td{min-width:5em;overflow-wrap:anywhere}"
        good = "<style>\n  @media ( max-width : 800px ) {\n    th , td { min-width : 5em ; overflow-wrap : anywhere }\n  }\n</style>"
        self.assertEqual(missing_rules(good), [])
        self.assertEqual(missing_rules(f"<style>@media(max-width:600px){{{rule}}}</style>"), [])
        compact = f"<style>@media(max-width:800px){{{rule}}}</style>"
        # A page may add its own rule on top, as offlink/manual/my.html does.
        extra = "@media(min-width:340px) and (max-width:800px){th,td{overflow-wrap:break-word}}</style>"
        self.assertEqual(missing_rules(compact.replace("</style>", extra)), [])
        for why, page in {
            "no media query": f"<style>{rule}</style>",
            "breakpoint too narrow": compact.replace("800px", "599px"),
            "only td": compact.replace("th,td", "td"),
            "no min-width": compact.replace("min-width:5em;", ""),
            "min-width of zero": compact.replace("min-width:5em", "min-width:0"),
            "min-width auto": compact.replace("min-width:5em", "min-width:auto"),
            "break-word does not shrink the column": compact.replace("anywhere", "break-word"),
            "commented out": f"<style>/*@media(max-width:800px){{{rule}}}*/</style>",
        }.items():
            with self.subTest(why=why):
                self.assertNotEqual(missing_rules(page), [])


if __name__ == "__main__":
    unittest.main()
