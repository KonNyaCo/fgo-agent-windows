# fgo-agent Changelog

## v0.8.0.20261227-0302 — 2026-12-27

基于 `0.8.0.20261227-0101` 及实测任务 `15f22d08`（X-C + X-A 两场 221 步日志与用户 3 项观察）定向修复全部 P0/P1 问题：

- **P0-1 根治自动提炼候选脚本失败（`auto_candidates=[]` / `ExtractionError`）**：
  - `script_trace.py`：`observe()` 仅在明确战外界面（`menu/support/repeat/ap_refill/result*`）清空 `last_battle`，在战斗过渡画面（`unknown/death_animation/between_waves/loading/close_dialog/withdraw`）保留上下文并记录 `saw_withdraw`；`_turns_with_warnings()` 在 `pre_wave/pre_turn` 缺失或滞后时，优先采用 `act` 自身返回的 `wave/turn` 或按上下文顺推/反推补全并记录 `warnings`，不再整场报废。回放真实 `15f22d08` 两场日志均成功提炼（X-C 15 回合、X-A 18 回合）。
- **P0-2 根治残阵 `death_animation` 4.5 秒早退导致 X-A 日志缺 turn 8**：
  - `FlowStateTracker.kt` / `Flow.kt`：新增 `shouldAbortRepeatedHandler()`，把 `death_animation` / `between_waves` 从 8 次（~4.5s）硬中断解绑，仅在画面连续静止 20 帧（~10s）或达安全上限 90 次（~45s）才退出，杜绝残阵 1–2 人时敌方长宝具/Break 演出被提前截断。
  - `Main.kt` / `server.py`：`cards` 响应与 `open_cards()` 同步透传当前 `battle` 状态，即便某回合跳过 `look/act` 直接 `open_cards`，日志、`run_ledger` 与 `script_trace` 仍完整记录每回合 `wave/turn_in_wave/servants`。
- **P0-3 根治灵脉石/令咒全灭续关后 `battle.servants` 变成 `{"1":0,"2":0}` / `{}`**：
  - `FlowStateTracker.kt` / `Flow.kt`：新增 `revivePending` 与 `TurnDecision.shouldReviveParty`。观察到 `withdraw` 后若续关回到 `battle`，调用 `servantTracker.nextRun()` 恢复前排 `{1:1,2:2,3:3}` 与后排队列 `[4,5,6]`（同时保留当前 `wave/turn` 计数器并复用已有 `checkImages`/`faceCardImages`）；若真正撤退回 `menu/support` 则清空 `revivePending` 并正常 `resetSession()`。
  - `FlowStateTrackerSelfTest.kt` 扩展至 **11 项离线自测**（新增单次续关、二次空图续关+撤退区分、残阵长动画不早退 3 组回归）。
- **P1-4 攻略库防污染与 `verified` 语义收紧**：
  - `strategy_index.py`：任何含续关/灵脉石/令咒/圣晶石/失败信号或带 `fact_warnings` 的记录，即便调用方显式传 `verified=True` 也强制落盘 `verified=False`（区分 `verified_clean_clear` / `unverified_continue` / `unverified_fact_warning`）。
  - `windows_runner.py`：新增 `_audit_quest_guide_args()` 在调用 `learn_quest_guide` 前对照 `run_ledger` 核验续关次数、实测总回合数与是否核实礼装，自动降级异常声称并回传提醒。
- **P1-5 模板误标纠偏与裁剪优化**：
  - `template_index.py` / `server.py`：新增 `delete_template`、`relabel_template`、`list_servant_index` 工具；自动学习成功返回 `verify_hint` 强制核对若点错立即删模板重选；从者头像裁剪框微调为 `112×88` 居中（1080p），避开顶部「等级」与底部「消耗」文字。
- **P1-6 `open_cards` 附加从者名与配队/换人护栏**：
  - `server.py` 维护当前场次 `_active_party`，`open_cards()` 为每张卡附加 `servant_name`（`_view()` 在 `battle` 中附 `servants_named`）；`CLAUDE.md` 与 `WINDOWS_WORKFLOW_HINT` 明确选错立刻删模板重选、不猜禁礼装、后排顺移换人 `x*1` 规则。
- **P1-7 终报回合数与续关客观核验**：
  - `windows_runner.py`：`run_ledger` 追踪 `continues`、`checked_ce`、`wave_max_turns`、`observed_total_turns`；`_validate_final_report()` 新增明显夸大回合数（如实测 15/18 却写 23）与隐瞒续关拦截；`_format_verified_summary()` 逐场列出实测回合与续关次数。
- `tests/test_v080_core_fixes.py` 新增 5 组回归测试（覆盖 `script_trace` 容错、攻略防误标 `verified`、模板删除改名、`open_cards` 附名、攻略/终报回合数与续关拦截）。

## v0.8.0.20261227-0101 — 2026-12-27

- DS 在开发机验证 `0.8.0.20261227-0042` 后修复的编译/清理项：
  - `FlowStateTrackerSelfTest.kt` 的 KDoc 示例 `lib/*` 在 Kotlin 中形成嵌套块注释，
    导致 `Unclosed comment`、`runFlowStateTrackerSelfTests` 未定义；已改写注释示例。
  - `Flow.kt` `match.handle != null` 分支内的 `match.handle?.invoke(this)` 改为
    `match.handle.invoke(this)`，消除 Kotlin unnecessary safe-call warning。
- 验证：Python `compileall` 通过，`pytest tests/ -q` 74 passed + 31 subtests；
  Gradle `installDist` BUILD SUCCESSFUL（无 warning）；`FlowStateTrackerSelfTest` 8/8 passed。

## v0.8.0.20261227-0042 — 2026-12-27

基于 `0.8.0.20261226-2254`（保留 DS 全部 6 项热修）及实测任务 `aa40fbb7` 证据定向修复：

- **修复 Kotlin Bridge `turn_in_wave` 归 0 / 反复归 1 与战斗中途洗白 `servants`（§0A.2 & §3.4）**：
  - `Flow.kt`：`init` 与 `resetSession()` 创建新 `ScriptComponent` 后立即预热 `session.battle()`，根治 Dagger 懒加载构造 `Battle` 时 `Battle.init { resetState() }` 把 `state.stage/turn` 抹回 `-1/-1`（即 `wave=0, turn_in_wave=0`）的致命 Bug。
  - 新增纯 Kotlin、零外部依赖的状态机 `FlowStateTracker.kt` 与 8 场景离线自测 `FlowStateTrackerSelfTest.kt`（可通过 `java -cp ... fgo.bridge.FlowStateTrackerSelfTestKt` 或 bridge 命令 `self_test` 运行）。
  - 对齐 FGA `AutoBattle.kt`：战斗期间禁用 `story`（引入 `storySkipPossible`）与 `bond10_reward`/`ce_reward`/`rank_up`/`friend_request` 匹配；对 `result`/`result_bond`/`result_drops`/`quest_reward` 实行战斗内连续 2 帧确认，彻底杜绝宝具动画单帧闪光误触发 `markBattleEnded()` 导致战斗中途 `resetSession()`。
  - 取消 `noteScreen("unknown")` 立即置离屏标记，杜绝同回合裸 `tap` 技能弹窗引发双加回合；`advance()` 增加持续 ≥2.5 秒战斗过渡判定；扩展 `turnHudRegion()` 宽度覆盖顶栏 `TURN/回合数` 并对零方差二值图安全返回 `false`。
  - `Main.kt`：`advance` 响应新增 `saw_result: bool` 字段，向 Runner 准确通报是否经过真实结算页。
- **修复主线/BOSS 战通关 `total_clears=0` 致无自进化文件与步数不清零（§0A.1）**：
  - `windows_runner.py`：抽离 `_detect_settlement()`，引入跨 `unknown`/`loading` 持久的 `in_battle_session`、`battle_saw_withdraw`、`battle_saw_result` 状态位，修复 `play_cards -> unknown -> advance -> menu` 被 `last_screen="unknown"` 冲掉导致的通关漏判，同时阻止撤退回 `menu` 误判通关；结算后追加 `learn_quest_guide` 沉淀提醒（无 Atlas `quest_id` 同样可按 `quest_name` 记录）。
- **修复 `select_servant` 自动学模板误录「筛选」按钮与旧图错裁（§0A.3）**：
  - `server.py`：`_in_picker_card_grid` 上界从 `0.18*H` 收紧至 `0.24*H`（排除 1080p `y=197` 筛选栏）；`select_servant`/`select_ce` 记录 `armed_screen`；`tap()` 点击前即时抓拍 `pre_tap_img` 避免筛选/滚屏后裁旧图，且从者即时落盘必须同时满足真正离开选择器画面（`after != armed_screen`）；从者裁剪框收紧为 `112×96` 比例并微上移避开「消耗/等级」叠加字。
- **修复终报防串台验证器漏判与反向误报（§5）与礼装核实规则（§0A.4）**：
  - `windows_runner.py`：扩展 `_SIX_SERVANT_CLAIM_RE` 覆盖 `"我方 6 人只剩..."`、`"共6人"` 等表述；删除错误的 `not party_count and max_field <= 3` 误报分支（避免误拦未调 `prepare_battle` 的真实 6 人战）；`select_servant`/自动学习成功时同步收集 `party` 成员。
  - `CLAUDE.md` 与 `WINDOWS_WORKFLOW_HINT` 新增配礼装核实硬规则：看到空白礼装槽且 COST 允许时严禁猜测“特殊编队禁礼装”，必须至少点击 1 次空白槽确认。
- **修复 §6 与 §4.3 残余问题**：
  - `upgrade_planner.py`：`_missing_from_adhoc_servants()` 自动扣减本地最新抓包库存与 QP；`_norm()` 增加 NFKD 去变音符号折叠（修复 `Götterdämmerung` 失配）。
  - `script_selector.py`：`knowledge_flow`/`saved_farm` 校验从者覆盖率，缺从者时不再返回 `can_run_full_script=True`；`team_preset` 分支补全 `owned_only` 过滤。
  - `windows_desktop.py`：保留 `--no-sandbox` 默认行为（不回归白屏），新增 `FGO_EDGE_USE_SANDBOX=1` 便于真机 A/B 测沙箱；新增 Crashpad `.dmp` 增量检测告警；为 `_configure_paths()` 加 `_config_lock` 解决并发重扫竞态。
  - `index_maintenance.py`：接入 `quest_guide` 的修订查看与回滚；`llm_settings.py` 对跨源剥离旧 Key 触发 401/403 给出清晰中文提示。
- `tests/test_v080_core_fixes.py` 新增 6 组回归测试（覆盖结算跨 `unknown`、终报正反校验、筛选按钮拦截与新帧裁剪、养成库存扣减、缺从者拦截、攻略回滚）。

## v0.8.0.20261226-2254 — 2026-12-26

- 修桌面快捷方式打开 board 白屏：v0.8.0 移除了 Edge app 启动参数 `--no-sandbox`，本机
  Edge renderer 在加载 `/board` 时崩溃（Crashpad 有 dmp，窗口标题“已崩溃”）。
  恢复 `--no-sandbox`（该私有 --app 窗口只加载本地 127.0.0.1 board）；实测恢复后同环境
  同 profile 正常渲染。

## v0.8.0.20261226-2200 — 2026-12-26

### P0 核心修复（稳定性与安全）
- **Kotlin Bridge 彻底根治跨战斗状态残留与 `Flow.kt` 回归**：
  - `Di.kt` 拆分 `@Singleton BridgeComponent` 与 `@ScriptScope ScriptComponent`：每场新战斗自动关闭并重建独立的 `Battle`/`ServantTracker`/`StageTracker`/`BattleState`，彻底解决跨战换队后 `ServantTracker` 残留旧 `checkImages`/`faceCardImages`/`supportSlot` 导致 `servants` 变成 `{"2":0,"3":0}` 的根因。
  - `Flow.kt` 引入「战斗过场观测 (`leftCommandScreen`) + 顶部 `BATTLE/TURN` 白字阈值指纹」：修复 `open_cards` 后裸 `tap` 取消选卡导致回合双倍递增的回归，同时修复全程裸 `tap` 点 Attack+选卡导致 `turnStarted` 再次卡死的遗漏，补全 `result_drops`/`quest_reward`/`withdraw`/`story` 转换。
  - `Main.kt` 的 `farm()` 后台看门狗改调纯只读 `Flow.peekScreen()`，消除周回中途触发 `startTurn()` → `initFaceCard()` 抢点屏幕的竞态。
  - `Adb.kt` / `CvPattern.kt` / `device.py` 补全截屏帧边界校验、退出容错和 OpenCV 原生 `Mat` 释放。
- **修复本地 Web API 安全漏洞**：
  - `llm_settings.py`：`fetch_models` 仅在与已保存 `base_url` 同源时附带本地 `api_key`，杜绝跨站/局域网 SSRF 窃取用户 API Key；支持全局共享 `llm_settings.json` 与双模型字段 `planner_model`。
  - `api.py`：为写操作与敏感接口增加 `Origin`/`Referer` 同源校验与 `application/json` 强制检查。
  - `windows_desktop.py`：移除 Edge 启动参数中不必要的 `--no-sandbox`，并在重扫 `FGO_SERIAL` 时同步重建 `_bridge`。

### 六项产品需求闭环升级
- **脚本优先与索引库统一选关/选编队**：新增 `script_selector.py` 与 MCP 工具 `select_quest_script`、`select_formation_script`（及 API `/api/scripts/recommend`），按「最优周回流 → 已保存周回计划 → 敌阵脚本 → 固定模板 → 历史攻略」严格脚本优先决策，并校验持有从者覆盖率。
- **从者养成需求自动选本与选脚本**：新增 `upgrade_planner.py` 与 MCP 工具 `plan_upgrade_farming`、`set_upgrade_targets`（及 API `/api/upgrade_farm_plan`），打通养成目标 → 缺口素材/QP → 自由本推荐 → 已有脚本优先匹配；同步修复 `bond_fill.py` 好友助战 0 COST 计算。
- **自学习优化与更新脚本**：`script_trace.py` 放宽“宝具 + 凑数补刀面卡”编译为原生 FGA `farm_command`；`enemy_index.py` 收紧更高血量上限容差至 +5%、新增 `enrich_script` 补全候选中缺失的编队/助战信息、新增 `optimize_or_update`（MCP 工具 `update_and_optimize_script`）按「无令咒 > 原生 FGA 脚本 > 更少回合 > 更少步数」自动升级并替换劣质脚本；修复 `windows_runner.py` 结算双计次问题。
- **AI 推理与攻略学习推进主线**：新增 `strategy_index.py` 与 MCP 工具 `lookup_quest_guide`、`learn_quest_guide` 沉淀主线/高难 Boss 机制、对策与伤害校准倍率；升级 `plan_battle` 适配 Windows 独立版 OpenAI 兼容 API（优先使用 `planner_model`）。
- **防误氪安全回体与终报确定性核验（Issue 2）**：
  - Bridge 新增 `refill_ap`（代码级禁止圣晶石），`windows_runner.py` 增加确定性苹果上限拦截。
  - `windows_runner.py` 精简在线工具集、去重合并提示词、强限单轮 1 个游戏动作工具、跨战重置 `server._brief`、维护 `run_ledger` 并在终报前拦截串队幻觉（附程序核验摘要）。
- **日服与分辨率适配**：`Prefs.kt` / `bridge.py` / `emulator_adb.py` / `windows_sync.py` 全面接通 `FGO_SERVER=jp`；`support_index.py` 修复技能 `>=` 匹配并支持分辨率自适应缩放；修复 `server.py` `select_servant` 自动学习误录筛选按钮问题与 `cardmarks.py` 缺图容错。
- 新增 `tests/test_v080_core_fixes.py` 回归测试集。

### DS 接手验证修复
- `index_audit` 增加 `INDEX_DIR` / `FILE` 标准接口（保留 `AUDIT_FILE` 兼容），修复
  `test_v080_core_fixes.py` 对该模块 monkeypatch 的 1 个失败。
- `Flow.back()` 显式 `: Unit` 返回类型，消除 Kotlin 2.5 将升级为错误的 expression-body
  return warning。

## v0.7.7.20261226-0131 — 2026-12-26

- 修 FGA bridge Flow.kt 的 turn 状态机：手动 tap 选卡后 turnStarted 未清零，后续
  `startTurn()` 提前 return，导致 `battle.turn_in_wave` / `servants` 冻结、跨新战斗
  也不 reset（表现为用旧战斗的轮次/队伍状态）。
  现在手动选卡结束回到战斗画面（syncCardsOpen 关闭、advance/screen 命中 battle）及
  result() / menu·support·repeat 离开战斗都会清 turnStarted，重新走 nextTurn() /
  resetState()，新战斗从第 1 回合重新正常计数。
- runner 模板提示加最终报告防串台规则：写报告/笔记前按最后截图/state，只列当前战
  实际在场从者，不得复用旧战（终章_序）的 6 人队名单或“6人”表述。

## v0.7.7.20261225-2234 — 2026-12-25

- P0 索引 schema v2（enemy_index）：
  - tier（candidate/verified/probation/disabled）、stats（runs/success/fail/streaks/last times）、
    revision、last_failure 骨架
  - v1→v2 自动迁移：有胜绩且 active→verified；active 但0胜0负→candidate；inactive→disabled
  - 每次写 revision 快照 `index/revisions/enemy_scripts/<id>/rN.json` + v1 legacy 备份
  - `record_result(..., failure=...)` 保存结构化失败骨架（wave/turn/step/kind/screen/command/screenshot）
  - `validate_doc()` schema 校验；读写加锁；lookup/save 等旧 API 兼容
- P1 自动提炼：runner 记录每步 trace（screen、pre/post wave/turn、act、cards/nps）；
  手动通关时自动从 trace 生成 candidate 脚本并通知模型，失败写明原因，绝不再静默丢。
  - 全回合无 face cards → 合成 FGA `farm_command`；有指定 face cards → `turn_script`
  - 新增 `execute_turn_script` 按回合 {act,cards,nps} 重放（显式 trial）
  - candidate 默认不被 lookup 返回（P3 起改为返回但排在 verified 之后，仅 trial）
  - candidate 自动保存不改变 verified；执行结果仍按 P0 schema 记录
- 自动提炼只在手动来源（advance / play_cards / record_flow_index）触发；
  execute_enemy_script 仍由自身直接 record_result，不重复提炼。
- P2 失败上下文：`record_result(..., failure=...)` 保存 kind / wave / turn / step_index /
  screen / command / screenshot；`out_of_budget` 单独计 `budget_aborts`，不计 fail。
  `execute_enemy_script` 失败捕获截图 + farm_exit/last turn/actual_turns/deviation，返回 failure
  摘要；farm 异常转 kind=exception；runner 步数预算耗尽在 task 上标 failure_kind=out_of_budget。
- P3 多脚本排序：lookup 默认返回 candidate（不再默认隐藏），按 shape/HP precision → tier
  (verified>probation>candidate) → Wilson lower bound → EWMA/近10 → 样本量排序；
  返回 `rank` / `why_selected` / `ranking`，服务器返回 `recommended`；
  新增 `support_available` 可选硬过滤；stats 增 `recent`/`ewma`。
- P4 生命周期：新脚本 candidate；连续成功≥2、总样本≥2、成功率≥0.75 → verified；
  2连败 → probation，3连败 → disabled；成功重置 fail streak、失败重置 success streak；
  阈值可在 `data/index/enemy_script_rules.json` 配置（默认2/2/0.75/2/3）。
  lookup 默认有 verified 时只给 verified；没有 verified 时返回 candidate/probation 试验；
  include_candidates=true 可显式允许 candidate；已有旧脚本迁移保持 verified。
  拒绝 out_of_budget 改 tier/streak。
- P5 过期与失效：events 用 valid_until（缺省用 last_verified_at+TTL）；chapters/flows/
  enemy scripts 用 last_verified_at+TTL（默认30天，FGO_INDEX_TTL_DAYS 可覆盖）；
  flows 存 Atlas quest digest，quest 数据变则 stale。读取默认跳过 stale，不删除；
  include_stale=true 可查看 stale + invalidated_reason。重新成功 record_result /
  record_flow / 重新 upsert event/chapter 会刷新 last_verified_at（并接受新 digest）后
  才可再次进入 lookup。notes 解锁条件过期只写 `notes/_meta.json` 的 needs_recheck，
  不改正文；read_notes 显示警告，新增 mark_note_needs_recheck / mark_note_verified。
  旧 flows 已回填 last_verified_at 与 atlas_digest 基线。
- P6 清理/隔离/回滚：events/chapters/flows/enemy_scripts 每次写入递增 revision 并存
  `index/revisions/<kind>/<id>/rN.json` 快照；`rollback_index(kind,id,revision)` 恢复旧
  revision 并生成新 revision（可再回滚），旧快照不覆盖。events 的“删除”改为 archived
  软删（保留记录/图片/history）。可疑脚本自动 quarantine（2连败 wrong_screen/exception），
  lookup 跳过；恢复需重新验证/释放。candidate 自动去重（内容相同，含与 verified 重复的
  candidate 归档；同 shape candidate 上限可配）不归档 verified。索引审计日志
  `data/index/audit.jsonl` 记录提升/降级/屏蔽/archive/dedupe/rollback 的时间与原因。
  `cleanup_index` 只归档 candidate/expired（dry-run 默认），永不碰 verified。

## v0.7.6.20261225-2102 — 2026-12-25

- 前置未满足立即停（强制）：锁定条件→只去能直接显示数字/状态的界面；同屏 zoom最多2次；
  不满足就 set_goal(Blocked: ...) + final 报告，禁止翻列表耗到预算0；每次新结论立刻更新 goal。
- runner 每轮 prompt 同步追加该提醒。
- notes/grand-duel-caster 追加已确认解锁链：终章_序→冠位认定战→冠位星座开放数≥12。

## v0.7.6.20261225-1811 — 2026-12-25

- 清理 base 打包泄漏：build 不再 seed 主号专属 `team_presets.json`、
  `bond_preferences.json`、`bbc_templates.json`。基础包只保留公共静态数据
  （bbc_servant_ids/model_api_catalog）和默认敌阵脚本/素材清单。
- `accounts.create` 的共享默认同步收紧，不再复制上述个人配置。

## v0.7.6.20261225-1805 — 2026-12-25

- 账号初始化 bug：team_presets 是账号专属，不再从主号复制到新账号（已移除 acc3 的误拷贝）。
  `team_presets()` 若本账号未建立会返回明确提示，而不是抛错/借用别号。
- 重写“索引执行闭环（强制，按顺序）”：lookup_enemy_scripts 命中后脚本=计划；
  点任务直接到 `screen=support` 是正常入口，禁止 back 找不存在的队伍确认画面；
  禁止为确认编队回到 菜单→编队。runner 每轮 prompt 同步更新。
- build 改用 `accounts.default.json`（main+jp），不再复制 live `accounts.json`（active 的账号）。
- 新 base 锚点：0.7.6.20261225-1740 → 本版出相对它的更新包。

## v0.7.6.20261225-1740 — 2026-12-25

- 多账号切换：board 顶部「账号」下拉 +「切换」+「＋」新建。
  - 根目录 accounts.json：id/name/server/data；每账号独立 data 目录
  - /api/accounts、/api/accounts/create、/api/accounts/switch
  - 切换后自动关旧窗口/停服务，以 FGO_ACCOUNT 重启到新账号（不串数据）
  - 新账号 data-accounts/<id> 只复制公共设置 + 默认脚本；不复制 roster/ces/notes/capture/index
- runtime_profile 读取 accounts.json；FGO_ACCOUNT 优先，兼容 FGO_SERVER/FGO_DATA_DIR
- build 将 accounts.json 一起打进包

## v0.7.5.20261225-1517 — 2026-12-25

- 版本号改为 `X.Y.Z.修改时间`：大改 X，大功能 Y，小功能 Z，小修只刷新最后的时间戳（不改数字版本）。
- 本次为小修改：数字版本保持 0.7.5，只追加修改时间 20261225-1517。

- 禁止为了“确认编队”绕去 菜单→编队：任务开局强制提示 + CLAUDE 规则。
  已指定队伍/有匹配模板时，直接进任务，在进入前的「队伍确认」画面核对；
  只有要换人/礼装/御主礼装才进编队菜单。

## v0.7.4-beta — 2026-12-25

- `lookup_ce` 支持用户常用礼装绰号：醉贞→Holy Night Supper(#390/圣夜晚餐)、
  黑杯→The Black Grail(#48/黑之圣杯)，避免连续9次盲猜名称。
- `select_support` 的 `level` 改为最低等级下限（不再精确相等），
  避免把旧助战模板的 Lv100 当成本轮门槛；默认 max_scrolls 8→3、refresh_rounds 1→0。
- CLAUDE 强制规则补充：旧模板等级不是要求、按计划传 level≥1、miss 后直接手动选并 record。

## v0.7.3-beta — 2026-12-25

- 日服 (JP) profile：`FGO_SERVER=jp` / `--server jp` → 独立 `data-jp/`（队列、索引、笔记、
  设置、日志全隔离），包名切 `com.aniplex.fategrandorder`；无固定 Activity 时用 monkey 启动。
- 日服不要求抓包：没有 roster/账户数据时用画面事实、update_servant/update_ce 与模板自动学习。
- 加入 BB 日服 UI 素材：battle/JP、battle/public、commands_JP、expball/JP。
- `/api/version` 增加 `server`；view state 每次带 `server`；文档 docs/JP_SERVER.md。

## v0.7.2-beta — 2026-12-25

- 从者/礼装自动学习：`select_servant` / `select_ce` 返回 `index_miss` 时会 armed 学习状态，
  手动点对头像或礼装后（离开选择器）自动从点前截图裁剪并把模板写入索引，返回 `learned_template`。
  - 从者：点中即自动记录
  - 礼装：先记录候选点，点「决定」离开选择器时自动记录
  - `back` / 成功 select 时清除 pending，避免误记
- 更新 CLAUDE.md：miss 后不要再调用 record_*，直接手动点对即可自动建档。

## v0.7.1-beta — 2026-12-25

- 更新包示例：只覆盖 v0.7.0-beta 基础包之后变化的文件

## v0.7.0-beta — 2026-12-25

- 引入 BBchannel 必需素材到项目：`src/fgo_agent/bbc_assets/`（assist / classcard / servantface /
  servant_skill / battle/CH / masterequip / masterface / commands_CH，约135MB）
- 打包拆分为「基础包」与「更新包」：
  - 基础包含完整程序、上述资源和默认敌阵脚本 `data/index/enemy_scripts.json`
  - 更新包只含相对基础包变化/新增的文件，并写 `UPDATE_INFO.json` 声明 base 版本和哈希
- 修复 `execute_enemy_script` 遇到「请点击游戏界面」技能强化提示卡死：
  后台跑FGA farm，同时监控截图模板（0.99998）自动点(960,800)
- 敌阵模板 lookup 支持 `shape="*"` 通用兜底；已写入 BBC 基础地铺脚本
  （Caber_泳装艾蕾_Caber_光狐）

## v0.6.2-beta — 2026-12-25

- 修复应用重启后旧任务卡在 `running` 的僵尸状态：
  - `tasks.state()` 发现 Windows runner 不在运行但仍有 running 任务 → 自动标为 failed
  - error 写「任务被中断…点击重试可重新排队」，UI 的重试按钮可用
  - 不再永远显示 running / runner=false 不动

## v0.6.1-beta — 2026-12-25

- 修复“首次通关不建档 → 脚本缓存永远为空”的循环：
  - `lookup_enemy_scripts` count=0 时返回 required_after_clear 强制说明
  - windows_runner 记住 lookup miss 的 shape；该敌阵通关后向模型上下文注入
    “必须先 save_enemy_script 再继续下一本”的强制 user 消息（不是只写行动日志）
  - save_enemy_script 成功清除提醒
  - `select_support` miss 返回“手动选后必须立刻 record_support_template”；CLAUDE 同规则

## v0.6.0-beta — 2026-12-25

- 完善敌阵模板脚本执行闭环：`execute_enemy_script(script_id)` 在战斗画面一次调用，
  用存储的 skill_command 交给 FGA `farm` 整场自动打完，不需要 AI 逐回合 `act`/`play_cards`
- 自动回写 enemy_index：success/fail、runs、实际 turns、`predicted_turns` vs 实际偏差；
  失败多于成功自动 active=false
- `execute_enemy_script` 的 runs>0 也作为通关清零信号（windows_runner 步数预算）
- 回归：lookup shape/HP容差、成功/失败回写、偏差记录、自动通关清零、支持条件等

## v0.5.0-beta — 2026-12-25

- 新增敌阵模板脚本缓存 `data/index/enemy_scripts.json`
  - `lookup_enemy_scripts(shape, hp_per_wave, tolerance)` 按每波敌人数 shape 与每波HP匹配
  - `save_enemy_script(...)` 保存 队伍/礼装/助战条件/skill_command/逐面动作/预测
  - `record_enemy_script_result(...)` 记录实际 turn/剩余HP/成败，失败过多自动停用
  - 新敌阵 HP 明显高于已通过案例不会自动复用
- 决策提示改为：先查敌阵模板缓存；命中直接复用，未命中才决策并写脚本

## v0.4.1-beta — 2026-12-25

- `select_support` 自动从 Atlas 数据解析目标从者职阶，并自动点击顶部对应职阶标签
- 扫描无结果时自动点击右上「列表更新」并重新扫描（refresh_rounds，默认1次）
- 真实助战界面录入了首条 support 模板（C.I.E.L Lv100 10/10/10 NP1），
  不含好友名/签名；实际 select_support 匹配0.9986并点击成功
- 回归：自动结算模拟、助战条件匹配、自动切职阶 (caster→680,180) 测试通过

## v0.4.0-beta — 2026-12-25

- 步数预算自动结算：`play_cards`/`advance` 后从 `cards`/`battle` 回到 `menu`/`repeat`/`ap_refill`
  且 `battle` 字段消失时，即使模型忘了 `record_flow_index` 也自动清零
- 强制规则：羁绊只看结算截图，不再菜单→编队→灵基一览反复查（最多首场记基线）
- 助战脚本 `select_support(servant, ce, level, skills, min_np_level)`：
  - 按 从者/礼装/等级/技能等级/宝具等级 条件匹配；**好友名不参与筛选**
  - 自动逐屏扫描当前职阶助战列表、匹配模板、点击
  - 配套 `record_support_template(...)` 录一行裁剪与条件；`list_support_index(...)` 查看
  - 索引在 `data/index/supports.json` + `data/index/templates/supports/`

## v0.3.3-beta — 2026-12-25

- CE 模板支持同一礼装的多个视图（variant: picker / formation）和 tags
- 预置两张羁绊礼装索引（每张 2 个视图）：
  - Great Detective Foumes — picker + formation（标签 羁绊礼装 / 名侦探芙芙）
  - Chaldea Lunchtime — picker + formation（标签 羁绊礼装 / 午餐时光）
- `select_ce` 参数可按礼装名或标签查询；新增 `list_ce_index(tag)` 查看已建 CE 索引
- CE 模板只保留卡面/缩略局部，不再保存整屏截图
- picker 模板按原游戏1912/1920截图实测尺寸建立；在真实礼装选择截图上命中
  Foumes 0.9048 / Lunchtime 0.8860；formation 用用户提供原尺寸裁剪

## v0.3.2-beta — 2026-12-25

- 模型上下文只保留最新一轮截图：添加新截图前，旧的 `image_url` 消息替换为一行省略说明
  - 文本对话/工具输出保留
  - 前缀已生成并保存的索引截图和模板文件完全不受影响
  - 单测模拟3次 look，模型收到的图片数为 [0,1,1]，不再累积

## v0.3.1-beta — 2026-12-25

- 步数预算改成“单次结算预算”：确认通关结算后清零，下一次本重新获得预算
  - 默认 max_steps 100 → 40
  - 已保存的旧默认 100 自动迁移为 40；自定义值保留
  - 计数信号：`farm_battle.runs>0`、`record_farm_result`/`record_template_result` success、
    `record_flow_index(outcome="success")`、`advance` 停在 `repeat`
  - 结算日志写明“步数预算清零”，总执行步数仍记入结果 turns
  - 设置界面标签改为“单次结算步数（通关后重置）”

## v0.3.0-beta — 2026-12-24

- 统一长期索引库：活动 / 章节 / 周回最优解 / 原生分辨率模板（`data/index/`）
- 从者、礼装索引优先选择：
  - `record_servant_template` / `record_ce_template` 一次性记录截图模板
  - `select_servant` / `select_ce` 原分辨率直接匹配并点击（不逐次缩放）
  - 实机验证：从者正向换人并取消恢复、礼装选中并 back 取消、误点解除恢复
- 界面索引：`record_screen_template` + `look()` 自动扫描返回 `index_screens`
- 章节索引：`record_chapter_index`（同名章节/复刻不重置 first_seen）
- 周回方案索引：`record_flow_index` / `index_best_flow`
  - 无令咒 > 回合更少 > 步骤更少，只有严格更优才替换 active。
- 坐标统一：`look()` 返回 `screenshot_size`，所有坐标用截图原生像素（当前 1920×1080）；zoom 边界跟随实际截图。
- Atlas 图标预置（`refresh_icon_index`，受 CDN 网络影响）
- 提示词全量更新：索引优先、解除卡警告、取消恢复、章节/周回索引规则。

## v0.2.0-beta — 2026-12-24

- 新增「活动」页：长期活动索引，无活动时为空；有活动并成功建档后显示
- 新 MCP 工具 `index_events()` / `record_event_index(title, main_count, free_count, quests, notes)`
  - 用当前游戏截图 + 活动名 + 主线/自由本数量建档
  - 同名活动（复刻）复用同一 id，不重置 first_seen/见次数/关卡
  - 索引长期保留；只有用户在活动页手动点「删除索引」才删除
- `data/index/events.json` + `data/index/events/<id>-cover/latest.jpg` 持久存储
- API `/api/index/events`、`/api/index/events/{id}` (DELETE)、`.../{id}/image`
- 新规则写入 CLAUDE.md 与 Windows 任务提示

## v0.1.1-beta — 2026-12-24

- 修复旧版模拟器（Android < 14，例如雷电9）抓包CA注入失败：`nsenter: not found`
  - 无 `/apex/com.android.conscrypt/cacerts` 时走 legacy `/system/etc/security/cacerts` tmpfs 路径，不再调用 nsenter
  - Android14+ 有 APEX 时优先 `nsenter`，没有时尝试 `toybox nsenter`
- 版本号在窗口标题、页面、API、VERSION.txt、zip文件名

## v0.1.0-beta — 2026-12-24

首个公开 beta。当前版本在界面右上角、窗口标题和 `VERSION.txt` 中显示，API 见 `/api/version`。
以后每次修改重新打包，先递增 `src/fgo_agent/version.py` 的 `APP_VERSION`，并在本文件记一条。

### 本版内容

- 完全解绑 DSH：独立 OpenAI-compatible runner，模型列表下拉、推荐 API 目录（海内外）
- 打包为 Windows exe（PyInstaller onedir），内置 JDK21、标准 adb + UCRT/VC 运行库、bridge、素材
- Windows 多模拟器 ADB 探测：雷电/BlueStacks/夜神/MEmu/逍遥/MuMu，按 serialno 去重，有界扫描
- 程序内真实「同步」抓包：adb root、Android14+ Conscrypt CA 注入、内置 mitmproxy、adb reverse、
  FGO 重启、捕获 ac.php、数字规范化、导入从者/礼装、自动刷新看板（约40-170秒）
- 无抓包提示改为「尚未同步数据抓包」；不再显示脚本名/路径
- 抓包/ADB 失败熔断：连续5次工具失败或同错3次停止，避免模型无限重试
- 强制选人规则：先重置筛选器、快速配队、先浏览 farm_plan_for / team_presets / team_templates 再考虑新配队
- 内置灵基/技能培养目标编辑器（无需 Chaldea）：本地 data/upgrade_plan.json，重算素材和 QP
- 单实例保护；windowed exe 所有 adb/后台子进程加 CREATE_NO_WINDOW（修复由于无控制台而每个adb命令弹一个黑窗的“窗口无限增生”）
