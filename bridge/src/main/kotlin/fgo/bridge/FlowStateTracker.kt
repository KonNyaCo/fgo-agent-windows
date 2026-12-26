package fgo.bridge

/**
 * Pure-Kotlin battle lifecycle & turn-bookkeeping state machine used by [Flow].
 *
 * Kept free of Android, OpenCV, ADB, and Dagger dependencies so every transition
 * (lazy Battle init guard, mid-battle NP false-positive filtering, raw-tap popup
 * immunity, open_cards/back roundtrip, raw-tap card turns, settlement saw_result,
 * and cross-battle session resets) can be deterministically verified offline.
 */
class FlowStateTracker(
    private val resultConfirmFrames: Int = 2,
    private val sustainedTransitionMs: Long = 2500L
) {
    var isInBattle: Boolean = false
        private set

    /** Mirrors FGA AutoBattle.storySkipPossible: disabled during active combat to prevent mid-NP false skips. */
    var storySkipPossible: Boolean = true
        private set

    /** True once startTurn() bookkeeping has run for the active command turn. */
    var turnStarted: Boolean = false
        private set

    /** True once a battle definitely ended, so the next battle starts on a fresh ScriptComponent. */
    var runEnded: Boolean = false
        private set

    /**
     * True after observing the party-wipe continue/withdraw dialog ("withdraw") while still
     * potentially continuing the same fight (leyline stone / 3 command spells). Cleared if the
     * player actually withdraws (menu/support/etc.) or once the revived turn starts.
     */
    var revivePending: Boolean = false
        private set

    /** True between open_cards and close_cards/play_cards (or returning to battle command screen). */
    var cardsOpen: Boolean = false
        private set

    /**
     * Set ONLY by high-confidence turn-leaving signals (play(), between_waves, death_animation,
     * withdraw, or sustained >= [sustainedTransitionMs] non-battle transition inside advance()).
     * Never set by a single tap()/look() returning "unknown" (e.g. skill target/cooldown popup).
     */
    var confirmedTurnLeft: Boolean = false
        private set

    /** True if the most recent advance() call processed a confirmed post-battle result/reward screen. */
    var lastAdvanceSawResult: Boolean = false
        private set

    private var resultStreak: Int = 0

    data class TurnDecision(
        val shouldResetSession: Boolean,
        val shouldReviveParty: Boolean,
        val shouldStartTurn: Boolean
    )

    companion object {
        val RESULT_SCREENS = setOf("result_bond", "result", "result_drops", "quest_reward")
        val POST_BATTLE_ONLY_SCREENS = setOf("bond10_reward", "ce_reward", "rank_up", "friend_request")
        val OUTSIDE_BATTLE_SCREENS = setOf("menu", "support", "repeat", "ap_refill")
        val COMBAT_TRANSITION_SCREENS = setOf("death_animation", "between_waves")
        const val DEFAULT_HANDLER_ABORT_COUNT = 8
        const val COMBAT_TRANSITION_MAX_COUNT = 90
        const val COMBAT_TRANSITION_STILL_ABORT = 20
    }

    /** Reset per-advance tracking at the start of every advance() call. */
    fun beginAdvance() {
        lastAdvanceSawResult = false
        resultStreak = 0
    }

    /**
     * Gate noisy post-battle / story detectors during active combat (aligned with FGA AutoBattle.kt).
     * Prevents tiny grayscale templates (e.g. 33x28 Bond10Reward @ 0.75 or StorySkip @ 0.70)
     * from misfiring during flashy NP animations and resetting the battle mid-fight.
     */
    fun canCheckScreen(name: String): Boolean = when (name) {
        "story" -> storySkipPossible
        in POST_BATTLE_ONLY_SCREENS -> !isInBattle
        else -> true
    }

    /**
     * Debounce result/reward screens inside advance() while [isInBattle] is true:
     * requires [resultConfirmFrames] consecutive polls (~0.5s apart) before treating a match
     * as real post-battle settlement. Once outside battle, confirms immediately.
     */
    fun confirmResultInAdvance(screenName: String): Boolean {
        if (screenName !in RESULT_SCREENS) {
            resultStreak = 0
            return false
        }
        if (!isInBattle) {
            lastAdvanceSawResult = true
            return true
        }
        resultStreak += 1
        if (resultStreak >= resultConfirmFrames) {
            lastAdvanceSawResult = true
            return true
        }
        return false
    }

    fun resetResultStreak() {
        resultStreak = 0
    }

    fun noteCombatAnimation() {
        if (isInBattle) {
            confirmedTurnLeft = true
        }
    }

    fun noteUnmatchedElapsed(elapsedMs: Long) {
        if (isInBattle && !cardsOpen && elapsedMs >= sustainedTransitionMs) {
            confirmedTurnLeft = true
        }
    }

    fun noteBlackOrWhiteTransition() {
        if (isInBattle) {
            confirmedTurnLeft = true
        }
    }

    /**
     * Decide whether advance() should stop repeating an auto-handled screen and hand back control.
     *
     * Loading screens never abort on count alone (bounded by advance timeout).
     * Combat transition handlers ("death_animation", "between_waves") commonly fire continuously
     * for 15-40s during enemy NP chains or break animations when only 1-2 frontline servants remain
     * alive with an empty backline; aborting after 8 polls (~4.5s) prematurely exits mid-turn.
     * They therefore only abort if the screen freezes completely or hits a high safety ceiling.
     */
    fun shouldAbortRepeatedHandler(
        screenName: String,
        consecutiveCount: Int,
        stillFrames: Int = 0
    ): Boolean = when (screenName) {
        "loading" -> false
        in COMBAT_TRANSITION_SCREENS ->
            stillFrames >= COMBAT_TRANSITION_STILL_ABORT || consecutiveCount > COMBAT_TRANSITION_MAX_COUNT
        else -> consecutiveCount > DEFAULT_HANDLER_ABORT_COUNT
    }

    /**
     * Mark that the battle has ended. Called on confirmed post-battle results or explicit
     * outside-battle decision screens (menu/support/repeat/ap_refill) and afterFarm().
     */
    fun markBattleEnded(stageInitialized: Boolean, sawResult: Boolean = false) {
        isInBattle = false
        storySkipPossible = true
        runEnded = runEnded || stageInitialized || turnStarted
        revivePending = false
        turnStarted = false
        cardsOpen = false
        confirmedTurnLeft = false
        resultStreak = 0
        if (sawResult) {
            lastAdvanceSawResult = true
        }
    }

    /** Observe a non-battle decision screen returned by screen() or advance(). */
    fun noteScreen(name: String, stageInitialized: Boolean) {
        when (name) {
            in OUTSIDE_BATTLE_SCREENS -> {
                markBattleEnded(stageInitialized = stageInitialized, sawResult = false)
            }
            "withdraw" -> {
                // Party wipe: if the player continues (leyline stone / command spells), all 6
                // servants revive back to starting formation while the same battle & turn counter
                // continue. If they instead withdraw, the next menu/support clears revivePending
                // and marks runEnded = true.
                confirmedTurnLeft = true
                revivePending = true
                turnStarted = false
                cardsOpen = false
                resultStreak = 0
            }
            "story" -> {
                // Only reachable when storySkipPossible == true (outside active combat).
                storySkipPossible = true
            }
            // Deliberately DO NOT set confirmedTurnLeft on "unknown" / "loading" / "close_dialog":
            // a skill confirmation dialog or mid-turn info popup during the same turn returns "unknown"
            // and must not double-increment turn_in_wave when returning to the command screen.
        }
    }

    /**
     * Evaluate what must happen when battle.isIdle() confirms we are on the command screen.
     *
     * @param stageIsUninitialized true when BattleState.stage == -1 (defensive guard against
     *   stale turnStarted=true ever freezing output at wave=0/turn=0).
     * @param hasHudChanged lazy HUD-diff callback, evaluated only when turnStarted is still true
     *   and confirmedTurnLeft is false (covers raw-tap card turns without advance()).
     */
    fun onCommandScreen(stageIsUninitialized: Boolean, hasHudChanged: () -> Boolean): TurnDecision {
        resultStreak = 0
        if (cardsOpen) {
            cardsOpen = false
        }
        if (turnStarted && (stageIsUninitialized || confirmedTurnLeft || hasHudChanged())) {
            turnStarted = false
        }
        if (turnStarted) {
            return TurnDecision(
                shouldResetSession = false,
                shouldReviveParty = false,
                shouldStartTurn = false
            )
        }
        val shouldReset = runEnded
        val shouldRevive = !shouldReset && revivePending
        return TurnDecision(
            shouldResetSession = shouldReset,
            shouldReviveParty = shouldRevive,
            shouldStartTurn = true
        )
    }

    fun onSessionReset() {
        isInBattle = false
        storySkipPossible = true
        turnStarted = false
        runEnded = false
        revivePending = false
        cardsOpen = false
        confirmedTurnLeft = false
        resultStreak = 0
    }

    fun onTurnStartedComplete() {
        isInBattle = true
        storySkipPossible = false
        confirmedTurnLeft = false
        revivePending = false
        turnStarted = true
        runEnded = false
        resultStreak = 0
    }

    fun onCardsOpened() {
        cardsOpen = true
    }

    fun onCardsClosed() {
        cardsOpen = false
        confirmedTurnLeft = false
    }

    fun onPlayCards() {
        cardsOpen = false
        turnStarted = false
        confirmedTurnLeft = true
        resultStreak = 0
    }

    fun onAfterFarm() {
        markBattleEnded(stageInitialized = true, sawResult = false)
        runEnded = true
    }
}
