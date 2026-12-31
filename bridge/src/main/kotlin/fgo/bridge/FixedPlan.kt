package fgo.bridge

import io.github.fate_grand_automata.scripts.models.AutoSkillAction
import io.github.fate_grand_automata.scripts.models.AutoSkillCommand

/** Use the exact parser that drives the battle. Command spells are never part of a fixed plan. */
internal fun checkedPlan(command: String): AutoSkillCommand {
    require(command.isNotBlank() && command.length <= 2048)
    val plan = AutoSkillCommand.parse(command)
    for (stage in plan.stages) {
        for (turn in stage) {
            require(turn.isNotEmpty()) { "empty turn" }
            require(turn.none { it is AutoSkillAction.CommandSpell }) { "command spells disabled" }
            val attacks = turn.filterIsInstance<AutoSkillAction.Atk>()
            require(attacks.size <= 1)
            for (atk in attacks) {
                require(atk.nps.size + atk.cardsBeforeNP <= 3 && atk.nps.distinct().size == atk.nps.size)
            }
        }
    }
    return plan
}
