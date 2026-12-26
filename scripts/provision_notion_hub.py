#!/usr/bin/env python3
"""
FleetNexus — Automated Notion Control Hub & Dispatch Queue Database Provisioner
===============================================================================
Creates a ready-to-use Notion Hub Page and the complete v1.0 Multi-Agent Dispatch
Queue Database (including `Notified`, `Pipeline ID`, `Pipeline Hop`, `Auto-Advance`,
and `Next Task Spec` columns) under any parent Notion page shared with your integration.

Usage:
  export NOTION_API_KEY="ntn_..."
  python3 scripts/provision_notion_hub.py --parent-page-id <32-char-notion-page-id> --write-env
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import stat
import sys
from typing import Any, Dict

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from fleet_nexus.dispatcher import HttpHelper, load_dotenv_files, load_topology, default_config_path  # noqa: E402


def build_dispatch_db_schema(parent_page_id: str, host_ids: list[str]) -> Dict[str, Any]:
    host_options = [{"name": h} for h in host_ids] or [
        {"name": "host:linux-gpu"},
        {"name": "host:win-3d"},
        {"name": "host:mac-studio"},
        {"name": "host:mac-lite"},
        {"name": "host:cloud-worker"},
    ]
    return {
        "parent": {"type": "page_id", "page_id": parent_page_id},
        "icon": {"type": "emoji", "emoji": "🛰️"},
        "title": [{"type": "text", "text": {"content": "FleetNexus · Multi-Agent Dispatch Queue"}}],
        "properties": {
            "Task Title": {"title": {}},
            "Status": {
                "select": {
                    "options": [
                        {"name": "Queued", "color": "yellow"},
                        {"name": "Waiting Host Boot", "color": "orange"},
                        {"name": "Coding", "color": "blue"},
                        {"name": "Cross-Review", "color": "purple"},
                        {"name": "Review Ready", "color": "green"},
                        {"name": "Quota Cooldown", "color": "pink"},
                        {"name": "Blocked", "color": "red"},
                        {"name": "Done", "color": "gray"},
                    ]
                }
            },
            "Priority": {
                "select": {
                    "options": [
                        {"name": "P0 Urgent", "color": "red"},
                        {"name": "P1 High", "color": "orange"},
                        {"name": "P2 Normal", "color": "blue"},
                        {"name": "P3 Low", "color": "gray"},
                    ]
                }
            },
            "Target Host": {"select": {"options": host_options}},
            "Primary Engine": {
                "select": {
                    "options": [
                        {"name": "engine:auto", "color": "default"},
                        {"name": "engine:antigravity", "color": "blue"},
                        {"name": "engine:codex", "color": "green"},
                        {"name": "engine:hermes", "color": "purple"},
                        {"name": "engine:workbuddy", "color": "orange"},
                    ]
                }
            },
            "Cross Review": {
                "select": {
                    "options": [
                        {"name": "review:codex", "color": "green"},
                        {"name": "review:antigravity", "color": "blue"},
                        {"name": "none", "color": "gray"},
                    ]
                }
            },
            "Sync State": {
                "select": {
                    "options": [
                        {"name": "Notion-Queued", "color": "yellow"},
                        {"name": "GitHub-Synced", "color": "blue"},
                        {"name": "Edge-Auto-Chained", "color": "purple"},
                    ]
                }
            },
            "Auto-Advance": {
                "select": {
                    "options": [
                        {"name": "Notify Only", "color": "default"},
                        {"name": "Auto-Next on PASS", "color": "green"},
                        {"name": "Human Gate", "color": "orange"},
                    ]
                }
            },
            "Notified": {"checkbox": {}},
            "Pipeline ID": {"rich_text": {}},
            "Pipeline Hop": {"number": {"format": "number"}},
            "Next Task Spec": {"rich_text": {}},
            "GitHub Repo": {"rich_text": {}},
            "Work Branch": {"rich_text": {}},
            "GitHub Issue URL": {"url": {}},
            "PR URL": {"url": {}},
            "Prompt & Acceptance": {"rich_text": {}},
            "Receipt Summary": {"rich_text": {}},
        },
    }


def upsert_env_var(env_path: pathlib.Path, key: str, val: str) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    updated = False
    new_lines = []
    for line in lines:
        if line.strip().startswith(f"{key}="):
            new_lines.append(f"{key}={val}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={val}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision FleetNexus Notion Dispatch Queue Database")
    parser.add_argument("--parent-page-id", default=os.environ.get("NOTION_PARENT_PAGE_ID", ""), help="Parent Notion Page ID")
    parser.add_argument("--config", default=str(default_config_path()))
    parser.add_argument("--write-env", action="store_true", help="Write created NOTION_DISPATCH_DB_ID into .env (chmod 600)")
    parser.add_argument("--dry-run", action="store_true", help="Print schema JSON without calling Notion API")
    args = parser.parse_args()

    load_dotenv_files()
    topo = load_topology(pathlib.Path(args.config))
    host_ids = list(topo.get("hosts", {}).keys())
    parent_id = args.parent_page_id or os.environ.get("NOTION_PARENT_PAGE_ID", "00000000-0000-0000-0000-000000000000")
    schema = build_dispatch_db_schema(parent_id, host_ids)

    if args.dry_run:
        print(json.dumps(schema, ensure_ascii=False, indent=2))
        return

    token = os.environ.get("NOTION_API_KEY", "").strip()
    if not token or not args.parent_page_id:
        sys.exit("Error: Set NOTION_API_KEY and pass --parent-page-id <PAGE_ID> (or run with --dry-run).")

    res = HttpHelper.json_request(
        "POST",
        "https://api.notion.com/v1/databases",
        headers={"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28"},
        payload=schema,
    )
    db_id = res.get("id", "")
    db_url = res.get("url", "")
    print(json.dumps({"ok": True, "database_id": db_id, "url": db_url}, ensure_ascii=False, indent=2))

    if args.write_env and db_id:
        env_path = REPO_ROOT / ".env"
        if not env_path.is_file() and (REPO_ROOT / ".env.example").is_file():
            env_path.write_text((REPO_ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
        upsert_env_var(env_path, "NOTION_DISPATCH_DB_ID", db_id)
        print(f"Updated {env_path} with NOTION_DISPATCH_DB_ID={db_id}")


if __name__ == "__main__":
    main()
