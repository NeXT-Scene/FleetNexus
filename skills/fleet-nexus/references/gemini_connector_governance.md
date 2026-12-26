# Gemini Business / Enterprise Connector Auto-Allow Reference

Use this reference when the user asks why Gemini Business, Gemini Team, or Gemini Enterprise keeps prompting `Agent needs your permission -> Allow` on GitHub or Notion actions, or asks to configure zero-popup orchestration for FleetNexus.

## Root Cause Summary

1. **`Workspace data permissions` only cover Google Workspace apps**: Setting `Always allow` under `Configurations -> Google Workspace -> Workspace data permissions` governs Gmail, Drive, Docs, Calendar, and Chat, not external MCP connectors.
2. **End-user `Customize -> Connectors` has no tool toggles**: Per-tool controls (`Allow`, `Allow if safe`, `Ask`, `Block`) live in **Gemini Admin Console** (`gemini.admin.google.com` -> `Library -> Connectors -> <Connector> -> Manage access`).
3. **`Allow if safe` (`AUTO_GUARDIAN`) still prompts on mutative writes**: Leaving routine orchestration tools (`issue_write`, `notion-create-pages`, `notion-update-page`) on `Allow if safe` passes read queries silently, but dynamically asks for confirmation on external state changes.

## Recommended 3-Tier Policy Matrix

- **GitHub (`Library -> Connectors -> GitHub -> Manage access`, Organization scope, 98 tools)**:
  - **`Allow` (86 tools)**: All 70 read/list/search/get tools + 16 routine write tools (`Create Branch`, `Push Files`, `Create Or Update File`, `Create Pull Request`, `Update Pull Request`, `Update Pull Request Branch`, `Pull Request Review Write`, `Add Comment To Pending Review`, `Add Reply To Pull Request Comment`, `Issue Write`, `Sub Issue Write`, `Add Issue Comment`, `Update Issue Comment`, `Label Write`, `Projects Write`, `Discussion Comment Write`).
  - **`Ask` (4 high-risk tools)**: `Delete File`, `Create Repository`, `Create Repository Ruleset`, `Actions Run Trigger`.
  - **`Allow if safe` (8 remaining writes + `Access for new tools`)**: Includes `Merge Pull Request` unless autonomous merges are explicitly requested (`--allow-merge-pr`).
- **Notion (`Library -> Connectors -> Notion -> Manage access`, Organization scope, 79 tools)**:
  - **`Allow` (50 tools)**: All 44 read/fetch/search/query/list/view tools + 6 routine write tools (`Create Pages`, `Update Page`, `Create Comment`, `Update Comment`, `Create Database`, `Update Data Source`).
  - **`Ask` (3 destructive tools)**: `Delete Pages`, `Delete Databases`, `Move Pages`.
  - **`Allow if safe` (26 remaining writes + `Access for new tools`)**.

## CLI Helper Commands

Run `scripts/fleet_cli.py` relative to the skill directory:

```bash
# Render human-readable Admin Console checklist (en or zh)
python3 scripts/fleet_cli.py gemini-allow --mode checklist --lang zh

# Generate a safe one-shot browser-agent prompt for an already signed-in admin workstation
python3 scripts/fleet_cli.py gemini-allow --mode agent-prompt --lang zh --admin-url 'https://gemini.admin.google.com/u/0/'
```
