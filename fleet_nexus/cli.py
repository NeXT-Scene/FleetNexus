#!/usr/bin/env python3
"""
FleetNexus Unified CLI (`fleet-nexus`)
======================================
Subcommands:
  - `fleet-nexus doctor`        : Check installed CLIs (`gh`, `agy`, `codex`, `hermes`), `.env`, and topology
  - `fleet-nexus route`         : Dry-run smart hardware & model-tier router for a task description
  - `fleet-nexus dispatch`      : Dispatch a task to a target host via Notion / GitHub Issues
  - `fleet-nexus status`        : Read live task status & receipt from Notion
  - `fleet-nexus gemini-allow`  : Gemini Business / Enterprise per-tool Connector Auto-Allow checklist & one-shot agent setup
  - `fleet-nexus mcp`           : Launch the FleetNexus MCP Server (stdio or HTTP)
  - `fleet-nexus daemon`        : Run the headless node worker daemon
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import sys
from typing import List, Optional

from fleet_nexus import __version__, dispatcher, gemini_governance, mcp_server, runner_manager


def cmd_doctor(config_path: pathlib.Path) -> int:
    dispatcher.load_dotenv_files()
    topo = dispatcher.load_topology(config_path)
    bins = {name: shutil.which(name) for name in ("python3", "git", "gh", "agy", "codex", "hermes", "node")}
    env_status = {
        k: ("SET" if os.environ.get(k) else "MISSING")
        for k in ("NOTION_API_KEY", "NOTION_DISPATCH_DB_ID", "CF_SYNC_BASE_URL", "CF_SYNC_TOKEN", "FEISHU_APP_ID")
    }
    report = {
        "fleet_nexus_version": __version__,
        "config_path": str(config_path),
        "configured_hosts": list(topo.get("hosts", {}).keys()),
        "detected_binaries": bins,
        "environment_keys": env_status,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(prog="fleet-nexus", description="FleetNexus Multi-Machine Multi-Agent CLI")
    parser.add_argument("--config", default=str(dispatcher.default_config_path()), help="Path to fleet_topology.yaml")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    sub.add_parser("doctor", help="Check local environment, CLIs, and topology config")

    p_route = sub.add_parser("route", help="Compute optimal host, engine, and model tier for a task")
    p_route.add_argument("query", help="Task description or workload keywords")

    p_disp = sub.add_parser("dispatch", help="Dispatch a task to the FleetNexus dual-ledger queue")
    p_disp.add_argument("--title", required=True)
    p_disp.add_argument("--prompt", required=True)
    p_disp.add_argument("--host", default="auto")
    p_disp.add_argument("--engine", default="auto")
    p_disp.add_argument("--review", default="review:codex")
    p_disp.add_argument("--priority", default="P1 High")
    p_disp.add_argument("--repo", default="")
    p_disp.add_argument("--auto-advance", default="Notify Only", choices=["Notify Only", "Auto-Next on PASS", "Human Gate"])

    p_stat = sub.add_parser("status", help="Fetch live status & receipt for a Notion task ID")
    p_stat.add_argument("task_id")

    p_gem = sub.add_parser(
        "gemini-allow",
        help="Generate Gemini Business / Team / Enterprise zero-popup Connector Auto-Allow checklists & setup tasks",
    )
    p_gem.add_argument(
        "action",
        nargs="?",
        default="checklist",
        choices=["checklist", "json", "agent-prompt", "check-tool"],
        help="Action: 'checklist' (default), 'json', 'agent-prompt' (one-shot browser agent task), or 'check-tool'",
    )
    p_gem.add_argument("--connector", default="all", choices=["all", "github", "notion", "workspace"])
    p_gem.add_argument("--lang", default="en", choices=["en", "zh"])
    p_gem.add_argument("--allow-merge-pr", action="store_true", help="Also promote GitHub 'Merge Pull Request' to Allow")
    p_gem.add_argument("--admin-url", default="https://gemini.admin.google.com/u/0/")
    p_gem.add_argument("--web-url", default="https://enterprise.gemini.google.com/u/0/")
    p_gem.add_argument("--allow-orgs", default="", help="Comma-separated owned GitHub orgs/users when clearing pending cards")
    p_gem.add_argument("--tool", default="", help="Tool slug or UI label when action is 'check-tool'")
    p_gem.add_argument("--dispatch", action="store_true", help="With 'agent-prompt', immediately dispatch to FleetNexus Notion queue")
    p_gem.add_argument("--host", default="host:mac-studio", help="Target host when --dispatch is set")
    p_gem.add_argument("--engine", default="hermes", help="Primary engine when --dispatch is set (default: hermes)")

    p_mcp = sub.add_parser("mcp", help="Start the FleetNexus MCP Server")
    p_mcp.add_argument("--http-port", type=int, default=0)

    p_daemon = sub.add_parser("daemon", help="Start the FleetNexus Node Worker Daemon")
    p_daemon.add_argument("--host", required=True)
    p_daemon.add_argument("--interval", type=int, default=30)
    p_daemon.add_argument("--dry-run", action="store_true")

    p_runner = sub.add_parser("runner-doctor", help="Probe local hardware eligibility for GitHub Actions self-hosted runner & audit workflow YAML")
    p_runner.add_argument("--audit-workflows", default="", help="Optional directory containing .github/workflows/*.yml to audit")

    args = parser.parse_args(argv)
    cfg = pathlib.Path(args.config)

    if args.subcommand == "doctor":
        sys.exit(cmd_doctor(cfg))
    if args.subcommand == "runner-doctor":
        spec = runner_manager.probe_local_runner_hardware()
        ev = runner_manager.evaluate_runner_eligibility(spec)
        audits = []
        if args.audit_workflows:
            wf_dir = pathlib.Path(args.audit_workflows)
            for p in sorted(wf_dir.glob("*.y*ml")):
                audits.append(runner_manager.audit_workflow_yaml(p.read_text(encoding="utf-8", errors="ignore"), p.name))
        print(json.dumps({"hardware": spec, "eligibility": ev, "workflow_audits": audits}, ensure_ascii=False, indent=2))
        return
    if args.subcommand == "route":
        srv = mcp_server.FleetNexusMCPServer(cfg)
        print(json.dumps(srv.call_tool("fleet_recommend_route", {"task_description": args.query}), ensure_ascii=False, indent=2))
        return
    if args.subcommand == "dispatch":
        srv = mcp_server.FleetNexusMCPServer(cfg)
        res = srv.call_tool(
            "fleet_dispatch_task",
            {
                "title": args.title,
                "prompt": args.prompt,
                "target_host": args.host,
                "primary_engine": args.engine,
                "cross_review": args.review,
                "priority": args.priority,
                "repo": args.repo,
                "auto_advance": args.auto_advance,
            },
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    if args.subcommand == "status":
        srv = mcp_server.FleetNexusMCPServer(cfg)
        print(json.dumps(srv.call_tool("fleet_get_task_status", {"task_id": args.task_id}), ensure_ascii=False, indent=2))
        return
    if args.subcommand == "gemini-allow":
        if args.action == "check-tool":
            if args.connector not in {"github", "notion"} or not args.tool:
                parser.error("`check-tool` requires `--connector github|notion` and `--tool <tool_name>`.")
            res = gemini_governance.audit_tool_classification(
                connector=args.connector,
                tool_name=args.tool,
                allow_merge_pr=args.allow_merge_pr,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return
        if args.action == "json":
            plan = gemini_governance.build_connector_plan(
                connector=args.connector,
                allow_merge_pr=args.allow_merge_pr,
            )
            print(json.dumps(plan, ensure_ascii=False, indent=2))
            return
        if args.action == "checklist":
            print(
                gemini_governance.render_admin_checklist(
                    connector=args.connector,
                    lang=args.lang,
                    allow_merge_pr=args.allow_merge_pr,
                ),
                end="",
            )
            return
        if args.action == "agent-prompt":
            orgs = [x.strip() for x in args.allow_orgs.split(",") if x.strip()]
            spec = gemini_governance.build_admin_browser_agent_prompt(
                admin_url=args.admin_url,
                web_url=args.web_url,
                connector=args.connector,
                lang=args.lang,
                allow_merge_pr=args.allow_merge_pr,
                clear_pending_orgs=orgs,
            )
            if args.dispatch:
                srv = mcp_server.FleetNexusMCPServer(cfg)
                dispatched = srv.call_tool(
                    "fleet_dispatch_task",
                    {
                        "title": spec["title"],
                        "prompt": spec["prompt"],
                        "target_host": args.host,
                        "primary_engine": args.engine,
                        "cross_review": "none",
                        "priority": "P0 Urgent",
                        "auto_advance": "Notify Only",
                    },
                )
                print(json.dumps(dispatched, ensure_ascii=False, indent=2))
            else:
                print(spec["prompt"])
            return
    if args.subcommand == "mcp":
        mcp_args = ["--config", str(cfg)] + (["--http-port", str(args.http_port)] if args.http_port else [])
        mcp_server.main(mcp_args)
        return
    if args.subcommand == "daemon":
        d_args = ["--config", str(cfg), "--host", args.host, "--interval", str(args.interval)] + (["--dry-run"] if args.dry_run else [])
        dispatcher.main(d_args)


if __name__ == "__main__":
    main()
