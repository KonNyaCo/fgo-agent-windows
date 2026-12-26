from pathlib import Path
import tempfile
import unittest

import numpy as np

from fgo_agent.bgo.driver import BgoDriver, PreconditionError
from fgo_agent.bgo.registry import ScreenRegistry, imread_unicode

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "screens"


class FakeDevice:
    def __init__(self, images):
        self.images = list(images)
        self.calls = []
        self.swipes = []
        self.back_calls = 0

    def screenshot(self):
        return self.images.pop(0) if len(self.images) > 1 else self.images[0]

    def tap(self, x, y):
        self.calls.append((x, y))

    def swipe(self, x1, y1, x2, y2, ms=300):
        self.swipes.append((x1, y1, x2, y2, ms))

    def back(self):
        self.back_calls += 1


class DriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = ScreenRegistry()
        cls.list_image = imread_unicode(FIXTURES / "grand_duel_caster_list.png")
        cls.class_select = imread_unicode(FIXTURES / "grand_duel_class_select.png")

    def test_dry_plan_finds_vii_center_on_correct_screen(self):
        driver = BgoDriver(self.registry, FakeDevice([self.list_image]))
        _, match, candidate = driver.plan("open_quest_vii")
        self.assertEqual(candidate.center, match.center("quest_vii_label"))
        self.assertEqual(match.screen_id, "grand_duel_caster_list")

    def test_wrong_screen_refuses_to_plan(self):
        driver = BgoDriver(self.registry, FakeDevice([self.class_select]))
        with self.assertRaises(PreconditionError):
            driver.plan("open_quest_vii")

    def test_perform_taps_exactly_once_and_records_evidence(self):
        dev = FakeDevice([self.list_image, self.list_image, self.class_select])
        driver = BgoDriver(self.registry, dev, sleep=lambda s: None)
        with tempfile.TemporaryDirectory() as td:
            # timeout must not be tiny: perform() uses the real monotonic clock
            # even with a fake device, so a loaded machine can otherwise expire
            # before the in-memory image sequence reaches the next screen.
            rec = driver.perform("open_quest_vii", Path(td), timeout=30, poll=0)
            self.assertEqual(len(dev.calls), 1)
            self.assertEqual(rec["center"], [1330, 510])
            self.assertTrue(rec["changed"])
            self.assertEqual(rec["post"]["screen_id"], "grand_duel_caster_select")
            self.assertTrue((Path(td) / "before.png").exists())
            self.assertTrue((Path(td) / "after.png").exists())
            self.assertTrue((Path(td) / "record.json").exists())

    def test_perform_swipes_exactly_once_without_tapping(self):
        support = imread_unicode(FIXTURES / "grand_duel_support_select.png")
        dev = FakeDevice([support])
        driver = BgoDriver(self.registry, dev, sleep=lambda s: None)
        with tempfile.TemporaryDirectory() as td:
            rec = driver.perform("scroll_support_list_down", Path(td), timeout=0)
            self.assertEqual(dev.calls, [])
            self.assertEqual(dev.swipes, [(960, 850, 960, 300, 400)])
            self.assertEqual(rec["kind"], "swipe")

    def test_perform_back_exactly_once_and_records_evidence(self):
        party = imread_unicode(FIXTURES / "party_formation.png")
        menu = imread_unicode(FIXTURES / "formation_menu.png")
        dev = FakeDevice([party, menu])
        driver = BgoDriver(self.registry, dev, sleep=lambda s: None)
        with tempfile.TemporaryDirectory() as td:
            rec = driver.perform("leave_party_formation", Path(td), timeout=30, poll=0)
            self.assertEqual(dev.calls, [])
            self.assertEqual(dev.swipes, [])
            self.assertEqual(dev.back_calls, 1)
            self.assertEqual(rec["kind"], "back")
            self.assertTrue(rec["changed"])
            self.assertEqual(rec["post"]["screen_id"], "formation_menu")


if __name__ == "__main__":
    unittest.main()
