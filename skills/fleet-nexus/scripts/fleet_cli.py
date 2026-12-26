#!/usr/bin/env python3
"""
Standalone FleetNexus Skill CLI Helper (`scripts/fleet_cli.py`)
===============================================================
Zero-external-dependency helper bundled inside the `fleet-nexus` skill so any AI
assistant can inspect nodes, compute smart hardware/model routing, dispatch tasks
to Notion/GitHub, read live `[RECEIPT_META]` task statuses, and output Gemini
Business / Enterprise per-tool Connector Auto-Allow checklists or one-shot
browser-agent setup prompts.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import urllib.request
from typing import Any, Dict, List

DEFAULT_NODES: Dict[str, Dict[str, Any]] = {
    "host:linux-gpu": {
        "os": "linux",
        "workloads": ["ros2", "cuda", "isaac", "lerobot", "embodied", "lidar", "backend"],
        "default_engine": "antigravity",
        "model_tier": "gemini-pro-orchestrator (carbon -> claude-opus-5-5-high / gemini-helium-high)",
        "cross_review": "review:codex (gpt-6.2-sol)",
    },
    "host:win-3d": {
        "os": "windows",
        "workloads": ["unreal", "blender", "3d", "shader", "miniprogram", "wechatapp"],
        "default_engine": "codex",
        "model_tier": "gpt-6.3-astra",
        "cross_review": "review:antigravity",
    },
    "host:mac-studio": {
        "os": "macos",
        "workloads": ["unity", "xcode", "swift", "ios", "fullstack", "web"],
        "default_engine": "antigravity",
        "model_tier": "gemini-pro-orchestrator",
        "cross_review": "review:codex (gpt-6.2-sol)",
    },
    "host:mac-lite": {
        "os": "macos",
        "workloads": ["workbuddy", "invoice", "contract", "daily-brief", "rpa"],
        "default_engine": "hermes",
        "model_tier": "hermes:auto / workbuddy:hy4.1-flash",
        "cross_review": "none",
    },
    "host:cloud-worker": {
        "os": "linux",
        "workloads": ["schema", "docs", "unit-tests", "api-spec", "pure-python"],
        "default_engine": "antigravity",
        "model_tier": "gemini-pro-orchestrator",
        "cross_review": "review:codex (gpt-6.2-sol)",
    },
}

GITHUB_ALLOW_WRITES: List[str] = [
    "Create Branch",
    "Push Files",
    "Create Or Update File",
    "Create Pull Request",
    "Update Pull Request",
    "Update Pull Request Branch",
    "Pull Request Review Write",
    "Add Comment To Pending Review",
    "Add Reply To Pull Request Comment",
    "Issue Write",
    "Sub Issue Write",
    "Add Issue Comment",
    "Update Issue Comment",
    "Label Write",
    "Projects Write",
    "Discussion Comment Write",
]
GITHUB_ASK_TOOLS: List[str] = [
    "Delete File",
    "Create Repository",
    "Create Repository Ruleset",
    "Actions Run Trigger",
]
NOTION_ALLOW_WRITES: List[str] = [
    "Create Pages",
    "Update Page",
    "Create Comment",
    "Update Comment",
    "Create Database",
    "Update Data Source",
]
NOTION_ASK_TOOLS: List[str] = [
    "Delete Pages",
    "Delete Databases",
    "Move Pages",
]


def load_env() -> None:
    for candidate in (
        pathlib.Path.home() / ".config" / "fleet-nexus" / ".env",
        pathlib.Path.cwd() / ".env",
    ):
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'").strip('"'))


def notion_http(method: str, path: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
    token = os.environ.get("NOTION_API_KEY", "").strip()
    if not token:
        raise RuntimeError("Missing NOTION_API_KEY in environment or ~/.config/fleet-nexus/.env")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"https://api.notion.com/v1{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def recommend(query: str) -> Dict[str, Any]:
    q = query.lower()
    chosen = "host:cloud-worker"
    for hid, meta in DEFAULT_NODES.items():
        if any(kw in q for kw in meta["workloads"]):
            chosen = hid
            break
    node = DEFAULT_NODES[chosen]
    is_complex_modeling = any(k in q for k in ("3d", "blender", "unreal", "shader", "modeling", "建模", "复杂算法"))
    engine = "codex" if (is_complex_modeling and chosen != "host:mac-lite") else node["default_engine"]
    if "workbuddy" in q or "rpa" in q or "发票" in q:
        engine = "workbuddy"
    model = (
        "gpt-6.3-astra"
        if engine == "codex"
        else ("hy4.1-flash" if engine == "workbuddy" else node["model_tier"])
    )
    review = "review:codex (gpt-6.2-sol)" if engine == "antigravity" else node["cross_review"]
    return {
        "recommended_host": chosen,
        "primary_engine": engine,
        "model_tier": model,
        "cross_review": review,
        "fallback_cascade": ["gemini-pro-orchestrator", "gemini-helium-high", "codex:gpt-6.3-astra"]
        if engine == "antigravity"
        else [f"{engine}:{model}"],
    }


def render_gemini_allow(mode: str, lang: str, admin_url: str, allow_merge_pr: bool) -> str:
    gh_writes = list(GITHUB_ALLOW_WRITES) + (["Merge Pull Request"] if allow_merge_pr else [])
    if mode == "json":
        return json.dumps(
            {
                "admin_url": admin_url,
                "github": {"allow_writes": gh_writes, "allow_reads": "all_get_list_search_read", "ask": GITHUB_ASK_TOOLS, "default": "Allow if safe"},
                "notion": {"allow_writes": NOTION_ALLOW_WRITES, "allow_reads": "all_fetch_search_query_list", "ask": NOTION_ASK_TOOLS, "default": "Allow if safe"},
            },
            ensure_ascii=False,
            indent=2,
        )
    if mode == "agent-prompt":
        if lang == "zh":
            return (
                "[FleetNexus] Gemini Business/Enterprise 连接器工具级 Allow 免审批一键配置\n"
                "RULES: 1) 在独立后台浏览器 Space 中复用已登录管理员会话执行，不部署常驻轮询脚本；"
                "2) 严禁读取/打印任何 Cookie/Token/密钥，严禁注册账号或点击服务条款，遇 2FA 停机回报 Needs-Login；"
                "3) 输出以 [FleetNexus Connector Allow OK] 开头。\n"
                f"Step 1 (GitHub): 打开 {admin_url} -> Library -> Connectors -> GitHub -> Manage access (Organization)，"
                f"先用 Set all tools 设为 Allow if safe，再将全部只读工具及 {', '.join(gh_writes)} 设为 Allow，将 {', '.join(GITHUB_ASK_TOOLS)} 设为 Ask，保存并重开校验 ALLOWED。\n"
                f"Step 2 (Notion): 进入 Notion -> Manage access (Organization)，先批量设为 Allow if safe，"
                f"再将全部只读查询工具及 {', '.join(NOTION_ALLOW_WRITES)} 设为 Allow，将 {', '.join(NOTION_ASK_TOOLS)} 设为 Ask，保存并重开校验 ALLOWED，最后关闭临时 Space。"
            )
        return (
            "[FleetNexus] Configure Gemini Business/Enterprise Per-Tool Connector Auto-Allow\n"
            "RULES: 1) Run one-shot in an isolated background browser Space reusing signed-in admin profile (no polling daemon); "
            "2) ZERO cookies/tokens/secrets in logs, NO account creation or ToS acceptance (stop with Needs-Login on 2FA); "
            "3) Start summary with [FleetNexus Connector Allow OK].\n"
            f"Step 1 (GitHub): Open {admin_url} -> Library -> Connectors -> GitHub -> Manage access (Organization), "
            f"set all tools to Allow if safe, promote all read/list/search/get tools + {', '.join(gh_writes)} to Allow, lock {', '.join(GITHUB_ASK_TOOLS)} to Ask, Save & reopen to verify ALLOWED.\n"
            f"Step 2 (Notion): Open Notion -> Manage access (Organization), set all tools to Allow if safe, "
            f"promote all read/fetch/search/query tools + {', '.join(NOTION_ALLOW_WRITES)} to Allow, lock {', '.join(NOTION_ASK_TOOLS)} to Ask, Save & reopen to verify ALLOWED, then close temporary Space."
        )
    if lang == "zh":
        return (
            f"# Gemini Business / Enterprise 零弹窗连接器配置清单 ({admin_url})\n"
            f"- GitHub (Library -> Connectors -> GitHub -> Manage access): 先点 Set all tools -> Allow if safe；"
            f"将全部只读查询工具 + {len(gh_writes)} 项写工具 ({', '.join(gh_writes)}) 设为 Allow；将 {', '.join(GITHUB_ASK_TOOLS)} 设为 Ask。\n"
            f"- Notion (Library -> Connectors -> Notion -> Manage access): 先点 Set all tools -> Allow if safe；"
            f"将全部检索/查询工具 + {len(NOTION_ALLOW_WRITES)} 项写工具 ({', '.join(NOTION_ALLOW_WRITES)}) 设为 Allow；将 {', '.join(NOTION_ASK_TOOLS)} 设为 Ask。"
        )
    return (
        f"# Gemini Business / Enterprise Zero-Popup Connector Checklist ({admin_url})\n"
        f"- GitHub (Library -> Connectors -> GitHub -> Manage access): Click Set all tools -> Allow if safe; "
        f"promote all read/list/search/get tools + {len(gh_writes)} write tools ({', '.join(gh_writes)}) to Allow; lock {', '.join(GITHUB_ASK_TOOLS)} to Ask.\n"
        f"- Notion (Library -> Connectors -> Notion -> Manage access): Click Set all tools -> Allow if safe; "
        f"promote all read/fetch/search/query tools + {len(NOTION_ALLOW_WRITES)} write tools ({', '.join(NOTION_ALLOW_WRITES)}) to Allow; lock {', '.join(NOTION_ASK_TOOLS)} to Ask."
    )


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser(description="FleetNexus Standalone Skill CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("nodes", help="List configured compute nodes & default engine policies")

    p_route = sub.add_parser("route", help="Recommend optimal target host, engine, and model tier")
    p_route.add_argument("--query", required=True)

    p_disp = sub.add_parser("dispatch", help="Create a queued task in Notion Dispatch Queue DB")
    p_disp.add_argument("--title", required=True)
    p_disp.add_argument("--prompt", required=True)
    p_disp.add_argument("--host", default="auto")
    p_disp.add_argument("--engine", default="auto")
    p_disp.add_argument("--review", default="review:codex")
    p_disp.add_argument("--priority", default="P1 High")
    p_disp.add_argument("--repo", default="")
    p_disp.add_argument("--auto-advance", default="Notify Only")
    p_disp.add_argument("--next-task-spec", default="")
    p_disp.add_argument("--dry-run", action="store_true")

    p_stat = sub.add_parser("status", help="Read live task status & receipt from Notion")
    p_stat.add_argument("--task-id", required=True)

    p_gem = sub.add_parser("gemini-allow", help="Output Gemini Business/Enterprise zero-popup Connector Auto-Allow checklist or agent prompt")
    p_gem.add_argument("--mode", choices=["checklist", "json", "agent-prompt"], default="checklist")
    p_gem.add_argument("--lang", choices=["en", "zh"], default="en")
    p_gem.add_argument("--admin-url", default="https://gemini.admin.google.com/u/0/")
    p_gem.add_argument("--allow-merge-pr", action="store_true")

    args = parser.parse_args()
    if args.cmd == "nodes":
        print(json.dumps(DEFAULT_NODES, ensure_ascii=False, indent=2))
        return
    if args.cmd == "route":
        print(json.dumps(recommend(args.query), ensure_ascii=False, indent=2))
        return
    if args.cmd == "gemini-allow":
        print(render_gemini_allow(args.mode, args.lang, args.admin_url, args.allow_merge_pr))
        return
    if args.cmd == "dispatch":
        rec = recommend(f"{args.title} {args.prompt}")
        host = rec["recommended_host"] if args.host == "auto" else args.host
        eng = rec["primary_engine"] if args.engine == "auto" else args.engine
        eng_tag = eng if eng.startswith("engine:") else f"engine:{eng}"
        tagged_title = args.title if args.title.startswith("[FleetNexus]") else f"[FleetNexus] {args.title}"
        payload: Dict[str, Any] = {
            "parent": {"database_id": os.environ.get("NOTION_DISPATCH_DB_ID", "MISSING_DB_ID")},
            "properties": {
                "Task Title": {"title": [{"text": {"content": tagged_title[:180]}}]},
                "Status": {"select": {"name": "Queued"}},
                "Priority": {"select": {"name": args.priority}},
                "Target Host": {"select": {"name": host}},
                "Primary Engine": {"select": {"name": eng_tag}},
                "Cross Review": {"select": {"name": args.review}},
                "Sync State": {"select": {"name": "Notion-Queued"}},
                "Auto-Advance": {"select": {"name": args.auto_advance}},
                "Prompt & Acceptance": {"rich_text": [{"text": {"content": args.prompt[:1900]}}]},
            },
        }
        if args.repo:
            payload["properties"]["GitHub Repo"] = {"rich_text": [{"text": {"content": args.repo}}]}
        if args.next_task_spec:
            payload["properties"]["Next Task Spec"] = {"rich_text": [{"text": {"content": args.next_task_spec[:1900]}}]}
        if args.dry_run:
            print(json.dumps({"dry_run": True, "route": rec, "notion_payload": payload}, ensure_ascii=False, indent=2))
            return
        created = notion_http("POST", "/pages", payload)
        print(json.dumps({"dispatched": True, "id": created.get("id"), "url": created.get("url"), "host": host, "engine": eng_tag}, ensure_ascii=False, indent=2))
        return
    if args.cmd == "status":
        clean_id = args.task_id.strip().split("/")[-1]
        page = notion_http("GET", f"/pages/{clean_id}")
        props = page.get("properties", {})
        title = "".join(t.get("plain_text", "") for t in props.get("Task Title", {}).get("title", []))
        summary = "".join(t.get("plain_text", "") for t in props.get("Receipt Summary", {}).get("rich_text", []))
        print(json.dumps({
            "id": page.get("id"),
            "title": title,
            "status": (props.get("Status", {}).get("select") or {}).get("name"),
            "host": (props.get("Target Host", {}).get("select") or {}).get("name"),
            "pr_url": props.get("PR URL", {}).get("url"),
            "notified": props.get("Notified", {}).get("checkbox", False),
            "receipt_summary": summary,
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
