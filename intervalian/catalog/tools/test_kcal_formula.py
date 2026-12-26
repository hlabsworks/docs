"""Tests that every calorie range in the catalog comes from one formula.

kcal per minute = MET x 3.5 x body weight (kg) / 200, for 50 kg (min) and
70 kg (max). The README (消費カロリー目安) says where the METs come from.

A new menu with a range needs its id in MENUS below. When a range is off, the
failure shows the one the formula gives. Routines, translations and the index
only repeat the ranges of the menus, which lint_catalog.py checks.

Run: python3 -m unittest discover -s intervalian/catalog/tools -p 'test_*.py' -v
"""
import json
import sys
import unittest
from fractions import Fraction
from math import floor
from pathlib import Path

sys.dont_write_bytecode = True
REAL_ROOT = Path(__file__).resolve().parent.parent / "v1"
WORK = 1

# (MET of the work, MET of everything else: rests, get-ready, cool-down).
# On a bike, a walk or a run the rest is an easy pace, not standing still.
MENUS = {
    # Interval training
    ("12", "1.5"): "tabata-basic tabata-burpee-4 fatburn-tabata-2r",
    ("10", "1.5"): """newyear-reset-hiit-15 hiit-20min emom-10 tue-fullbody-hiit-main1
        fri-fullbody-core-main1 belly-fat-burn-main1""",
    ("7", "1.5"): "beginner-hiit-4",
    # Strength circuits, low-impact circuits, core
    ("8", "1.5"): """no-jump-hiit-10 beginner-circuit-10 core-10 emom-pushups-10 emom-pullups-10
        legs-circuit-12 upper-body-circuit-12 abs-8 glutes-10 arms-shoulders-8 fullbody-30
        fatburn-lowimpact-circuit mon-chest-shoulders-main1 mon-chest-shoulders-main2
        tue-fullbody-hiit-main2 wed-back-main1 wed-back-main2 thu-chest-arms-main1
        thu-chest-arms-main2 fri-fullbody-core-main2 sun-am-circuit-main1 sun-am-circuit-main2
        belly-fat-burn-main2""",
    # Planks only
    ("2.8", "1.5"): "plank-1min-3 sun-pm-conditioning-main2",
    # Boxing, golf swings
    ("7.8", "1.5"): "boxing-2min-rounds-4 boxing-rounds-3 boxing-rounds-6 boxing-rounds-12",
    ("3", "1.5"): "golf-swing-10",
    # Stretching and mobility, on or off the chair
    ("2.3", "1.3"): """neck-shoulder-stretch morning-mobility-6 stretch-30s-fullbody-10
        sleep-stretch-10 mon-chest-shoulders-warmup mon-chest-shoulders-stretch
        tue-fullbody-hiit-warmup tue-fullbody-hiit-stretch wed-back-warmup wed-back-stretch
        thu-chest-arms-warmup thu-chest-arms-stretch fri-fullbody-core-warmup
        fri-fullbody-core-stretch sat-am-hill-bike-warmup sat-am-hill-bike-stretch
        sun-am-circuit-warmup sun-am-circuit-stretch sun-pm-conditioning-warmup
        sun-pm-conditioning-main1 sun-pm-conditioning-stretch belly-fat-burn-warmup
        belly-fat-burn-stretch""",
    ("2", "1.3"): "chair-yoga-5",
    # Walking (slow walk between), running (jog between), drills (walk between)
    ("4.3", "3"): "interval-walking-30 fatburn-walk-intervals",
    ("9.8", "6"): "interval-run-30",
    ("8", "3"): "running-drills-15",
    # Bike (easy spin between): hard intervals, upper body, steady, easy
    ("10", "3.5"): """bike-training-30min-main1 sat-am-hill-bike-main1
        sat-am-hill-bike-main2""",
    ("8", "3.5"): "bike-training-30min-main2",
    ("6.8", "3.5"): "fatburn-bike-z2 bike-training-30min-warmup",
    ("3.5", "3.5"): "sat-pm-recovery bike-training-30min-stretch",
}

# Segments that are easier than the work of their menu, by name.
SEGMENTS = {
    "bike-training-30min-stretch": {
        "カーフリリース(右)": "2.3",
        "カーフリリース(左)": "2.3",
        "肩・首リセット": "2.3",
        "背中・骨盤リセット": "2.3",
    },
    "bike-training-30min-warmup": {"ゆるゆるペダリング": "3.5"},
    "fatburn-bike-z2": {"イージースピン": "3.5", "イージースピン(クールダウン)": "3.5"},
    "fatburn-walk-intervals": {"ゆっくり歩く(ウォームアップ)": "3"},
    "fullbody-30": {"ウォームアップ": "1.5"},
    "no-jump-hiit-10": {"ウォームアップ": "1.5"},
    "running-drills-15": {"ウォームアップ": "6"},
}


def expected_range(menu: dict, work: str, rest: str, segments: dict) -> tuple:
    """(min, max) of [menu]. Exact fractions, so that no value lands on the
    wrong side of a rounding step."""
    met_seconds = Fraction(rest) * (
        menu["prepareSeconds"]
        + menu["cooldownSeconds"]
        + menu["restBetweenSetsSeconds"] * (menu["sets"] - 1)
    )
    for segment in menu["segments"]:
        met = segments.get(segment["name"], work if segment["type"] == WORK else rest)
        met_seconds += Fraction(met) * segment["durationSeconds"] * menu["sets"]
    return tuple(rounded(met_seconds / 60 * Fraction("3.5") * kg / 200) for kg in (50, 70))


def rounded(kcal: Fraction) -> int:
    """To the nearest 5 from 20 up, else to the nearest 1; halves go up."""
    step = 5 if kcal >= 20 else 1
    return floor(kcal / step + Fraction(1, 2)) * step


class KcalFormulaTest(unittest.TestCase):
    def setUp(self):
        index = json.loads((REAL_ROOT / "index.json").read_text(encoding="utf-8"))
        self.menus = {
            entry["id"]: json.loads((REAL_ROOT / entry["entryPath"]).read_text(encoding="utf-8"))["menu"]
            for entry in index["entries"]
            if entry["type"] == "menu" and "estimatedKcalMin" in entry and "translationOf" not in entry
        }

    def test_every_menu_with_a_range_has_its_mets_once(self):
        listed = [menu_id for ids in MENUS.values() for menu_id in ids.split()]
        self.assertEqual(sorted(listed), sorted(self.menus), "left: MENUS, right: the catalog")
        self.assertLessEqual(set(SEGMENTS), set(listed))

    def test_every_range_comes_from_the_formula(self):
        for (work, rest), ids in MENUS.items():
            for menu_id in ids.split():
                menu = self.menus[menu_id]
                segments = SEGMENTS.get(menu_id, {})
                with self.subTest(menu_id):
                    self.assertLessEqual(set(segments), {s["name"] for s in menu["segments"]})
                    self.assertEqual(
                        (menu["estimatedKcalMin"], menu["estimatedKcalMax"]),
                        expected_range(menu, work, rest, segments),
                        "left: in the catalog, right: from the formula",
                    )


if __name__ == "__main__":
    unittest.main()
