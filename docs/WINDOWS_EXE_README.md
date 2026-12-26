# fgo-agent Windows 桌面版

## 启动

1. 解压本文件夹到可写位置（不要只把 `fgo-agent.exe` 单独拿走，旁边的 `_internal`、`bridge`、`adb`、`.gradle-home`、`data` 都要保留）。
2. 启动 MuMu 模拟器（推荐 MuMu 12）/ 雷电模拟器 9 或其他主流安卓模拟器，并确认已安装 FGO 国服（`com.bilibili.fatego`）。
3. 双击 `fgo-agent.exe`。它会启动本地看板并在 Edge 应用窗口中打开。

本包自带 Python 运行时、JDK 21、adb 和 FGA bridge；不需要安装 Python / DSH / Java / Android SDK。仍需本机有 Microsoft Edge 和已启动的模拟器。

## 模型 API 设置

1. 点顶部的「模型 API 设置」。
2. 填 API 地址、API Key，点「保存 API 设置」或「读取模型列表」。
3. 「读取模型列表」会 GET `{API地址}/models`，把返回的真实模型 ID 填到下拉框；选中即回填模型输入框。
4. 程序直接调用 OpenAI Chat Completions 兼容接口，不经过 DSH。模型必须支持**图像输入 + tool calling**。

API Key 只保存在本机 `data/llm_settings.json`，发布包里不包含任何 Key。
「推荐模型 API」列了海内外 34 个常见服务（OpenAI/Gemini/Claude/OpenRouter/DeepSeek/通义/智谱/Kimi/SiliconFlow/火山/混元/千帆/MiniMax/本地 vLLM 等），点「填入」可带出示例 URL 和模型；模型名以服务商控制台或 /models 返回为准。

## 模拟器 / adb 自动识别

本包自带标准 adb，会在启动时自动探测本地模拟器 ADB 端口：

- 雷电 LDPlayer 9/14：`127.0.0.1:(5555 + index×2)`（5555、5557、5559…）
- BlueStacks：5555/5556/5565/5575/5585/5595 等
- 夜神 Nox：62001、62025+
- MEmu / 逍遥：21503、21513+10×i
- MuMu 12：16384+32×i（如 16448）；也支持识别
- WSA：58526 等

程序用 `adb connect` 尝试这些本机端口，再 `adb devices`；优先选择**正在运行 FGO**的设备；如果只有一个在线设备就选它。多开/手动端口请设环境变量 `FGO_SERIAL=127.0.0.1:5555`（雷电第一实例）再启动。

### 雷电模拟器实测注意事项（雷电9.5.50）

- 雷电同一台虚拟机同时会报两个 ADB 别名（例如 `127.0.0.1:5555` 和 `emulator-5554`，`ro.serialno`相同）。程序已按 serialno 去重，不会误判成多个设备。
- 多开时请先在要用的实例里启动 FGO，程序会选正在运行 FGO 的那台；也可设 `FGO_SERIAL` 指定（雷电端口：5555+实例编号×2）。
- 新装的雷电实例默认可能是 1280×720/240dpi。FGA 只认 1920×1080（横屏）截图。请把要用的实例分辨率/DPI 设为 **1920×1080 / 280dpi**，重启该实例；否则 `look` 会返回 `bgo_error: expected screenshot shape (1080,1920)`（ADB本身是通的）。
- 雷电首次启动在 94% 可能停顿较久。若真卡住，官方建议**用多开器新建一个实例**（默认实例数据可能损坏），或用管理员身份/更新显卡驱动；不要反复强杀。本次实测新建实例约 50秒出现 `adb device`，真实截图和 `look` 均成功。
- 如果包内 adb 自己启动 server 失败（旧版曾报 `%TEMP%\adb.log Permission denied`），新版已把 adb 子进程的 TEMP/TMP 指到程序自己的 `.tmp\adbtemp`，不再用系统Temp里的旧 adb.log。
- 「模型 API 设置」页最下面有「模拟器 ADB · 设备诊断」：点「重新扫描 ADB」只跑**一次**、最多约10秒，不会循环。若有多台不同实例且都没运行 FGO，会提示请先启动FGO或设置 FGO_SERIAL。

## 失败重试保护

如果模拟器/ADB断开导致工具连续失败，runner 会在**连续5次工具失败 / 同一错误3次 / 累计20次失败**时熔断，把任务标为 failed 并给出最后错误，不再让模型无限调用 look/restart_fgo。修复ADB后重新提交任务即可。

## 数据说明

- 发布包 `data/` 只带公开模板/API目录/编队用途；不含账号抓包、从者列表、API Key、队列或日志。
- 首次在朋友机器上启动时看板为空；点顶部「同步」即可真实抓包同步账号数据。
- 如果启动后窗口白屏，查看 `evidence\windows_desktop_logs\desktop-*.log`。

## 账号同步（真实抓包，Windows）

1. 先启动模拟器并确认「模型 API 设置 → 模拟器 ADB → 重新扫描 ADB」识别到设备。
2. 点顶部「同步」。程序会：获取 adb root → 生成/使用本机 mitmproxy CA → 临时注入 Android 14+ Conscrypt 系统信任库（tmpfs + zygote namespace bind mount）→ 启动内置 mitmproxy（127.0.0.1:18080）→ adb reverse + http_proxy → 重启 FGO → 自动点击登录提示 → 等新的 `ac.php` 账号响应 → 规范化数字字段 → 导入从者/礼装 → 刷新看板。
3. 整个过程约 40-170 秒，按钮会等待；窗口保持打开即可。

要求：模拟器已开启 root（雷电：设置 → 其他设置 → root权限），FGO 国服已安装；同步时 FGO 会被自动重启。CA 只在内存中注入，模拟器重启后失效，再点同步会重新注入。抓包日志在 `evidence/windows_sync.log`，临时数据在 `data/capture/`。

如果多实例：先在要同步的实例里启动 FGO，或设置 `FGO_SERIAL`，确保程序选中对的实例。

## 内置灵基/技能培养计划（无需 Chaldea）

「灵基 & 技能」页展开 **编辑培养目标** → 搜索从者名/编号 → 添加 → 设置目标灵基、
三个技能等级和追加技能（逗号分隔的5个数）→ 保存。程序会立刻用你拥有的素材计算
缺少素材与QP。

- 计划保存在本机 `data/upgrade_plan.json`，跟 Chaldea 无关。
- 本程序计划优先；本程序计划为空时才回退读取旧 Chaldea userdata（可选兼容）。
- 如果目标与当前完全相同，该从者会从清单里跳过（没有可培养内容）。

## 已知限制

- 需要 Microsoft Edge；`--no-sandbox` 启动提示条是 Edge 自身的提示。
- 文件夹位置需要可写（不要直接放 `Program Files` 下只读目录）。
