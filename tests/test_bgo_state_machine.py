from pathlib import Path
import unittest

import numpy as np

from fgo_agent.bgo.registry import ScreenRegistry, imread_unicode
from fgo_agent.bgo.state_machine import BgoStateMachine

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "screens"


class StateMachineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sm = BgoStateMachine(ScreenRegistry())
        cls.image = imread_unicode(FIXTURES / "grand_duel_caster_list.png")

    def test_known_list_offers_vii_and_leave_candidates(self):
        match, actions = self.sm.step(self.image)
        self.assertEqual(match.screen_id, "grand_duel_caster_list")
        self.assertEqual([a.action_id for a in actions],
                         ["open_quest_vii", "leave_grand_duel_list"])
        self.assertEqual(actions[0].anchor, "quest_vii_label")
        self.assertEqual(actions[0].center, match.center("quest_vii_label"))

    def test_unknown_offers_no_action(self):
        match, actions = self.sm.step(np.zeros((1080, 1920, 3), np.uint8))
        self.assertIsNone(match.screen_id)
        self.assertEqual(actions, ())

    def test_class_select_offers_grand_formation_action(self):
        image = imread_unicode(FIXTURES / "grand_duel_class_select.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_caster_select")
        self.assertEqual([a.action_id for a in actions],
                         ["open_grand_formation", "open_duel_menu", "enter_grand_duel"])
        self.assertEqual(actions[0].anchor, "formation_button")
        self.assertEqual(actions[1].anchor, "menu_button")
        self.assertEqual(actions[1].center, (1780, 980))
        self.assertEqual(actions[2].center, (1530, 837))

    def test_confirmation_offers_only_start_button_candidate(self):
        image = imread_unicode(FIXTURES / "grand_duel_caster_vii_confirm.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_caster_vii_confirm")
        self.assertEqual([a.action_id for a in actions], ["confirm_start_quest"])
        self.assertEqual(actions[0].center, (1255, 827))

    def test_duel_menu_overlay_offers_party_formation(self):
        image = imread_unicode(FIXTURES / "grand_duel_menu_overlay.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_menu_overlay")
        self.assertEqual([a.action_id for a in actions],
                         ["open_party_formation", "close_duel_menu_back"])
        self.assertEqual(actions[0].center, (458, 876))
        self.assertEqual(actions[1].kind, "back")

    def test_formation_menu_offers_party_list(self):
        image = imread_unicode(FIXTURES / "formation_menu.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "formation_menu")
        self.assertEqual([a.action_id for a in actions],
                         ["open_party_list", "leave_formation_menu"])
        self.assertEqual(actions[0].center, (1448, 251))
        self.assertEqual(actions[1].kind, "back")

    def test_party_formation_offers_only_back_for_now(self):
        image = imread_unicode(FIXTURES / "party_formation.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "party_formation")
        self.assertEqual([a.action_id for a in actions], ["leave_party_formation"])
        self.assertEqual(actions[0].kind, "back")

    def test_grand_duel_party_confirm_offers_two_empty_slots(self):
        image = imread_unicode(FIXTURES / "grand_duel_party_confirm.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_party_confirm")
        self.assertEqual([a.action_id for a in actions],
                         ["select_empty_slot5", "select_empty_slot6"])
        self.assertEqual([a.center for a in actions],
                         [(1425, 450), (1715, 450)])

    def test_caster_servant_select_offers_tamamo_and_kongming(self):
        image = imread_unicode(FIXTURES / "servant_select_caster.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "servant_select_caster")
        self.assertEqual([a.action_id for a in actions],
                         ["select_tamamo_card", "select_kongming_card"])
        self.assertEqual([a.center for a in actions],
                         [(1208, 404), (1448, 404)])

    def test_party_edit_with_tamamo_offers_empty_slot6(self):
        image = imread_unicode(FIXTURES / "grand_duel_party_edit.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_party_edit")
        self.assertEqual([a.action_id for a in actions], ["select_empty_slot6"])
        self.assertEqual(actions[0].center, (1715, 450))

    def test_second_caster_picker_offers_kongming(self):
        image = imread_unicode(FIXTURES / "servant_select_caster_after_tamamo.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "servant_select_caster_after_tamamo")
        self.assertEqual([a.action_id for a in actions], ["select_kongming_card"])
        self.assertEqual(actions[0].center, (1448, 404))

    def test_filled_party_edit_offers_confirm_party_edit(self):
        image = imread_unicode(FIXTURES / "grand_duel_party_edit_full.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_party_edit_full")
        self.assertEqual([a.action_id for a in actions], ["confirm_party_edit"])
        self.assertEqual(actions[0].center, (1750, 1007))

    def test_new_team_confirmation_offers_start_vii(self):
        image = imread_unicode(FIXTURES / "grand_duel_party_confirm_new_team.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_party_confirm_new_team")
        self.assertEqual([a.action_id for a in actions], ["start_grand_duel_vii"])
        self.assertEqual(actions[0].center, (1750, 1007))

    def test_loaded_support_select_offers_scroll_and_leave(self):
        image = imread_unicode(FIXTURES / "grand_duel_support_select.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_support_select")
        self.assertEqual([a.action_id for a in actions],
                         ["leave_support_select", "select_top_support",
                          "scroll_support_list_down"])
        leave = actions[0]
        self.assertEqual((leave.kind, leave.center), ("tap", (132, 72)))
        select = actions[1]
        self.assertEqual(select.center, (950, 435))
        scroll = actions[2]
        self.assertEqual(scroll.kind, "swipe")
        self.assertEqual((scroll.start, scroll.end), ((960, 850), (960, 300)))

    def test_scheherazade_support_row_offers_select_action(self):
        image = imread_unicode(FIXTURES / "grand_duel_support_select_scheherazade.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_duel_support_select")
        ids = [a.action_id for a in actions]
        self.assertIn("select_scheherazade_support", ids)
        self.assertIn("scroll_support_list_down", ids)
        chosen = next(a for a in actions if a.action_id == "select_scheherazade_support")
        self.assertEqual(chosen.center, (695, 540))

    def test_grand_graph_offers_grand_caster_slot_candidate(self):
        image = imread_unicode(FIXTURES / "grand_graph.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph")
        self.assertEqual([a.action_id for a in actions], ["open_grand_caster_slot"])
        self.assertEqual(actions[0].center, (940, 590))

    def test_grand_caster_slot_dialog_offers_clear_grand(self):
        image = imread_unicode(FIXTURES / "grand_graph_caster_slot_dialog.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph_caster_slot_dialog")
        self.assertEqual([a.action_id for a in actions], ["open_clear_grand"])
        self.assertEqual(actions[0].center, (1380, 700))

    def test_clear_grand_confirm_offers_confirm_action(self):
        image = imread_unicode(FIXTURES / "grand_graph_clear_confirm.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph_clear_confirm")
        self.assertEqual([a.action_id for a in actions], ["confirm_clear_grand"])
        self.assertEqual(actions[0].center, (1260, 832))

    def test_slider_confirm_offers_only_the_drag_candidate(self):
        image = imread_unicode(FIXTURES / "grand_graph_clear_slider_confirm.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph_clear_slider_confirm")
        self.assertEqual([a.action_id for a in actions], ["drag_clear_slider_to_end"])
        self.assertEqual(actions[0].kind, "swipe")
        self.assertEqual((actions[0].start, actions[0].end), ((555, 776), (1345, 778)))

    def test_unlocked_slider_offers_final_confirm_only(self):
        image = imread_unicode(FIXTURES / "grand_graph_clear_slider_ready.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph_clear_slider_ready")
        self.assertEqual([a.action_id for a in actions], ["confirm_clear_grand_final"])
        self.assertEqual(actions[0].center, (1258, 901))

    def test_clear_success_offers_close(self):
        image = imread_unicode(FIXTURES / "grand_graph_clear_success.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph_clear_success")
        self.assertEqual([a.action_id for a in actions], ["close_clear_success"])
        self.assertEqual(actions[0].center, (960, 844))

    def test_empty_caster_slot_offers_choose_new_grand_caster(self):
        image = imread_unicode(FIXTURES / "grand_graph_caster_empty.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_graph_caster_empty")
        self.assertEqual([a.action_id for a in actions], ["choose_new_grand_caster"])
        self.assertEqual(actions[0].center, (940, 590))

    def test_grand_select_offers_next_candidate(self):
        image = imread_unicode(FIXTURES / "grand_select_caster.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_select_caster")
        self.assertEqual([a.action_id for a in actions],
                         ["next_grand_candidate", "confirm_grand_candidate"])
        self.assertEqual(actions[0].center, (1800, 705))
        self.assertEqual(actions[1].center, (950, 955))

    def test_grand_select_confirm_offers_final_confirm_action(self):
        image = imread_unicode(FIXTURES / "grand_select_caster_confirm.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_select_caster_confirm")
        self.assertEqual([a.action_id for a in actions], ["confirm_grand_selection_final"])
        self.assertEqual(actions[0].center, (1259, 845))

    def test_grand_select_success_offers_close(self):
        image = imread_unicode(FIXTURES / "grand_select_success.png")
        match, actions = self.sm.step(image)
        self.assertEqual(match.screen_id, "grand_select_success")
        self.assertEqual([a.action_id for a in actions], ["close_select_success"])
        self.assertEqual(actions[0].center, (960, 844))


if __name__ == "__main__":
    unittest.main()
