#!/usr/bin/env python3
"""
FleetNexus MCP Server (Model Context Protocol — JSON-RPC 2.0 over stdio & HTTP)
===============================================================================
Allows Gemini CLI, Google Antigravity, Claude Desktop / Claude Code, Cursor,
Hermes Agent, or any MCP-compatible client to inspect nodes, compute optimal
hardware/model routes, dispatch tasks across machines, and query live receipts.

Usage (stdio — standard MCP configuration):
  python3 -m fleet_nexus.mcp_server --config config/fleet_topology.yaml

Usage (HTTP JSON-RPC endpoint for remote/cloud bridges):
  python3 -m fleet_nexus.mcp_server --http-port 8765
"""

from __future__ import annotations

import argparse
import http.server
import json
import pathlib
import subprocess
import sys
from typing import Any, Dict, List, Optional

from fleet_nexus import __version__, gemini_governance, runner_manager
from fleet_nexus.dispatcher import (
    DualLedgerClient,
    FleetPolicyEngine,
    HttpHelper,
    default_config_path,
    load_dotenv_files,
    load_topology,
)

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "fleet_list_nodes",
        "description": "List all compute nodes in the FleetNexus cluster, including OS, workloads, installed coding agents, dual-boot mutex groups, and live edge heartbeats.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_heartbeats": {
                    "type": "boolean",
                    "description": "Whether to query live node heartbeats from the Cloudflare Edge Sync Worker.",
                }
            },
        },
    },
    {
        "name": "fleet_recommend_route",
        "description": "Recommend the optimal target machine, primary coding agent, model tier (Antigravity Carbon/Opus/Helium, Codex Astra/Sol, Hermes auto, WorkBuddy Hy4.1 flash), and blind cross-reviewer for a task.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_description": {
                    "type": "string",
                    "description": "Task summary, repo name, or workload keywords (e.g. 'ROS2 lidar node refactor' or 'Blender shader cleanup').",
                }
            },
            "required": ["task_description"],
        },
    },
    {
        "name": "fleet_dispatch_task",
        "description": "Dispatch a coding, 3D/simulation, research, or ops task to a specific remote machine in the FleetNexus cluster via the Notion + GitHub Issues dual-insurance ledger.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short task title."},
                "prompt": {"type": "string", "description": "Self-contained instructions and acceptance test commands."},
                "target_host": {"type": "string", "description": "Target host ID (e.g. 'host:linux-gpu', 'host:win-3d', 'host:mac-studio') or 'auto'."},
                "primary_engine": {
                    "type": "string",
                    "enum": ["auto", "antigravity", "codex", "hermes", "workbuddy"],
                    "description": "Primary agent engine to execute the task.",
                },
                "cross_review": {
                    "type": "string",
                    "enum": ["review:codex", "review:antigravity", "none"],
                    "description": "Heterogeneous blind reviewer after primary coding finishes.",
                },
                "priority": {
                    "type": "string",
                    "enum": ["P0 Urgent", "P1 High", "P2 Normal", "P3 Low"],
                },
                "repo": {"type": "string", "description": "Optional GitHub owner/repo (creates isolated Git worktree & Draft PR)."},
                "create_github_issue": {"type": "boolean", "description": "Also create a mirrored GitHub Issue with host/engine labels if repo is set."},
                "auto_advance": {
                    "type": "string",
                    "enum": ["Notify Only", "Auto-Next on PASS", "Human Gate"],
                    "description": "Autonomous pipeline chaining mode (bounded by Max Hops = 5 & risk gate).",
                },
                "pipeline_id": {"type": "string", "description": "Optional pipeline identifier for multi-step workflows."},
                "pipeline_hop": {"type": "integer", "description": "Step number in the pipeline (1-5)."},
                "next_task_spec": {"type": "string", "description": "Optional JSON or prompt spec for automatic next step when Auto-Advance is 'Auto-Next on PASS'."},
            },
            "required": ["title", "prompt"],
        },
    },
    {
        "name": "fleet_get_task_status",
        "description": "Read the live execution status, [RECEIPT_META] outcome, PR URL, and receipt summary of a dispatched task from Notion without triggering confirmation popups.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Notion page ID or URL returned by fleet_dispatch_task."}
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "fleet_trigger_pipeline_event",
        "description": "Send a structured task completion or alert event to the FleetNexus Cloudflare Edge Bus for instant Feishu/Lark, Google Chat, Slack, or WeCom notification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "host_id": {"type": "string"},
                "engine": {"type": "string"},
                "outcome": {"type": "string", "enum": ["PASS", "BLOCKED", "COOLDOWN"]},
                "summary": {"type": "string"},
                "notion_page_id": {"type": "string"},
            },
            "required": ["title", "outcome", "summary"],
        },
    },
    {
        "name": "fleet_gemini_connector_policy",
        "description": "Generate the Gemini Business / Team / Enterprise per-tool Connector Auto-Allow checklist, JSON policy matrix, or one-shot Admin Browser-Agent setup prompt for zero-popup GitHub & Notion orchestration.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["summary", "checklist", "browser_agent_prompt"],
                    "description": "Output format: structured JSON 'summary', human-readable 'checklist', or one-shot 'browser_agent_prompt'.",
                },
                "connector": {
                    "type": "string",
                    "enum": ["all", "github", "notion", "workspace"],
                    "description": "Which connector matrix to inspect (default: 'all').",
                },
                "lang": {"type": "string", "enum": ["en", "zh"], "description": "Output language ('en' or 'zh')."},
                "allow_merge_pr": {"type": "boolean", "description": "Also promote GitHub 'Merge Pull Request' to Allow."},
                "admin_url": {"type": "string", "description": "Gemini Admin Console URL (e.g. 'https://gemini.admin.google.com/u/0/')."},
                "web_url": {"type": "string", "description": "Gemini Web URL (e.g. 'https://enterprise.gemini.google.com/u/0/')."},
                "allow_orgs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of owned GitHub orgs/usernames when clearing pending cards.",
                },
            },
        },
    },
    {
        "name": "fleet_runner_hardware_audit",
        "description": "Evaluate local or custom machine specs (CPU, RAM, disk, macOS/Linux version) for GitHub Actions self-hosted runner eligibility, safe concurrency labels, and optional workflow YAML minute-burn anti-patterns.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "custom_spec": {
                    "type": "object",
                    "description": "Optional machine spec override (`os_family`, `os`, `os_version`, `arch`, `cpu_cores`, `ram_gib`, `free_disk_gib`, `docker_daemon_ready`). Probes local machine when omitted.",
                },
                "workflow_yaml": {
                    "type": "string",
                    "description": "Optional GitHub Actions workflow YAML text to audit for 2x/10x OS multipliers, micro-job rounding waste, and missing concurrency.",
                },
            },
        },
    },
]


class FleetNexusMCPServer:
    """Stateless JSON-RPC 2.0 handler implementing MCP protocol methods."""

    def __init__(self, config_path: pathlib.Path) -> None:
        load_dotenv_files()
        self.config_path = config_path
        self.topology = load_topology(config_path)
        self.policy = FleetPolicyEngine(self.topology)
        first_host = next(iter(self.topology.get("hosts", {}).keys()), "host:cloud-worker")
        self.ledger = DualLedgerClient(first_host, self.topology, dry_run=False)

    def _fetch_live_heartbeats(self) -> Dict[str, float]:
        if not self.ledger.cf_sync_url or not self.ledger.cf_sync_token:
            return {}
        try:
            res = HttpHelper.json_request(
                "GET",
                f"{self.ledger.cf_sync_url}/api/heartbeat",
                headers={"Authorization": f"Bearer {self.ledger.cf_sync_token}"},
                timeout=10,
            )
            return res.get("heartbeats", {}) if isinstance(res, dict) else {}
        except Exception:
            return {}

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name == "fleet_list_nodes":
            hbs = self._fetch_live_heartbeats() if arguments.get("include_heartbeats", True) else {}
            nodes = []
            for hid, cfg in self.topology.get("hosts", {}).items():
                nodes.append({
                    "host_id": hid,
                    "display_name": cfg.get("display_name", hid),
                    "os": cfg.get("os"),
                    "compute_tier": cfg.get("compute_tier"),
                    "mutex_group": cfg.get("mutex_group"),
                    "installed_engines": cfg.get("installed_engines", []),
                    "default_engine": cfg.get("default_engine"),
                    "workloads": cfg.get("workloads", []),
                    "last_heartbeat_epoch": hbs.get(hid),
                })
            return {
                "cluster_version": self.topology.get("version", "1.0"),
                "mutex_groups": self.topology.get("mutex_groups", {}),
                "engine_model_policies": self.topology.get("engine_model_policies", {}),
                "nodes": nodes,
            }

        if name == "fleet_recommend_route":
            hbs = self._fetch_live_heartbeats()
            return self.policy.recommend_route(arguments.get("task_description", ""), peer_heartbeats=hbs)

        if name == "fleet_dispatch_task":
            title = arguments["title"]
            prompt = arguments["prompt"]
            target_host = arguments.get("target_host") or "auto"
            if target_host == "auto":
                rec = self.policy.recommend_route(f"{title} {prompt[:300]}", peer_heartbeats=self._fetch_live_heartbeats())
                target_host = rec["recommended_host"]
            primary_engine = arguments.get("primary_engine") or "auto"
            cross_review = arguments.get("cross_review") or "review:codex"
            priority = arguments.get("priority") or "P1 High"
            repo = arguments.get("repo") or ""

            notion_page = self.ledger.create_notion_task(
                title=title,
                target_host=target_host,
                prompt=prompt,
                primary_engine=primary_engine,
                cross_review=cross_review,
                priority=priority,
                repo=repo,
                auto_advance=arguments.get("auto_advance", "Notify Only"),
                pipeline_id=arguments.get("pipeline_id", ""),
                pipeline_hop=int(arguments.get("pipeline_hop", 1)),
                next_task_spec=arguments.get("next_task_spec", ""),
            )
            gh_issue_url = None
            if repo and arguments.get("create_github_issue"):
                body = f"{prompt}\n\n---\n`notion_page_id: {notion_page.get('id')}`\n"
                proc = subprocess.run(
                    [
                        "gh", "issue", "create",
                        "--repo", repo,
                        "--title", title,
                        "--body", body,
                        "--label", target_host,
                        "--label", f"engine:{primary_engine}",
                        "--label", "status:queued",
                    ],
                    capture_output=True, text=True,
                )
                if proc.returncode == 0:
                    gh_issue_url = proc.stdout.strip().splitlines()[-1]

            return {
                "dispatched": True,
                "notion_page_id": notion_page.get("id"),
                "notion_url": notion_page.get("url"),
                "github_issue_url": gh_issue_url,
                "target_host": target_host,
                "primary_engine": primary_engine,
                "cross_review": cross_review,
            }

        if name == "fleet_get_task_status":
            return self.ledger.get_notion_task_status(arguments["task_id"])

        if name == "fleet_trigger_pipeline_event":
            task_stub = {
                "title": arguments["title"],
                "notion_page_id": arguments.get("notion_page_id", ""),
                "dedup_key": arguments.get("notion_page_id", arguments["title"]),
            }
            self.ledger.host_id = arguments.get("host_id", self.ledger.host_id)
            delivered = self.ledger.emit_task_event(
                task_stub,
                engine_used=arguments.get("engine", "mcp"),
                outcome=arguments["outcome"],
                summary=arguments["summary"],
            )
            return {"ok": True, "delivered_channels": delivered}

        if name == "fleet_gemini_connector_policy":
            mode = arguments.get("mode", "summary")
            connector = arguments.get("connector", "all")
            lang = arguments.get("lang", "en")
            allow_merge_pr = bool(arguments.get("allow_merge_pr", False))
            if mode == "checklist":
                return {
                    "mode": "checklist",
                    "connector": connector,
                    "lang": lang,
                    "checklist_markdown": gemini_governance.render_admin_checklist(
                        connector=connector,
                        lang=lang,
                        allow_merge_pr=allow_merge_pr,
                    ),
                }
            if mode == "browser_agent_prompt":
                return gemini_governance.build_admin_browser_agent_prompt(
                    admin_url=arguments.get("admin_url", "https://gemini.admin.google.com/u/0/"),
                    web_url=arguments.get("web_url", "https://enterprise.gemini.google.com/u/0/"),
                    connector=connector,
                    lang=lang,
                    allow_merge_pr=allow_merge_pr,
                    clear_pending_orgs=arguments.get("allow_orgs") or [],
                )
            return gemini_governance.build_connector_plan(
                connector=connector,
                allow_merge_pr=allow_merge_pr,
            )

        if name == "fleet_runner_hardware_audit":
            spec = arguments.get("custom_spec") or runner_manager.probe_local_runner_hardware()
            ev = runner_manager.evaluate_runner_eligibility(spec)
            wf_audit = None
            if arguments.get("workflow_yaml"):
                wf_audit = runner_manager.audit_workflow_yaml(arguments["workflow_yaml"])
            return {"spec": spec, "eligibility": ev, "workflow_audit": wf_audit}

        raise ValueError(f"Unknown tool: {name}")

    def handle_rpc(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = request.get("method", "")
        req_id = request.get("id")
        params = request.get("params") or {}

        # Notifications (no id) require no response
        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "fleet-nexus-mcp", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": MCP_TOOLS}
            elif method == "tools/call":
                tool_name = params.get("name", "")
                tool_args = params.get("arguments") or {}
                payload = self.call_tool(tool_name, tool_args)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            if method == "tools/call":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }


def serve_stdio(server: FleetNexusMCPServer) -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = server.handle_rpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def serve_http(server: FleetNexusMCPServer, host: str, port: int) -> None:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = json.dumps({"ok": True, "service": "fleet-nexus-mcp", "version": __version__}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            req = json.loads(raw)
            resp = server.handle_rpc(req) or {"jsonrpc": "2.0", "result": {}}
            body = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    httpd = http.server.ThreadingHTTPServer((host, port), Handler)
    sys.stderr.write(f"FleetNexus MCP HTTP server listening on http://{host}:{port}\n")
    httpd.serve_forever()


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="FleetNexus MCP Server (stdio & HTTP)")
    parser.add_argument("--config", default=str(default_config_path()), help="Path to fleet_topology.yaml")
    parser.add_argument("--http-host", default="127.0.0.1")
    parser.add_argument("--http-port", type=int, default=0, help="If >0, serve JSON-RPC over HTTP instead of stdio")
    args = parser.parse_args(argv)

    mcp = FleetNexusMCPServer(pathlib.Path(args.config))
    if args.http_port > 0:
        serve_http(mcp, args.http_host, args.http_port)
    else:
        serve_stdio(mcp)


if __name__ == "__main__":
    main()
