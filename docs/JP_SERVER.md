# 日服 (JP) profile

Use `FGO_SERVER=jp` or the global CLI option `--server jp`:

With the installed console entry: `fgo-agent --server jp desktop-win --port 8766`.

From the source checkout (no `__main__.py`):

```powershell
$env:FGO_SERVER = "jp"
$env:PYTHONPATH = "$PWD\src"   # run from the repository root
.venv\Scripts\python.exe -X utf8 -c "import sys; sys.argv=['fgo-agent','desktop-win','--port','8766']; from fgo_agent import main; main()"
```

`--server jp` is a global option before the subcommand.

JP uses its own **`data-jp/`** directory (queue, notes, templates, settings, logs). It never
reads CN's `data/roster.json`, `data/ces.json`, capture files, or queues. Do not copy CN
account captures into it.

- Default package: `com.aniplex.fategrandorder` (`FGO_PACKAGE` can override)
- JP has no known Activity: launch uses `monkey -p <package>`; CN still uses its activity.
- Use a different desktop port for JP (e.g. `--port 8766`) when the CN 8765 instance is running.
- `FGO_SERIAL`/ADB serial is unchanged; set it to the emulator running the JP client.

## What works without account capture

Screenshots, LLM tools, battle/FGA scripts, enemy scripts, template indexes (servant/CE/
support/screen), auto-learning, notes, activities/chapters/flows.

## What is unavailable without capture

`roster`, `list_ces`, `account_summary`, `inventory`, `pending_quests`, `find_owned`,
`bond_fill`: they need a CN login-response capture. JP data-jp starts empty — use screenshot
facts, manual `update_servant`/`update_ce`, and auto-learned templates instead. Do not use CN
roster data to decide JP parties.

## JP assets

`src/fgo_agent/bbc_assets` includes `battle/JP`, `battle/public`, `commands_JP`, `expball/JP`
in addition to the language-neutral portraits/classcard/CE assets. The CN-only skill-up
prompt template (`skillup_prompt.png`) is Chinese; a JP screenshot prompt template still needs
to be captured on a real JP client for the automatic post-clear tap.
