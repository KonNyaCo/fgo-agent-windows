# fgo-agent Changelog

## v0.9.0.20270101-0210 — 2027-01-01

仅文档补丁，无功能代码变更：

- 同步 README「开发过程与 AI 使用披露」：补充 0.9.0 阶段分工——以 DSH（DeepSeek Harness：总管 + S-01 实机 / S-03 Debug / S-02 发布）为主，GPT（OpenAI）经用户转交的复核/定向修复文档参与部分复核与修复，早期以 DS 4.3 Flash 与 Gemini Neon 为主；明确 T-006/T-007 助战时序与刷新 loop 由 DSH S-03 直接修复，用户全程定目标、授权实机并做最终验收。
- 版本号同步至 `0.9.0.20270101-0210`；功能与 `v0.9.0.20270101-0120` 相同。

## v0.9.0.20270101-0120 — 2027-01-01

自 `v0.8.0.20261228-0116` 起的累计更新：新增「纯脚本周回」固定路线，并加强索引隔离、决策校验、目标验收与 QP 路线稳定性。

### 纯脚本周回 / 固定路线

- 新增固定路线绑定、界面核对、预设队伍选择、固定行动表执行、结果证据与验证标记。默认队列只跑纯脚本任务，旧版 AI/自定义任务单独启动；运行固定路线不调用模型。
- 首次绑定支持在预览图上人工标记目标；可选调用视觉模型给出步骤坐标建议，仅在显式请求时发生，模型不参与设备点击、保存路线或固定路线运行。
- 新增使用桥接包原生 FGA 解析器的离线命令/波次/令咒校验；Box 按图鉴编号或唯一名称匹配，未持有、空 Box 与编号冲突时停止；按实际波次执行并记录结果证据。
- QP 固定路线实机修复：页面比对改为比较稳定区域，忽略「上次执行」标记、活动横幅、AP/资源数值等动态装饰，同时继续拒绝目标区域、关卡标题或队伍卡片真正变化的页面。
- 路线参考页签优先、有界助战扫描与刷新确认链、等待页面可交互、开始任务最多 6 次尝试并仅以进入战斗为成功；保留 fixed_pending 保护，不自动重放结果未知的出击。
- 修正 QP 路线的开始任务坐标为 (1735,1010)；当前画面已匹配目标队伍模板时跳过 switch 并记录 `switch_skipped`，不再多点 (848,73)，未匹配时仍保留 switch。正式 `fixed_runner` 已在 QP 单场路线完成实机验证。

### 索引、决策与安全

- 失败教训单独保存在 revision 中，查询只返回未验证提示，不再与已验证攻略合并；有续关/令咒等非干净通关证据或事实警告的攻略不能标为 verified；被标脏的历史版本默认拒绝回滚，不同 quest 的攻略不以模糊标题串用。
- 手动战斗只采信本场登记的队伍；缺登记、缺从者、空 Box 或通配缺少 HP 依据的自动候选更严格隔离，不再误报为可完整执行；按 ID 直接执行也会检查停用、隔离与归档状态。
- 从者/礼装自动建档须由同一次卡面点击离开选择器，过滤筛选弹窗、页眉与确认栏操作；新截图不可用时放弃学习，既有头像不会被试选覆盖。新增模板删除、改名和核对。
- 主线任务与战斗规划预读章节索引；新增账号独立的连携记录 `lookup_team_synergy` 与 `rehearse_team_turn` 只读回放，区分暴击观测与宝具伤害，并核对当前阵容、发牌、星、增益、技能次数、敌充能与生存条件。
- 运行器在 `act` 成功后清除此前指令界面未就绪计数；按次记录外层模型、规划模型和重试用量，缺失费用数据标为未知。

### 目标验收与运行器

- 目标契约支持 `primary_goal`（advance_story / spend_ap / generic）、`forbid_ap_burn_detour` 与一次性任务；主线任务必须有 `story_clears`，非主线通关不能替代，出现非主线或未归类清关时不能因 AP<25 判 done。
- 修复「消耗AP20」等入场成本被误判为「把 AP 消耗到阈值」：显式一次性约束优先于泛化 AP 描述，目标改为一次核验通关；最终报告验收从当前任务文本重新推导契约，支持 payload/params 显式覆盖，不再沿用旧的错误契约。
- 修正为达成 AP<25 验收而改刷非主线关卡的行为；修正战斗菜单撤退被误计通关、全灭撤退误计续关，以及手动停止后 runner 状态滞留和队列并发写问题。

### 测试

- 开发机 Python 全套 **212 passed + 31 subtests passed**（含画面素材与已构建 bridge）；自动化测试不等于完整实机验收。

## v0.9.0.20261230-0910

- 修复固定路线在实机页面出现“上次执行”标记、活动横幅、AP 或资源数值变化时被整屏匹配误判为失效的问题。
- 选关、确认、切队和出击步骤改为比较稳定的界面区域，同时继续保留点击目标和队伍卡片校验。
- 增加动态装饰回归测试。固定路线仍会拒绝目标区域、关卡标题或队伍卡片真正变化的页面。

## v0.9.0.20261229-1515 — 2026-12-29（本地调试版）

- 首次建立固定路线时可按步骤请求视觉模型给出目标坐标建议。模型请求只在登记页面显式点击时发生，不会点击设备、保存路线、启动任务或参与固定路线运行。 可选开启“高置信度时自动采用”，达到 90% 的坐标会自动登记。
- 人工点击建索引继续保留，低置信度或模型失败时可以直接在截图上点选。建索引面板改成 分步说明，并标出可选步骤。

## v0.9.0.20261228-2350 — 2026-12-28（本地调试版）

- P0 使用桥接包的原生 FGA 解析器离线校验命令、波次和令咒。Box 按图鉴编号或唯一名称匹配，未持有、空 Box 和编号冲突时停止。区分同名节点的敌人和检索参数与实际战斗证据。
- P0 按每次运行记录独立用量，包含外层模型、规划模型和重试。旧任务重试时清理残留字段，缺失的费用数据标为未知。记录索引本身不能触发结算。
- P1 新增固定路线标记、出击前画面核对、预设队伍选择、按实际波次执行的 FGA 战斗、结果证据和限次再战。只读标记不操作游戏。正常执行和异常分支均不调用模型。
- Windows 队列默认只运行纯脚本任务。单独点击旧版执行按钮才运行其他任务。详见 [操作说明](docs/FIXED_ROUTES.md)。

## v0.8.0.20261228-1735 — 2026-12-28（本地调试版）

- D1 失败尝试的原文单独留在历史版本中，查询只返回未验证提示。撤退与通关按两种顺序写入，均不会合并彼此的机制、队伍和伤害校准。
- D2 手动战斗仅采纳本场 `register_party` 登记的真实队伍，保留同名助战和可选礼装信息。查询、试配、单次点击和事后脚本保存均不得替代实际登记。缺少登记的自动候选默认停用。
- D3 通配脚本缺少 HP 依据时不参与具体敌阵匹配，其他通配匹配仅供试验。选脚本时跳过缺人的方案，精确候选可见。按 ID 执行也会检查停用、隔离和归档状态。
- D4 从者自动建档须由同一次卡面点击离开选择器，过滤筛选弹窗、页眉和确认栏操作。新截图不可用时放弃学习，既有头像不会被试选覆盖。
- D5 主线任务与战斗规划预读章节索引。回到菜单时提醒根据地图更新进度、下一节点及已通关节点。未观察到的数量保留为空。
- D6 增加账号独立的连携记录与 `lookup_team_synergy`。选队、出牌、伤害估算和规划区分暴击观测与宝具伤害，核对当前阵容、发牌、星、增益、技能次数、敌充能与生存条件。`rehearse_team_turn` 可按补全的逐回合记录和实际手牌只读回放，缺失轨迹不会生成脚本。
- 运行器在 `act` 成功后清除该操作此前的指令界面未就绪计数。仅等待或查看不会重置计数，连续失败和全局失败上限仍生效。
- 验证覆盖 107 项测试与 31 个子测试。另用现场日志离线验证两次撤退后通关的攻略隔离和六人队伍提取。未在模拟器执行新战斗。

## v0.8.0.20261228-0116 — 2026-12-28

修复「为达成 AP<25 验收，改刷种火等非主线关卡」的逃兵行为（其余内容同 0105）：

- 任务契约新增 `primary_goal`（advance_story / spend_ap / generic）与 `forbid_ap_burn_detour`；
  主线任务的 `stop_when` 改为「推进主线（需有主线通关/进度证据）；AP<25 只是尝试预算，不是完成
  条件；禁止种火/强化/宝物库等非主线凑 AP；主线卡关→blocked」。纯 AP/farm 任务保持原逻辑。
- `_new_fight_facts` 新增 `quest_name`（从 `select_quest_script` / `register_party` /
  `prepare_battle` 的 quest_name 参数获取）；通关结算新增 `story_clears` / `side_clears` /
  `unclassified_clears` 分类计数并写回 run_ledger。
- `_evaluate_goal_completion`：主线任务必须有 `story_clears`，且只要出现 `side_clears` 或
  `unclassified_clears` 就不能因 `AP<25` 判 done（即使之前已有主线通关）；原因会回给模型。
  总通关数/种火通关不再能替代主线进度。
- 系统拒绝文案与 `_system_prompt` 明确：绝不得为满足 AP<25 改刷种火/强化/宝物库等非主线关卡；
  主线关卡确实打不过时报告明确 blocker，标 `blocked` 而非 `done`。
- 测试新增：`X-B 主线1次 + 种火1次 → AP 5/142 仍不 done`、未归类 clear 同样拒绝、quest_name
  捕获与 side-quest 名称判定。core 33 passed。

## v0.8.0.20261228-0105 — 2026-12-28

接入 GameWith（ゲームウィズ）攻略站（其余内容同 2340）：

- `web_guide.WHITELISTED_HOSTS` 加 `gamewith.jp` / `www.gamewith.jp` + `search.gamewithservice.jp`；
  返回 `whitelisted_sites`、no-source 提示、server docstring、CLAUDE/runner 提示都加入 GameWith。
  GameWith 的 FGO 第2节攻略 `https://gamewith.jp/fgo/article/show/536720` 有進行度5/6 的具体机制与
  「全体宝具で取り巻きごと」「ターゲット集中」「奇数ターン3連発」等明确打法。
- 新增 `_search_gamewith`：GameWith 搜索页是 Vue（HTML 表单无结果），改为读取页面
  `<gds-walkthrough-search>` 的 `game-id/timestamp/request-token`，再带
  `X-GAMEWITH-REQUEST-TOKEN` + `X-GAMEWITH-TIMESTAMP` header 调用公开全文搜索 API
  `search.gamewithservice.jp/api/v2/search/fulltext/article`。已实测 top 命中 536720。
- `_http_get_text` 支持额外 headers，并对 429/500/502/503/504 做 3 次重试（GameWith 间歇性 500；
  实测重试可成功）。`lookup_web_guide` 候选先按标题与本次 quest/chapter/class 的相关性预排序
  （避免冠位 Archer 等无关页挤掉；抓取 cap 5→8），新增冬木章专用 query「原初特異点 冬木」，
  搜索 query 取前3个。
- `extract_structured_guide` 新增 `extracted.relevant_sections`：GameWith 单页含進行度1–8，
  原 7 个 bucket 只取全页前几个匹配而只见進行度1/2；现按「第N節...進行度N」切段，按可操作
  关键词密度取 top2 原文段。实测 X-B/X-G lookup 都包含 GameWith 536720 且 relevant_sections
  含「全体宝具...」「奇数ターン...」「ターゲット集中」。
- 测试 33 项 core（新增 GameWith tokenized search + direct article 测试）；全量 93 passed +31 subtests。

## v0.8.0.20261227-2340 — 2026-12-27

DS review 2325 后的补丁（其余内容同 2325）：

- **修 `web_guide._pick()` 正则 join**：调用传的是单个 alternation 字符串，原 `"|".join(patterns)` 会拆成逐字符，导致 AppMedia 抽取结果全是导航条（`turn_pattern`/`debuff_triggers` 都不含真实机制）。现在 str 直接作 regex（tuple 仍 join），并强化测试断言必须包含「奇数ターン」真实句、不能含「攻略Wiki」。
- **修 P0-2 未报 AP 绕过**：`_evaluate_goal_completion` 对 `spend_ap_until_empty` 任务原先把 `reported_ap is None` + `total_clears=1`（不提 AP）判为 satisfied；现在没有 AP 数值或明确耗尽/回体上限证据一律不通过，补回归测试。
- **修 `lookup_web_guide` 搜索路径**：AppMedia 站内搜索对长 query 返回 0 件，短 query「アーチャー戦」能命中目标；`build_search_queries` 现将短 query 放首位。另在 `score_candidate` 给标题含「掲示板/コメント/質問」的留言板降 70 分，避免评论页压过攻略正文。真实搜索复测：target 85 → top，留言板 30，旧新宿 25。
- 已知外部限制：kamigame 站内搜索是 Google CSE 前端渲染，当前 `_search_kamigame` 的 `/fgo/search.html?q=` 404、改 `/search.html?q=` 也只有壳页；kamigame 仍只能用 `direct_url` 精准取正文。Mooncell opensearch 对长日文查询无结果。

## v0.8.0.20261227-2325 — 2026-12-27

基于 `0.8.0.20261227-1920`（完整保留 DS review 的 `#38 C狗` / `Memory of Londinium` / `_is_retreat_after_withdraw()` 与全部 25 项测试）及终章第 2 节 X-B 实机任务 `438bc7c6`（758 events）深度复盘，全面修复 P0-1、P0-2 及 P1/P2 策略与知识约束问题：

- **P0-1 根治「战斗菜单撤退」被误判通关并生成假 candidate（如 `es-67121f833131`、`es-5a5f2345bc34`）**：
  - `windows_runner._detect_settlement()`：彻底移除 `or manual_actions > 0` 推导逻辑，回到 `menu` / `ap_refill` 必须具备正向结算证明（`new_screen == "repeat"`、`battle_saw_result`、`saw_result=true` 或显式 `result/bond/exp/drop` 画面），`menu + saw_result=false` 永不算通关。
  - 新增 `windows_runner._is_menu_retreat_from_battle()`，与 DS 的 `_is_retreat_after_withdraw()` 统一接入撤退收口：确认菜单撤退或全灭撤退后记录 `total_retreats += 1` 与 `retreated_fights`，清 `in_battle_session`、`battle_saw_withdraw`、`battle_saw_result` 与 `party_hint_sent_in_epoch`，调用 `server.reset_battle_context(reset_bridge=False)` 使旧 `_active_party` 立即失效，重置 `battle_trace`——**严禁递增 `total_clears`、严禁提炼假 candidate、严禁清零 `budget_used`**。
- **P0-2 根治任务目标未完成（如 AP 145/142 且 0 通关）却擅自收工并落盘 `status="done"`**：
  - `windows_runner.py`：新增 `_extract_task_goal_contract()`、`_parse_reported_ap()` 与 `_evaluate_goal_completion()`。模型交终报时先做事实核验，再做确定性目标完成度验收：若要求消耗 AP 至用完（默认 `<25`）或推进主线而仍剩余充足 AP、通关不足且无明确硬 blocker，前 2 次硬拒绝并回发继续指令；若仍未达成则落盘 `status="blocked"`、`goal_status="blocked"`、`exit=2` 及 `error` 说明，**绝不标 `done`**。
  - 拦截 `set_goal` 写入「停在本关/下次再打」等延期子目标并附 `【目标保护提醒】`，禁止子目标覆盖用户长期任务。
  - `tasks.py` / `board.html`：`tasks.retry()` 支持重试 `status="blocked"` 任务；面板增加 `已阻塞` 中文状态显示与重试按钮。
- **P1 接入白名单日服/中文攻略站与固定攻略检索流程**：
  - 新增 `src/fgo_agent/web_guide.py` 及 MCP 工具 `lookup_web_guide(quest_name, chapter, enemy_class, hp_per_wave, direct_url)`：仅允许 `appmedia.jp`、`kamigame.jp`、`fgo.wiki` 白名单域名；支持日文 URL 自动 percent-encode、系统/环境变量代理、HTML 与 prompt-injection 清洗、基于「章节 + 敌职阶 + HP」的相关性打分（自动降权第一部旧冬木 X-B「爆心地」噪音）、返回结构化机制字段 + 原文片段 + URL + 抓取时间，统一标记 `trust_level="external_unverified"`。
  - `strategy_index.py` / `script_selector.py` / `CLAUDE.md` / `WINDOWS_WORKFLOW_HINT`：固定顺序 `select_quest_script` → `lookup_quest_guide` → 游戏内「攻略提示」→ `lookup_web_guide` → 配队；`source="web:..."` 强制 `verified=False`（`external_unverified`）。
- **P1 精准从者职阶解析、战术摘要与色卡配合确定性校验**：
  - `atlas.py` / `fact_check.py` / `server.py`：修复 `find_servants()` 括号职阶限定解析与同名覆盖 Bug，`"Ereshkigal (Lancer)"` 精准命中 `#196 [lancer]`（不再误判为 `#417 beastEresh`）；新增 `_resolve_servant_precise()`，多职阶歧义时返回 `None` 走 `unknown` 绝不乱猜。
  - `fact_check.py` / `server.py`：新增 `build_servant_brief()` / `servant_brief(query)`（直白翻译 Mélusine S3 `transformServant` 从 Arts 单体变 Buster 全体，明确区分 OC(+1) 与 NP 充能(+%)）以及 `check_party_synergy()` 工具并接入 `register_party()`（自动拦截梅林 S3 Buster 拐 ↔ 兽艾蕾 Arts 宝具等色卡错配）。
- **P1/P2 `open_cards` 卡主权威性/三连统计、残局评估解耦与失败教训沉淀**：
  - `server.open_cards()`：新增 `owner_counts`、`owner_cards`、`same_servant_triple_available`（同从者 ≥3 张三连+EX 提示）、`authority_note` 及 `card_owner_conflict`（以 `battle.servants` 为唯一权威）；换队/结算/撤退均自动失效旧 `_active_party`。
  - 新增 `evaluate_endgame(...)` MCP 工具并更新文案：将灵脉石硬预算与残局撤退彻底解耦，禁止在未试 Mash 减伤/对肃正/宝具/防御手段前直接撤退。
  - `strategy_index.learn_guide()` 支持 `outcome="retreat"` 与 `tried_endgame` 落盘 `verification_status="failure_lesson"`（不覆盖已有 `verified=True`），`script_selector` 命中时主动提示历史失败教训与陷阱。
- `tests/test_v080_core_fixes.py`：新增 **7 组离线回归测试**（共 **32 组**，含完整菜单撤退端到端事件链、P0-2 目标验收与 `blocked` 状态、`web_guide` 白名单/编码/防注入/旧冬木降权、`Ereshkigal (Lancer)` 精准解析与色卡错配、Mélusine 变身摘要、`open_cards` 三连/冲突校验、`evaluate_endgame` 与失败教训）。

## v0.8.0.20261227-1920 — 2026-12-27

DS review 1905 后的补丁（其余内容同 1905）：

- **修正全灭撤退被误计为续关**：0302 已有逻辑在看到 `withdraw` 后只在下一场 `battle/cards` 才清标记；按新提示点「撤退」回到 `menu/support/repeat/ap_refill` 时没有清，导致重新编队再进新战斗会被误算 `continues += 1`，白耗 1 次续关预算并被标 unverified。新增 `_is_retreat_after_withdraw()`，在明确战外画面清掉 `battle_saw_withdraw`/`in_battle_session`/`battle_saw_result`；真正的 withdraw→unknown→battle 续关路径保持不变，仍计 1 次。
- **修正 C狗 collectionNo 写错**：真实 Atlas 数据中 **#38** 才是 `Cú Chulainn` (Caster / Wicker Man)；**#32 是 Gilles de Rais (Caster)**。1905 的 `NP_ALIAS_TABLE`/告警/测试 fake pool 与 data notes 里的 #32 全部改为 #38（英文名按 Atlas 为 `Cú Chulainn`），否则 `lookup_servant("Wicker Man")` 会在真实缓存下反查到吉尔·德·雷。
- **校正 #385 Aesc 的 NP 名**：Atlas 实际为 `Memory of Londinium`（原表写 `Memory of Lonnrot` 且无实际英文别名）；顺手补上 `memory of londinium` 别名。
- `tests/test_v080_core_fixes.py`：新增 `test_withdraw_retreat_is_not_counted_as_a_continue`（25 项核心测试）。

## v0.8.0.20261227-1905 — 2026-12-27

基于 `0.8.0.20261227-0302` 公开源码树及实机短测（终章 X-B 260 events + 用户 4 张截图与红线反馈）定向修复 BUG-1 ~ BUG-8：

- **BUG-1 根治从者身份幻觉与宝具张冠李戴（把客将 #38 C狗 `Wicker Man / 灼烧殆尽的炎笼` 认成 #37 诸葛孔明）**：
  - 新增 `src/fgo_agent/fact_check.py`：提供离线/在线通用的常用国服/日服/英文宝具别名反查表 `lookup_np_alias()`、句级身份/宝具矛盾检测 `check_identity_conflicts()`（显式勘误否定句免误报）及职阶克制评估 `check_party_class_match()`。
  - `atlas.py` / `server.py`：新增 `find_servants_by_np()` 并接入 `find_servants()` / `lookup_servant()`，支持直接传屏幕宝具名（如 `"灼烧殆尽的炎笼"` / `"Wicker Man"`）反查真实从者 `#38 Cú Chulainn (Caster)`；`select_support` miss 提示明确要求客将从者用宝具名反查、禁止沿用旧笔记猜名。
  - `strategy_index.py` / `windows_runner.py` / `memory.py`：写攻略、写笔记、读旧笔记及终报校验全部接入 `fact_check.check_identity_conflicts()`——攻略含身份矛盾强制 `verified=False`（`unverified_identity_conflict`）；读旧脏笔记自动置顶冲突警告条；终报含身份矛盾直接拦截重写。
- **BUG-2 & BUG-7 脏修订快照防回滚与彻底清理**：
  - `index_revisions.py` / `index_maintenance.py`：新增 `mark_tainted()`，在 `load_snapshot()` / `rollback_index()` 中默认拒绝回滚至已标脏（`tainted=true`）的历史快照（如清理前含 `23回合/无礼装槽/孔明=Wicker Man` 的 `r1.json`）。
- **BUG-3 & BUG-4 无 `quest_id` 新本编队登记、`open_cards` 从者名与职阶克制自检**：
  - `server.py`：新增免 `quest_id` 工具 `register_party(party, quest_name="", enemy_classes=None)`，立即写入 `_active_party` 使后续 `open_cards` 标注真实 `servant_name`、`battle` 附 `servants_named`，同时输出职阶克制风险告警（如打弓兵无枪阶主手、带了被克制从者）。
  - `open_cards()` 未登记时不再留空，明确标注 `队位N(未登记)` 并附 `party_names_hint`；`windows_runner.py` 首次进战斗若未登记队伍自动发一次登记提醒。
- **BUG-5 修复手动停止后 `windows_runner.json` 滞留 `running` 与队列并发写竞态**：
  - `windows_runner.py`：`stop()` 强杀进程后立即原子写入 `windows_runner.json` 为 `stopped`；`is_running()` 清理僵死 PID 时同步修正滞留的 `running` 状态为 `idle`。
  - `tasks.py` / `api.py`：为 `queue.json` 读写加入进程内锁 + 唯一临时文件原子替换 + 短重试防并发覆盖；新增原子 `stop_running_tasks()` 消除 `stop_queue()` 与前端轮询 `recover_interrupted()` 的竞态，并写入轻量 `queue_audit.jsonl` 便于追溯队列增删。
- **BUG-8 落实用户红线：灵脉石续关硬预算、全灭重评护栏与非干净通关判定**：
  - `tasks.py` / `api.py` / `windows_runner.py`：新增任务级续关预算 `max_continues`（支持任务参数与 `FGO_MAX_CONTINUES`，默认总上限 `1`、单场硬上限 `1`，设 `0` 则严格零续关）；在 `withdraw` 画面新增坐标级硬拦截 `_is_continue_tap_on_withdraw()`，预算用尽时直接拒绝点击灵脉石/令咒/圣晶石及其确认按钮（始终放行「撤退」与「取消」），并强制要求撤退重配克制队或停手汇报；`run_ledger` 与【程序核验摘要】明确区分干净通关与依赖续关通关。
- `tests/test_v080_core_fixes.py` 新增 5 组单元测试（共 **24 组**，覆盖身份矛盾检测、宝具反查、脏快照禁回滚、`register_party` 职阶检查、续关硬预算与停止状态持久化）。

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
