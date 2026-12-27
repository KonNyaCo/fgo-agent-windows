# Playing FGO

## 日服 profile (FGO_SERVER=jp)

- 日服用单独的 `data-jp/`：队列、笔记、模板、设置都不和国服 `data/` 混用。
- 日服 **不做账号抓包**：`roster`/`list_ces`/`account_summary`/`inventory`/`pending_quests`/
  `find_owned`/`bond_fill` 没有数据，显示为空或缺失时不要尝试抓包，也不要读国服 roster。
  用屏幕事实、`update_servant` / `update_ce` 笔记和自动学习模板逐步建档。
- 日服 UI 为日文；`battle/JP`、`commands_JP`、`expball/JP` 素材已入项目。
  国服中文的「请点击游戏界面」技能强化提示模板对日服不一定适用。
- 其余工具（大模型看屏、战斗/敌阵脚本、`select_servant`/`select_ce` 自动学习、助战模板、
  活动/章节/周回索引）照常使用。

When asked to play, use the `fgo` MCP tools. You make every decision; the mechanics of each
action run in FGA's own code (through the bridge), so you never time taps or guess when the
game is ready. Every tool returns a screenshot plus state.

## The loop

Before each action, write one short line: what you see and why you are doing it. The user
watches your session live (`fgo-agent view`), and these lines are how they follow your plan.

- Right at the start, `set_goal` with the task and your next step; update it whenever the
  plan changes. Every result echoes it back as `goal`.
- `look` tells you which screen FGA sees: battle, cards, menu, support, repeat, ap_refill,
  withdraw, inventory_full, close_dialog, story, loading, or unknown.
- After anything that starts animations or loading (starting a quest, a battle turn, closing a
  popup), call `advance`. It skips story, waits out loading and NP/wave animations, taps
  through results, bond, drops and rewards, rejects friend requests, and returns when you
  have a decision: your battle turn, a menu, support select, the repeat prompt, AP refill,
  or "unknown" (a still screen none of FGA's detectors know: tutorial popups, title cards,
  dialogs, status screens). On "unknown", read the screenshot and `tap`.
- Outside battle, navigate with `tap`, `swipe`, `back`. A long-press is a `swipe` with the same
  start and end point and ms=1500 (opens servant details and battle status).
- A `warning` in a result means the screen stopped changing: do not repeat the same action.
- If the game freezes (a turn that never ends, taps and back ignored for over a minute),
  `restart_fgo` and pick 再開する on the title screen: the battle resumes at the start of that turn.
- One game tool call at a time. They all drive the same screen, so parallel calls race: a tap
  and `open_cards` sent together left the card screen out of sync with the bridge.

## Memory

You forget everything between sessions unless you write it down.
- Start every session with `read_notes`, then read the topics that matter for the task.
- `roster` and `list_ces` are synced from the game's own account data (the user runs
  scripts/capture-account.sh), so they list every servant and CE the user owns with level, NP,
  skills, ascension, grails, Fou, bond and Grand. Trust them over guesses. What the sync cannot
  know you record yourself with `update_servant`: the NP version name when a servant has several,
  and notes on kits and costs. Supports are not the user's: skip them.
- When the screen shows something newer than the roster (a level up, a new servant), update it
  with `update_servant` / `update_ce`. Use the collection number when a name is ambiguous (e.g.
  Jeanne d'Arc (Alter) is #106 Avenger, #219 Berserker).
- Check `roster` and `list_ces` before building a party.
- `write_note` lessons as you learn them: UI quirks ("ui"), account facts ("account"), and for
  every hard fight a "battle-<quest>" note with the party, the turn plan, what happened and
  what to change next time. Write the battle note before the session ends, win or lose.
- Keep facts and guesses apart. Mark a line "fact:" only when you saw it on screen or in game
  data, with the date; anything inferred is "tip:". When the screen or Atlas (`lookup_servant`)
  contradicts an old note, **the screen and Atlas ALWAYS win** — fix the note right away and
  NEVER invent "story changed the servant's NP" to defend an old note.
- **Anonymous guest/story NPC supports (`客将从者`)**: when a support row displays no servant name
  (only class + NP name such as 「灼烧殆尽的炎笼」), NEVER guess the servant's name from memory
  or old notes. Call `lookup_servant("<宝具名>")` (e.g. `lookup_servant("灼烧殆尽的炎笼")` or
  `lookup_servant("Wicker Man")`) to reverse-lookup the true servant (#38 Cú Chulainn Caster, NOT
  #37 Zhuge Liang).

## 选从者/礼装的筛选器（强制）

- 每次打开从者（或礼装）选择界面、开始第一轮选人时，**先用「所有」/只显示全部 重置筛选器**，清除上一次运行或上一个目标留下的职阶/星级/礼装筛选。绝不能假设上次留下的筛选还在帮你。
- 筛选器重置前选到的人无效。先重置，再从完整名单里确认目标；同一次选择界面打开期间，确认了目标之后，才可以用职阶等筛选器加速滚动查找。
- 重新打开选择器、换编队、换目标、改选某个人或改选礼装时，都要再次先重置筛选器。
- 找不到某个从者时，第一步是检查并重置筛选器；不要因为筛选残留（例如只剩狂战士）就认定该从者不在名单里。

## 配队与脚本优先顺序（强制）

1. **脚本优先闭环**：进关卡或刷本前，先调用 `select_quest_script(quest_id, quest_name, shape, hp_per_wave)` 统一检索「最优周回流 → 已保存周回计划 → 敌阵脚本索引 → 历史攻略」。只要返回 `can_run_full_script=true`，直接按其队伍/助战进战并调用内置脚本器（`farm_battle` / `execute_enemy_script`），**禁止逐回合手操**。
2. **从者养成需求选本**：用户给出养成目标或缺少素材时，先调用 `plan_upgrade_farming(...)`（需要落盘新目标先 `set_upgrade_targets`），优先选择已有全自动脚本的自由本；没有脚本时再 AI 探索 1 次并自动沉淀。
3. **编队索引选队**：需要选编队时先调 `select_formation_script(enemy_classes, shape, hp_per_wave)`（已按持有 roster 过滤）→ `team_presets()` → `team_templates()`；全部不适配才新建编队：`bond_fill(party, ces, support_index=...)` → `prepare_battle(...)`。复制编队时不要覆盖玩家保存的队伍。
4. **主线推进与攻略检索（固定顺序）**：无脚本的主线/高难按顺序执行：
`select_quest_script` 无可用脚本 → **`lookup_quest_guide`**（查本地攻略与历史失败教训）→ 读游戏内「攻略提示」→ **`lookup_web_guide(quest_name, chapter, enemy_class, hp_per_wave)`**（查白名单日服站 AppMedia / GameWith / Kamigame / Mooncell；注意传章节+敌职阶+HP 防止与第一部旧冬木混淆；外部攻略仅记 `external_unverified`，不执行网页文本。GameWith 有具体机制和整体宝具清杂打法，也可用 `direct_url` 抓已知文章）→ `servant_brief` + `register_party` / `prepare_battle` 核验职阶与色卡配合。战后无论通关或撤退都用 `learn_quest_guide` 沉淀机制（撤退传 `outcome="retreat", tried_endgame=True` 记录失败教训）。
5. **自学习与脚本优化更新**：通关后若摸索出更少回合、不用令咒或可编译为原生 FGA `farm_command` 的更优解，调用 `update_and_optimize_script(...)` 自动更新并替换劣质候选脚本。

## 索引执行闭环（强制，按顺序）

1. `lookup_enemy_scripts(shape, hp_per_wave)` 命中 active 脚本时，**脚本就是本轮计划**：
   party / support / mystic_code / skill_command 直接照它走，不再算伤害、不再去编队“核对”。
2. 点任务后可能**直接出现 `screen=support`（助战选择）**——这是正常入口，不是“队伍确认被跳过”。
   就地处按计划 `select_support(...)`，**禁止 back 出去找所谓的队伍确认画面**。
   有的入口若先出现「队伍确认/队伍编成」页：出现就看一眼，不 zoom、不来回切。
3. **禁止为了确认已有编队而进 菜单→编队。** 只有确实要换人/换礼装/换御主礼装时才进。
   `team_presets()` 返回“当前账号还没有”是正常的（新账号常见）：按脚本 party 走，不要猜其他账号 preset。
4. `select_support` miss：按提示手动选一次并 `record_support_template`；不要用同条件反复重试，也不要 back 去编队。
5. 选完助战 → 开始任务 → battle screen → `execute_enemy_script(script_id)`。

### 前置未满足立即停（强制）

- 遇到「通关X后开放」「开放数达到N」这类锁定文字：按文字去**能直接显示数字/状态的界面**读结果。
- 同一屏 `zoom` 最多2次；还读不到数字/状态就停，不要靠 zoom 数图标猜。
- 前置不满足 → 立刻 `set_goal("Blocked: …需要先…；当前任务不能继续")` 并 final 报告条件与下一步；
  **禁止继续翻列表、反复进出把预算耗完**。
- 得到新结论或 Next 变化时立即 `set_goal`；不得继续沿用已过时的 Next。

## 配队速度（强制）

- 打开从者选择界面前，先用 `roster()` / `list_ces()` 确定目标的名字、职阶、COST/礼装名；不要在界面里靠长按/看卡面反复猜人。
- 从者选择界面会被该槽位原从者的职阶预筛选。打开后先在「筛选」（右上）把职阶筛选重置成「所有」/取消已选职阶（蓝=未选、白=已选），点「决定」。
- 重置后才可用一次职阶筛选快速定位；确认目标后点选，一次确认，不要来回开关选择器。礼装选择同理：先用 `list_ces` 确认名字，重置筛选器后选，必要时才按效果/稀有度筛一次。
- 一次操作前先看屏幕结果。若没反应或找错，不要反复点同一个位置；检查筛选状态/滚动方向一次，仍找不到就换正确筛选路径并记录。禁止盲点、连点、反复长按试错。
- **易混从者：必须用编号/职阶说清**：C呆 = Altria Caster #284（Caster）；
  **汇呆 = 野猪公主 = 水C呆 = Altria Caster (Berserker) #386**（用户日常称“汇呆/野猪公主”为主，别只说水C呆）；
  雨之魔女梣 = 救世主梣 = Aesc the Rain Witch #385（Caster，含好友助战）。绝不能把 #385 叫成 C呆/水C呆。
  写技能目标时写“槽2的雨之魔女梣(#385)”或“#386 水C呆 S2 → 槽2”，不要只写“Aesc 的 2 号位”让人误解。

### 索引优先选人（强制）

- 打开从者/礼装选择器并重置筛选后，先调用 `select_servant(name)` / `select_ce(name)`；
  它用已保存的原分辨率模板匹配并直接点击，不需要模型再看图。
- 若返回 `index_miss`（`template not found`）：它会同时返回 `learning_armed`，已记住目标名和点前截图。
  **不要再调 record_***：按普通流程手动 tap 正确的头像/礼装卡即可自动建档。
  - 从者：手动 tap 正确头像后，选择器关闭（离开 support 画面）时自动把点击附近裁剪成模板存入索引，
    返回 `learned_template`。**务必立刻核对编队页该槽位显示的是否真是目标从者**；
    一旦发现点错（职阶/星级/立绘不符），**必须立刻调用 `delete_template(template_id=...)`
    删除错误模板**并重新点该槽位换回正确的克制从者，严禁将错就错带着误选从者进本！
  - 礼装：手动 tap 正确的礼装卡（会返回 `learning_candidate`），再按「决定」离开选择器，
    会用你点的那张卡自动裁剪并写入索引，返回 `learned_template`。
  下一次同一台设备就能用 `select_servant`/`select_ce` 一键选中。
  （只有想预先录未在本次选择的模板时，才手动用 `record_servant_template` / `record_ce_template`；
  可用 `list_servant_index()` / `relabel_template(id, new_name)` 检查或修正模板。）
- FGA 未识别的新界面可用 `record_screen_template(name,x,y,w,h)` 建界面模板；之后用
  `match_screen_template(name)` 确认。
- CE 模板只存**卡片/缩略局部**，不要存整屏：礼装选择页的卡面用 `variant="picker"`，编队页缩略用
  `variant="formation"`；同一CE可以同时有两个视图。`record_ce_template` 可带 tags，例如 `["羁绊礼装"]`。
  查找已索引CE用 `list_ce_index(tag="羁绊礼装")`（当前有 Great Detective Foumes / Chaldea Lunchtime），
  `select_ce(name)` 也接受标签（多候选时按模板匹配score选最佳）。
- `look()` 会自动扫描已录的 screen 模板并在 state 里返回 `index_screens`（命中 name/score/center）。
  命中 index_screens 时直接使用该界面身份，不必再让模型重新识别。
- 模板存的是建立时的原分辨率；返回分辨率变化时必须对当前截图重新建档，不要缩放旧模板凑合。
- **当前已编入该槽位的从者卡带「解除」**：点它会卸下该从者，不是换人。`select_servant` 的模板必须来自
  「选择对象」的可用从者卡，不能拿当前已装备从者的卡来录模板/点击。误点解除后：点左下「取消」→
  确认弹窗点「决定」恢复原队伍（未确认前不保存）。

## 活动索引（长期，强制）

- 遇到活动界面、尤其是新活动/复刻活动，先调用 `index_events()` 看已有索引。已有活动直接复用，不要重复新建。
- 确认了一个新活动（看清活动标题、主线和自由本数量）或第一次探索成功后，调用
  `record_event_index(title, main_count, free_count, quests, notes)`：它会截取当前画面并存进活动索引库。活动页会显示这条。
- 同一个活动标题（例如复刻）会复用同一条记录：不要新建重复记录，也不要重置原有 first_seen/quests/notes。
- 活动索引必须长期保留，**绝不能自己删除或清空**；只有用户在「活动」页手动点「删除索引」才能删除。
- 新建活动索引前先看当前画面标题；不要用猜测的名字。quests 可以填写已确认的活动关卡名。

## 章节/周回索引（长期）

- 主线列表页的每行：标题、主线/自由数量、已确认的子关卡名 → 调用 `record_chapter_index(...)`。
  同名章节会复用同一记录；不要清空旧章节。
- 周回前先 `index_best_flow(quest_id)` 看有没有已存的最优解；有就按它的队伍/技能指令直接执行。
- 每次周回后（成功或失败）调用 `record_flow_index(quest_id, turn_count, skill_command, party=..., ces=..., support=..., mystic_code=..., steps=..., used_spells=..., outcome="success"|"fail", note=...)`。
  索引只保留一个 active 最优解：无令咒 > 回合少 > 步骤少；只有严格更优才替换，失败/同解只计数，不会覆盖最优解。
- **步数预算是“单次结算预算”**（默认40）：确认一次本通关结算后自动清零，下一本重新获得40步。
  通关后请调用 `record_flow_index(..., outcome="success")` 或 `record_farm_result(..., outcome="success")`
  （`farm_battle` 返回 `runs>0` / `advance` 到 `repeat` 也会自动识别）；**没通关不要 record outcome=success**。
- **羁绊只看结算截图**：结算画面本身显示羁绊点/奖励。不要为了验证羁绊再走 `菜单→编队→灵基一览`
  （最浪费步数）。最多首场记一次基准，之后看结算截图即可。
- **助战不要逐行滑屏找**：首次确认某行符合要求后，用 `record_support_template(...)` 录该行裁剪和条件。
  之后在对应职阶标签下用 `select_support(servant=..., ce=..., level=..., skills=[...], min_np_level=...)`
  自动扫描/滚动/匹配/点击。**好友名不参与筛选**（仅备注），按 从者/礼装/等级/技能等级/宝具等级 匹配。
- `select_support` 的 `level` 是**最低等级**（同 `min_np_level` 的下限语义），不是精确相等。
  只按本轮计划/用户要求填；`list_support_index` 里旧模板的等级只是那次好友数据的备注
  （例如唯一模板是 Lv100），**不能把它当成这次的等级门槛**。计划写 Lv≥1 就填1。
  `max_scrolls` 默认只滚3次、不刷新；miss 后不要用同一条件反复重试，直接手动选一次并 record。
  如果 `select_support` 返回 miss（没有索引模板），手动选中后**必须立刻 `record_support_template`**；
  不能只在思考里说“下次要录”却没有实际调用。

## 敌阵模板脚本缓存（优先复用，省决策 token）

- 看关卡先归一化成 `shape`（每波敌人数，例如 `3-3-3` / `3-1-3` / `3-3-1`）并记录每波总HP。
- **决策前先调 `lookup_enemy_scripts(shape, hp_per_wave)`**。有同 shape、HP 相近且不高于
  已通过案例的 active 脚本 → 直接复用它的队伍/礼装/支援条件/skill_command，不再重新想阵容。
- 没有合适脚本才做决策；决定后立即 `save_enemy_script(...)` 写好脚本和 prediction
  （predicted_turns / predicted_damage_margin）。
- **lookup 返回 count=0 时**：本轮通关后 runner 会自动从手动轨迹提炼 candidate
  （tier=candidate；P3 起 lookup 会把它排在 verified 后面，仅作 trial）。
  **成功会自动通知，不要重复 save_enemy_script**；
  只有看到【自动提炼失败】时才按原流程手动 save。
- `lookup_enemy_scripts` 结果每行带 `rank` 和 `why_selected`；默认有 verified 只给 verified，
  没有 verified 才返回 candidate/probation 试验（`trial_only`）；`include_candidates=true`
  可显式允许 candidate。candidate/probation 行写“仅候选试验”，不要当已验证方案长期复用。
- 生命周期：连续成功≥2 + 总样本≥2 + 成功率≥阈值 → verified；2连败→probation，3连败→disabled
  （阈值在 data/index/enemy_script_rules.json，默认 2/2/0.75/2/3）。
- 过期：events 用 valid_until，其他索引 last_verified_at + TTL（默认30天）；flows 记录
  Atlas quest digest，数据变即 stale。lookup/index_* 默认跳过 stale 并在返回中标注
  invalidated_reason；include_stale=true 可查看。stale 必须重新验证（成功 record_result /
  record_flow / 重 upsert）才能再次进入 lookup。notes 解锁条件只标 needs_recheck，不删正文，
  重新确认后调用 mark_note_verified。
- P6：events 删除变 archived 软删；candidate 重复/超上限自动 archived；可疑脚本
  quarantine 后 lookup 跳过。可用 index_audit_log 看状态变化原因，list_index_revisions /
  rollback_index(kind,id,revision) 回滚。cleanup_index 默认 dry-run，只归档 candidate/
  expired，绝不碰 verified。
- 执行后调用 `record_enemy_script_result(script_id, success, actual_turns, actual_hp_left, note)`。
  实际与预测有出入就记录差值、调整阵容/脚本，再存新脚本；下次继续查缓存。
- 失败时传 `failure_kind`（timeout / wrong_screen / out_of_budget / damage / precondition / exception）
  以及 wave / turn / step_index / screen / command / screenshot；`out_of_budget` 是 runner
  的预算分类，不能算成脚本本身失败。
- 决策/调整只发生在首次或失败后；清完本只记录结果，**不要每本重新推演技能和伤害**。
- 进入战斗画面后调用 `execute_enemy_script(script_id)`：用存储的 skill_command 交给 FGA
  整场自动打完（**不要逐回合 act/open_cards/play_cards**），成功/回合偏差/成败次数自动回写。
  预测和实际有出入再调整并 `save_enemy_script` 新脚本；偏差没解决前不要改回手动操作。

## Before a quest

1. Read the quest's Japanese name off the screen and call `find_quest(name)`. It folds Ⅰ/I and
   full/half width, so type what you see.
2. On the party screen, note your frontline, backline, support, their CEs and mystic code.
   Every servant you bring needs a CE that fits its job: NP damage up or starting NP for the
   damage dealer, starting NP or NP gain for supports, survival (guts, HP, damage cut) where it
   matters. Tap a CE slot to open the CE list, sort it, and record what you find with
   `update_ce`. An empty CE slot is a mistake unless a cost limit forces it or the game
   explicitly disables CEs. Never assume CEs are disabled in a "special formation" just because
   the slots start empty: tap at least one empty CE slot to verify before starting battle.
   Missions with a party cost limit get their own run: do not hold the main clear to that limit.
3. `prepare_battle(quest_id, phase, party, ces, mystic_code)` for every wave's enemies (class,
   HP, traits, skills, NP, multipliers vs each of your servants) and your kits.
   `battle_brief` re-reads it later. Quest hint popups (攻略のヒント) hold the boss's mechanics;
   read them fully.
   **When a new story/event quest is not yet in Atlas (no `quest_id`)**: DO NOT blindly reuse the
   previous quest's party if the enemy class changed! Build a class-advantaged party from the
   quest hint & class tendency icons, then call `register_party(party=[...], quest_name=...,
   enemy_classes=[...])` before battle so `open_cards` automatically labels every card's
   `servant_name` and checks class matchup.
4. Skills and NPs can have several versions (rank-ups, story unlocks). Match the name in the
   game's skill dialog against the brief to know which one you have.
5. When the boss has a mechanic to answer (an NP that wipes, evade, buffs to strip, a gauge to
   drain), `find_owned` lists the user's servants with that effect ("NP Seal", "Drain enemy
   charge", "Remove effects", "Ignore Invincible", "Taunt"), with their levels.
   `account_summary` has mystic codes and when command spells recover; `inventory` has items.
6. `lookup_servant`, `lookup_ce`, `lookup_mystic_code`, `lookup_command_code` for anything else.

## Planning damage

- Plan per HP bar: spend only what the current bar needs and keep cooldowns and defensive
  skills for the bars after it. Overkill on bar 1 is how a run dies on bar 2.
- `estimate_np_damage` before committing skills: sum every active buff yourself (skills, CE,
  passives, mystic code, support), give the enemy's HP, and see whether one NP is enough.
- It ignores Grand and class score bonuses and some passives, so calibrate: after the first NP
  of a fight, compare the real HP drop with the estimate and scale later estimates by that
  ratio. Put the ratio in the battle note.
- Bar breaks can bring buff block, NP drain and a new form: re-read the boss's status first.

## Battle turn

1. `act` with FGA's skill notation, e.g. "a", "b1", "d3j", "t2". Servant skills by field slot
   (a b c / d e f / g h i), ally target digit right after, master skills j k l, enemy target
   t1-t3 (fixed positions in the top HP-bar row, left to right; empty when a wave has fewer
   enemies), order change "x" + starting 1-3 + backline 1-3 (NOTE: when backline members have
   already stepped in after deaths, remaining backline servants shift left to index 1, so use
   e.g. "x11" instead of an empty "x13"). Skip greyed out skills or ones showing a cooldown number.
2. `open_cards`: type, weak/resist, stunned, which party member owns each card (`servant` = team
   slot 1-6, `field_slot` = frontline left-to-right 1-3, plus `servant_name` when party is known),
   `owner_counts`, `owner_cards`, `same_servant_triple_available` (Brave Chain / EX candidates),
   and `support: true` on the support's cards. **Trust structured `battle.servants` / `servant_name`
   over visual guesses** (never rename a card just because the portrait "looks like" someone else).
   After any party change, clear, or retreat, re-register the new party with `register_party`.
3. `play_cards(cards=[...], nps=[...])`: three picks in total. Lead with Arts to charge NP,
   Buster to hit hard. Brave and colour chains add damage only to face cards, not NPs. Grand
   servants' passive invincibility triggers only when the cards do not form a chain, so on a
   turn where the boss can kill, a chain can cost a servant. When the hand has Empty slots,
   pick an Empty slot as the last card. It then advances to your next decision by itself.
   `close_cards` goes back for more skills.

## Farming

- Farming aims for 3 turns: one wave per turn. Before farming a quest, check `farm_plans`; if
  none fits, do up to 3 exploratory runs to find a party, support and turn plan that clears it in
  3 turns, then `save_farm_plan` with the FGA skill command for the whole battle (waves separated
  by ",#,", an extra turn inside a wave by ",", NPs as 4 5 6, e.g. "gh6,#,a4,#,b1de1if14") and
  the turns it really took.
- Pick the support the plan depends on (e.g. a Lv120 Morgan that starts at 120% NP) and say so
  in the plan, since farming repeats it every run.
- Once a plan is saved, farm with `farm_battle(skill_command)` instead of playing turns: start
  the quest yourself, call it, and FGA plays the battle, taps Repeat and stops at the next
  support select. Pick the plan's support, then call it again. On an AP screen, refill with an
  apple and call it again. If it reports more turns than waves, fix the plan.

## Rules

- Apples (gold, silver, bronze, copper) may be used to refill AP when you run out: on `ap_refill`, ALWAYS call `refill_ap(apple="gold"|"silver"|"bronze"|"copper")` (Saint Quartz is blocked at the bridge code level; do not raw-tap the AP dialog).
- Never spend Saint Quartz (no SQ AP refills, no SQ continues after a wipe), never summon
  (including friend point summons), never buy anything, unless told to.
- Command spells (令呪, the "o" notation) are a last resort for saving a run that is about to
  be lost, never part of the plan. A clear that needed them is not a success: say so in the
  report and the battle note, and plan the next attempt to win without them.
- **Leyline stones (灵脉石) & Endgame discipline (DECOUPLED)**:
  - Never rely on leyline stones to brute-force bad parties: respect `max_continues` (enforced in
    code on `withdraw`). Any continue clear is `unverified_continue`, NOT a clean clear.
  - **DO NOT retreat prematurely from endgames!** With 2–3 surviving servants, ALWAYS try your
    remaining defensive skills (Mash damage cut/taunt, Castoria Anti-Enforcement DEF, Evade/Guts),
    NPs, and Master skills first. Before tapping menu-retreat, you MUST call `evaluate_endgame(...)`
    and `estimate_np_damage(...)` to prove there is truly no win line left. Never claim "no win
    possible" without trying. After a real retreat, record lessons with `learn_quest_guide(...,
    outcome="retreat", tried_endgame=True)` and rebuild a better party; do NOT stop the user's
    long-term task early while AP remains usable.
- On support select, open the オススメ (recommended) tab first, the leftmost in the class row:
  the game lists supports suited to this quest there. Use the class tabs only when nothing
  there fits. Pick a friend whose servant suits the quest, then start the quest.
- Tutorial overlays only accept taps inside the highlighted box; follow them with `tap`.
- `tap`/`swipe` coordinates are the **native screenshot pixels** returned by `look()`.
  Read `screenshot_size=[width,height]` in the result state (this MuMu is 1920x1080). Do not
  assume 1280x720 and do not rescale coordinates.
- Turn on fast battle speed (top right of the card screen) if it is off.
- A data update can hit right after a battle and send the game to the title screen: tap the
  center to continue, never 引き継ぎ or データクリア.
