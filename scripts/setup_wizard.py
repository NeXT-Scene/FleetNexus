#!/usr/bin/env python3
"""
FleetNexus (星枢) — Interactive & Non-Interactive Setup Wizard (EN / 中文)
==========================================================================
Guides users through:
  1. Checking installed CLIs (`python3`, `git`, `gh`, `agy`, `codex`, `hermes`, `node`)
  2. Initializing `.env` (`chmod 600`) and `config/fleet_topology.yaml`
  3. Generating ready-to-paste `mcpServers` JSON snippets for Gemini CLI, Antigravity,
     Claude Desktop / Claude Code, Cursor, and Hermes Agent.
  4. Configuring Gemini Business / Team / Enterprise Connector Auto-Allow (`gemini.admin.google.com`)
     so GitHub & Notion Dual-Ledger dispatches run with zero `Allow` popups.

Usage:
  python3 scripts/setup_wizard.py --check
  python3 scripts/setup_wizard.py --lang zh --init-files
  python3 scripts/setup_wizard.py --lang en --init-files
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import stat
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from fleet_nexus import __version__  # noqa: E402
from fleet_nexus.dispatcher import default_config_path, load_dotenv_files, load_topology  # noqa: E402

MESSAGES = {
    "en": {
        "banner": f"=== FleetNexus v{__version__} · Multi-Machine Multi-Agent Setup Wizard ===",
        "cli_header": "[1/5] Local Agent & Toolchain Discovery",
        "cfg_header": "[2/5] Topology & Environment Configuration",
        "mcp_header": "[3/5] Ready-to-Paste MCP Server Configuration (Gemini / Antigravity / Claude / Cursor)",
        "gem_header": "[4/5] Gemini Business / Enterprise Zero-Popup Connector Auto-Allow",
        "next_header": "[5/5] Next Steps to Launch Node Daemons",
        "created_env": "Created .env from .env.example (permissions 0600). Fill in NOTION_API_KEY & NOTION_DISPATCH_DB_ID.",
        "created_topo": "Created config/fleet_topology.yaml from example template.",
        "gem_tip_1": "Print 2-min Admin Console checklist : fleet-nexus gemini-allow checklist --lang en",
        "gem_tip_2": "One-shot local browser-agent prompt : fleet-nexus gemini-allow agent-prompt --lang en",
        "gem_tip_3": "Full guide                          : docs/GEMINI_BUSINESS_AUTO_ALLOW.md",
    },
    "zh": {
        "banner": f"=== FleetNexus (星枢) v{__version__} · 跨端多智能体算力调度安装向导 ===",
        "cli_header": "[1/5] 本机 CLI 与多智能体引擎探测",
        "cfg_header": "[2/5] 集群拓扑与环境变量配置检查",
        "mcp_header": "[3/5] 一键接入 MCP 客户端配置片段 (Gemini / Antigravity / Claude / Cursor / Hermes)",
        "gem_header": "[4/5] Gemini Business / Enterprise 连接器工具级自动免审批 (零弹窗派单必配)",
        "next_header": "[5/5] 启动各节点守护进程指引",
        "created_env": "已从模板生成 .env（权限 0600），请填入 NOTION_API_KEY 与 NOTION_DISPATCH_DB_ID。",
        "created_topo": "已从模板生成 config/fleet_topology.yaml，可按需修改机器标签与路由关键词。",
        "gem_tip_1": "输出 Admin 后台免弹窗配置清单       : fleet-nexus gemini-allow checklist --lang zh",
        "gem_tip_2": "生成浏览器 Agent 一键代配任务指令   : fleet-nexus gemini-allow agent-prompt --lang zh",
        "gem_tip_3": "完整图文配置文档                    : docs/GEMINI_BUSINESS_AUTO_ALLOW.md",
    },
}


def build_mcp_snippet(repo_root: pathlib.Path, config_path: pathlib.Path) -> dict:
    python_bin = shutil.which("python3") or sys.executable
    return {
        "mcpServers": {
            "fleet-nexus": {
                "command": python_bin,
                "args": ["-m", "fleet_nexus.mcp_server", "--config", str(config_path)],
                "cwd": str(repo_root),
                "env": {
                    "PYTHONPATH": str(repo_root),
                },
            }
        }
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="FleetNexus Bilingual Setup Wizard")
    parser.add_argument("--lang", choices=["en", "zh"], default="en", help="Display language (en or zh)")
    parser.add_argument("--check", action="store_true", help="Non-interactive environment & MCP config check")
    parser.add_argument("--init-files", action="store_true", help="Copy .env.example -> .env and fleet_topology.example.yaml -> fleet_topology.yaml if missing")
    args = parser.parse_args()

    msg = MESSAGES[args.lang]
    print(msg["banner"])

    if args.init_files:
        env_dst = REPO_ROOT / ".env"
        env_src = REPO_ROOT / ".env.example"
        if not env_dst.exists() and env_src.exists():
            env_dst.write_text(env_src.read_text(encoding="utf-8"), encoding="utf-8")
            try:
                os.chmod(env_dst, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
            print("  ✓", msg["created_env"])

        topo_dst = REPO_ROOT / "config" / "fleet_topology.yaml"
        topo_src = REPO_ROOT / "config" / "fleet_topology.example.yaml"
        if not topo_dst.exists() and topo_src.exists():
            topo_dst.write_text(topo_src.read_text(encoding="utf-8"), encoding="utf-8")
            print("  ✓", msg["created_topo"])

    load_dotenv_files()
    cfg_path = default_config_path()
    topo = load_topology(cfg_path)

    print(f"\n{msg['cli_header']}:")
    for tool in ("python3", "git", "gh", "agy", "codex", "hermes", "node", "ssh"):
        found = shutil.which(tool)
        mark = "✓" if found else "○"
        print(f"  {mark} {tool:<10} : {found or '(optional / not installed on this node)'}")

    print(f"\n{msg['cfg_header']}:")
    print(f"  ✓ Topology   : {cfg_path} ({len(topo.get('hosts', {}))} hosts configured)")
    for key in ("NOTION_API_KEY", "NOTION_DISPATCH_DB_ID", "CF_SYNC_BASE_URL", "FEISHU_APP_ID"):
        state = "SET" if os.environ.get(key) else "NOT SET"
        print(f"  • {key:<24} : {state}")

    print(f"\n{msg['mcp_header']}:")
    print(json.dumps(build_mcp_snippet(REPO_ROOT, cfg_path), ensure_ascii=False, indent=2))

    print(f"\n{msg['gem_header']}:")
    print(f"  • {msg['gem_tip_1']}")
    print(f"  • {msg['gem_tip_2']}")
    print(f"  • {msg['gem_tip_3']}")

    print(f"\n{msg['next_header']}:")
    print("  1) Provision Notion Queue DB : python3 scripts/provision_notion_hub.py --parent-page-id <PAGE_ID> --write-env")
    print("  2) Install Linux/macOS Node  : bash scripts/install_node_unix.sh --host host:linux-gpu")
    print("  3) Install Windows Node      : powershell -ExecutionPolicy Bypass -File scripts/install_node_windows.ps1 -HostId host:win-3d")
    print("  4) Deploy Edge Sync Worker   : cd cloudflare-worker && npx wrangler deploy")


if __name__ == "__main__":
    main()
