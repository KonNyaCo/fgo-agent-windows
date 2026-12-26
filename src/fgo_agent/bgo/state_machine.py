"""Deterministic BGO navigation state machine (skeleton).

Only screens that have been visually verified enter this module.  An unknown
screen does not produce an action: the caller must stop instead of letting an
LLM guess a tap coordinate.

The actions returned here are *candidates*.  The executor is responsible for
calling the game and then verifying the observed screen changed as intended.
No GUI action is executed by this module.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .registry import ScreenMatch, ScreenRegistry, default_registry


@dataclass(frozen=True)
class ActionCandidate:
    action_id: str
    screen_id: str
    kind: str = "tap"
    anchor: str | None = None
    center: tuple[int, int] | None = None
    start: tuple[int, int] | None = None
    end: tuple[int, int] | None = None
    duration_ms: int = 300


# screen id -> (action id, anchor) pairs that are safe to offer for that screen.
ALLOWED_ACTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "grand_duel_caster_list": (
        ("open_quest_vii", "quest_vii_label"),
        ("leave_grand_duel_list", "back_button"),
    ),
    "grand_duel_caster_vii_confirm": (
        ("confirm_start_quest", "start_button"),
    ),
    "grand_duel_caster_select": (
        ("open_grand_formation", "formation_button"),
        ("open_duel_menu", "menu_button"),
        ("enter_grand_duel", "challenge_button"),
    ),
    "grand_duel_menu_overlay": (
        ("open_party_formation", "party_formation_button"),
    ),
    "formation_menu": (
        ("open_party_list", "party_formation_row"),
    ),
    "grand_duel_party_confirm": (
        ("select_empty_slot5", "empty_slot5_select"),
        ("select_empty_slot6", "empty_slot6_select"),
    ),
    "servant_select_caster": (
        ("select_tamamo_card", "tamamo_card"),
        ("select_kongming_card", "kongming_card"),
    ),
    "grand_duel_party_edit": (
        ("select_empty_slot6", "empty_slot6_select"),
    ),
    "servant_select_caster_after_tamamo": (
        ("select_kongming_card", "kongming_card"),
    ),
    "grand_duel_party_edit_full": (
        ("confirm_party_edit", "confirm_party_edit_button"),
    ),
    "grand_duel_party_confirm_new_team": (
        ("start_grand_duel_vii", "start_quest_button"),
    ),
    "grand_graph": (
        ("open_grand_caster_slot", "grand_caster_slot"),
    ),
    "grand_graph_caster_empty": (
        ("choose_new_grand_caster", "grand_caster_empty_slot"),
    ),
    "grand_select_caster": (
        ("next_grand_candidate", "next_candidate_arrow"),
        ("confirm_grand_candidate", "confirm_candidate_button"),
    ),
    "grand_select_caster_confirm": (
        ("confirm_grand_selection_final", "confirm_button"),
    ),
    "grand_select_success": (
        ("close_select_success", "close_success_button"),
    ),
    "grand_graph_caster_slot_dialog": (
        ("open_clear_grand", "clear_grand_button"),
    ),
    "grand_graph_clear_confirm": (
        ("confirm_clear_grand", "confirm_button"),
    ),
    "grand_graph_clear_slider_ready": (
        ("confirm_clear_grand_final", "ready_confirm_button"),
    ),
    "grand_graph_clear_success": (
        ("close_clear_success", "close_success_button"),
    ),
    "grand_duel_support_select": (
        ("leave_support_select", "back_button"),
        ("select_top_support", "top_support_row"),
        ("select_scheherazade_support", "scheherazade_support_row"),
    ),
}

# Gesture candidates are screen-specific and only offered after the screen is
# uniquely identified.  Support list rows occupy roughly y=270..1050.
SWIPE_ACTIONS: dict[str, tuple[ActionCandidate, ...]] = {
    "grand_duel_support_select": (
        ActionCandidate(
            "scroll_support_list_down", "grand_duel_support_select", kind="swipe",
            start=(960, 850), end=(960, 300), duration_ms=400,
        ),
    ),
    "grand_graph_clear_slider_confirm": (
        ActionCandidate(
            "drag_clear_slider_to_end", "grand_graph_clear_slider_confirm", kind="swipe",
            start=(555, 776), end=(1345, 778), duration_ms=700,
        ),
    ),
}

# Android's system Back is offered only on navigation screens where it was
# observed to be a pure "leave" action (no resource consumption).
BACK_ACTIONS: dict[str, tuple[ActionCandidate, ...]] = {
    "party_formation": (
        ActionCandidate("leave_party_formation", "party_formation", kind="back"),
    ),
    "formation_menu": (
        ActionCandidate("leave_formation_menu", "formation_menu", kind="back"),
    ),
    "grand_duel_menu_overlay": (
        ActionCandidate("close_duel_menu_back", "grand_duel_menu_overlay", kind="back"),
    ),
}


class BgoStateMachine:
    def __init__(self, registry: ScreenRegistry | None = None) -> None:
        self.registry = registry or default_registry()

    def observe(self, image: np.ndarray) -> ScreenMatch:
        return self.registry.classify(image)

    @staticmethod
    def candidate_actions(match: ScreenMatch) -> tuple[ActionCandidate, ...]:
        if match.screen_id is None or match.ambiguous:
            return ()
        out = []
        for action_id, anchor in ALLOWED_ACTIONS.get(match.screen_id, ()):
            center = match.center(anchor)
            if center is not None:
                out.append(ActionCandidate(action_id, match.screen_id, anchor=anchor, center=center))
        out.extend(SWIPE_ACTIONS.get(match.screen_id, ()))
        out.extend(BACK_ACTIONS.get(match.screen_id, ()))
        return tuple(out)

    def step(self, image: np.ndarray) -> tuple[ScreenMatch, tuple[ActionCandidate, ...]]:
        match = self.observe(image)
        return match, self.candidate_actions(match)
