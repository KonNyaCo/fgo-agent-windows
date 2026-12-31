package fgo.bridge

import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.models.AutoSkillCommand
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread

/**
 * JSON lines on stdin/stdout. Each request is {"cmd": ..., ...}; each reply is
 * {"ok": true, ...} or {"ok": false, "error": ...}. FGA's own logs go to stderr.
 */
// This path is also used by the board and must never initialize ADB or OpenCV.
fun main(args: Array<String>) {
    if (args.contentEquals(arrayOf("--validate"))) {
        System.`in`.bufferedReader(Charsets.UTF_8).forEachLine { command ->
            val result = try {
                val plan = checkedPlan(command)
                buildJsonObject {
                    put("ok", true)
                    putJsonArray("turns") {
                        for (stage in plan.stages) add(JsonPrimitive(stage.size))
                    }
                }
            } catch (_: Exception) {
                buildJsonObject { put("ok", false) }
            }
            println(result)
        }
        return
    }
    nu.pattern.OpenCV.loadLocally()
    val component = DaggerBridgeComponent.create()
    val flow = Flow(component)
    val out = System.out

    try {
        reply(out, buildJsonObject { put("ok", true); put("ready", true) })
        while (true) {
            val line = readlnOrNull() ?: break
            if (line.isBlank()) continue
            val response = try {
                handle(flow, Json.parseToJsonElement(line).jsonObject)
            } catch (e: Exception) {
                buildJsonObject {
                    put("ok", false)
                    put("error", "${e.javaClass.simpleName}: ${e.message}")
                }
            }
            reply(out, response)
            if (response["quit"] != null) break
        }
    } finally {
        flow.close()
        component.images().clearImageCache()
        component.adb().close()
    }
}

private fun reply(out: java.io.PrintStream, json: JsonObject) {
    out.println(json.toString())
    out.flush()
}

private fun JsonObject.ints(key: String) = this[key]?.jsonArray?.map { it.jsonPrimitive.int } ?: emptyList()

private fun handle(flow: Flow, request: JsonObject): JsonObject = buildJsonObject {
    put("ok", true)
    when (val cmd = request["cmd"]?.jsonPrimitive?.content) {
        "fixed_turn" -> {
            flow.fixedTurn(request["command"]!!.jsonPrimitive.content,
                request["wave"]!!.jsonPrimitive.int, request["turn"]!!.jsonPrimitive.int)
        }
        "fixed_repeat" -> flow.fixedRepeat()
        "screen" -> put("screen", flow.screen())
        "peek_screen" -> put("screen", flow.peekScreen())
        "advance", "fixed_advance" -> {
            val screen = flow.advance(request["timeout"]?.jsonPrimitive?.int ?: 120, fixed = cmd == "fixed_advance")
            put("screen", screen)
            put("saw_result", flow.lastAdvanceSawResult)
            if (screen == "battle") put("battle", toJson(flow.battleInfo()))
        }
        "act" -> put("command_screen", flow.act(request["command"]!!.jsonPrimitive.content))
        "cards" -> {
            val cards = flow.cards()
            put("battle", toJson(flow.battleInfo()))
            putJsonArray("cards") {
                for (card in cards) {
                    add(buildJsonObject {
                        put("card", card.card.index)
                        put("type", card.type.name.lowercase())
                        put("affinity", card.affinity.name.lowercase())
                        put("stunned", card.isStunned)
                        put("servant", card.servant.position)
                        put("field_slot", card.fieldSlot?.position)
                    })
                }
            }
        }
        "back" -> flow.back()
        "play" -> flow.play(request.ints("nps"), request.ints("cards"), request["cards_before_np"]?.jsonPrimitive?.int ?: 0)
        "battle" -> put("battle", toJson(flow.battleInfo()))
        "reset_battle" -> flow.resetBattle()
        "refill_ap" -> put("refilled", flow.refillAp(request["apple"]?.jsonPrimitive?.content ?: "gold"))
        "debug_battle" -> put("diag", toJson(flow.battleDiagnostics()))
        "self_test" -> put("passed", runFlowStateTrackerSelfTests())
        "farm" -> farm(flow, request["command"]!!.jsonPrimitive.content, this)
        "quit" -> put("quit", true)
        else -> error("unknown cmd $cmd")
    }
}

/**
 * FGA's own battle loop (AutoBattle) with a saved plan.
 *
 * Uses an isolated BridgeComponent + ScriptComponent so ColorManager / battle state never
 * collide with the main Flow, and the watchdog ONLY calls the pure read-only [Flow.peekScreen]
 * so it never triggers startTurn() / servant-details clicks during farming.
 */
private const val STUCK_SECONDS = 120  // a turn of NP animations and chains reads as unknown for over a minute
private const val WATCH_SECONDS = 2

private fun farm(flow: Flow, command: String, out: kotlinx.serialization.json.JsonObjectBuilder) {
    AutoSkillCommand.parse(command)  // a bad command fails here, before anything taps
    FarmCommand.skillCommand = command
    val farmApp = DaggerBridgeComponent.create()
    val farmSession = farmApp.scriptComponent()
    val handBack = AtomicReference<String?>(null)  // read by the command thread
    val watchdog = thread(isDaemon = true, name = "farm-watchdog") {
        var menu = 0
        var unknown = 0
        while (handBack.get() == null) {
            try {
                Thread.sleep(WATCH_SECONDS * 1000L)
                // Pure read-only check: NEVER call flow.screen() which invokes startTurn().
                val screen = flow.peekScreen()
                menu = if (screen == "menu") menu + 1 else 0
                unknown = if (screen == "unknown") unknown + 1 else 0
                if (menu >= 2) handBack.set("menu")
                else if (unknown * WATCH_SECONDS >= STUCK_SECONDS) handBack.set("stuck")
            } catch (_: InterruptedException) {
                return@thread
            } catch (e: Exception) {
                System.err.println("farm watchdog: ${e.message}")
            }
        }
        farmSession.exitManager().exit()
    }
    try {
        farmSession.autoBattle().script()
    } catch (e: AutoBattle.ExitException) {
        out.put("exit", handBack.get() ?: e.reason::class.simpleName)
        e.reason.cause?.let { out.put("error", "${it.javaClass.simpleName}: ${it.message}") }
        out.put("runs", e.state.timesRan)
        if (e.state.timesRan > 0) {
            out.put("min_turns", e.state.minTurnsPerRun)
            out.put("max_turns", e.state.maxTurnsPerRun)
        }
    } finally {
        watchdog.interrupt()
        try { watchdog.join(2000) } catch (_: InterruptedException) {}
        try { farmSession.servantTracker().close() } catch (_: Exception) {}
        try { farmSession.screenshots().close() } catch (_: Exception) {}
        try { farmApp.images().clearImageCache() } catch (_: Exception) {}
        try { farmApp.adb().close() } catch (_: Exception) {}
        flow.afterFarm()
    }
}

private fun toJson(value: Any?): JsonElement = when (value) {
    null -> JsonNull
    is Number -> JsonPrimitive(value)
    is String -> JsonPrimitive(value)
    is Boolean -> JsonPrimitive(value)
    is Map<*, *> -> JsonObject(value.entries.associate { (k, v) -> k.toString() to toJson(v) })
    else -> JsonPrimitive(value.toString())
}
