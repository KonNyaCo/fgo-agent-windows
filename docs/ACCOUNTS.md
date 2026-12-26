# 多账号切换

Board 顶部「账号」下拉可以选择账号，点「切换」后程序会关闭窗口/服务并自动重启到
该账号的数据目录。点「＋」可以新建账号（名称 + 国服/日服）。

账号注册表：项目根 `accounts.json`：

```json
{"version":1,"active":"main","next_id":3,"accounts":[
  {"id":"main","name":"主账号（国服）","server":"cn","data":"data"},
  {"id":"jp","name":"日服账号","server":"jp","data":"data-jp"}
]}
```

- 每个账号的 `data` 独立：roster/ces/capture/notes/index/queue/模板都不共享。
- 新建账号的 `data-accounts/<id>` 只会复制公共设置（llm/api/模板/默认脚本），
  绝不复制 roster/ces/capture/notes/index；**team_presets 是账号专属，也不复制**。
  新账号 `team_presets()` 显示“当前账号还没有”是正常的，不能沿用其他账号的编队用途索引。
- 命令行也可 `--account jp`，或 `FGO_ACCOUNT=jp`（优先于 FGO_SERVER/FGO_DATA_DIR）。
- 默认 `main` 仍指向原来的 `data/`，不影响现有数据。
- 切换会关掉当前桌面的 Edge 窗口并由同一启动命令重新拉起自己。
