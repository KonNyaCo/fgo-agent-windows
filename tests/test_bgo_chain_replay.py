"""Offline replay of the real state-machine chain traversed on 2026-12-23.

Each image is a real program-captured before/after screenshot stored in
evidence/live_steps.  No game interaction happens here.
"""
from pathlib import Path
import unittest

from fgo_agent.bgo.registry import ScreenRegistry, imread_unicode

ROOT = Path(__file__).resolve().parents[1]

# (expected screen, screenshot relative to fgo-agent root)
CHAIN = [
    ("grand_duel_caster_list", "tests/fixtures/screens/grand_duel_caster_list.png"),
    ("grand_duel_caster_vii_confirm", "evidence/live_steps/round2_open_quest_vii/after.png"),
    ("grand_duel_support_select", "evidence/live_steps/round2_support_select_loaded/screen.png"),
    ("grand_duel_caster_list", "evidence/live_steps/round2_leave_support_select1/after.png"),
    ("grand_duel_caster_select", "evidence/live_steps/round2_leave_grand_duel_list1/after.png"),
    ("grand_graph", "evidence/live_steps/round2_open_grand_formation/after.png"),
    ("grand_graph_caster_slot_dialog", "evidence/live_steps/round2_open_grand_caster_slot/after.png"),
    ("grand_graph_clear_confirm", "evidence/live_steps/round2_open_clear_grand/after.png"),
    ("grand_graph_clear_slider_confirm", "evidence/live_steps/round2_confirm_clear_grand/after.png"),
    ("grand_graph_clear_slider_ready", "evidence/live_steps/round2_drag_clear_slider/after.png"),
    ("grand_graph_clear_success", "evidence/live_steps/round2_confirm_clear_grand_final3/after.png"),
    ("grand_graph_caster_empty", "evidence/live_steps/round2_close_clear_success/after.png"),
    ("grand_select_caster", "evidence/live_steps/round2_choose_new_grand_caster/after.png"),
    ("grand_select_caster_confirm", "evidence/live_steps/round2_restore_hans_grand/after.png"),
    ("grand_select_success", "evidence/live_steps/round2_restore_hans_grand_final/settled.png"),
    ("grand_graph_caster_reselected", "evidence/live_steps/round2_close_select_success/after.png"),
    # Round 3: the correct Grand Duel party flow (not Grand Graph).
    ("grand_duel_caster_select", "evidence/live_steps/round3_leave_formation_menu/after.png"),
    ("grand_duel_menu_overlay", "evidence/live_steps/round3_open_duel_menu/after.png"),
    ("formation_menu", "evidence/live_steps/round3_open_party_formation/after.png"),
    ("party_formation", "evidence/live_steps/round3_open_party_list/after.png"),
    ("formation_menu", "evidence/live_steps/round3_leave_party_formation/after.png"),
    ("grand_duel_caster_select", "evidence/live_steps/round3_leave_formation_menu/after.png"),
    ("grand_duel_caster_list", "evidence/live_steps/round3_enter_grand_duel/after.png"),
    ("grand_duel_caster_vii_confirm", "evidence/live_steps/round3_open_quest_vii/after.png"),
    ("grand_duel_support_select", "evidence/live_steps/round3_confirm_start_quest/after.png"),
    ("grand_duel_party_confirm", "evidence/live_steps/round3_select_top_support/after.png"),
    ("servant_select_caster", "evidence/live_steps/round3_select_empty_slot5/after.png"),
    ("grand_duel_party_edit", "evidence/live_steps/round3_select_tamamo_card/after.png"),
    ("servant_select_caster_after_tamamo", "evidence/live_steps/round3_select_empty_slot6/after.png"),
    ("grand_duel_party_edit_full", "evidence/live_steps/round3_select_kongming_card/after.png"),
    ("grand_duel_party_confirm_new_team", "evidence/live_steps/round3_confirm_party_edit/after.png"),
]


class ChainReplayTests(unittest.TestCase):
    def test_entire_recorded_chain_replays_unambiguously(self):
        registry = ScreenRegistry()
        for i, (expected, rel) in enumerate(CHAIN):
            with self.subTest(i=i, expected=expected):
                path = ROOT / rel
                self.assertTrue(path.exists(), f"missing replay screenshot: {rel}")
                match = registry.classify(imread_unicode(path))
                self.assertEqual(match.screen_id, expected)
                self.assertFalse(match.ambiguous)


if __name__ == "__main__":
    unittest.main()
