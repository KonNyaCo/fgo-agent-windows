package fgo.bridge

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.isInSupport
import io.github.fate_grand_automata.scripts.entrypoints.isInventoryFull
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.GameServers
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.models.AutoSkillAction
import io.github.fate_grand_automata.scripts.models.AutoSkillCommand
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.ParsedCard
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import org.opencv.core.Core
import org.opencv.core.Mat
import org.opencv.imgproc.Imgproc
import java.io.FileOutputStream
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/**
 * Turn-by-turn play on top of FGA's modules. The agent decides what to do; FGA's code decides
 * when the game is ready, how each action is performed, and how to get through the screens in
 * between turns.
 *
 * Each new battle gets a fresh [ScriptComponent] so [ServantTracker]'s cached face/check
 * templates never bleed from an earlier party into a different party.
 */
class Flow(private val app: BridgeComponent) : AutoCloseable {
    private var session: ScriptComponent = app.scriptComponent()
    private val tracker = FlowStateTracker()

    private val api get() = session.api()
    private val battle get() = session.battle()
    private val caster get() = session.caster()
    private val servantTracker get() = session.servantTracker()
    private val stageTracker get() = session.stageTracker()
    private val state get() = session.state()
    private val connectionRetry get() = session.connectionRetry()
    private val withdraw get() = session.withdraw()

    /** Thresholded white-text snapshot of the top-right BATTLE/TURN HUD bar for the active turn. */
    private var turnHudSnapshot: Pattern? = null

    /** True if the most recent advance() call processed a confirmed post-battle result/reward screen. */
    val lastAdvanceSawResult: Boolean
        @Synchronized get() = tracker.lastAdvanceSawResult

    init {
        // Eagerly construct @ScriptScope Battle while state.stage == -1 so Battle.init's
        // resetState() never fires lazily after startTurn() advances stage to 0.
        session.battle()
    }

    private class Screen(val name: String, val check: IFgoAutomataApi.() -> Boolean, val handle: (IFgoAutomataApi.() -> Unit)?)

    // Not FGA's: its loop just keeps polling through loading screens, but advance() has to tell
    // a loading screen apart from a still screen that waits for the agent. Cut from JP screens.
    private val loadingTexts = listOf("loading.png", "connecting.png").map { name ->
        Flow::class.java.getResourceAsStream("/$name")!!.use { CvPattern(it, isColor = false, tag = name) }
    }
    private val loadingRegion = Region(1760, 1280, 800, 160)

    // Same order as AutoBattle.loop(); a null handler means the agent decides.
    // Post-battle-only & story detectors are gated via tracker.canCheckScreen() so flashy
    // mid-battle NP animations cannot misfire tiny templates and reset battle state.
    private val screens = listOf(
        Screen("connection_retry", { connectionRetry.needsToRetry() }, { connectionRetry.retry() }),
        Screen("loading", { loadingTexts in loadingRegion }, { }),
        Screen("battle", { battle.isIdle() }, null),
        Screen("menu", { images[Images.Menu] in locations.menuScreenRegion }, null),
        Screen("result_bond", { images[Images.Bond] in locations.resultBondRegion }, { handleResult() }),
        Screen("result", { isInResult() }, { handleResult() }),
        Screen("result_drops", { images[Images.MatRewards] in locations.resultMatRewardsRegion }, {
            locations.resultMatRewardsRegion.click()
        }),
        Screen("quest_reward", { images[Images.QuestReward] in locations.resultQuestRewardRegion }, {
            locations.resultClick.click()
        }),
        Screen("support", { isInSupport() }, null),
        Screen("repeat", { findRepeatButton() != null }, null),
        Screen("close_dialog", {
            images[Images.Close] in locations.ordealCallOutOfPodsRegion ||
                images[Images.Close] in locations.interludeEndScreenClose
        }, null),
        Screen("withdraw", { withdraw.needsToWithdraw() }, null),
        Screen("story", { locations.menuStorySkipRegion.exists(images[Images.StorySkip], similarity = 0.7) }, { skipStory() }),
        Screen("friend_request", { images[Images.SupportExtra] in locations.resultFriendRequestRegion }, {
            locations.resultFriendRequestRejectClick.click()
        }),
        Screen("bond10_reward", {
            locations.resultCeRewardRegion.exists(images[Images.Bond10Reward], similarity = 0.75)
        }, {
            locations.scriptArea.center.click()
        }),
        Screen("ce_reward", { images[Images.CEDetails] in locations.resultCeRewardDetailsRegion }, {
            locations.resultCeRewardCloseClick.click()
        }),
        Screen("death_animation", { isDeathAnimation() }, {
            tracker.noteCombatAnimation()
            locations.battle.battleSafeMiddleOfScreenClick.click()
        }),
        Screen("rank_up", { images[Images.RankUp] in locations.rankUpRegion }, {
            locations.middleOfScreenClick.click()
        }),
        Screen("between_waves", { tracker.isInBattle && locations.npStartedRegion.isBlack() }, {
            tracker.noteCombatAnimation()
            locations.battle.battleSafeMiddleOfScreenClick.click()
        }),
        Screen("ap_refill", { images[Images.Stamina] in locations.staminaScreenRegion }, null),
        Screen("inventory_full", { isInventoryFull() }, null),
    )

    private val loopOnly = setOf(
        "death_animation", "between_waves", "bond10_reward", "ce_reward", "rank_up", "friend_request"
    )

    private fun IFgoAutomataApi.isInResult() = listOf(
        images[Images.Result] to locations.resultScreenRegion,
        images[Images.MasterLevelUp] to locations.resultMasterLvlUpRegion,
        images[Images.MasterExp] to locations.resultMasterExpRegion
    ).any { (image, region) -> image in region }

    private fun IFgoAutomataApi.isDeathAnimation() =
        tracker.isInBattle && FieldSlot.list
            .map { locations.battle.servantPresentRegion(it) }
            .count { it.exists(images[Images.ServantExist], similarity = 0.70) } in 1..2

    private fun IFgoAutomataApi.findRepeatButton() =
        locations.continueRegion.find(images[Images.Repeat])
            ?: if (prefs.gameServer is GameServer.Jp)
                locations.continueRegion.find(images[Images.Repeat, GameServers.default])
            else null

    private fun clearTurnHudSnapshot() {
        turnHudSnapshot?.close()
        turnHudSnapshot = null
    }

    private fun markBattleEnded(sawResult: Boolean = false) {
        tracker.markBattleEnded(stageInitialized = state.stage != -1, sawResult = sawResult)
        clearTurnHudSnapshot()
    }

    private fun IFgoAutomataApi.handleResult() {
        locations.resultClick.click(15)
    }

    private fun IFgoAutomataApi.skipStory() {
        locations.menuStorySkipClick.click()
        0.5.seconds.wait()
        locations.menuStorySkipYesClick.click()
    }

    /**
     * Replace the per-battle FGA ScriptComponent so ServantTracker's checkImages /
     * faceCardImages / supportSlot and StageTracker's stageCountSnapshot are completely clean
     * for the next battle (even when switching to a different party).
     */
    private fun resetSession() {
        clearTurnHudSnapshot()
        val old = session
        try { old.servantTracker().close() } catch (_: Exception) {}
        try { old.screenshots().close() } catch (_: Exception) {}
        session = app.scriptComponent()
        // CRITICAL: Warm up Dagger @ScriptScope Battle while state.stage == -1.
        // Otherwise Battle.init { resetState() } runs lazily on the next battle.isIdle() call
        // AFTER startTurn() incremented stage to 0, wiping wave/turn back to 0/0!
        session.battle()
        tracker.onSessionReset()
    }

    /**
     * Top-right BATTLE + ENEMY + TURN HUD strip (white text extracted via threshold).
     * Extended across the top-right bar so CN/JP "TURN / 回合数" digits to the right of
     * BATTLE 1/1 are included without overflowing scriptArea.
     */
    private fun IFgoAutomataApi.turnHudRegion(): Region {
        val sc = locations.battle.master.stageCountRegion
        val maxWidth = (locations.scriptArea.right - sc.x - 20).coerceAtLeast(sc.width)
        val width = minOf(680, maxWidth)
        return Region(sc.x, sc.y, width, sc.height)
    }

    private fun isConstantMat(pattern: Pattern): Boolean {
        if (pattern !is CvPattern || pattern.mat.empty()) return true
        if (pattern.mat.channels() != 1) return false
        val mm = Core.minMaxLoc(pattern.mat)
        return mm.maxVal <= mm.minVal
    }

    private fun IFgoAutomataApi.captureTurnHudSnapshot() {
        clearTurnHudSnapshot()
        try {
            val snap = turnHudRegion().getPattern("TURN-HUD").use { raw ->
                raw.threshold(0.70)
            }
            if (isConstantMat(snap)) {
                snap.close()
                turnHudSnapshot = null
            } else {
                turnHudSnapshot = snap
            }
        } catch (_: Exception) {
            turnHudSnapshot = null
        }
    }

    private fun IFgoAutomataApi.hasTurnHudChanged(): Boolean {
        val prev = turnHudSnapshot ?: return false
        return try {
            turnHudRegion().getPattern("TURN-HUD-NOW").use { raw ->
                raw.threshold(0.70).use { cur ->
                    // Zero-variance binary images yield TM_CCOEFF_NORMED == 0.0; fail closed
                    // (false) rather than falsely double-incrementing the turn counter.
                    if (isConstantMat(prev) || isConstantMat(cur)) {
                        false
                    } else {
                        !prev.findMatches(cur, 0.94).any()
                    }
                }
            }
        } catch (_: Exception) {
            false
        }
    }

    /**
     * Pure read-only screen detection with ZERO state mutations and ZERO screen clicks.
     * Safe for the background farm() watchdog thread.
     */
    @Synchronized
    fun peekScreen(): String = with(api) {
        useSameSnapIn {
            screens.firstOrNull {
                it.name !in loopOnly && tracker.canCheckScreen(it.name) && it.check(this)
            }?.name ?: "unknown"
        }
    }

    /**
     * Which screen is up, without clicking menus. Updates battle turn bookkeeping when the
     * battle command screen is present (so look() reports current wave/turn/servants).
     */
    @Synchronized
    fun screen(): String {
        val idle = with(api) { battle.isIdle() }
        if (idle) {
            onCommandScreen()
            return "battle"
        }
        if (tracker.cardsOpen) {
            return "cards"
        }
        val name = with(api) {
            useSameSnapIn {
                screens.firstOrNull {
                    it.name !in loopOnly && tracker.canCheckScreen(it.name) && it.check(this)
                }?.name ?: "unknown"
            }
        }
        noteScreen(name)
        return name
    }

    /** Update battle lifecycle flags when observing non-battle screens. */
    private fun noteScreen(name: String) {
        tracker.noteScreen(name, stageInitialized = state.stage != -1)
        if (name in FlowStateTracker.OUTSIDE_BATTLE_SCREENS || name == "withdraw") {
            clearTurnHudSnapshot()
        }
    }

    /**
     * Reconcile state once battle.isIdle() confirms the command screen is up, resetting the
     * Dagger ScriptComponent only when a previous battle genuinely ended and running startTurn()
     * whenever a new turn has started.
     */
    private fun onCommandScreen() {
        val decision = with(api) {
            tracker.onCommandScreen(
                stageIsUninitialized = (state.stage == -1),
                hasHudChanged = { hasTurnHudChanged() }
            )
        }
        if (decision.shouldResetSession) {
            resetSession()
        } else if (decision.shouldReviveParty) {
            // Party-wipe continue (leyline stone / 3 command spells) revives all 6 servants back
            // to frontline 1-3 and backline queue 4-6 while preserving wave/turn counters.
            servantTracker.nextRun()
        }
        if (decision.shouldStartTurn) {
            startTurn()
        }
    }

    /** The agent can reach a battle through look() as well as advance(), so act/cards set up the turn too. */
    private fun requireCommandScreen() {
        val idle = with(api) { battle.isIdle() }
        if (idle) {
            onCommandScreen()
            return
        }
        require(!tracker.cardsOpen) { "the card screen is open: play_cards or close_cards first" }
        error("not on the battle command screen")
    }

    /**
     * Run FGA's loop, handling the in-between screens, until the agent has something to decide.
     * Returns the decision screen; "unknown" when nothing matches and the picture has settled.
     */
    @Synchronized
    fun advance(timeoutSeconds: Int, fixed: Boolean = false): String {
        tracker.beginAdvance()
        val deadline = TimeSource.Monotonic.markNow() + timeoutSeconds.seconds
        var previous: Pattern? = null
        var transitionPrev: Pattern? = null
        var stillFor = 0
        var transitionStillFor = 0
        var unmatchedSince = TimeSource.Monotonic.markNow()
        var lastHandled: String? = null
        var handledInARow = 0
        try {
            while (deadline.hasNotPassedNow()) {
                val match = with(api) {
                    useSameSnapIn {
                        screens.firstOrNull { tracker.canCheckScreen(it.name) && it.check(this) }
                    }
                }
                // A fixed route never skips story or confirms a network retry.
                if (fixed && match?.name in setOf("story", "connection_retry")) return match!!.name
                if (match != null) {
                    stillFor = 0
                    unmatchedSince = TimeSource.Monotonic.markNow()
                }
                if (match == null || match.name !in FlowStateTracker.COMBAT_TRANSITION_SCREENS) {
                    transitionStillFor = 0
                    transitionPrev?.close()
                    transitionPrev = null
                }
                when {
                    // Black (fades, wave changes) and white (NP flashes) are transitions,
                    // never something to decide on.
                    match == null && with(api) { locations.scriptArea.isBlack() || locations.scriptArea.isWhite() } -> {
                        tracker.resetResultStreak()
                        tracker.noteBlackOrWhiteTransition()
                        stillFor = 0
                        unmatchedSince = TimeSource.Monotonic.markNow()
                    }
                    match == null -> {
                        tracker.resetResultStreak()
                        tracker.noteUnmatchedElapsed(unmatchedSince.elapsedNow().inWholeMilliseconds)
                        val now = with(api) { locations.scriptArea.getPattern("settle") }
                        stillFor = if (previous?.findMatches(now, 0.98)?.any() == true) stillFor + 1 else 0
                        previous?.close()
                        previous = now
                        val settled = stillFor >= if (tracker.isInBattle) 20 else 3
                        val idleTooLong = !tracker.isInBattle && unmatchedSince.elapsedNow() > 8.seconds
                        if (settled || idleTooLong) return "unknown"
                    }
                    match.name in FlowStateTracker.RESULT_SCREENS -> {
                        // Require 2 consecutive polls while in battle so a 1-frame NP flash
                        // never triggers markBattleEnded() mid-fight.
                        if (tracker.confirmResultInAdvance(match.name)) {
                            markBattleEnded(sawResult = true)
                            handledInARow = if (match.name == lastHandled) handledInARow + 1 else 1
                            lastHandled = match.name
                            if (tracker.shouldAbortRepeatedHandler(match.name, handledInARow)) return match.name
                            with(api) {
                                if (fixed && match.name in setOf("result", "result_bond"))
                                    locations.resultClick.click()
                                else match.handle?.invoke(this)
                            }
                        }
                    }
                    match.handle != null -> {
                        tracker.resetResultStreak()
                        if (match.name == "loading" && tracker.isInBattle) {
                            tracker.noteUnmatchedElapsed(2500L)
                        }
                        if (match.name != "loading") {
                            handledInARow = if (match.name == lastHandled) handledInARow + 1 else 1
                            lastHandled = match.name
                            if (match.name in FlowStateTracker.COMBAT_TRANSITION_SCREENS) {
                                val now = with(api) { locations.scriptArea.getPattern("transition-settle") }
                                transitionStillFor = if (transitionPrev?.findMatches(now, 0.99)?.any() == true) {
                                    transitionStillFor + 1
                                } else {
                                    0
                                }
                                transitionPrev?.close()
                                transitionPrev = now
                            }
                            if (tracker.shouldAbortRepeatedHandler(match.name, handledInARow, transitionStillFor)) {
                                return match.name
                            }
                        }
                        with(api) { match.handle.invoke(this) }
                    }
                    else -> {
                        tracker.resetResultStreak()
                        if (match.name == "battle") {
                            onCommandScreen()
                        } else {
                            noteScreen(match.name)
                        }
                        return match.name
                    }
                }
                with(api) { 0.5.seconds.wait() }
            }
            return "timeout"
        } finally {
            previous?.close()
            transitionPrev?.close()
        }
    }

    /** Battle.performBattle()'s turn-start steps: wave tracking, turn count, servant tracking. */
    private fun startTurn() {
        with(api) {
            prefs.waitBeforeTurn.wait()
            useSameSnapIn {
                stageTracker.checkCurrentStage()
                state.nextTurn()
            }
            servantTracker.beginTurn()
            captureTurnHudSnapshot()
        }
        tracker.onTurnStartedComplete()
    }

    /** FGA's AutoBattle just drove the game on its own component: nothing here is current. */
    @Synchronized
    fun afterFarm() {
        clearTurnHudSnapshot()
        tracker.onAfterFarm()
    }

    /** Explicitly tear down battle state before starting a fresh fight. */
    @Synchronized
    fun resetBattle() {
        resetSession()
    }

    @Synchronized
    fun battleInfo() = mapOf(
        "wave" to state.stage + 1,
        "turn_in_wave" to state.turn + 1,  // FGA counts turns per wave
        "servants" to servantTracker.deployed.entries.associate { (field, team) -> field.position to team.position }
    )

    /**
     * One turn's actions in FGA's skill-command notation, run through FGA's Caster.
     */
    @Synchronized
    fun act(command: String): Boolean {
        val stages = AutoSkillCommand.parse(command).stages
        require(stages.size == 1 && stages[0].size == 1) { "one turn at a time: no ',' or '#'" }
        requireCommandScreen()
        return with(api) {
            for (action in stages[0][0]) {
                when (action) {
                    is AutoSkillAction.Atk -> require(action.nps.isEmpty() && action.cardsBeforeNP == 0) {
                        "NPs are picked with play, not act"
                    }
                    is AutoSkillAction.ServantSkill -> caster.castServantSkill(action.skill, action.targets)
                    is AutoSkillAction.MasterSkill -> caster.castMasterSkill(action.skill, action.target)
                    is AutoSkillAction.CommandSpell -> caster.castCommandSpell(action.skill, action.target)
                    is AutoSkillAction.TargetEnemy -> caster.selectEnemyTarget(action.enemy)
                    is AutoSkillAction.OrderChange -> caster.orderChange(action)
                }
            }
            locations.battle.screenCheckRegion.exists(images[Images.BattleScreen], 4.seconds)
        }
    }

    /** The controller owns navigation, run limits and settlement. FGA owns this turn only. */
    @Synchronized
    fun fixedTurn(command: String, wave: Int, turn: Int) {
        val plan = checkedPlan(command)
        requireCommandScreen()
        require(state.stage == wave - 1 && state.turn == turn - 1) { "unexpected battle turn" }
        require(wave in 1..plan.stages.size && turn in 1..plan.stages[wave - 1].size)
        val usage = io.github.fate_grand_automata.scripts.modules.AutoSkill(api, plan, caster)
            .execute(state.stage, state.turn)
        with(api) {
            check(locations.battle.screenCheckRegion.exists(images[Images.BattleScreen], 5.seconds))
            val hand = battle.clickAttack()
            tracker.onCardsOpened()
            session.card().clickCommandCards(hand, usage)
            tracker.onPlayCards()
            clearTurnHudSnapshot()
            0.5.seconds.wait()
        }
    }

    @Synchronized
    fun fixedRepeat() {
        with(api) {
            val button = findRepeatButton() ?: error("repeat button missing")
            button.region.click()
        }
    }

    /** Battle.clickAttack(): open the cards and parse them with FGA's CardParser. */
    @Synchronized
    fun cards(): List<ParsedCard> {
        requireCommandScreen()
        return with(api) {
            battle.clickAttack().also { tracker.onCardsOpened() }
        }
    }

    /** Leave the card screen (AttackScreenLocations.backClick) without advancing the turn. */
    @Synchronized
    fun back(): Unit {
        val idle = with(api) { battle.isIdle() }
        if (idle) {
            // Already back on command screen; keep turnStarted intact unless HUD changed.
            onCommandScreen()
            return
        }
        require(tracker.cardsOpen) { "the card screen is not open" }
        with(api) {
            locations.attack.backClick.click()
            locations.battle.screenCheckRegion.exists(images[Images.BattleScreen], 5.seconds)
        }
        tracker.onCardsClosed()
    }

    /** Card.clickCommandCards() with the agent's picks instead of card priority. */
    @Synchronized
    fun play(nps: List<Int>, faces: List<Int>, cardsBeforeNp: Int) {
        if (tracker.cardsOpen && with(api) { battle.isIdle() }) {
            onCommandScreen()
        }
        require(tracker.cardsOpen) { "open the cards first" }
        require(nps.size + faces.size in 1..3) { "pick 1 to 3 cards in total" }
        require(cardsBeforeNp in 0..faces.size) { "cards_before_np is more than the face cards picked" }
        with(api) {
            val face = faces.map { CommandCard.Face.list[it - 1] }
            face.take(cardsBeforeNp).forEach { caster.use(it) }
            nps.forEach { caster.use(CommandCard.NP.list[it - 1]) }
            face.drop(cardsBeforeNp).forEach { caster.use(it) }
        }
        tracker.onPlayCards()
        clearTurnHudSnapshot()
        with(api) { 0.5.seconds.wait() }
    }

    /**
     * Deterministic AP refill using FGA's resolution-independent locations.
     * Saint Quartz is strictly forbidden here at the code level.
     */
    @Synchronized
    fun refillAp(apple: String): Boolean = with(api) {
        val resource = when (apple.trim().lowercase()) {
            "gold", "golden", "金苹果" -> RefillResourceEnum.Gold
            "silver", "银苹果" -> RefillResourceEnum.Silver
            "bronze", "铜苹果" -> RefillResourceEnum.Bronze
            "copper", "blue", "cobalt", "青铜苹果", "蓝苹果" -> RefillResourceEnum.Copper
            else -> throw IllegalArgumentException(
                "forbidden or unknown apple type '$apple': only gold/silver/bronze/copper allowed (Saint Quartz is blocked)"
            )
        }
        require(images[Images.Stamina] in locations.staminaScreenRegion) {
            "not on the AP refill screen"
        }
        locations.locate(resource).forEach { it.click() }
        1.seconds.wait()
        locations.staminaOkClick.click()
        2.seconds.wait()
        true
    }

    /** Read-only diagnostic for the battle-screen detector. */
    @Synchronized
    fun battleDiagnostics(): Map<String, Any?> = with(api) {
        useSameSnapIn {
            val sc = locations.battle.screenCheckRegion
            val pat = images[Images.BattleScreen] as CvPattern
            val cropped = sc.getPattern("battle-diag") as CvPattern
            val full = locations.scriptArea.getPattern("battle-diag-full") as CvPattern
            val result = Mat()
            try {
                val fullDesc = "${full.width}x${full.height}"
                System.getenv("FGO_DIAG_FULL")?.let { p ->
                    FileOutputStream(p).use { full.save(it) }
                }
                val cropDesc = "${cropped.width}x${cropped.height}"
                val chan = cropped.mat.channels()
                System.getenv("FGO_DIAG_CROP")?.let { p ->
                    FileOutputStream(p).use { cropped.save(it) }
                }
                System.getenv("FGO_DIAG_TEMPLATE")?.let { p ->
                    FileOutputStream(p).use { pat.save(it) }
                }
                Imgproc.matchTemplate(cropped.mat, pat.mat, result, Imgproc.TM_CCOEFF_NORMED)
                val mm = Core.minMaxLoc(result)
                mapOf(
                    "idle" to battle.isIdle(),
                    "region" to "${sc.x},${sc.y},${sc.width},${sc.height}",
                    "template" to "${pat.width}x${pat.height}",
                    "minSimilarity" to prefs.platformPrefs.minSimilarity,
                    "crop" to cropDesc,
                    "full" to fullDesc,
                    "channels" to chan,
                    "maxScore" to mm.maxVal,
                    "maxLocation" to "${mm.maxLoc.x},${mm.maxLoc.y}"
                )
            } finally {
                result.release()
                cropped.close()
                full.close()
            }
        }
    }

    @Synchronized
    override fun close() {
        clearTurnHudSnapshot()
        loadingTexts.forEach { it.close() }
        try { session.servantTracker().close() } catch (_: Exception) {}
        try { session.screenshots().close() } catch (_: Exception) {}
    }
}
