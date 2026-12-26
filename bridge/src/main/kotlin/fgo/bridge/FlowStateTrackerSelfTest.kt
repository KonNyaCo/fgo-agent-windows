package fgo.bridge

/**
 * Offline, zero-dependency regression suite for [FlowStateTracker] & the Battle.init lazy-reset
 * contract. Compiled directly with the bridge (`gradle installDist`) and runnable with:
 *
 *   java -cp "bridge/build/install/fga-bridge/lib/<all jars>" fgo.bridge.FlowStateTrackerSelfTestKt
 */
private class FakeSession {
    var stage: Int = -1
    var turn: Int = -1
    var battleInitialized: Boolean = false
    var servants: MutableMap<Int, Int> = mutableMapOf(1 to 1, 2 to 2, 3 to 3)
    var backlineQueue: MutableList<Int> = mutableListOf(4, 5, 6)

    /** Mirrors FGA Battle.init { if (state.stage != -1) { state.nextRun(); servantTracker.nextRun() } }. */
    fun accessBattle() {
        if (!battleInitialized) {
            battleInitialized = true
            if (stage != -1) {
                stage = -1
                turn = -1
                reviveServants()
            }
        }
    }

    /** Mirrors ServantTracker.nextRun() while keeping stage/turn counters intact. */
    fun reviveServants() {
        servants = mutableMapOf(1 to 1, 2 to 2, 3 to 3)
        backlineQueue = mutableListOf(4, 5, 6)
    }

    fun startTurn(waveChanged: Boolean) {
        if (stage == -1 || waveChanged) {
            stage += 1
            turn = -1
        }
        turn += 1
    }

    val wave get() = stage + 1
    val turnInWave get() = turn + 1
}

private class FakeFlowHarness {
    val tracker = FlowStateTracker(resultConfirmFrames = 2, sustainedTransitionMs = 2500L)
    var session = FakeSession().also { it.accessBattle() }
    var hudChangedFlag = false
    var resetCount = 0
    var reviveCount = 0

    private fun resetSession() {
        session = FakeSession()
        // Mirrors the critical Flow.resetSession() fix: eagerly initialize Battle while stage == -1.
        session.accessBattle()
        tracker.onSessionReset()
        resetCount += 1
    }

    fun enterBattleCommandScreen(waveChanged: Boolean = false) {
        session.accessBattle()
        val decision = tracker.onCommandScreen(
            stageIsUninitialized = (session.stage == -1),
            hasHudChanged = { hudChangedFlag }
        )
        hudChangedFlag = false
        if (decision.shouldResetSession) {
            resetSession()
        } else if (decision.shouldReviveParty) {
            session.reviveServants()
            reviveCount += 1
        }
        if (decision.shouldStartTurn) {
            session.startTurn(waveChanged = waveChanged)
            tracker.onTurnStartedComplete()
        }
    }

    fun act() {
        enterBattleCommandScreen()
        session.accessBattle()
    }

    fun openCards() {
        enterBattleCommandScreen()
        session.accessBattle()
        tracker.onCardsOpened()
    }

    fun closeCards(alreadyOnCommandScreen: Boolean = false) {
        if (alreadyOnCommandScreen) {
            enterBattleCommandScreen()
        } else {
            check(tracker.cardsOpen) { "cards not open" }
            tracker.onCardsClosed()
        }
    }

    fun playCards() {
        check(tracker.cardsOpen) { "cards not open" }
        tracker.onPlayCards()
    }

    fun pollAdvanceScreen(screenName: String): Boolean {
        if (!tracker.canCheckScreen(screenName)) return false
        if (screenName in FlowStateTracker.RESULT_SCREENS) {
            if (tracker.confirmResultInAdvance(screenName)) {
                tracker.markBattleEnded(stageInitialized = session.stage != -1, sawResult = true)
                return true
            }
            return false
        }
        tracker.resetResultStreak()
        when (screenName) {
            "death_animation", "between_waves" -> tracker.noteCombatAnimation()
            "menu", "support", "repeat", "ap_refill", "withdraw" ->
                tracker.noteScreen(screenName, stageInitialized = session.stage != -1)
        }
        return true
    }
}

private fun assertEq(expected: Any?, actual: Any?, msg: String) {
    check(expected == actual) { "ASSERT FAILED ($msg): expected=$expected actual=$actual" }
}

private fun assertTrue(cond: Boolean, msg: String) {
    check(cond) { "ASSERT FAILED: $msg" }
}

fun runFlowStateTrackerSelfTests(): Int {
    var passed = 0

    // 1. Regression for wave=0 / turn_in_wave=0 after resetSession + act/close_cards/look
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        assertEq(1, h.session.wave, "T1 wave")
        assertEq(1, h.session.turnInWave, "T1 turn")
        // End fight cleanly and start a brand-new battle
        h.tracker.markBattleEnded(stageInitialized = true, sawResult = true)
        h.enterBattleCommandScreen()
        assertEq(1, h.resetCount, "new fight triggers 1 session reset")
        assertEq(1, h.session.wave, "new fight T1 wave")
        assertEq(1, h.session.turnInWave, "new fight T1 turn")
        // Immediate act() / openCards() / closeCards() must NEVER wipe to 0/0!
        h.act()
        assertEq(1, h.session.wave, "after act wave != 0")
        assertEq(1, h.session.turnInWave, "after act turn != 0")
        h.openCards()
        h.closeCards()
        assertEq(1, h.session.wave, "after closeCards wave != 0")
        assertEq(1, h.session.turnInWave, "after closeCards turn != 0")
        passed++
    }

    // 2. Regression for aa40fbb7: 19-turn boss fight with mid-NP false positives & backline swap
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        assertEq(1, h.session.turnInWave, "T1")
        for (turn in 1..19) {
            assertEq(1, h.session.wave, "turn $turn wave")
            assertEq(turn, h.session.turnInWave, "turn $turn count")
            if (turn == 12) {
                // Simulate servant #2 dying and backline #4 entering
                h.session.servants[2] = 4
            }
            h.act()
            assertEq(turn, h.session.turnInWave, "turn $turn after act")
            h.openCards()
            h.playCards()
            h.tracker.beginAdvance()
            // Simulate noisy single-frame false positives during NP animations:
            // bond10_reward, story, rank_up, ce_reward, friend_request, and a 1-frame result flash!
            assertTrue(!h.pollAdvanceScreen("bond10_reward"), "bond10_reward blocked in battle")
            assertTrue(!h.pollAdvanceScreen("story"), "story blocked in battle")
            assertTrue(!h.pollAdvanceScreen("rank_up"), "rank_up blocked in battle")
            assertTrue(!h.pollAdvanceScreen("ce_reward"), "ce_reward blocked in battle")
            assertTrue(!h.pollAdvanceScreen("friend_request"), "friend_request blocked in battle")
            assertTrue(!h.pollAdvanceScreen("result_bond"), "1-frame result flash must not end battle")
            h.tracker.resetResultStreak() // next frame back to NP animation
            if (turn < 19) {
                h.enterBattleCommandScreen()
            }
        }
        assertEq(0, h.resetCount, "must NEVER resetSession mid-battle")
        assertEq(4, h.session.servants[2], "backline swap 2->4 must survive NPs")
        // Now real victory settlement: 2 consecutive result_bond frames -> menu
        h.tracker.beginAdvance()
        assertTrue(!h.pollAdvanceScreen("result_bond"), "first result frame waits confirmation")
        assertTrue(h.pollAdvanceScreen("result_bond"), "second result frame confirms settlement")
        assertTrue(h.tracker.lastAdvanceSawResult, "advance records saw_result=true")
        assertTrue(h.tracker.storySkipPossible, "storySkipPossible re-enabled post-battle")
        assertTrue(h.pollAdvanceScreen("bond10_reward"), "bond10_reward allowed post-battle")
        h.pollAdvanceScreen("menu")
        assertTrue(h.tracker.runEnded, "runEnded=true after victory")
        passed++
    }

    // 3. Regression for aa40fbb7 #694: same-turn raw tap popup ("unknown") must NOT double-increment turn
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        assertEq(1, h.session.turnInWave, "T1")
        h.act()
        // Raw tap opens a skill info/target dialog -> screen() returns "unknown"
        h.tracker.noteScreen("unknown", stageInitialized = true)
        // Same turn returns to command screen (HUD unchanged)
        h.act()
        assertEq(1, h.session.turnInWave, "same-turn popup must keep turn=1")
        passed++
    }

    // 4. open_cards -> cancel/back (via tool or raw tap) must NOT double-increment turn
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        h.openCards()
        h.closeCards(alreadyOnCommandScreen = true)
        assertEq(1, h.session.turnInWave, "raw-tap cancel cards keeps turn=1")
        h.openCards()
        h.closeCards(alreadyOnCommandScreen = false)
        h.enterBattleCommandScreen()
        assertEq(1, h.session.turnInWave, "close_cards keeps turn=1")
        passed++
    }

    // 5. Raw-tap card play (without open_cards/play_cards): both sustained advance() and HUD change work
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        assertEq(1, h.session.turnInWave, "T1")
        // Path A: advance() sees sustained animation >= 2.5s
        h.tracker.beginAdvance()
        h.tracker.noteUnmatchedElapsed(3000L)
        h.enterBattleCommandScreen()
        assertEq(2, h.session.turnInWave, "raw-tap + advance increments to T2")
        // Path B: direct wait() + look() where HUD TURN text changed
        h.hudChangedFlag = true
        h.enterBattleCommandScreen()
        assertEq(3, h.session.turnInWave, "raw-tap + HUD change increments to T3")
        passed++
    }

    // 6. Multi-wave progression resets turn_in_wave to 1 on new wave
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen() // W1 T1
        h.openCards(); h.playCards()
        h.enterBattleCommandScreen(waveChanged = false) // W1 T2
        assertEq(1, h.session.wave, "W1")
        assertEq(2, h.session.turnInWave, "W1 T2")
        h.openCards(); h.playCards()
        h.pollAdvanceScreen("between_waves")
        h.enterBattleCommandScreen(waveChanged = true) // W2 T1
        assertEq(2, h.session.wave, "W2")
        assertEq(1, h.session.turnInWave, "W2 T1")
        passed++
    }

    // 7. Withdraw vs Victory distinction: withdraw -> menu must have saw_result=false
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        h.tracker.beginAdvance()
        h.pollAdvanceScreen("withdraw")
        h.pollAdvanceScreen("menu")
        assertTrue(!h.tracker.lastAdvanceSawResult, "withdraw->menu must have saw_result=false")
        assertTrue(h.tracker.runEnded, "withdraw->menu marks runEnded=true for next battle")
        passed++
    }

    // 8. Defensive guard: even if state.stage somehow becomes -1 while turnStarted=true, never freeze at 0/0
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen()
        h.session.stage = -1
        h.session.turn = -1
        h.enterBattleCommandScreen()
        assertEq(1, h.session.wave, "recovers from stage=-1 to wave=1")
        assertEq(1, h.session.turnInWave, "recovers from turn=-1 to turn=1")
        passed++
    }

    // 9. Regression for 15f22d08 P0-3: leyline-stone continue after withdraw restores servants {1:1,2:2,3:3}
    //    without resetting wave/turn counters (T9 -> T10).
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen() // T1
        for (t in 1..8) {
            h.openCards(); h.playCards(); h.enterBattleCommandScreen()
        }
        assertEq(9, h.session.turnInWave, "reached T9")
        // Deplete backline & leave only 2 servants alive (like X-A T9: {1:5, 2:6})
        h.session.servants.clear()
        h.session.servants[1] = 5
        h.session.servants[2] = 6
        h.session.backlineQueue.clear()
        h.openCards(); h.playCards()
        // Party wiped -> withdraw dialog -> user taps leyline stone continue -> back on battle T10
        h.pollAdvanceScreen("withdraw")
        assertTrue(h.tracker.revivePending, "withdraw arms revivePending")
        h.enterBattleCommandScreen()
        assertEq(0, h.resetCount, "continue must NOT resetSession")
        assertEq(1, h.reviveCount, "continue triggers servantTracker.nextRun()")
        assertEq(1, h.session.wave, "wave stays 1")
        assertEq(10, h.session.turnInWave, "turn continues smoothly T9 -> T10")
        assertEq(mapOf(1 to 1, 2 to 2, 3 to 3), h.session.servants, "servants restored to 1-2-3")
        assertEq(listOf(4, 5, 6), h.session.backlineQueue, "backline queue restored to 4-5-6")
        assertTrue(!h.tracker.revivePending, "revivePending cleared after T10 starts")
        passed++
    }

    // 10. Regression for 15f22d08 P0-3 (second continue): empty deployed map {} -> withdraw -> revive
    //     restores full frontline again, whereas genuine withdraw->menu resets session without revive.
    run {
        val h = FakeFlowHarness()
        h.enterBattleCommandScreen() // T1
        h.openCards(); h.playCards()
        h.session.servants.clear() // total wipe emptied _deployed to {}
        h.session.backlineQueue.clear()
        h.pollAdvanceScreen("withdraw")
        h.enterBattleCommandScreen() // T2 revived
        assertEq(2, h.session.turnInWave, "turn increments to T2 after revive")
        assertEq(mapOf(1 to 1, 2 to 2, 3 to 3), h.session.servants, "empty map restored on 2nd revive")
        // Now genuinely retreat: withdraw -> menu -> next battle must resetSession, NOT revive
        h.pollAdvanceScreen("withdraw")
        h.pollAdvanceScreen("menu")
        assertTrue(!h.tracker.revivePending, "menu clears revivePending")
        assertTrue(h.tracker.runEnded, "menu sets runEnded")
        h.enterBattleCommandScreen()
        assertEq(1, h.resetCount, "next fight after genuine retreat resets session")
        assertEq(1, h.reviveCount, "genuine retreat does not trigger revive")
        assertEq(1, h.session.turnInWave, "new fight restarts at T1")
        passed++
    }

    // 11. Regression for 15f22d08 P0-2: 1-2 surviving servants during long enemy NP / break animations
    //     must not abort advance() on poll 9 (~4.5s) as "death_animation".
    run {
        val t = FlowStateTracker()
        assertTrue(!t.shouldAbortRepeatedHandler("loading", 50, 50), "loading never aborts on count")
        assertTrue(!t.shouldAbortRepeatedHandler("death_animation", 9, 0), "active death_animation at poll 9 continues")
        assertTrue(!t.shouldAbortRepeatedHandler("death_animation", 40, 2), "active 20s enemy NP animation continues")
        assertTrue(t.shouldAbortRepeatedHandler("death_animation", 10, 20), "frozen death_animation aborts after still threshold")
        assertTrue(t.shouldAbortRepeatedHandler("death_animation", 91, 0), "safety ceiling still caps runaway loop")
        assertTrue(!t.shouldAbortRepeatedHandler("between_waves", 15, 0), "long wave transition continues")
        assertTrue(!t.shouldAbortRepeatedHandler("connection_retry", 8, 0), "normal handler allowed up to 8")
        assertTrue(t.shouldAbortRepeatedHandler("connection_retry", 9, 0), "normal handler aborts above 8")
        passed++
    }

    return passed
}

fun main() {
    val count = runFlowStateTrackerSelfTests()
    println("FlowStateTrackerSelfTest: $count/11 tests passed")
}
