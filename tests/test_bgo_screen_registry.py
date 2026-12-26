from pathlib import Path
import unittest

import numpy as np

from fgo_agent.bgo import ScreenRegistry
from fgo_agent.bgo.registry import imread_unicode

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_caster_list.png"
OLD_LIST_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_caster_list_old.png"
CLASS_SELECT_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_class_select.png"
CONFIRM_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_caster_vii_confirm.png"
SUPPORT_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_support_select.png"
SUPPORT_BANNER_B_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_support_select_banner_b.png"
GRAND_GRAPH_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph.png"
GRAND_SLOT_DIALOG_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_caster_slot_dialog.png"
CLEAR_CONFIRM_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_clear_confirm.png"
CLEAR_SLIDER_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_clear_slider_confirm.png"
CLEAR_SLIDER_READY_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_clear_slider_ready.png"
CLEAR_SUCCESS_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_clear_success.png"
EMPTY_CASTER_SLOT_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_caster_empty.png"
GRAND_DUEL_MENU_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_menu_overlay.png"
FORMATION_MENU_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "formation_menu.png"
PARTY_FORMATION_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "party_formation.png"
PARTY_CONFIRM_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_party_confirm.png"
SERVANT_SELECT_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "servant_select_caster.png"
PARTY_EDIT_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_party_edit.png"
AFTER_TAMAMO_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "servant_select_caster_after_tamamo.png"
PARTY_EDIT_FULL_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_party_edit_full.png"
NEW_TEAM_CONFIRM_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_duel_party_confirm_new_team.png"
GRAND_SELECT_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_select_caster.png"
GRAND_SELECT_CONFIRM_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_select_caster_confirm.png"
GRAND_SELECT_SUCCESS_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_select_success.png"
RESELECTED_GRAPH_FIXTURE = ROOT / "tests" / "fixtures" / "screens" / "grand_graph_caster_reselected.png"


class ScreenRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = ScreenRegistry()
        cls.image = imread_unicode(FIXTURE)

    def test_grand_duel_caster_list_recognized(self):
        match = self.registry.classify(self.image)
        self.assertEqual(match.screen_id, "grand_duel_caster_list")
        self.assertFalse(match.ambiguous)
        self.assertGreaterEqual(match.anchors["title"].score, 0.999)
        self.assertGreaterEqual(match.anchors["caster"].score, 0.999)
        self.assertGreaterEqual(match.anchors["quest_vii_label"].score, 0.999)
        self.assertIsNotNone(match.center("quest_vii_label"))

    def test_blank_is_unknown(self):
        blank = np.zeros((1080, 1920, 3), np.uint8)
        match = self.registry.classify(blank)
        self.assertIsNone(match.screen_id)
        self.assertFalse(match.ambiguous)

    def test_other_real_caster_list_scroll_is_recognized(self):
        match = self.registry.classify(imread_unicode(OLD_LIST_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_caster_list")
        self.assertFalse(match.ambiguous)

    def test_class_selection_screen_recognized_as_its_own_screen(self):
        # It shares the top-right title and Caster display with the list page,
        # but has the 冠位编制 button instead of quest rows.
        match = self.registry.classify(imread_unicode(CLASS_SELECT_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_caster_select")
        self.assertFalse(match.ambiguous)
        self.assertNotIn("grand_duel_caster_list", match.candidates)
        self.assertIsNotNone(match.center("formation_button"))

    def test_vii_confirmation_dialog_is_recognized(self):
        match = self.registry.classify(imread_unicode(CONFIRM_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_caster_vii_confirm")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("start_button"), (1255, 827))
        self.assertIsNotNone(match.center("cancel_button"))
        self.assertNotIn("grand_duel_caster_list", match.candidates)

    def test_loaded_support_select_is_recognized(self):
        match = self.registry.classify(imread_unicode(SUPPORT_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_support_select")
        self.assertFalse(match.ambiguous)
        self.assertGreaterEqual(match.anchors["class_info_button"].score, 0.99)

    def test_support_select_with_rotated_banner_is_still_recognized(self):
        # The top-left hint banner alternates between 编制限制 and 推荐; it
        # must not be a required anchor.
        match = self.registry.classify(imread_unicode(SUPPORT_BANNER_B_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_support_select")
        self.assertFalse(match.ambiguous)
        self.assertGreaterEqual(match.anchors["title"].score, 0.99)

    def test_grand_graph_screen_is_recognized(self):
        match = self.registry.classify(imread_unicode(GRAND_GRAPH_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("grand_caster_slot"), (940, 590))

    def test_grand_caster_slot_dialog_is_recognized(self):
        match = self.registry.classify(imread_unicode(GRAND_SLOT_DIALOG_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_caster_slot_dialog")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("clear_grand_button"), (1380, 700))

    def test_clear_grand_confirm_is_recognized(self):
        match = self.registry.classify(imread_unicode(CLEAR_CONFIRM_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_clear_confirm")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("confirm_button"), (1260, 832))

    def test_clear_slider_confirm_is_recognized(self):
        match = self.registry.classify(imread_unicode(CLEAR_SLIDER_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_clear_slider_confirm")
        self.assertFalse(match.ambiguous)
        self.assertGreaterEqual(match.anchors["slider_prompt"].score, 0.999)

    def test_unlocked_slider_state_is_its_own_screen(self):
        match = self.registry.classify(imread_unicode(CLEAR_SLIDER_READY_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_clear_slider_ready")
        self.assertFalse(match.ambiguous)
        # unlocked_confirm_button is the visual state cue; the actual white
        # button area (ready_confirm_button) is what must be tapped.
        self.assertEqual(match.center("ready_confirm_button"), (1258, 901))

    def test_clear_success_dialog_is_recognized(self):
        match = self.registry.classify(imread_unicode(CLEAR_SUCCESS_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_clear_success")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("close_success_button"), (960, 844))

    def test_empty_grand_caster_slot_is_recognized(self):
        match = self.registry.classify(imread_unicode(EMPTY_CASTER_SLOT_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_caster_empty")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("grand_caster_empty_slot"), (940, 590))

    def test_grand_duel_menu_overlay_is_recognized(self):
        match = self.registry.classify(imread_unicode(GRAND_DUEL_MENU_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_menu_overlay")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("party_formation_button"), (458, 876))

    def test_formation_menu_is_recognized(self):
        match = self.registry.classify(imread_unicode(FORMATION_MENU_FIXTURE))
        self.assertEqual(match.screen_id, "formation_menu")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("party_formation_row"), (1448, 251))

    def test_party_formation_is_recognized(self):
        match = self.registry.classify(imread_unicode(PARTY_FORMATION_FIXTURE))
        self.assertEqual(match.screen_id, "party_formation")
        self.assertFalse(match.ambiguous)

    def test_grand_duel_party_confirm_is_recognized(self):
        match = self.registry.classify(imread_unicode(PARTY_CONFIRM_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_party_confirm")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("empty_slot5_select"), (1425, 450))
        self.assertEqual(match.center("empty_slot6_select"), (1715, 450))

    def test_caster_servant_select_is_recognized(self):
        match = self.registry.classify(imread_unicode(SERVANT_SELECT_FIXTURE))
        self.assertEqual(match.screen_id, "servant_select_caster")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("tamamo_card"), (1208, 404))
        self.assertEqual(match.center("kongming_card"), (1448, 404))

    def test_grand_duel_party_edit_after_tamamo_is_recognized(self):
        match = self.registry.classify(imread_unicode(PARTY_EDIT_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_party_edit")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("empty_slot6_select"), (1715, 450))

    def test_second_caster_picker_is_its_own_state(self):
        match = self.registry.classify(imread_unicode(AFTER_TAMAMO_FIXTURE))
        self.assertEqual(match.screen_id, "servant_select_caster_after_tamamo")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("kongming_card"), (1448, 404))

    def test_filled_party_edit_preview_is_recognized(self):
        match = self.registry.classify(imread_unicode(PARTY_EDIT_FULL_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_party_edit_full")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("confirm_party_edit_button"), (1750, 1007))

    def test_new_team_confirmation_is_recognized(self):
        match = self.registry.classify(imread_unicode(NEW_TEAM_CONFIRM_FIXTURE))
        self.assertEqual(match.screen_id, "grand_duel_party_confirm_new_team")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("start_quest_button"), (1750, 1007))

    def test_grand_select_screen_is_recognized(self):
        match = self.registry.classify(imread_unicode(GRAND_SELECT_FIXTURE))
        self.assertEqual(match.screen_id, "grand_select_caster")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("next_candidate_arrow"), (1800, 705))

    def test_grand_select_confirm_dialog_is_recognized(self):
        match = self.registry.classify(imread_unicode(GRAND_SELECT_CONFIRM_FIXTURE))
        self.assertEqual(match.screen_id, "grand_select_caster_confirm")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("confirm_button"), (1259, 845))

    def test_grand_select_success_dialog_is_recognized(self):
        match = self.registry.classify(imread_unicode(GRAND_SELECT_SUCCESS_FIXTURE))
        self.assertEqual(match.screen_id, "grand_select_success")
        self.assertFalse(match.ambiguous)
        self.assertEqual(match.center("close_success_button"), (960, 844))

    def test_post_restore_grand_graph_is_its_own_recognized_state(self):
        match = self.registry.classify(imread_unicode(RESELECTED_GRAPH_FIXTURE))
        self.assertEqual(match.screen_id, "grand_graph_caster_reselected")
        self.assertFalse(match.ambiguous)

    def test_random_noise_is_unknown(self):
        noise = np.random.default_rng(1).integers(
            0, 256, size=(1080, 1920, 3), dtype=np.uint8
        )
        match = self.registry.classify(noise)
        self.assertIsNone(match.screen_id)
        self.assertFalse(match.ambiguous)

    def test_wrong_resolution_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.classify(np.zeros((720, 1280, 3), np.uint8))


if __name__ == "__main__":
    unittest.main()
