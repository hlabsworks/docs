"""Tests for lint_catalog.py.

Every error rule has a red case: copy the REAL catalog to a temp dir, apply
one targeted corruption, assert the CLI exits 1 with the expected message,
then undo it and assert the CLI is clean again. The repository is never
modified.

Run: python3 -m unittest discover -s intervalian/catalog/tools -p 'test_*.py' -v
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import lint_catalog  # noqa: E402
import minify_index  # noqa: E402

LINT = TOOLS_DIR / "lint_catalog.py"
REAL_ROOT = TOOLS_DIR.parent / "v1"

# Fixtures taken from the real catalog.
ROUTINE = "tue-fullbody-hiit"  # routine; its 4 menus are also standalone entries
STANDALONE = "tue-fullbody-hiit-warmup"  # menu, 11 segments, inline copy in ROUTINE
SINGLE = "sat-pm-recovery"  # menu, one work segment, no routine embeds it
INTERVAL_ROUTINE = "bike-training-30min"  # routine whose menus use sets > 1
INTERVAL_MENU = "bike-training-30min-main1"  # sets 8
TRANSLATION = "bike-training-30min-en"  # translationOf bike-training-30min


def dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class LintCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "v1"
        shutil.copytree(REAL_ROOT, self.root)
        self.pristine = self.tmp / "pristine"
        shutil.copytree(REAL_ROOT, self.pristine)

    # -- helpers -----------------------------------------------------------

    def run_lint(self, *args, cwd=None):
        proc = subprocess.run(
            [sys.executable, "-B", str(LINT), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd,
        )
        self.assertEqual(proc.stderr, "", "lint wrote to stderr (crash?)")
        return proc.returncode, proc.stdout

    def lint(self):
        return self.run_lint("--root", str(self.root))

    def index(self):
        return json.loads((self.root / "index.json").read_text(encoding="utf-8"))

    def save_index(self, data):
        dump(self.root / "index.json", data)

    def index_entry(self, entry_id):
        return next(e for e in self.index()["entries"] if e["id"] == entry_id)

    def edit_index(self, fn):
        data = self.index()
        fn(data)
        self.save_index(data)

    def edit_index_entry(self, entry_id, fn):
        def apply(data):
            fn(next(e for e in data["entries"] if e["id"] == entry_id))

        self.edit_index(apply)

    def entry_path(self, entry_id):
        return self.root / self.index_entry(entry_id)["entryPath"]

    def edit_entry(self, entry_id, fn):
        path = self.entry_path(entry_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        fn(data)
        dump(path, data)

    def restore(self):
        shutil.rmtree(self.root)
        shutil.copytree(self.pristine, self.root)

    def error_lines(self, out):
        return [line for line in out.splitlines() if line.startswith("ERROR ")]

    def assertRed(self, out, rc, rule, contains=""):
        self.assertEqual(rc, 1, out)
        matches = [line for line in self.error_lines(out) if f"[{rule}]" in line and contains in line]
        self.assertTrue(matches, f"no ERROR [{rule}] containing {contains!r} in:\n{out}")

    def red_green(self, mutate, rule, contains=""):
        """mutate -> lint must fail with [rule]; restoring -> lint is clean."""
        mutate()
        rc, out = self.lint()
        self.assertRed(out, rc, rule, contains)
        self.restore()
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)


class RealCatalogTest(LintCase):
    def test_real_catalog_has_no_errors(self):
        rc, out = self.run_lint("--root", str(REAL_ROOT))
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.assertRegex(out, r"lint_catalog: \d+ index entries checked, 0 error\(s\)")

    def test_default_root_does_not_depend_on_cwd(self):
        rc, out = self.run_lint(cwd=str(self.tmp))
        self.assertEqual(rc, 0, out)

    def test_every_entry_file_is_referenced(self):
        _, out = self.run_lint("--root", str(REAL_ROOT))
        self.assertNotIn("orphan-entry", out)

    def test_every_entry_has_an_exercise_type(self):
        _, out = self.run_lint("--root", str(REAL_ROOT))
        self.assertNotIn("exercise-type-undecided", out)


class IndexFileTest(LintCase):
    def test_missing_index(self):
        self.red_green(lambda: (self.root / "index.json").unlink(), "index-missing")

    def test_index_not_json(self):
        def mutate():
            text = (self.root / "index.json").read_text(encoding="utf-8")
            (self.root / "index.json").write_text(text[: len(text) // 2], encoding="utf-8")

        self.red_green(mutate, "json", "index.json")

    def test_index_not_utf8(self):
        self.red_green(lambda: (self.root / "index.json").write_bytes(b'{"a": "\xff\xfe"}'), "utf8")

    def test_index_with_bom_is_rejected(self):
        raw = (self.root / "index.json").read_bytes()
        self.red_green(lambda: (self.root / "index.json").write_bytes(b"\xef\xbb\xbf" + raw), "json")

    def test_index_duplicate_key(self):
        raw = (self.root / "index.json").read_text(encoding="utf-8")
        self.red_green(
            lambda: (self.root / "index.json").write_text(raw.replace('"catalogVersion"', '"catalogVersion": 1, "catalogVersion"', 1), encoding="utf-8"),
            "json",
            "duplicate",
        )

    def test_index_nan_constant(self):
        raw = (self.root / "index.json").read_text(encoding="utf-8")
        self.red_green(
            lambda: (self.root / "index.json").write_text(raw.replace('"catalogVersion": 1', '"catalogVersion": NaN', 1), encoding="utf-8"),
            "json",
            "NaN",
        )

    def test_index_that_cannot_be_published_is_reported(self):
        # Valid JSON as stored, but minify_index.py cannot write it back out.
        raw = (self.root / "index.json").read_text(encoding="utf-8")
        for value in ('"\\ud83d"', "1e999"):
            with self.subTest(value=value):
                self.red_green(
                    lambda: (self.root / "index.json").write_text(
                        raw.replace('"catalogVersion"', f'"note": {value}, "catalogVersion"', 1), encoding="utf-8"
                    ),
                    "json",
                    "cannot be published",
                )

    def test_index_top_level_not_object(self):
        self.red_green(lambda: self.save_index([]), "index-field", "top-level")

    def test_catalog_version_must_be_1(self):
        self.red_green(lambda: self.edit_index(lambda d: d.update(catalogVersion=2)), "catalog-version")

    def test_catalog_version_must_be_int(self):
        self.red_green(lambda: self.edit_index(lambda d: d.update(catalogVersion="1")), "index-field", "catalogVersion")

    def test_catalog_version_bool_is_not_int(self):
        self.red_green(lambda: self.edit_index(lambda d: d.update(catalogVersion=True)), "index-field", "catalogVersion")

    def test_updated_at_must_parse(self):
        self.red_green(lambda: self.edit_index(lambda d: d.update(updatedAt="yesterday")), "index-field", "updatedAt")

    def test_updated_at_missing(self):
        self.red_green(lambda: self.edit_index(lambda d: d.pop("updatedAt")), "index-field", "updatedAt")

    def test_entries_must_be_array(self):
        self.red_green(lambda: self.edit_index(lambda d: d.update(entries={})), "index-field", "entries")

    def test_entry_element_must_be_object(self):
        self.red_green(lambda: self.edit_index(lambda d: d["entries"].append("oops")), "index-field", "not an object")


class IndexEntryFieldTest(LintCase):
    def red_entry(self, entry_id, fn, rule, contains=""):
        self.red_green(lambda: self.edit_index_entry(entry_id, fn), rule, contains)

    def test_level_is_optional(self):
        self.assertNotIn("level", self.index_entry(SINGLE))
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    def test_valid_category_and_level_pass(self):
        self.edit_index_entry(SINGLE, lambda e: e.update(category="life", level="advanced"))
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    SOURCE = "bike-training-30min"

    def tag_pair(self, source_values, translation_values):
        self.edit_index_entry(self.SOURCE, lambda e: e.update(**source_values))
        self.edit_index_entry(TRANSLATION, lambda e: e.update(**translation_values))

    def test_translation_with_same_category_and_level_passes(self):
        self.tag_pair(dict(category="cardio", level="beginner"), dict(category="cardio", level="beginner"))
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    def test_translation_category_must_match_source(self):
        self.red_green(
            lambda: self.tag_pair(dict(category="cardio", level="beginner"), dict(category="hiit", level="beginner")),
            "translation-metadata",
            "category",
        )

    def test_translation_level_must_match_source(self):
        self.red_green(
            lambda: self.tag_pair(dict(category="cardio", level="beginner"), dict(category="cardio", level="advanced")),
            "translation-metadata",
            "level",
        )

    def test_translation_missing_level_when_source_has_it(self):
        self.red_green(
            lambda: self.tag_pair(dict(level="beginner"), {}),
            "translation-metadata",
            "level",
        )

    def test_category_is_required(self):
        self.red_entry(SINGLE, lambda e: e.pop("category", None), "index-category", "missing")

    def test_unknown_category(self):
        self.red_entry(SINGLE, lambda e: e.update(category="yoga"), "index-category", "yoga")

    def test_category_must_be_string(self):
        self.red_entry(SINGLE, lambda e: e.update(category=["hiit"]), "index-category", "category")

    def test_unknown_level(self):
        self.red_entry(SINGLE, lambda e: e.update(level="expert"), "index-level", "expert")

    def test_level_null_is_rejected(self):
        self.red_entry(SINGLE, lambda e: e.update(level=None), "index-level", "level")

    def test_missing_required_fields(self):
        for key in ("id", "type", "author", "entryPath", "publishedAt", "tags", "title", "description", "minSchemaVersion", "estimatedSeconds"):
            with self.subTest(key=key):
                self.red_entry(STANDALONE, lambda e, key=key: e.pop(key), "index-field", key)

    def test_empty_string_required_field(self):
        self.red_entry(STANDALONE, lambda e: e.update(author=""), "index-field", "author")

    def test_unknown_type(self):
        self.red_entry(STANDALONE, lambda e: e.update(type="playlist"), "index-field", "type")

    def test_min_schema_version_not_int(self):
        self.red_entry(STANDALONE, lambda e: e.update(minSchemaVersion="6"), "index-field", "minSchemaVersion")

    def test_estimated_seconds_not_int(self):
        self.red_entry(STANDALONE, lambda e: e.update(estimatedSeconds=390.0), "index-field", "estimatedSeconds")

    def test_published_at_unparseable(self):
        self.red_entry(STANDALONE, lambda e: e.update(publishedAt="2026/07/20"), "index-field", "publishedAt")

    def test_published_at_full_width_digits(self):
        self.red_entry(STANDALONE, lambda e: e.update(publishedAt="２０２６-07-20"), "index-field", "publishedAt")

    def test_published_at_trailing_newline(self):
        self.red_entry(STANDALONE, lambda e: e.update(publishedAt="2026-07-20\n"), "index-field", "publishedAt")

    def test_min_schema_version_beyond_64_bit(self):
        for value in (2**63, 10**20):
            with self.subTest(value=value):
                self.red_entry(STANDALONE, lambda e, value=value: e.update(minSchemaVersion=value), "index-field", "minSchemaVersion")

    def test_min_schema_version_float_exponent(self):
        raw = (self.root / "index.json").read_text(encoding="utf-8")
        self.assertIn('"minSchemaVersion": 6', raw)
        self.red_green(
            lambda: (self.root / "index.json").write_text(raw.replace('"minSchemaVersion": 6', '"minSchemaVersion": 1e20', 1), encoding="utf-8"),
            "index-field",
            "minSchemaVersion",
        )

    def test_tags_must_be_strings(self):
        self.red_entry(STANDALONE, lambda e: e.update(tags=["hiit", 3]), "index-field", "tags")

    def test_title_needs_en(self):
        self.red_entry(STANDALONE, lambda e: e["title"].pop("en"), "index-field", "en")

    def test_title_values_must_be_strings(self):
        self.red_entry(STANDALONE, lambda e: e["title"].update(ja=5), "index-field", "title")

    def test_empty_en_title(self):
        self.red_entry(STANDALONE, lambda e: e["title"].update(en=" "), "locale-text", "title.en")

    def test_ja_entry_needs_ja_description(self):
        self.red_entry(STANDALONE, lambda e: e["description"].pop("ja"), "locale-text", "description.ja")

    def test_ja_entry_needs_non_empty_ja_title(self):
        self.red_entry(STANDALONE, lambda e: e["title"].update(ja=""), "locale-text", "title.ja")

    def test_english_entry_does_not_need_ja(self):
        # Every entry now ships an 18-locale title, so drop ja from the English
        # entry's title and from both twins' `languages` to check the rule itself.
        def drop_ja(e):
            e["title"].pop("ja", None)
            e["languages"].remove("ja")

        self.edit_index_entry(TRANSLATION, drop_ja)
        self.edit_index_entry(TRANSLATION.removesuffix("-en"), lambda e: e["languages"].remove("ja"))
        self.assertNotIn("ja", self.index_entry(TRANSLATION)["title"])
        rc, out = self.lint()
        self.assertEqual(rc, 0, out)

    def test_menu_count_must_be_int(self):
        self.red_entry(ROUTINE, lambda e: e.update(menuCount="4"), "index-field", "menuCount")

    def test_menu_entry_ids_must_be_strings(self):
        self.red_entry(ROUTINE, lambda e: e.update(menuEntryIds=[1]), "index-field", "menuEntryIds")

    def test_empty_language(self):
        self.red_entry(STANDALONE, lambda e: e.update(language=""), "index-field", "language")


class IndexCrossReferenceTest(LintCase):
    def test_duplicate_id(self):
        def mutate():
            self.edit_index(lambda d: d["entries"].append(dict(d["entries"][0], entryPath=d["entries"][1]["entryPath"])))

        self.red_green(mutate, "duplicate-id")

    def test_entry_file_deleted(self):
        self.red_green(lambda: self.entry_path(STANDALONE).unlink(), "entry-path", "does not exist")

    def test_entry_path_parent_segments(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="entries/../index.json")),
            "entry-path",
            '".."',
        )

    def test_entry_path_absolute_url(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="https://example.com/x.json")),
            "entry-path",
            "relative",
        )

    def test_entry_path_protocol_relative(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="//example.com/x.json")),
            "entry-path",
            "relative",
        )

    def test_entry_path_whitespace(self):
        self.red_green(lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="  ")), "entry-path", "empty")

    def test_entry_path_percent_encoded_dots(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="entries/%2e%2e/index.json")),
            "entry-path",
            "may only contain",
        )

    def test_entry_path_leading_slash(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="/entries/x.json")),
            "entry-path",
            "must not start",
        )

    def test_entry_path_outside_entries_dir(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="index.json")),
            "entry-path",
            "inside entries/",
        )

    def test_entry_path_wrong_letter_case(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(entryPath="entries/Tue-Fullbody-Hiit-Warmup.json")),
            "entry-path",
            "letter case",
        )

    def test_entry_path_shared_by_two_entries(self):
        def mutate():
            self.edit_index_entry(SINGLE, lambda e: e.update(entryPath=self.index_entry(STANDALONE)["entryPath"]))

        self.red_green(mutate, "entry-path", "share entryPath")

    def test_entry_path_symlink_escaping_entries(self):
        outside = self.tmp / "outside.json"
        outside.write_text("{}", encoding="utf-8")

        def mutate():
            path = self.entry_path(SINGLE)
            path.unlink()
            path.symlink_to(outside)

        self.red_green(mutate, "entry-path", "outside entries/")

    def test_menu_entry_ids_unknown_id(self):
        self.red_green(
            lambda: self.edit_index_entry(ROUTINE, lambda e: e["menuEntryIds"].__setitem__(0, "no-such-entry")),
            "menu-entry-ids",
            "no-such-entry",
        )

    def test_routine_may_only_reference_menus(self):
        self.red_green(
            lambda: self.edit_index_entry(ROUTINE, lambda e: e["menuEntryIds"].__setitem__(0, INTERVAL_ROUTINE)),
            "routine-refs-menus",
        )

    def test_routine_without_menu_entry_ids(self):
        def mutate():
            self.edit_index_entry(ROUTINE, lambda e: e.update(menuEntryIds=[], menuCount=0))

        self.red_green(mutate, "menu-entry-ids", "no menuEntryIds")

    def test_menu_count_must_equal_menu_entry_ids(self):
        self.red_green(lambda: self.edit_index_entry(ROUTINE, lambda e: e.update(menuCount=3)), "menu-count")

    def test_menu_count_missing_on_routine(self):
        self.red_green(lambda: self.edit_index_entry(ROUTINE, lambda e: e.pop("menuCount")), "menu-count")

    def test_routine_estimate_must_equal_sum_of_menus(self):
        self.red_green(
            lambda: self.edit_index_entry(ROUTINE, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] + 60)),
            "estimated-seconds",
            "menu entries total",
        )

    def test_routine_menu_estimate_drift_is_caught(self):
        self.red_green(
            lambda: self.edit_index_entry(STANDALONE, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] + 60)),
            "estimated-seconds",
            ROUTINE,
        )

    def test_index_over_size_limit(self):
        def mutate():
            self.edit_index_entry(STANDALONE, lambda e: e["description"].update(en="x" * (512 * 1024)))

        self.red_green(mutate, "size-limit", "index.json")

    def test_index_over_75_percent_only_warns(self):
        published = len(minify_index.minified(self.index()))
        # Halfway between the WARN threshold (or today's size, once past it) and the limit.
        target = (max(published, int(512 * 1024 * 0.75)) + 512 * 1024) // 2
        self.edit_index_entry(STANDALONE, lambda e: e["description"].update(en="x" * (target - published)))
        rc, out = self.lint()
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"WARN index\.json: \[size-limit\]")

    def test_indentation_does_not_count_towards_the_index_limit(self):
        path = self.root / "index.json"
        path.write_text(json.dumps(self.index(), ensure_ascii=False, indent=64), encoding="utf-8")
        self.assertGreater(path.stat().st_size, 512 * 1024)
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    def test_entry_over_size_limit(self):
        def mutate():
            self.edit_entry(STANDALONE, lambda d: d["menu"].update(description="x" * (256 * 1024)))

        self.red_green(mutate, "size-limit", "entries/")

    def test_entry_over_75_percent_only_warns(self):
        self.edit_entry(STANDALONE, lambda d: d["menu"].update(description="x" * (200 * 1024)))
        rc, out = self.lint()
        self.assertEqual(rc, 1, out)  # the inline copy in the routine no longer matches
        self.assertRegex(out, r"WARN entries/.*: \[size-limit\]")
        self.assertNotRegex(out, r"ERROR entries/[^:]*: \[size-limit\]")


class EntryDocumentTest(LintCase):
    def test_entry_not_json(self):
        self.red_green(lambda: self.entry_path(STANDALONE).write_text("{ nope", encoding="utf-8"), "json", "entries/")

    def test_entry_not_utf8(self):
        self.red_green(lambda: self.entry_path(STANDALONE).write_bytes(b"\xff\xff"), "utf8")

    def test_entry_top_level_not_object(self):
        self.red_green(lambda: self.entry_path(STANDALONE).write_text("[]", encoding="utf-8"), "entry-document")

    def test_schema_version_above_min_schema_version(self):
        self.red_green(
            lambda: self.edit_entry(STANDALONE, lambda d: d.update(schemaVersion=self.index_entry(STANDALONE)["minSchemaVersion"] + 1)),
            "schema-version",
            "unsupportedVersion",
        )

    def test_schema_version_missing(self):
        self.red_green(lambda: self.edit_entry(STANDALONE, lambda d: d.pop("schemaVersion")), "schema-version")

    def test_menu_entry_without_menu_key(self):
        self.red_green(lambda: self.edit_entry(STANDALONE, lambda d: d.pop("menu")), "entry-document", '"menu"')

    def test_routine_entry_without_routine_key(self):
        self.red_green(lambda: self.edit_entry(ROUTINE, lambda d: d.pop("routine")), "entry-document", '"routine"')

    def test_routine_entry_without_menus(self):
        self.red_green(lambda: self.edit_entry(ROUTINE, lambda d: d.pop("menus")), "entry-document", '"menus"')

    def test_routine_item_references_missing_menu(self):
        self.red_green(
            lambda: self.edit_entry(ROUTINE, lambda d: d["routine"]["items"][0].update(menuId="cat-nope")),
            "routine-items",
            "cat-nope",
        )

    def test_routine_item_order_gap(self):
        self.red_green(lambda: self.edit_entry(ROUTINE, lambda d: d["routine"]["items"][3].update(orderIndex=7)), "order-index", "item orderIndex")

    def test_routine_item_duplicate_order(self):
        self.red_green(lambda: self.edit_entry(ROUTINE, lambda d: d["routine"]["items"][3].update(orderIndex=0)), "order-index", "duplicate")

    def test_routine_items_empty(self):
        self.red_green(lambda: self.edit_entry(ROUTINE, lambda d: d["routine"].update(items=[])), "routine-items")

    def test_routine_fields(self):
        self.red_green(lambda: self.edit_entry(ROUTINE, lambda d: d["routine"].update(name="")), "routine-field", "name")

    def test_duplicate_menu_id_inside_routine_document(self):
        def mutate():
            self.edit_entry(ROUTINE, lambda d: d["menus"][1].update(id=d["menus"][0]["id"]))

        self.red_green(mutate, "menu-id", "more than once")

    def test_inline_menu_must_match_standalone(self):
        self.red_green(
            lambda: self.edit_entry(ROUTINE, lambda d: d["menus"][0]["segments"][0].update(name="changed")),
            "inline-menu-mismatch",
            "name differs",
        )

    def test_inline_menu_setting_must_match_standalone(self):
        self.red_green(
            lambda: self.edit_entry(ROUTINE, lambda d: d["menus"][0].update(prepareSeconds=61)),
            "inline-menu-mismatch",
            "prepareSeconds",
        )

    def test_inline_menu_segment_count_must_match_standalone(self):
        def mutate():
            self.edit_entry(STANDALONE, lambda d: d["menu"]["segments"].pop())

        self.red_green(mutate, "inline-menu-mismatch", "segment count")

    def test_inline_menu_name_and_timestamps_may_differ(self):
        self.edit_entry(ROUTINE, lambda d: d["menus"][0].update(name="renamed", createdAt="2020-01-01T00:00:00Z"))
        rc, out = self.lint()
        self.assertEqual(rc, 0, out)

    def test_routine_items_count_must_match_menu_entry_ids(self):
        def mutate():
            self.edit_index_entry(ROUTINE, lambda e: e.update(menuEntryIds=e["menuEntryIds"][:3], menuCount=3))

        self.red_green(mutate, "routine-menu-mismatch")


class MenuAndSegmentTest(LintCase):
    def segment(self, d, position=0):
        return d["menu"]["segments"][position]

    def test_menu_fields(self):
        for key in ("id", "name"):
            with self.subTest(key=key):
                self.red_green(lambda key=key: self.edit_entry(SINGLE, lambda d: d["menu"].update({key: ""})), "menu-field", key)

    def test_menu_sets_must_be_positive(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(sets=0)), "menu-field", "sets")

    def test_menu_numeric_setting_not_negative(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(prepareSeconds=-1)), "menu-field", "prepareSeconds")

    def test_menu_numeric_setting_beyond_64_bit(self):
        self.red_green(
            lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(cooldownCountdownSeconds=2**63)),
            "menu-field",
            "cooldownCountdownSeconds",
        )

    def test_menu_numeric_setting_must_be_int(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(cooldownSeconds="60")), "menu-field", "cooldownSeconds")

    def test_menu_timestamp_must_parse(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(createdAt="2026-13-40")), "menu-field", "createdAt")

    def test_menu_description_must_be_string(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(description=5)), "menu-field", "description")

    def test_menu_without_segments(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(segments=[])), "segments")

    def test_segment_name_required(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).pop("name")), "segment-field", "name")

    def test_segment_order_index_required(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).pop("orderIndex")), "segment-field", "orderIndex")

    def test_segment_not_object(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"]["segments"].append(5)), "segment-field", "not an object")

    def test_segment_id_unique_within_menu(self):
        def mutate():
            self.edit_entry(STANDALONE, lambda d: self.segment(d, 1).update(id=self.segment(d, 0)["id"]))

        self.red_green(mutate, "segment-id", "more than once")

    def test_segment_id_unique_across_catalog(self):
        def mutate():
            other = json.loads(self.entry_path(STANDALONE).read_text(encoding="utf-8"))["menu"]["segments"][0]["id"]
            self.edit_entry(SINGLE, lambda d: self.segment(d).update(id=other))

        self.red_green(mutate, "duplicate-segment-id", "cat-tue-m0-s1-solo")

    def test_menu_id_unique_across_catalog(self):
        def mutate():
            other = json.loads(self.entry_path(STANDALONE).read_text(encoding="utf-8"))["menu"]["id"]
            self.edit_entry(SINGLE, lambda d: d["menu"].update(id=other))

        self.red_green(mutate, "duplicate-menu-id")

    def test_routine_id_unique_across_catalog(self):
        def mutate():
            other = json.loads(self.entry_path(ROUTINE).read_text(encoding="utf-8"))["routine"]["id"]
            self.edit_entry("wed-back", lambda d: d["routine"].update(id=other))

        self.red_green(mutate, "duplicate-routine-id")

    def test_translation_siblings_may_share_ids(self):
        ours = json.loads(self.entry_path(INTERVAL_MENU).read_text(encoding="utf-8"))
        theirs = json.loads(self.entry_path(INTERVAL_MENU + "-en").read_text(encoding="utf-8"))
        self.assertEqual(ours["menu"]["segments"][0]["id"], theirs["menu"]["segments"][0]["id"])
        rc, out = self.lint()
        self.assertEqual(rc, 0, out)

    def test_non_translation_may_not_share_ids_with_a_translation_pair(self):
        def mutate():
            self.edit_index_entry(TRANSLATION, lambda e: e.pop("translationOf"))

        self.red_green(mutate, "duplicate-segment-id")

    def test_order_index_gap(self):
        self.red_green(lambda: self.edit_entry(STANDALONE, lambda d: self.segment(d, 10).update(orderIndex=12)), "order-index", "contiguous")

    def test_order_index_must_start_at_zero(self):
        def mutate():
            def shift(d):
                for s in d["menu"]["segments"]:
                    s["orderIndex"] += 1

            self.edit_entry(STANDALONE, shift)

        self.red_green(mutate, "order-index", "contiguous from 0")

    def test_order_index_duplicate(self):
        self.red_green(lambda: self.edit_entry(STANDALONE, lambda d: self.segment(d, 1).update(orderIndex=0)), "order-index", "duplicate")

    def test_order_index_listing_order_only_warns(self):
        self.edit_entry(STANDALONE, lambda d: d["menu"]["segments"].reverse())
        _, out = self.lint()
        self.assertRegex(out, r"WARN entries/.*: \[order-index\].*orderIndex order")
        self.assertNotRegex(out, r"ERROR entries/[^:]*: \[order-index\]")

    def test_duration_must_be_positive(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(durationSeconds=0)), "duration")

    def test_duration_must_be_int(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(durationSeconds=1680.5)), "segment-field", "durationSeconds")

    def test_duration_negative(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(durationSeconds=-5)), "duration")

    def test_segment_type_unknown(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(type=9)), "segment-type")

    def test_segment_type_cooldown_is_not_a_catalog_type(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(type=3)), "segment-type", "menu-level")

    def test_segment_type_must_be_int(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(type="work")), "segment-type")

    def test_work_segment_needs_illustration_id(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).pop("illustrationId")), "illustration-id", "no illustrationId")

    def test_explicit_null_illustration_id_on_work_is_allowed(self):
        self.edit_entry(SINGLE, lambda d: self.segment(d).update(illustrationId=None))
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.restore()
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    def test_blank_illustration_id_counts_as_missing(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(illustrationId="  ")), "illustration-id", "no illustrationId")

    def test_unknown_illustration_id(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(illustrationId="not-a-pose")), "illustration-id", "not-a-pose")

    def test_illustration_id_too_long(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(illustrationId="x" * 41)), "segment-field", "at most 40")

    def test_rest_segment_must_not_carry_illustration_id(self):
        self.red_green(
            lambda: self.edit_entry(STANDALONE, lambda d: self.segment(d, 1).update(illustrationId="plank-forearm")),
            "illustration-on-rest",
        )

    def test_rest_segment_with_null_illustration_id_is_fine(self):
        self.edit_entry(STANDALONE, lambda d: self.segment(d, 1).update(illustrationId=None))
        _, out = self.lint()
        self.assertNotIn("illustration-on-rest", out)

    def test_estimated_seconds_menu(self):
        self.red_green(
            lambda: self.edit_index_entry(SINGLE, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] - 1)),
            "estimated-seconds",
            "totals 1800",
        )

    def test_estimated_seconds_follows_segment_edit(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: self.segment(d).update(durationSeconds=1700)), "estimated-seconds")

    def test_estimated_seconds_counts_prepare_and_cooldown(self):
        self.red_green(lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(cooldownSeconds=0)), "estimated-seconds")

    def test_estimated_seconds_counts_sets(self):
        self.red_green(lambda: self.edit_entry(INTERVAL_MENU, lambda d: d["menu"].update(sets=7)), "estimated-seconds", INTERVAL_MENU)

    def test_estimated_seconds_counts_rest_between_sets(self):
        def mutate():
            self.edit_entry(INTERVAL_MENU, lambda d: d["menu"].update(restBetweenSetsSeconds=5))

        self.red_green(mutate, "estimated-seconds", INTERVAL_MENU)

    def test_rest_between_sets_applies_between_sets_only(self):
        # 8 sets -> 7 gaps. Correct estimate in the index: the rule for this
        # file passes (other files still disagree because they embed a copy).
        self.edit_entry(INTERVAL_MENU, lambda d: d["menu"].update(restBetweenSetsSeconds=5))
        self.edit_index_entry(INTERVAL_MENU, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] + 7 * 5))
        _, out = self.lint()
        self.assertNotRegex(out, rf"ERROR entries/{INTERVAL_MENU}\.json: \[estimated-seconds\]")

    def test_default_menu_values_follow_the_app(self):
        menu = {"sets": 3, "prepareSeconds": 10, "restBetweenSetsSeconds": 30, "cooldownSeconds": 0}
        menu["segments"] = [{"durationSeconds": 20}]
        self.assertEqual(lint_catalog.menu_total_seconds(menu), 10 + 3 * 20 + 2 * 30 + 0)
        self.assertEqual(lint_catalog.menu_total_seconds(menu, sets=1), 10 + 20)
        self.assertEqual(lint_catalog.menu_total_seconds(menu, sets=0), 0)

    def test_routine_sets_override_is_honoured(self):
        for entry_id in (INTERVAL_ROUTINE, TRANSLATION):  # a twin shares its source's items
            self.edit_entry(entry_id, lambda d: d["routine"]["items"][1].update(setsOverride=4))
        rc, out = self.lint()
        self.assertRed(out, rc, "estimated-seconds", INTERVAL_ROUTINE)
        # 8 sets -> 4 sets removes 4 x (40 + 20) seconds; the app's
        # RoutineDurationCalculator would show exactly that total.
        for entry_id in (INTERVAL_ROUTINE, TRANSLATION):
            self.edit_index_entry(entry_id, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] - 240))
        # the kcal pair of that item halves too (KcalEstimate.scaled: 60-85 x 4/8 = 30-43)
        rc, out = self.lint()
        self.assertRed(out, rc, "kcal-mismatch", INTERVAL_ROUTINE)
        for entry_id in (INTERVAL_ROUTINE, TRANSLATION):
            self.edit_index_entry(
                entry_id,
                lambda e: e.update(estimatedKcalMin=e["estimatedKcalMin"] - 30, estimatedKcalMax=e["estimatedKcalMax"] - 42),
            )
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    def test_routine_sets_override_must_be_positive(self):
        self.red_green(
            lambda: self.edit_entry(INTERVAL_ROUTINE, lambda d: d["routine"]["items"][1].update(setsOverride=0)),
            "routine-items",
            "setsOverride",
        )


class WarningTest(LintCase):
    def warn_only(self, pattern):
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.assertRegex(out, pattern)

    def test_single_set_menu_ending_on_rest_warns(self):
        def mutate(d):
            segment = d["menu"]["segments"][0]
            segment["type"] = 2
            segment.pop("illustrationId")

        self.edit_entry(SINGLE, mutate)
        self.warn_only(r"WARN entries/sat-pm-recovery\.json: \[last-segment\]")

    def test_interval_menu_ending_on_rest_is_accepted(self):
        _, out = self.lint()
        self.assertNotRegex(out, rf"{INTERVAL_MENU}(-en)?\.json: \[last-segment\]")

    def test_japanese_work_description_over_40_characters_warns(self):
        self.edit_entry(STANDALONE, lambda d: d["menu"]["segments"][0].update(description="あ" * 41))
        self.edit_entry(ROUTINE, lambda d: d["menus"][0]["segments"][0].update(description="あ" * 41))
        self.warn_only(r"WARN entries/tue-fullbody-hiit-warmup\.json: \[ja-description-length\].*41 characters")

    def test_forty_characters_is_fine(self):
        self.edit_entry(STANDALONE, lambda d: d["menu"]["segments"][0].update(description="あ" * 40))
        self.edit_entry(ROUTINE, lambda d: d["menus"][0]["segments"][0].update(description="あ" * 40))
        _, out = self.lint()
        self.assertNotRegex(out, r"tue-fullbody-hiit-warmup\.json: \[ja-description-length\]")

    def test_english_entries_are_not_length_checked(self):
        _, out = self.lint()
        self.assertNotRegex(out, r"-en\.json: \[ja-description-length\]")

    def test_title_minutes_mismatch_warns(self):
        self.edit_index_entry(SINGLE, lambda e: e["title"].update(ja="回復ライド（45分）"))
        self.warn_only(r"WARN index\.json: \[title-minutes\].*sat-pm-recovery.*45 min")

    def test_title_minutes_round_half_up(self):
        _, out = self.lint()
        # tidy-up-15 (and its -en twin, whose localised titles repeat the figure) is
        # intentionally named for its 15-minute block, not its 18-minute total.
        unexpected = [l for l in out.splitlines() if "[title-minutes]" in l and "entry tidy-up-15" not in l]
        self.assertEqual(unexpected, [], out)

    def test_unknown_tag_warns(self):
        self.edit_index_entry(SINGLE, lambda e: e["tags"].append("yoga"))
        self.warn_only(r"WARN index\.json: \[tag-vocabulary\].*yoga")

    def test_orphan_entry_file_warns(self):
        (self.root / "entries" / "orphan.json").write_text("{}", encoding="utf-8")
        self.warn_only(r"WARN entries/orphan\.json: \[orphan-entry\]")

    def test_dangling_translation_of_warns(self):
        self.edit_index_entry(TRANSLATION, lambda e: e.update(translationOf="gone"))
        _, out = self.lint()
        self.assertRegex(out, r"WARN index\.json: \[translation-of\]")

    def test_menu_entry_with_routine_fields_warns(self):
        self.edit_index_entry(SINGLE, lambda e: e.update(menuCount=1))
        self.warn_only(r"WARN index\.json: \[menu-entry-ids\]")

    def test_embedded_but_unreferenced_menu_warns(self):
        def mutate(d):
            d["menus"].append(json.loads(json.dumps(d["menus"][0])))
            d["menus"][-1]["id"] = "cat-extra"
            for position, segment in enumerate(d["menus"][-1]["segments"]):
                segment["id"] = f"cat-extra-s{position}"

        self.edit_entry(ROUTINE, mutate)
        _, out = self.lint()
        self.assertRegex(out, r"WARN entries/tue-fullbody-hiit\.json: \[routine-items\].*cat-extra")

    def test_long_japanese_description_is_a_warning_not_an_error(self):
        self.edit_entry(SINGLE, lambda d: d["menu"]["segments"][0].update(description="あ" * 41))
        self.warn_only(r"WARN entries/sat-pm-recovery\.json: \[ja-description-length\]")
        self.edit_entry(SINGLE, lambda d: d["menu"]["segments"][0].update(description="あ" * 40))
        _, out = self.lint()
        self.assertNotRegex(out, r"sat-pm-recovery\.json: \[ja-description-length\]")

    def test_min_schema_version_above_released_app_warns(self):
        newer = lint_catalog.RELEASED_APP_SCHEMA_VERSION + 1
        self.edit_index_entry(SINGLE, lambda e: e.update(minSchemaVersion=newer))
        self.warn_only(r"WARN index\.json: \[min-schema-version\].*sat-pm-recovery")

    def lint_without_errors(self):
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        return out

    def arrow_lines(self, out, entry_id=None):
        prefix = "WARN " if entry_id is None else f"WARN entries/{entry_id}.json: "
        return [l for l in out.splitlines() if l.startswith(prefix) and "[arrow-in-name]" in l]

    def test_arrow_in_a_rest_step_name_warns_until_it_is_removed(self):
        # A step name must match between a menu entry and its copy inside a routine.
        self.edit_entry(STANDALONE, lambda d: d["menu"]["segments"][1].update(name="次→腕回し"))
        self.edit_entry(ROUTINE, lambda d: d["menus"][0]["segments"][1].update(name="次→腕回し"))
        out = self.lint_without_errors()
        for entry_id in (STANDALONE, ROUTINE):
            self.assertEqual(len(self.arrow_lines(out, entry_id)), 1, out)
        self.restore()
        out = self.lint_without_errors()
        self.assertEqual(self.arrow_lines(out, STANDALONE) + self.arrow_lines(out, ROUTINE), [], out)

    def test_arrow_in_one_locale_of_a_step_name_names_that_locale(self):
        for locale, arrow in (("ja", "→"), ("de", "←"), ("zh-Hant", "⇒")):
            with self.subTest(locale=locale, arrow=arrow):
                self.edit_entry(
                    SINGLE, lambda d, k=locale, a=arrow: d["menu"]["segments"][0]["names"].update({k: f"A{a}B"})
                )
                out = self.lint_without_errors()
                lines = self.arrow_lines(out, SINGLE)
                self.assertEqual(len(lines), 1, out)
                self.assertIn(f"arrow in {locale};", lines[0])
                self.restore()

    def test_arrows_are_reported_on_one_line_per_menu_and_per_step(self):
        def mutate(d):
            menu = d["menu"]
            menu["name"] = "朝→夜"
            menu["names"]["de"] = "Morgen → Abend"
            menu["segments"][0]["name"] = "上り→下り"
            menu["segments"][0]["names"]["en"] = "Up → Down"

        self.edit_entry(SINGLE, mutate)
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, SINGLE)
        self.assertEqual(len(lines), 2, out)
        self.assertIn("menu cat-satpm-m1: arrow in name, de;", lines[0])
        self.assertIn("segment cat-satpm-m1-s1: arrow in name, en;", lines[1])

    def test_arrow_in_the_name_of_a_menu_embedded_in_a_routine_warns(self):
        # Only the inline copy changes: a menu's name may differ from its standalone entry.
        self.edit_entry(ROUTINE, lambda d: d["menus"][0].update(name="前半→後半"))
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, ROUTINE)
        self.assertEqual(len(lines), 1, out)
        self.assertIn("menu cat-tue-m0: arrow in name;", lines[0])
        self.assertEqual(self.arrow_lines(out, STANDALONE), [], out)

    def test_arrow_in_the_last_step_of_an_english_twin_warns(self):
        # No other rule compares the names of a menu and its -en twin.
        self.edit_entry("balance-8-en", lambda d: d["menu"]["segments"][-1]["names"].update(ja="A→B"))
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, "balance-8-en")
        self.assertEqual(len(lines), 1, out)
        self.assertIn("arrow in ja;", lines[0])

    def test_arrow_in_a_step_description_warns_until_it_is_removed(self):
        def mutate(menu, seg_type):
            next(s for s in menu["segments"] if s["type"] == seg_type)["description"] = "A→B"

        for seg_type in (lint_catalog.SEGMENT_WORK, lint_catalog.SEGMENT_REST):
            with self.subTest(type=seg_type):
                # A step description must match between a menu entry and its copy inside a routine.
                self.edit_entry(STANDALONE, lambda d, t=seg_type: mutate(d["menu"], t))
                self.edit_entry(ROUTINE, lambda d, t=seg_type: mutate(d["menus"][0], t))
                out = self.lint_without_errors()
                for entry_id in (STANDALONE, ROUTINE):
                    lines = self.arrow_lines(out, entry_id)
                    self.assertEqual(len(lines), 1, out)
                    self.assertIn("arrow in description;", lines[0])
                self.restore()
                out = self.lint_without_errors()
                self.assertEqual(self.arrow_lines(out, STANDALONE) + self.arrow_lines(out, ROUTINE), [], out)

    def test_arrows_in_a_step_name_and_its_description_share_one_line(self):
        self.edit_entry(SINGLE, lambda d: d["menu"]["segments"][0].update(name="上り→下り", description="坂→平地"))
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, SINGLE)
        self.assertEqual(len(lines), 1, out)
        self.assertIn("segment cat-satpm-m1-s1: arrow in name, description;", lines[0])
        # The locales of the name are listed before the description.
        self.edit_entry(SINGLE, lambda d: d["menu"]["segments"][0]["names"].update(en="Up → Down"))
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, SINGLE)
        self.assertEqual(len(lines), 1, out)
        self.assertIn("segment cat-satpm-m1-s1: arrow in name, en, description;", lines[0])

    def test_arrow_in_a_step_description_of_an_english_twin_warns(self):
        # No other rule compares the step descriptions of a menu and its -en twin.
        self.edit_entry("balance-8-en", lambda d: d["menu"]["segments"][-1].update(description="A→B"))
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, "balance-8-en")
        self.assertEqual(len(lines), 1, out)
        self.assertIn("arrow in description;", lines[0])

    def test_arrows_outside_spoken_text_do_not_warn(self):
        def mutate_menu(d):
            menu = d["menu"]
            menu["description"] = "A→B"
            menu["descriptions"]["ja"] = "A→B"
            menu["caution"] = {code: "A→B" for code in menu["names"]}

        def mutate_routine(d):
            d["routine"]["name"] = "A→B"
            d["routine"]["names"]["ja"] = "A→B"

        def mutate_index(e):
            e["title"].update(ja="A→B", en="A→B")
            e["description"].update(ja="A→B", en="A→B")

        before = self.arrow_lines(self.lint_without_errors())
        self.edit_entry(SINGLE, mutate_menu)
        self.edit_entry(ROUTINE, mutate_routine)
        self.edit_index_entry(SINGLE, mutate_index)
        self.assertEqual(self.arrow_lines(self.lint_without_errors()), before)
        # A spoken name in the same file does add a line, so the silence above is not vacuous.
        self.edit_entry(SINGLE, lambda d: d["menu"].update(name="A→B"))
        self.assertEqual(len(self.arrow_lines(self.lint_without_errors())), len(before) + 1)

    def test_arrow_check_is_limited_to_the_arrows_block(self):
        def mutate(d):
            segment = d["menu"]["segments"][0]
            segment["name"] = "a \u2190 b"  # first code point of the block
            # de: the last one; fr and es: the neighbours just outside it
            segment["names"].update(de="a \u21ff b", fr="a \u218b b", es="a \u2200 b")

        self.edit_entry(SINGLE, mutate)
        out = self.lint_without_errors()
        lines = self.arrow_lines(out, SINGLE)
        self.assertEqual(len(lines), 1, out)
        self.assertIn("arrow in name, de;", lines[0])


class Batch3RoutineTest(LintCase):
    """Catalog batch 3 (2026-12-18): routines may embed break menus that are not
    catalog entries, and the same inline menu may be referenced by several items."""

    GAP_ROUTINE = "routine-morning-full"  # 3 menu entries + a 30 s break menu referenced twice
    GAP_MENU_ID = "cat-routine-morning-full-gap"
    UNLISTED = "breathing-5"  # a menu entry the routine does not list

    def gap_routine_lines(self, out, rule):
        return [l for l in out.splitlines() if f"[{rule}]" in l and f"{self.GAP_ROUTINE}.json" in l]

    def test_real_batch3_routines_pass_with_inline_only_warning(self):
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.assertTrue(self.gap_routine_lines(out, "inline-only-menu"), out)
        self.assertIn(self.GAP_MENU_ID, "\n".join(self.gap_routine_lines(out, "inline-only-menu")))

    def test_same_inline_menu_referenced_twice_is_one_warning(self):
        _, out = self.lint()
        self.assertEqual(len(self.gap_routine_lines(out, "inline-only-menu")), 1, out)

    def test_inline_only_menu_with_work_segment_is_rejected(self):
        def mutate():
            def make_gap_a_workout(d):
                gap = next(m for m in d["menus"] if m["id"] == self.GAP_MENU_ID)
                gap["segments"][0]["type"] = 1
                gap["segments"][0]["illustrationId"] = None

            self.edit_entry(self.GAP_ROUTINE, make_gap_a_workout)

        self.red_green(mutate, "inline-only-menu", "must consist of rest segments only")

    def test_inline_only_menu_counts_toward_estimate(self):
        self.red_green(
            lambda: self.edit_index_entry(self.GAP_ROUTINE, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] + 60)),
            "estimated-seconds",
            "including 60 s of inline-only menus",
        )

    def test_inline_menu_equal_to_unlisted_entry_is_rejected(self):
        unlisted = json.loads(self.entry_path(self.UNLISTED).read_text(encoding="utf-8"))["menu"]

        def mutate():
            def replace_gap(d):
                gap = next(m for m in d["menus"] if m["id"] == self.GAP_MENU_ID)
                copy = dict(unlisted)
                copy["id"] = gap["id"]
                copy["segments"] = [dict(s, id=f"{gap['id']}-s{i + 1}") for i, s in enumerate(unlisted["segments"])]
                d["menus"][d["menus"].index(gap)] = copy

            self.edit_entry(self.GAP_ROUTINE, replace_gap)
            # keep the index total consistent so only the link rule fires
            self.edit_index_entry(self.GAP_ROUTINE, lambda e: e.update(estimatedSeconds=e["estimatedSeconds"] - 60 + 600))

        self.red_green(mutate, "routine-menu-mismatch", f"equals menu entry '{self.UNLISTED}'")

    def test_menu_entry_id_without_matching_inline_menu(self):
        # routine-study-full has 2 items (Pomodoro x4, long break) and lists 1 entry;
        # listing two more entries than the document embeds cannot be matched.
        def mutate():
            self.edit_index_entry(
                "routine-study-full",
                lambda e: e.update(
                    menuEntryIds=e["menuEntryIds"] + [self.UNLISTED, "tidy-up-15"],
                    menuCount=3,
                    estimatedSeconds=e["estimatedSeconds"] + 300 + 1080,
                ),
            )

        self.red_green(mutate, "routine-menu-mismatch", "no inline menu matches")

    def test_drifted_copy_is_still_reported_precisely(self):
        # With exactly as many items left as entries left, a differing copy is a drift, not a break menu.
        self.red_green(
            lambda: self.edit_entry(self.GAP_ROUTINE, lambda d: d["menus"][-1].update(prepareSeconds=61)),
            "inline-menu-mismatch",
            "prepareSeconds",
        )

    def test_new_categories_pass(self):
        for category in ("sports", "music", "health"):
            with self.subTest(category=category):
                self.edit_index_entry(SINGLE, lambda e, c=category: e.update(category=c))
                rc, out = self.lint()
                self.assertEqual((rc, self.error_lines(out)), (0, []), out)
                self.restore()

    def test_title_minutes_skips_round_length_before_multiplier(self):
        self.edit_index_entry(SINGLE, lambda e: e["title"].update(en="Boxing 3min x6 Rounds"))
        _, out = self.lint()
        self.assertNotRegex(out, r"\[title-minutes\].*sat-pm-recovery")

    def test_title_minutes_uses_last_figure(self):
        expected = (self.index_entry(SINGLE)["estimatedSeconds"] + 30) // 60
        self.edit_index_entry(SINGLE, lambda e: e["title"].update(en=f"1 min talks, {expected} min"))
        _, out = self.lint()
        self.assertNotRegex(out, r"\[title-minutes\].*sat-pm-recovery")
        self.edit_index_entry(SINGLE, lambda e: e["title"].update(en=f"{expected} min talks, 1 min"))
        _, out = self.lint()
        self.assertRegex(out, r"\[title-minutes\].*sat-pm-recovery.*says 1 min")


class LocalisedEntryTest(LintCase):
    """names / descriptions / caution / ttsLang on entry documents and
    languages on index entries (2026-12 all-language catalog)."""

    MENU = "kegel-5"  # 18-locale names, caution + descriptions
    FLASHCARDS = "voice-flashcards-en-50"  # segments with ttsLang "en"
    ROUTINE = "routine-study-full"  # embeds pomodoro-25-5 with names

    def test_real_catalog_declares_eighteen_languages_everywhere_it_says_so(self):
        for entry in self.index()["entries"]:
            if entry.get("languages"):
                self.assertEqual(len(entry["languages"]), 18, entry["id"])
                for code in entry["languages"]:
                    self.assertTrue(entry["title"].get(code, "").strip(), (entry["id"], code))

    def test_declared_language_missing_from_a_segment_name_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["segments"][0]["names"].pop("de")),
            "names-locale",
            "lacks ['de']",
        )

    def test_declared_language_missing_from_the_menu_name_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["names"].pop("sw")),
            "names-locale",
            "names lacks ['sw']",
        )

    def test_declared_language_missing_from_the_caution_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["caution"].pop("th")),
            "names-locale",
            "caution lacks ['th']",
        )

    def test_segment_without_names_is_rejected_when_languages_are_declared(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["segments"][1].pop("names")),
            "names-locale",
            "names is missing",
        )

    def test_routine_name_missing_a_declared_language_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.ROUTINE, lambda d: d["routine"]["names"].pop("ko")),
            "names-locale",
            "routine",
        )

    def test_caution_without_descriptions_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"].pop("descriptions")),
            "caution-without-descriptions",
        )

    def test_empty_localised_name_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["names"].update(fr="  ")),
            "locale-map",
            "names.'fr'",
        )

    def test_unknown_locale_key_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["names"].update(xx="x")),
            "locale-map",
            "unknown locale 'xx'",
        )

    def test_over_long_localised_name_is_rejected(self):
        self.red_green(
            lambda: self.edit_entry(self.MENU, lambda d: d["menu"]["segments"][0]["names"].update(de="x" * 101)),
            "locale-map",
            "101 characters",
        )

    def test_tts_lang_must_be_a_language_tag(self):
        self.red_green(
            lambda: self.edit_entry(self.FLASHCARDS, lambda d: d["menu"]["segments"][0].update(ttsLang="English!")),
            "tts-lang",
        )
        self.red_green(
            lambda: self.edit_entry(self.FLASHCARDS, lambda d: d["menu"]["segments"][0].update(ttsLang=1)),
            "tts-lang",
        )

    def test_real_flashcards_mark_only_the_english_words(self):
        doc = json.loads(self.entry_path(self.FLASHCARDS).read_text(encoding="utf-8"))
        tagged = [s["name"] for s in doc["menu"]["segments"] if s.get("ttsLang") == "en"]
        self.assertEqual(len(tagged), 50)
        self.assertTrue(all(name.isascii() for name in tagged), tagged)

    def test_languages_must_each_have_a_title(self):
        def drop_title(entry):
            del entry["title"]["vi"]

        self.red_green(lambda: self.edit_index_entry(self.MENU, drop_title), "languages", "title.vi")

    def test_languages_must_be_known_and_distinct(self):
        self.red_green(
            lambda: self.edit_index_entry(self.MENU, lambda e: e["languages"].append("xx")),
            "languages",
        )
        self.red_green(
            lambda: self.edit_index_entry(self.MENU, lambda e: e["languages"].append("ja")),
            "languages",
        )

    def test_translation_must_declare_the_same_languages(self):
        self.red_green(
            lambda: self.edit_index_entry(self.MENU + "-en", lambda e: e["languages"].remove("de")),
            "translation-metadata",
            "languages",
        )

    # routine-run-full's last item is the neck-shoulder-stretch copy; with one
    # item and one menuEntryIds entry left, a drift there is reported precisely.
    TAIL_ROUTINE = "routine-run-full"

    def test_inline_copy_with_drifted_names_is_reported(self):
        self.red_green(
            lambda: self.edit_entry(
                self.TAIL_ROUTINE, lambda d: d["menus"][-1]["segments"][0]["names"].update(de="Nackenrolle")
            ),
            "inline-menu-mismatch",
            "names",
        )

    def test_inline_copy_with_drifted_tts_lang_is_reported(self):
        self.red_green(
            lambda: self.edit_entry(self.TAIL_ROUTINE, lambda d: d["menus"][-1]["segments"][0].update(ttsLang="en")),
            "inline-menu-mismatch",
            "ttsLang",
        )

    def test_inline_copy_with_drifted_caution_is_reported(self):
        def drift(d):
            d["menus"][-1]["caution"] = {code: "x" for code in self.index_entry(self.TAIL_ROUTINE)["languages"]}

        self.red_green(lambda: self.edit_entry(self.TAIL_ROUTINE, drift), "inline-menu-mismatch", "caution")

    def test_title_minutes_understands_chinese_and_thai_units(self):
        self.assertEqual(lint_catalog.title_minutes("HIIT 燃脂 20分钟"), 20)
        self.assertEqual(lint_catalog.title_minutes("拳击 3分钟×6回合"), None)
        self.assertEqual(lint_catalog.title_minutes("ฝึกพูด 1 นาที 9 นาที"), 9)


class KcalEstimateTest(LintCase):
    """estimatedKcalMin / estimatedKcalMax (app: KcalEstimate.tryFrom)."""

    def set_pair(self, entry_id, low, high):
        def index_fn(e):
            e["estimatedKcalMin"], e["estimatedKcalMax"] = low, high

        def doc_fn(d):
            d["menu"]["estimatedKcalMin"], d["menu"]["estimatedKcalMax"] = low, high

        self.edit_index_entry(entry_id, index_fn)
        self.edit_entry(entry_id, doc_fn)

    def test_real_catalog_carries_pairs_on_the_fixtures(self):
        for entry_id in (INTERVAL_MENU, INTERVAL_ROUTINE, TRANSLATION, ROUTINE, STANDALONE):
            entry = self.index_entry(entry_id)
            self.assertIn("estimatedKcalMin", entry, entry_id)
            self.assertIn("estimatedKcalMax", entry, entry_id)

    def test_one_key_only_in_the_index_fails(self):
        self.red_green(
            lambda: self.edit_index_entry(INTERVAL_MENU, lambda e: e.pop("estimatedKcalMax")),
            "kcal-range",
            "estimatedKcalMin is present without its partner",
        )

    def test_one_key_only_in_the_menu_fails(self):
        self.red_green(
            lambda: self.edit_entry(INTERVAL_MENU, lambda d: d["menu"].pop("estimatedKcalMin")),
            "kcal-range",
            "estimatedKcalMax is present without its partner",
        )

    def test_min_above_max_fails(self):
        def mutate():
            self.edit_index_entry(INTERVAL_MENU, lambda e: e.update(estimatedKcalMin=141))
            self.edit_entry(INTERVAL_MENU, lambda d: d["menu"].update(estimatedKcalMin=141))

        self.red_green(mutate, "kcal-range", "min <= max")

    def test_zero_min_fails(self):
        self.red_green(
            lambda: self.edit_index_entry(INTERVAL_MENU, lambda e: e.update(estimatedKcalMin=0)),
            "kcal-range",
        )

    def test_max_above_100000_fails_and_100000_passes(self):
        self.set_pair(SINGLE, 1, 100000)
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.red_green(
            lambda: self.edit_entry(SINGLE, lambda d: d["menu"].update(estimatedKcalMin=1, estimatedKcalMax=100001)),
            "kcal-range",
            "100001",
        )

    def test_float_fails(self):
        self.red_green(
            lambda: self.edit_index_entry(INTERVAL_MENU, lambda e: e.update(estimatedKcalMax=140.5)),
            "kcal-range",
            "ints",
        )

    def test_index_pair_differing_from_the_menu_fails(self):
        self.red_green(
            lambda: self.edit_index_entry(INTERVAL_MENU, lambda e: e.update(estimatedKcalMax=150)),
            "kcal-mismatch",
            INTERVAL_MENU,
        )

    def test_index_pair_present_but_menu_has_none_fails(self):
        def mutate():
            def drop(d):
                d["menu"].pop("estimatedKcalMin")
                d["menu"].pop("estimatedKcalMax")

            self.edit_entry(INTERVAL_MENU, drop)

        self.red_green(mutate, "kcal-mismatch", "None")

    def test_routine_pair_not_equal_to_the_sum_fails(self):
        self.red_green(
            lambda: self.edit_index_entry(INTERVAL_ROUTINE, lambda e: e.update(estimatedKcalMin=1)),
            "kcal-mismatch",
            INTERVAL_ROUTINE,
        )

    def test_routine_pair_is_the_sum_of_its_menus(self):
        entry = self.index_entry(INTERVAL_ROUTINE)
        parts = [self.index_entry(f"bike-training-30min-{part}") for part in ("warmup", "main1", "main2", "stretch")]
        self.assertEqual(entry["estimatedKcalMin"], sum(p["estimatedKcalMin"] for p in parts))
        self.assertEqual(entry["estimatedKcalMax"], sum(p["estimatedKcalMax"] for p in parts))

    def test_dropping_a_pair_from_one_embedded_menu_while_the_routine_keeps_its_pair_fails(self):
        def mutate():
            def drop(d):
                d["menus"][0].pop("estimatedKcalMin")
                d["menus"][0].pop("estimatedKcalMax")

            self.edit_entry(ROUTINE, drop)

        self.red_green(mutate, "kcal-mismatch", ROUTINE)

    def test_routine_without_a_pair_when_every_menu_has_one_fails(self):
        def mutate():
            def drop(e):
                e.pop("estimatedKcalMin")
                e.pop("estimatedKcalMax")

            self.edit_index_entry(ROUTINE, drop)

        self.red_green(mutate, "kcal-mismatch", "None")

    def test_routine_with_a_pairless_gap_menu_sums_the_others(self):
        # batch-3 routines embed rest-only gap menus without a pair; those count as 0
        routine = self.index_entry("routine-morning-full")
        parts = [self.index_entry(part) for part in ("morning-mobility-6", "hiit-20min", "neck-shoulder-stretch")]
        self.assertEqual(routine["estimatedKcalMin"], sum(p["estimatedKcalMin"] for p in parts))
        self.assertEqual(routine["estimatedKcalMax"], sum(p["estimatedKcalMax"] for p in parts))

        def drop(e):
            e.pop("estimatedKcalMin")
            e.pop("estimatedKcalMax")

        self.red_green(lambda: self.edit_index_entry("routine-morning-full", drop), "kcal-mismatch", "routine-morning-full")

    def test_routine_whose_menus_all_lack_a_pair_has_none(self):
        routine = self.index_entry("routine-study-full")
        self.assertNotIn("estimatedKcalMin", routine)
        self.red_green(
            lambda: self.edit_index_entry("routine-study-full", lambda e: e.update(estimatedKcalMin=1, estimatedKcalMax=2)),
            "kcal-mismatch",
            "routine-study-full",
        )

    def test_translation_with_a_different_pair_fails(self):
        def mutate():
            self.edit_index_entry(TRANSLATION, lambda e: e.update(estimatedKcalMin=1))

        self.red_green(mutate, "translation-metadata", "estimatedKcal")

    def test_inline_copy_differing_from_the_standalone_entry_fails(self):
        def mutate():
            self.edit_entry(ROUTINE, lambda d: d["menus"][0].update(estimatedKcalMax=999))

        self.red_green(mutate, "inline-menu-mismatch", "estimatedKcal")

    def test_pair_on_a_study_entry_only_warns(self):
        for entry_id in ("exam-final-60-10", "exam-final-60-10-en"):
            self.set_pair(entry_id, 10, 20)
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.assertRegex(out, r"WARN index\.json: \[kcal-category\] entry exam-final-60-10:.*'study'")

    def test_kcal_in_a_description_warns(self):
        self.edit_entry(SINGLE, lambda d: d["menu"].update(description=d["menu"]["description"] + "消費カロリー目安: 約1〜2kcal"))
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.assertRegex(out, rf"WARN index\.json: \[kcal-in-text\] entry {SINGLE}:")

    def test_kcal_in_the_index_description_warns(self):
        self.edit_index_entry(SINGLE, lambda e: e["description"].update(en=e["description"]["en"] + " About 10 kcal."))
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        self.assertRegex(out, rf"WARN index\.json: \[kcal-in-text\] entry {SINGLE}:")

    def test_clean_catalog_has_no_kcal_warnings(self):
        _, out = self.lint()
        self.assertNotIn("kcal-category", out)
        self.assertNotIn("kcal-in-text", out)

    def test_scaling_rounds_half_up_with_a_floor_of_one(self):
        self.assertEqual(lint_catalog.scale_kcal(100, 4, 8), 50)
        self.assertEqual(lint_catalog.scale_kcal(5, 1, 2), 3)  # 2.5 -> 3
        self.assertEqual(lint_catalog.scale_kcal(3, 1, 8), 1)  # 0.375 -> floor of 1
        self.assertEqual(lint_catalog.scale_kcal(7, 3, 3), 7)

    def test_routine_sum_scales_items_by_sets_override(self):
        menu = {"sets": 4, "estimatedKcal": (40, 60)}
        doc = {
            "by_id": {"m": menu},
            "routine": {"items": [{"menuId": "m", "setsOverride": 2}, {"menuId": "m", "setsOverride": None}]},
        }
        self.assertEqual(lint_catalog.expected_routine_kcal(doc), (60, 90))
        gap = {"sets": 1, "estimatedKcal": None}
        doc["by_id"]["gap"] = gap
        doc["routine"]["items"].append({"menuId": "gap", "setsOverride": None})
        self.assertEqual(lint_catalog.expected_routine_kcal(doc), (60, 90))
        menu["estimatedKcal"] = None
        self.assertIsNone(lint_catalog.expected_routine_kcal(doc))


class ExerciseTypeTest(LintCase):
    """exerciseType of a menu / routine (app: CatalogExerciseTypeMapper)."""

    MENU = "interval-walking-30"  # category cardio, has an -en twin
    OTHER_MENU = "kegel-5"  # category health, likewise
    RUN_ROUTINE = "routine-run-full"  # category sports; most of its time is cardio / sports menus
    BEDTIME = "routine-bedtime"  # category health; sleep-stretch-10, then the shorter breathing-478

    def setUp(self):
        super().setUp()

        # The real documents may or may not carry the key. Every test starts without it
        # and sets the values it is about.
        def without_key(pairs):
            return {key: value for key, value in pairs if key != "exerciseType"}

        for path in (self.root / "entries").rglob("*.json"):
            text = path.read_text(encoding="utf-8")
            if '"exerciseType"' in text:
                data = json.loads(text, object_pairs_hook=without_key)
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        # The tests set values in single documents, so no other entry of the copy may have
        # to repeat them: no routine that embeds the two menus, no translation of the
        # weekly routines or their menus.
        alone = {menu + suffix for menu in (self.MENU, self.OTHER_MENU) for suffix in ("", "-en")}
        weekly = (ROUTINE, "mon-chest-shoulders")

        def keep(e):
            return not alone & set(e.get("menuEntryIds") or []) and not (e.get("translationOf") or "").startswith(weekly)

        self.edit_index(lambda d: d.update(entries=[e for e in d["entries"] if keep(e)]))
        shutil.rmtree(self.pristine)
        shutil.copytree(self.root, self.pristine)

    def set_type(self, value, *targets):
        """A target is an entry id, or (routine id, position) for a menu embedded in it."""
        for target in targets:
            entry_id, position = target if isinstance(target, tuple) else (target, None)

            def apply(d, p=position):
                item = d["menus"][p] if p is not None else d.get("menu") or d["routine"]
                item["exerciseType"] = value

            self.edit_entry(entry_id, apply)

    def lint_without_errors(self):
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)
        return out

    def undecided(self, out):
        return re.findall(r"^WARN entries/(\S+)\.json: \[exercise-type-undecided\]", out, re.MULTILINE)

    def test_only_ints_from_0_to_8_pass_in_a_menu_a_routine_and_an_embedded_menu(self):
        # One lint run covers every bad value: each goes into documents of its own.
        entries = self.index()["entries"]
        menus = [e["id"] for e in entries if e["type"] == "menu"]
        routines = [e["id"] for e in entries if e["type"] == "routine"]
        expected = []
        for value, menu, routine in zip((True, "5", 5.0, None, 9, -1), menus, routines):
            self.set_type(value, menu, routine, (routine, 0))
            expected += [(e, kind, repr(value)) for e, kind in ((menu, "menu"), (routine, "routine"), (routine, "menu"))]
        self.assertEqual(len(expected), 18)
        rc, out = self.lint()
        self.assertEqual(rc, 1, out)
        found = re.findall(
            r"^ERROR entries/(\S+)\.json: \[exercise-type\] (menu|routine) \S+: "
            r"exerciseType must be an int from 0 to 8, got (.+?);",
            out,
            re.MULTILINE,
        )
        self.assertCountEqual(found, expected, out)
        self.restore()
        for value, routine in ((0, ROUTINE), (8, "mon-chest-shoulders")):
            self.set_type(value, routine, (routine, 0), f"{routine}-warmup")
        self.lint_without_errors()

    def test_embedded_menu_must_carry_the_value_of_its_standalone_entry(self):
        # The four menus of ROUTINE in order; None = no key.
        parts = (("warmup", 6, 1), ("main1", 1, None), ("main2", None, 0), ("stretch", 6, 6))
        for position, (part, inline, standalone) in enumerate(parts):
            if inline is not None:
                self.set_type(inline, (ROUTINE, position))
            if standalone is not None:
                self.set_type(standalone, f"{ROUTINE}-{part}")
        rc, out = self.lint()
        for part, inline, standalone in parts[:3]:
            self.assertRed(
                out,
                rc,
                "inline-menu-mismatch",
                f"{ROUTINE}-{part}: exerciseType differs (inline {inline} vs standalone {standalone})",
            )
        self.assertEqual(len(self.error_lines(out)), 3, out)
        self.restore()
        self.lint_without_errors()

    def test_value_missing_in_a_routine_with_break_menus_is_named(self):
        # The break menus leave more items than entries to match, which alone would take
        # the copy for an inline-only menu.
        doc = json.loads(self.entry_path(self.RUN_ROUTINE).read_text(encoding="utf-8"))
        self.assertGreater(len(doc["routine"]["items"]), len(self.index_entry(self.RUN_ROUTINE)["menuEntryIds"]))
        self.set_type(4, "running-drills-15")
        _, out = self.lint()
        lines = [line for line in self.error_lines(out) if f"entries/{self.RUN_ROUTINE}.json:" in line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("[inline-menu-mismatch]", lines[0])
        self.assertIn("running-drills-15: exerciseType differs (inline None vs standalone 4)", lines[0])

    def test_translation_must_carry_the_value_of_its_source(self):
        # (source entry, its value, the value of its -en twin); None = no key.
        pairs = ((self.MENU, None, 5), (self.OTHER_MENU, 0, None), (self.RUN_ROUTINE, 4, 8))
        for source, value, twin_value in pairs:
            if value is not None:
                self.set_type(value, source)
            if twin_value is not None:
                self.set_type(twin_value, source + "-en")
        rc, out = self.lint()
        for source, value, twin_value in pairs:
            self.assertRed(
                out,
                rc,
                "translation-metadata",
                f"exerciseType {twin_value} differs from its source {source!r} ({value})",
            )
        self.assertEqual(len(self.error_lines(out)), 3, out)
        for source, _, _ in pairs:
            self.set_type(7, source, source + "-en")
        self.lint_without_errors()

    def test_translation_check_skips_a_document_that_was_rejected(self):
        self.set_type(9, self.MENU, self.OTHER_MENU + "-en")
        self.set_type(5, self.MENU + "-en", self.OTHER_MENU)
        rc, out = self.lint()
        self.assertEqual(rc, 1, out)
        self.assertEqual([line.split("[")[1].split("]")[0] for line in self.error_lines(out)], ["exercise-type"] * 2, out)

    def test_undecided_entry_warns_until_its_document_says(self):
        values = {self.MENU: 5, self.OTHER_MENU: 0, self.RUN_ROUTINE: 4}
        out = self.lint_without_errors()
        for entry_id in values:
            for twin in (entry_id, entry_id + "-en"):
                self.assertEqual(self.undecided(out).count(twin), 1, out)
        self.assertRegex(out, rf"WARN entries/{self.MENU}\.json: .*'cardio'.* add exerciseType to its \"menu\"")
        self.assertRegex(out, rf"WARN entries/{self.RUN_ROUTINE}\.json: .*'sports'.* add exerciseType to its \"routine\"")
        for entry_id, value in values.items():
            self.set_type(value, entry_id, entry_id + "-en")
        out = self.lint_without_errors()
        for entry_id in values:
            for twin in (entry_id, entry_id + "-en"):
                self.assertNotIn(twin, self.undecided(out))

    def test_entry_the_app_can_decide_needs_no_value(self):
        undecided = self.undecided(self.lint_without_errors())
        self.assertNotIn("tabata-basic", undecided)  # category hiit
        # The routine's own category would leave it undecided; its longest menu decides.
        self.assertEqual(self.index_entry(self.BEDTIME)["category"], "health")
        self.assertIn("breathing-478", undecided)
        self.assertNotIn(self.BEDTIME, undecided)

    def test_tags_decide_only_without_a_category(self):
        self.assertIn("fatburn-bike-z2", self.undecided(self.lint_without_errors()))  # category cardio
        for entry_id in ("fatburn-bike-z2", "fatburn-bike-z2-en"):
            self.edit_index_entry(entry_id, lambda e: e.pop("category"))
        self.assertNotIn("fatburn-bike-z2", self.undecided(self.lint()[1]))  # tag cycling

    def test_routine_whose_longest_group_is_undecided_uses_its_own_fields(self):
        self.assertIn(self.RUN_ROUTINE, self.undecided(self.lint_without_errors()))
        for fields in ({"category": "hiit"}, {"tags": ["strength"]}):
            with self.subTest(fields=fields):

                def apply(e, f=fields):
                    e.pop("category")
                    e.update(f)

                for entry_id in (self.RUN_ROUTINE, self.RUN_ROUTINE + "-en"):
                    self.edit_index_entry(entry_id, apply)
                self.assertNotIn(self.RUN_ROUTINE, self.undecided(self.lint()[1]))
                self.restore()

    def test_tie_goes_to_the_group_listed_first(self):
        # Only the index changes, so other rules fail too; this reads the undecided lines alone.
        seconds = self.index_entry("sleep-stretch-10")["estimatedSeconds"]
        self.edit_index_entry("breathing-478", lambda e: e.update(estimatedSeconds=seconds))
        _, out = self.lint()
        self.assertNotIn(self.BEDTIME, self.undecided(out))
        self.edit_index_entry(self.BEDTIME, lambda e: e["menuEntryIds"].reverse())
        _, out = self.lint()
        self.assertIn(self.BEDTIME, self.undecided(out))

    @staticmethod
    def fake_entry(category=None, tags=(), seconds=60, menus=()):
        return {
            "type": "routine" if menus else "menu",
            "category": category,
            "tags": list(tags),
            "estimatedSeconds": seconds,
            "menuEntryIds": list(menus),
        }

    def test_type_from_category_and_tags_follows_the_app(self):
        by_category = dict(hiit=1, strength=2, stretch=6, study=0, life=0, music=0, cardio=None, sports=None, health=None)
        self.assertEqual(set(by_category), lint_catalog.CATEGORY_VALUES)
        for category, expected in by_category.items():
            # A category decides alone: the tag would say cycling.
            entry = self.fake_entry(category, ["cycling"])
            self.assertEqual(lint_catalog.derived_exercise_type(entry, {}), expected, category)
        for tags, expected in (
            (["strength", "hiit", "cycling", "study"], 0),
            (["strength", "hiit", "cycling"], 3),
            (["strength", "hiit"], 1),
            (["mobility", "strength"], 2),
            (["mobility"], 6),
            (["mobility", "cardio"], None),
            (["life"], None),
            ([], None),
        ):
            self.assertEqual(lint_catalog.derived_exercise_type(self.fake_entry(tags=tags), {}), expected, tags)

    def test_type_from_the_menus_of_a_routine_follows_the_app(self):
        by_id = {
            "stretch": self.fake_entry("stretch", seconds=40),
            "study": self.fake_entry("study", seconds=60),
            "empty": self.fake_entry("stretch", seconds=0),
        }
        for menus, expected in (
            (["stretch", "study"], 0),
            (["stretch", "study", "stretch"], 6),  # 80 s in two parts beat 60 s
            (["empty"], 1),  # takes no time, so the routine's own category decides
            (["stretch", "gone"], 1),  # not all in the index: likewise
        ):
            routine = self.fake_entry("hiit", menus=menus)
            self.assertEqual(lint_catalog.derived_exercise_type(routine, by_id), expected, menus)


class MinifyIndexTest(LintCase):
    def run_minify(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(TOOLS_DIR / "minify_index.py"), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_no_whitespace_is_left_outside_strings(self):
        text = minify_index.minified(self.index()).decode("utf-8")
        self.assertNotRegex(re.sub(r'"(?:[^"\\]|\\.)*"', '""', text), r"\s")

    def test_content_is_unchanged_and_text_stays_utf8(self):
        data = self.index()
        text = minify_index.minified(data).decode("utf-8")
        self.assertEqual(json.loads(text), data)
        self.assertNotIn("\\u", text)

    def test_cli_rewrites_only_the_index_and_it_still_lints_clean(self):
        entries = {p.name: p.read_bytes() for p in (self.root / "entries").iterdir()}
        expected = minify_index.minified(self.index())
        proc = self.run_minify(str(self.root))
        self.assertEqual((proc.returncode, proc.stderr), (0, ""), proc.stdout)
        self.assertIn(f"-> {len(expected)} bytes", proc.stdout)
        self.assertEqual((self.root / "index.json").read_bytes(), expected)
        self.assertEqual({p.name: p.read_bytes() for p in (self.root / "entries").iterdir()}, entries)
        rc, out = self.lint()
        self.assertEqual((rc, self.error_lines(out)), (0, []), out)

    def test_deploy_job_minifies_before_uploading(self):
        workflow = (TOOLS_DIR.parents[2] / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        deploy = workflow[workflow.index("\n  deploy:\n") :]
        self.assertRegex(
            deploy,
            r"(?ms)^ +run: python3 -B intervalian/catalog/tools/minify_index\.py intervalian/catalog/v1$"
            r".*^ +- uses: actions/upload-pages-artifact@",
        )

    def test_cli_without_a_directory_is_refused(self):
        proc = self.run_minify()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn("usage:", proc.stderr)

    def test_cli_leaves_an_unparseable_index_untouched(self):
        path = self.root / "index.json"
        path.write_text('{"entries": [', encoding="utf-8")
        proc = self.run_minify(str(self.root))
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(path.read_text(encoding="utf-8"), '{"entries": [')


class PoseIdsFileTest(LintCase):
    def pose_file(self, text):
        path = self.tmp / "poses.txt"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_missing_pose_ids_file_is_an_error(self):
        rc, out = self.run_lint("--root", str(self.root), "--known-pose-ids", str(self.tmp / "absent.txt"))
        self.assertRed(out, rc, "pose-ids")

    def test_empty_pose_ids_file_is_an_error(self):
        rc, out = self.run_lint("--root", str(self.root), "--known-pose-ids", self.pose_file("# nothing\n\n"))
        self.assertRed(out, rc, "pose-ids", "no pose ids")

    def test_comments_and_blank_lines_are_ignored(self):
        ids = lint_catalog.load_known_pose_ids(lint_catalog.DEFAULT_POSE_IDS, lint_catalog.Report())
        lines = lint_catalog.DEFAULT_POSE_IDS.read_text(encoding="utf-8").splitlines()
        listed = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
        self.assertGreater(len(ids), 0)
        self.assertEqual(len(ids), len(listed))
        self.assertTrue(all(not i.startswith("#") for i in ids))

    def test_removing_a_used_pose_id_fails_the_catalog(self):
        ids = sorted(lint_catalog.load_known_pose_ids(lint_catalog.DEFAULT_POSE_IDS, lint_catalog.Report()) - {"cycling-riding"})
        rc, out = self.run_lint("--root", str(self.root), "--known-pose-ids", self.pose_file("\n".join(ids)))
        self.assertRed(out, rc, "illustration-id", "cycling-riding")


class DartDatetimeTest(unittest.TestCase):
    def test_accepts_what_dart_parses(self):
        for value in ("2026-07-20", "2026-07-20T09:15:00Z", "2026-07-20 09:15:00+09:00", "20260720", "2026-07-20T09:15:00.123Z"):
            with self.subTest(value=value):
                self.assertTrue(lint_catalog.is_dart_datetime(value))

    def test_rejects_what_dart_rejects(self):
        # "2026-02-30" and "T25:00:00Z" are stricter catalog conventions: Dart's
        # DateTime.parse accepts both (it rolls the date over).
        for value in (
            "2026/07/20", "yesterday", "2026-13-01", "2026-02-30", "2026-07-20T25:00:00Z", "", "7/20/2026",
            "２０２６-07-20",  # full-width digits
            "٢٠٢٦-07-20",  # Arabic-Indic digits
            "2026-07-20\n",  # trailing newline
        ):
            with self.subTest(value=value):
                self.assertFalse(lint_catalog.is_dart_datetime(value))


if __name__ == "__main__":
    unittest.main()
