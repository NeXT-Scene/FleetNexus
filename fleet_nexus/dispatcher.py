#!/usr/bin/env python3
"""
FleetNexus (星枢) — Node Supervisor & Dual-Ledger Dispatcher
=============================================================
Runs on Linux (systemd), macOS (LaunchAgent), Windows (Scheduled Task), and Cloud VMs.

Core Capabilities:
1. Zero GitHub Actions Cost: Dual-polls GitHub Issues (`gh` CLI) + Notion Dispatch Queue DB.
2. Hardware-Aware Guardrails:
   - Enforces physical dual-boot mutex groups (`Waiting Host Boot` when peer OS is active).
   - Enforces lightweight node constraints (blocks heavy engines/workloads on low-compute nodes).
   - Protects sensitive local directory paths defined per host.
3. Isolated Git Worktrees + Single-Writer Daily Deduplication.
4. Four-Engine Model Routing & Quota Cascade:
   - Google Antigravity (`agy`): Orchestrator mode (`gemini-pro-orchestrator`: Carbon planner +
     Claude Opus 5.5 / Helium executor), optional read-only `agy-powertools` quota pre-check,
     automatic intra-engine downgrade (`-> gemini-helium-high`) and cross-engine fallback (`-> codex`).
   - OpenAI Codex (`codex`): `-m gpt-6.3-astra` for 3D modeling / complex primary dev; `-m gpt-6.2-sol`
     for independent blind cross-review when Antigravity is primary; auto `--skip-git-repo-check` on
     non-repo ops tasks.
   - Hermes Agent (`hermes`): Profile-aware `-p <profile> --source cli --model auto` + session tagging.
   - WorkBuddy (`workbuddy`): Controlled drop-folder inbox/outbox protocol (`hy4.1-flash`).
5. Instant Push Callbacks: Emits structured `[RECEIPT_META]` + `/api/task-event` to Cloudflare Edge
   for Feishu/Lark Bot, Google Chat, Slack, and WeCom notifications + zero-popup `Auto-Next on PASS`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

LOG = logging.getLogger("fleet_nexus.dispatcher")

HEADLESS_SAFETY_PREAMBLE = """[FLEETNEXUS HEADLESS EXECUTION CONTRACT]
1. You are running non-interactively inside an automated workspace orchestrated by FleetNexus.
2. DO NOT ask interactive clarifying questions or launch interactive browser permission prompts.
3. Stay strictly inside the assigned Git worktree. NEVER modify `main`/`master` directly, force-push, or delete untracked user directories.
4. Read `AGENTS.md` if present in the repository root and obey all contract/test gates.
5. Run verification tests before concluding. If blocked by missing hardware or credentials, document the exact blocker in `DISPATCH_RECEIPT.md` and exit cleanly.
"""

QUOTA_ERROR_PATTERNS = [
    r"quota.*exceeded",
    r"rate.?limit",
    r"429\s+too\s+many\s+requests",
    r"resource_exhausted",
    r"weekly.*limit",
    r"try\s+again\s+in\s+\d+\s*(hour|minute)",
    r"额度耗尽",
    r"请求过于频繁",
    r"配额已用完",
]


def default_config_path() -> pathlib.Path:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    custom = repo_root / "config" / "fleet_topology.yaml"
    if custom.is_file():
        return custom
    return repo_root / "config" / "fleet_topology.example.yaml"


def load_dotenv_files(extra_env: Optional[pathlib.Path] = None) -> None:
    """Load key=value pairs from local .env files without echoing secret values."""
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    candidates = [
        pathlib.Path.home() / ".config" / "fleet-nexus" / ".env",
        pathlib.Path.home() / ".hermes" / ".env",
        repo_root / ".env",
    ]
    if extra_env:
        candidates.insert(0, extra_env)
    for path in candidates:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export ") :].strip()
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = val


def load_topology(config_path: pathlib.Path) -> Dict[str, Any]:
    if yaml is not None and config_path.is_file():
        return yaml.safe_load(config_path.read_text(encoding="utf-8"))
    json_twin = config_path.with_suffix(".json")
    if json_twin.is_file():
        return json.loads(json_twin.read_text(encoding="utf-8"))
    raise RuntimeError(
        f"Cannot load topology from {config_path}. Install PyYAML (`pip install pyyaml`) or generate {json_twin.name}."
    )


def is_quota_exhausted(output_text: str) -> bool:
    lowered = output_text.lower()
    return any(re.search(pat, lowered) for pat in QUOTA_ERROR_PATTERNS)


class FleetPolicyEngine:
    """Validates host eligibility, dual-boot mutex state, keyword routing, and engine fallback chain."""

    def __init__(self, topology: Dict[str, Any]) -> None:
        self.topology = topology
        self.hosts: Dict[str, Dict[str, Any]] = topology.get("hosts", {})
        self.mutex_groups: Dict[str, Dict[str, Any]] = topology.get("mutex_groups", {})
        self.routing_rules: List[Dict[str, Any]] = topology.get("routing_rules", [])

    def recommend_route(
        self,
        query_text: str,
        peer_heartbeats: Optional[Dict[str, float]] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Recommends optimal target host, primary engine, model tier, and cross-reviewer for a task."""
        lowered = query_text.lower()
        preferred_host = next(iter(self.hosts.keys()), "host:cloud-worker")
        backup_host = preferred_host

        for rule in self.routing_rules:
            keywords = [str(k).lower() for k in rule.get("match_any", [])]
            if any(k in lowered for k in keywords):
                preferred_host = rule.get("preferred_host", preferred_host)
                backup_host = rule.get("backup_host", preferred_host)
                break

        disposition, chain = self.validate_and_select_engines(
            preferred_host, "auto", [], peer_heartbeats=peer_heartbeats, now_ts=now_ts
        )
        chosen_host = preferred_host if disposition == "proceed" else backup_host
        host_cfg = self.hosts.get(chosen_host, {})
        primary_engine = chain[0] if disposition == "proceed" and chain else host_cfg.get("default_engine", "hermes")
        cross_review = host_cfg.get("default_cross_review", "none")

        model_hint = "auto"
        if primary_engine == "antigravity":
            model_hint = os.environ.get("AGY_ORCHESTRATOR_MODEL", "gemini-pro-orchestrator")
        elif primary_engine == "codex":
            model_hint = os.environ.get("CODEX_PRIMARY_MODEL", "gpt-6.3-astra")
        elif primary_engine == "workbuddy":
            model_hint = os.environ.get("WORKBUDDY_MODEL", "hy4.1-flash")

        return {
            "recommended_host": chosen_host,
            "preferred_host": preferred_host,
            "backup_host": backup_host,
            "mutex_disposition": disposition,
            "primary_engine": primary_engine,
            "model_tier": model_hint,
            "fallback_chain": host_cfg.get("fallback_chain", [primary_engine]),
            "cross_review": f"review:{cross_review}" if cross_review != "none" else "none",
        }

    def validate_and_select_engines(
        self,
        host_id: str,
        requested_engine: str,
        workload_tags: List[str],
        peer_heartbeats: Optional[Dict[str, float]] = None,
        now_ts: Optional[float] = None,
    ) -> Tuple[str, List[str]]:
        if host_id not in self.hosts:
            return ("reject_capability", [])

        host_cfg = self.hosts[host_id]
        blocked = set(host_cfg.get("blocked_workloads", []))
        if blocked.intersection(workload_tags):
            return ("reject_capability", [])

        # Physical dual-boot mutex enforcement (30-min window matches 15-min heartbeat x 2)
        mutex_name = host_cfg.get("mutex_group")
        if mutex_name and mutex_name in self.mutex_groups and peer_heartbeats:
            now = now_ts if now_ts is not None else time.time()
            members = self.mutex_groups[mutex_name].get("members", [])
            for sibling in members:
                if sibling != host_id:
                    last_seen = peer_heartbeats.get(sibling, 0.0)
                    if (now - last_seen) < 1800:
                        return ("hold_mutex", [])

        installed: List[str] = host_cfg.get("installed_engines", [])
        fallback_chain: List[str] = list(host_cfg.get("fallback_chain", installed))

        if requested_engine and requested_engine != "auto":
            if requested_engine not in installed:
                return ("reject_capability", [])
            ordered = [requested_engine] + [e for e in fallback_chain if e != requested_engine]
            return ("proceed", ordered)

        default_eng = host_cfg.get("default_engine", installed[0] if installed else "hermes")
        ordered = [default_eng] + [e for e in fallback_chain if e != default_eng]
        return ("proceed", ordered)


class HttpHelper:
    @staticmethod
    def json_request(
        method: str,
        url: str,
        headers: Dict[str, str],
        payload: Optional[Dict[str, Any]] = None,
        timeout: int = 25,
    ) -> Any:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req_headers = {
            "Content-Type": "application/json",
            "User-Agent": "FleetNexus-Dispatcher/1.0 (+https://github.com/NeXT-Scene/FleetNexus)",
            **headers,
        }
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError:
            raise
        except Exception:
            # Direct no-proxy fallback when a local VPN/proxy drops TLS on *.workers.dev / open.feishu.cn
            direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req_retry = urllib.request.Request(url, data=data, headers=req_headers, method=method)
            with direct_opener.open(req_retry, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}


class DualLedgerClient:
    """Reads & updates tasks across Cloudflare Edge Sync, GitHub Issues, and Notion Dispatch DB."""

    def __init__(
        self,
        host_id: str,
        topology: Dict[str, Any],
        dry_run: bool = False,
        workspace_root: Optional[pathlib.Path] = None,
    ) -> None:
        self.host_id = host_id
        self.topology = topology
        self.dry_run = dry_run
        self.workspace_root = workspace_root
        self.cf_sync_url = os.environ.get("CF_SYNC_BASE_URL", "").rstrip("/")
        self.cf_sync_token = os.environ.get("CF_SYNC_TOKEN", "")
        self.notion_token = os.environ.get("NOTION_API_KEY", "")
        notion_eco = topology.get("notion_ecosystem", {})
        self.notion_dispatch_db_id = os.environ.get(
            "NOTION_DISPATCH_DB_ID", notion_eco.get("dispatch_queue_db_id", "")
        )
        self.notion_work_log_db_id = os.environ.get(
            "NOTION_WORK_LOG_DB_ID", notion_eco.get("work_log_db_id", "")
        )
        host_cfg = topology.get("hosts", {}).get(host_id, {})
        default_hb = 900 if host_cfg.get("mutex_group") else 3600
        self.heartbeat_interval_sec = int(os.environ.get("HEARTBEAT_INTERVAL_SEC", str(default_hb)))
        self._hb_cache_file = (
            workspace_root / f".hb_{host_id.replace(':', '_')}.json" if workspace_root else None
        )
        self._last_hb_ts: float = 0.0
        self._cached_heartbeats: Dict[str, float] = {}
        if self._hb_cache_file and self._hb_cache_file.is_file():
            try:
                cached = json.loads(self._hb_cache_file.read_text(encoding="utf-8"))
                self._last_hb_ts = float(cached.get("last_sent_ts", 0.0))
                self._cached_heartbeats = dict(cached.get("heartbeats", {}))
            except Exception:
                pass

    def send_heartbeat(self, now_ts: Optional[float] = None) -> Dict[str, float]:
        if not self.cf_sync_url or not self.cf_sync_token or self.dry_run:
            return {}
        now = now_ts if now_ts is not None else time.time()
        if self._last_hb_ts > 0 and (now - self._last_hb_ts) < self.heartbeat_interval_sec:
            return dict(self._cached_heartbeats)
        try:
            res = HttpHelper.json_request(
                "POST",
                f"{self.cf_sync_url}/api/heartbeat",
                headers={"Authorization": f"Bearer {self.cf_sync_token}"},
                payload={
                    "host_id": self.host_id,
                    "hostname": platform.node(),
                    "os": platform.system().lower(),
                    "ts": now,
                },
            )
            heartbeats = res.get("heartbeats", {})
            self._last_hb_ts = now
            self._cached_heartbeats = dict(heartbeats)
            if self._hb_cache_file:
                self._hb_cache_file.write_text(
                    json.dumps({"last_sent_ts": now, "heartbeats": heartbeats}),
                    encoding="utf-8",
                )
            return heartbeats
        except Exception as exc:
            LOG.warning("Edge heartbeat skipped (%s); continuing with GitHub/Notion.", exc)
            return dict(self._cached_heartbeats)

    def create_notion_task(
        self,
        title: str,
        target_host: str,
        prompt: str,
        primary_engine: str = "engine:auto",
        cross_review: str = "review:codex",
        priority: str = "P1 High",
        repo: str = "",
        auto_advance: str = "Notify Only",
        pipeline_id: str = "",
        pipeline_hop: int = 1,
        next_task_spec: str = "",
    ) -> Dict[str, Any]:
        """Creates a queued task row in the Notion Multi-Agent Dispatch Queue DB."""
        if not self.notion_token or not self.notion_dispatch_db_id:
            raise RuntimeError("NOTION_API_KEY and NOTION_DISPATCH_DB_ID are required to create Notion tasks.")
        tagged = title if title.startswith("[FleetNexus]") or title.startswith("[Gemini]") else f"[FleetNexus] {title}"
        props: Dict[str, Any] = {
            "Task Title": {"title": [{"text": {"content": tagged[:180]}}]},
            "Status": {"select": {"name": "Queued"}},
            "Priority": {"select": {"name": priority}},
            "Target Host": {"select": {"name": target_host}},
            "Primary Engine": {"select": {"name": primary_engine if primary_engine.startswith("engine:") else f"engine:{primary_engine}"}},
            "Cross Review": {"select": {"name": cross_review}},
            "Sync State": {"select": {"name": "Notion-Queued"}},
            "Auto-Advance": {"select": {"name": auto_advance}},
            "Prompt & Acceptance": {"rich_text": [{"text": {"content": prompt[:1900]}}]},
        }
        if repo:
            props["GitHub Repo"] = {"rich_text": [{"text": {"content": repo}}]}
        if pipeline_id:
            props["Pipeline ID"] = {"rich_text": [{"text": {"content": pipeline_id}}]}
            props["Pipeline Hop"] = {"number": pipeline_hop}
        if next_task_spec:
            props["Next Task Spec"] = {"rich_text": [{"text": {"content": next_task_spec[:1900]}}]}

        return HttpHelper.json_request(
            "POST",
            "https://api.notion.com/v1/pages",
            headers={
                "Authorization": f"Bearer {self.notion_token}",
                "Notion-Version": "2022-06-28",
            },
            payload={"parent": {"database_id": self.notion_dispatch_db_id}, "properties": props},
        )

    def get_notion_task_status(self, page_id: str) -> Dict[str, Any]:
        if not self.notion_token:
            raise RuntimeError("NOTION_API_KEY is required to query Notion task status.")
        clean_id = page_id.strip().split("/")[-1]
        page = HttpHelper.json_request(
            "GET",
            f"https://api.notion.com/v1/pages/{clean_id}",
            headers={
                "Authorization": f"Bearer {self.notion_token}",
                "Notion-Version": "2022-06-28",
            },
        )
        props = page.get("properties", {})
        title = "".join(t.get("plain_text", "") for t in props.get("Task Title", {}).get("title", []))
        receipt = "".join(t.get("plain_text", "") for t in props.get("Receipt Summary", {}).get("rich_text", []))
        return {
            "page_id": page.get("id"),
            "url": page.get("url"),
            "title": title,
            "status": (props.get("Status", {}).get("select") or {}).get("name"),
            "target_host": (props.get("Target Host", {}).get("select") or {}).get("name"),
            "primary_engine": (props.get("Primary Engine", {}).get("select") or {}).get("name"),
            "pr_url": props.get("PR URL", {}).get("url"),
            "notified": props.get("Notified", {}).get("checkbox", False),
            "receipt_summary": receipt,
            "last_edited_time": page.get("last_edited_time"),
        }

    def poll_queued_tasks(self, repos: List[str]) -> List[Dict[str, Any]]:
        tasks_by_key: Dict[str, Dict[str, Any]] = {}

        if shutil.which("gh"):
            for repo in repos:
                cmd = [
                    "gh", "issue", "list",
                    "--repo", repo,
                    "--state", "open",
                    "--label", self.host_id,
                    "--label", "status:queued",
                    "--json", "number,title,body,labels,url",
                    "--limit", "10",
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode == 0 and proc.stdout.strip():
                    for item in json.loads(proc.stdout):
                        labels = [lb["name"] for lb in item.get("labels", [])]
                        parsed = self._parse_issue_to_task(repo, item, labels)
                        tasks_by_key[parsed["dedup_key"]] = parsed

        if self.notion_token and self.notion_dispatch_db_id:
            try:
                for nt in self._poll_notion_dispatch_db():
                    if nt["dedup_key"] not in tasks_by_key:
                        tasks_by_key[nt["dedup_key"]] = nt
            except Exception as exc:
                LOG.warning("Notion fallback poll warning: %s", exc)

        return list(tasks_by_key.values())

    def _parse_issue_to_task(
        self, repo: str, issue: Dict[str, Any], labels: List[str]
    ) -> Dict[str, Any]:
        engine = "auto"
        cross_review = "codex"
        workloads: List[str] = []
        hermes_profile = "default"
        for lb in labels:
            if lb.startswith("engine:"):
                engine = lb.split(":", 1)[1]
            elif lb.startswith("review:"):
                cross_review = lb.split(":", 1)[1]
            elif lb.startswith("workload:"):
                workloads.append(lb.split(":", 1)[1])
            elif lb.startswith("profile:"):
                hermes_profile = lb.split(":", 1)[1]

        issue_num = issue["number"]
        url = issue["url"]
        body = issue.get("body") or ""
        branch_match = re.search(r"work_branch:\s*([A-Za-z0-9._/-]+)", body)
        work_branch = branch_match.group(1) if branch_match else f"fleet/issue-{issue_num}"
        m_notion = re.search(r"notion_page_id:\s*([0-9a-fA-F-]{32,36})", body)
        return {
            "dedup_key": url,
            "source": "github_issue",
            "repo": repo,
            "issue_number": issue_num,
            "issue_url": url,
            "notion_page_id": m_notion.group(1) if m_notion else None,
            "title": issue["title"],
            "prompt": body,
            "engine": engine,
            "cross_review": cross_review,
            "workloads": workloads,
            "hermes_profile": hermes_profile,
            "work_branch": work_branch,
            "pipeline_id": "",
            "pipeline_hop": 1,
            "auto_advance": "Notify Only",
            "next_task_spec": "",
        }

    def _poll_notion_dispatch_db(self) -> List[Dict[str, Any]]:
        url = f"https://api.notion.com/v1/databases/{self.notion_dispatch_db_id}/query"
        payload = {
            "filter": {
                "and": [
                    {"property": "Status", "select": {"equals": "Queued"}},
                    {"property": "Target Host", "select": {"is_not_empty": True}},
                ]
            },
            "page_size": 20,
        }
        res = HttpHelper.json_request(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {self.notion_token}",
                "Notion-Version": "2022-06-28",
            },
            payload=payload,
        )
        out: List[Dict[str, Any]] = []
        for page in res.get("results", []):
            props = page.get("properties", {})
            target_sel = (props.get("Target Host", {}).get("select") or {}).get("name", "")
            if not target_sel.startswith(self.host_id):
                continue
            gh_url = props.get("GitHub Issue URL", {}).get("url") or ""
            title = "".join(t.get("plain_text", "") for t in props.get("Task Title", {}).get("title", []))
            repo = "".join(t.get("plain_text", "") for t in props.get("GitHub Repo", {}).get("rich_text", [])).strip()
            prompt = "".join(t.get("plain_text", "") for t in props.get("Prompt & Acceptance", {}).get("rich_text", [])).strip()
            branch = "".join(t.get("plain_text", "") for t in props.get("Work Branch", {}).get("rich_text", [])).strip() or f"fleet/notion-{page['id'][:8]}"
            eng = ((props.get("Primary Engine", {}).get("select") or {}).get("name") or "engine:auto").replace("engine:", "")
            rev = ((props.get("Cross Review", {}).get("select") or {}).get("name") or "review:codex").replace("review:", "")
            pipeline_id = "".join(t.get("plain_text", "") for t in props.get("Pipeline ID", {}).get("rich_text", [])).strip()
            pipeline_hop = int(props.get("Pipeline Hop", {}).get("number") or 1)
            auto_advance = (props.get("Auto-Advance", {}).get("select") or {}).get("name") or "Notify Only"
            next_task_spec = "".join(t.get("plain_text", "") for t in props.get("Next Task Spec", {}).get("rich_text", [])).strip()
            out.append({
                "dedup_key": gh_url or f"notion://{page['id']}",
                "source": "notion_db",
                "repo": repo,
                "issue_number": None,
                "issue_url": gh_url or None,
                "notion_page_id": page["id"],
                "title": title,
                "prompt": prompt,
                "engine": eng,
                "cross_review": rev,
                "workloads": [],
                "hermes_profile": "default",
                "work_branch": branch,
                "pipeline_id": pipeline_id,
                "pipeline_hop": pipeline_hop,
                "auto_advance": auto_advance,
                "next_task_spec": next_task_spec,
            })
        return out

    def update_status(
        self,
        task: Dict[str, Any],
        gh_status_label: str,
        notion_status: str,
        summary: str,
        pr_url: Optional[str] = None,
    ) -> None:
        if self.dry_run:
            LOG.info("[DRY-RUN] Status -> %s / %s: %s", gh_status_label, notion_status, summary)
            return

        if task.get("repo") and task.get("issue_number") and shutil.which("gh"):
            repo = task["repo"]
            num = str(task["issue_number"])
            for old_lb in ["status:queued", "status:running", "status:blocked", "status:cooldown"]:
                if old_lb != gh_status_label:
                    subprocess.run(
                        ["gh", "issue", "edit", num, "--repo", repo, "--remove-label", old_lb],
                        capture_output=True, text=True,
                    )
            subprocess.run(
                ["gh", "issue", "edit", num, "--repo", repo, "--add-label", gh_status_label],
                capture_output=True, text=True,
            )
            comment_body = f"### 🤖 FleetNexus Node `{self.host_id}` Receipt (`{notion_status}`)\n\n{summary}"
            if pr_url:
                comment_body += f"\n\n- **Pull Request**: {pr_url}"
            subprocess.run(
                ["gh", "issue", "comment", num, "--repo", repo, "--body", comment_body],
                capture_output=True, text=True,
            )

        if self.notion_token and task.get("notion_page_id"):
            props: Dict[str, Any] = {
                "Status": {"select": {"name": notion_status}},
                "Receipt Summary": {"rich_text": [{"text": {"content": summary[:1900]}}]},
            }
            if notion_status in ("Review Ready", "Blocked"):
                props["Notified"] = {"checkbox": False}
            if pr_url:
                props["PR URL"] = {"url": pr_url}
            try:
                HttpHelper.json_request(
                    "PATCH",
                    f"https://api.notion.com/v1/pages/{task['notion_page_id']}",
                    headers={
                        "Authorization": f"Bearer {self.notion_token}",
                        "Notion-Version": "2022-06-28",
                    },
                    payload={"properties": props},
                )
            except Exception as exc:
                LOG.warning("Notion status patch warning: %s", exc)

    def emit_task_event(
        self,
        task: Dict[str, Any],
        engine_used: str,
        outcome: str,
        summary: str,
        pr_url: Optional[str] = None,
    ) -> List[str]:
        if self.dry_run:
            return []
        delivered: List[str] = []
        payload: Dict[str, Any] = {
            "host_id": self.host_id,
            "engine": engine_used,
            "outcome": outcome,
            "title": task.get("title", ""),
            "dedup_key": task.get("dedup_key", ""),
            "notion_page_id": task.get("notion_page_id") or "",
            "pr_url": pr_url or "",
            "pipeline_id": task.get("pipeline_id", ""),
            "pipeline_hop": int(task.get("pipeline_hop") or 1),
            "auto_advance": task.get("auto_advance", "Notify Only"),
            "next_task_spec": task.get("next_task_spec", ""),
            "summary": summary[:800],
        }
        cf_delivered: List[str] = []
        if self.cf_sync_url and self.cf_sync_token:
            try:
                cf_res = HttpHelper.json_request(
                    "POST",
                    f"{self.cf_sync_url}/api/task-event",
                    headers={"Authorization": f"Bearer {self.cf_sync_token}"},
                    payload=payload,
                    timeout=15,
                )
                delivered.append("cf_task_event")
                if isinstance(cf_res, dict):
                    cf_delivered = [str(x) for x in cf_res.get("delivered", [])]
                    delivered.extend(cf_delivered)
            except Exception as exc:
                LOG.warning("CF task-event callback skipped (%s).", exc)

        icon = "✅" if outcome == "PASS" else ("❌" if outcome == "BLOCKED" else "⚠️")
        clean_body = re.sub(r"^\[RECEIPT_META\][\s\S]*?\n\n", "", summary).strip()
        short_msg = (
            f"{icon} [{self.host_id}/{engine_used}] {task.get('title', '')[:100]}\n"
            f"Outcome: {outcome}\n{clean_body[:360]}"
        )
        if "feishu_bot" not in cf_delivered and self._send_feishu_bot_direct(short_msg):
            delivered.append("direct_feishu_bot")

        for env_key, cf_key, label, body_builder in [
            ("GOOGLE_CHAT_WEBHOOK_URL", "google_chat_webhook", "direct_gchat", lambda t: {"text": t}),
            ("SLACK_WEBHOOK_URL", "slack_webhook", "direct_slack", lambda t: {"text": t}),
            ("FEISHU_WEBHOOK_URL", "feishu_webhook", "direct_feishu", lambda t: {"msg_type": "text", "content": {"text": t}}),
            ("WECOM_WEBHOOK_URL", "wecom_webhook", "direct_wecom", lambda t: {"msgtype": "markdown", "markdown": {"content": t}}),
        ]:
            hook_url = os.environ.get(env_key, "").strip()
            if hook_url and cf_key not in cf_delivered:
                try:
                    HttpHelper.json_request("POST", hook_url, headers={}, payload=body_builder(short_msg), timeout=10)
                    delivered.append(label)
                except Exception as exc:
                    LOG.warning("Direct webhook %s skipped (%s).", label, exc)
        return delivered

    @staticmethod
    def _send_feishu_bot_direct(text_msg: str) -> bool:
        app_id = os.environ.get("FEISHU_APP_ID", "").strip()
        app_secret = os.environ.get("FEISHU_APP_SECRET", "").strip()
        receive_raw = (
            os.environ.get("FEISHU_RECEIVE_ID", "").strip()
            or os.environ.get("FEISHU_HOME_CHANNEL", "").strip()
            or os.environ.get("FEISHU_ALLOWED_USERS", "").strip()
        )
        if not (app_id and app_secret and receive_raw):
            return False
        receive_id = receive_raw.split(",")[0].strip()
        domain = os.environ.get("FEISHU_DOMAIN", "feishu").strip().lower()
        base = "https://open.larksuite.com" if domain == "lark" else "https://open.feishu.cn"
        id_type = (
            "chat_id"
            if receive_id.startswith("oc_")
            else ("open_id" if receive_id.startswith("ou_") else ("email" if "@" in receive_id else "user_id"))
        )
        try:
            tok = HttpHelper.json_request(
                "POST",
                f"{base}/open-apis/auth/v3/tenant_access_token/internal",
                headers={},
                payload={"app_id": app_id, "app_secret": app_secret},
                timeout=10,
            )
            access_token = tok.get("tenant_access_token", "")
            if not access_token:
                return False
            res = HttpHelper.json_request(
                "POST",
                f"{base}/open-apis/im/v1/messages?receive_id_type={id_type}",
                headers={"Authorization": f"Bearer {access_token}"},
                payload={
                    "receive_id": receive_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": text_msg}, ensure_ascii=False),
                },
                timeout=10,
            )
            return res.get("code") == 0
        except Exception:
            return False


def build_receipt_meta(
    task: Dict[str, Any],
    host_id: str,
    engine_used: str,
    outcome: str,
    next_hint: str,
) -> str:
    lines = [
        "[RECEIPT_META]",
        f"task_id: {task.get('notion_page_id') or task.get('dedup_key', '')}",
        f"host: {host_id}",
        f"engine: {engine_used}",
        f"outcome: {outcome}",
        f"next_hint: {next_hint}",
    ]
    if task.get("pipeline_id"):
        lines.append(f"pipeline: {task['pipeline_id']} (hop {int(task.get('pipeline_hop') or 1)})")
    return "\n".join(lines) + "\n\n"


class EngineRunner:
    """Executes tasks inside isolated Git worktrees across Antigravity, Codex, Hermes, or WorkBuddy."""

    def __init__(self, workspace_root: pathlib.Path, host_id: str, host_cfg: Dict[str, Any]) -> None:
        self.workspace_root = workspace_root
        self.host_id = host_id
        self.host_cfg = host_cfg
        self.worktree_base = workspace_root / ".agy-worktrees"
        self.worktree_base.mkdir(parents=True, exist_ok=True)

    def prepare_worktree(self, repo_full_name: str, branch: str) -> pathlib.Path:
        repo_name = repo_full_name.split("/")[-1]
        base_clone = self.workspace_root / "repos" / repo_name
        base_clone.parent.mkdir(parents=True, exist_ok=True)
        if not (base_clone / ".git").exists():
            subprocess.run(["gh", "repo", "clone", repo_full_name, str(base_clone)], check=True)
        else:
            subprocess.run(["git", "-C", str(base_clone), "fetch", "origin", "--prune"], check=True)

        safe_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", branch)
        wt_dir = self.worktree_base / f"{repo_name}-{safe_slug}"
        if wt_dir.exists():
            return wt_dir

        head_proc = subprocess.run(
            ["git", "-C", str(base_clone), "symbolic-ref", "refs/remotes/origin/HEAD"],
            capture_output=True, text=True,
        )
        base_ref = head_proc.stdout.strip().replace("refs/remotes/", "") if head_proc.returncode == 0 else "origin/main"
        subprocess.run(
            ["git", "-C", str(base_clone), "worktree", "add", "-B", branch, str(wt_dir), base_ref],
            check=True,
        )
        return wt_dir

    @staticmethod
    def _extract_hermes_session_id(output: str) -> Optional[str]:
        m = re.search(r"session_id:\s*([A-Za-z0-9._-]+)", output)
        return m.group(1) if m else None

    @staticmethod
    def _resolve_hermes_profile_dir(profile_name: Optional[str]) -> Optional[str]:
        if not profile_name or profile_name == "default":
            return None
        profiles_root = pathlib.Path.home() / ".hermes" / "profiles"
        if not profiles_root.is_dir():
            return None
        if (profiles_root / profile_name).is_dir():
            return profile_name
        for child in profiles_root.iterdir():
            if child.is_dir() and child.name.lower() == profile_name.lower():
                return child.name
        return None

    @staticmethod
    def _rename_hermes_session(
        hermes_bin: str, session_id: str, title: str, mapped_profile: Optional[str] = None
    ) -> None:
        tagged = title if title.startswith(("[FleetNexus]", "[Gemini]")) else f"[FleetNexus] {title}"
        cmd = [hermes_bin]
        if mapped_profile and mapped_profile != "default":
            cmd.extend(["-p", mapped_profile])
        cmd.extend(["sessions", "rename", session_id, tagged[:90]])
        subprocess.run(cmd, capture_output=True, text=True, timeout=30)

    @staticmethod
    def _read_powertools_exhausted_pools() -> List[str]:
        exhausted: List[str] = []
        home = pathlib.Path.home()
        candidates = [
            home / ".gemini" / "antigravity" / "plugin_data" / "agy-powertools" / "quota-samples.json",
            home / ".gemini" / "antigravity-cli" / "plugin_data" / "agy-powertools" / "quota-samples.json",
        ]
        for p in candidates:
            if not p.is_file():
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                pools = data.get("pools") if isinstance(data, dict) else None
                if isinstance(pools, dict):
                    for k, v in pools.items():
                        rem = v.get("remainingRatio", v.get("remaining", 1)) if isinstance(v, dict) else 1
                        if isinstance(rem, (int, float)) and rem <= 0.01:
                            exhausted.append(k.lower())
            except Exception:
                pass
        return exhausted

    @staticmethod
    def select_codex_model(task: Dict[str, Any], as_cross_review: bool = False, agy_primary: bool = False) -> str:
        if as_cross_review or agy_primary:
            return os.environ.get("CODEX_REVIEW_MODEL", "gpt-6.2-sol")
        return os.environ.get("CODEX_PRIMARY_MODEL", "gpt-6.3-astra")

    def run_engine(self, engine: str, task: Dict[str, Any], cwd: Optional[pathlib.Path]) -> Tuple[int, str]:
        tagged_title = task["title"] if task["title"].startswith(("[FleetNexus]", "[Gemini]")) else f"[FleetNexus] {task['title']}"
        full_prompt = f"{HEADLESS_SAFETY_PREAMBLE}\n\n# {tagged_title}\n\n{task['prompt']}"

        if engine == "antigravity":
            if not shutil.which("agy"):
                return (127, "agy CLI binary not found in PATH")
            exhausted_pools = self._read_powertools_exhausted_pools()
            orch_model = os.environ.get("AGY_ORCHESTRATOR_MODEL", "gemini-pro-orchestrator")
            opus_model = os.environ.get("AGY_OPUS_EXEC_MODEL", "claude-opus-5-5-high")
            helium_model = os.environ.get("AGY_HELIUM_FALLBACK_MODEL", "gemini-helium-high")

            if "gemini" in exhausted_pools and "claude" in exhausted_pools:
                return (1, "quota exceeded: local Agy Powertools reports both Gemini and Claude pools at 0%.")

            model_chain = [helium_model] if "claude" in exhausted_pools else (
                [opus_model, orch_model, helium_model] if task.get("prefer_opus") else [orch_model, helium_model]
            )
            last_rc, last_out = 1, ""
            for m_slug in model_chain:
                proc = subprocess.run(
                    ["agy", "-p", full_prompt, "--model", m_slug, "--output-format", "json"],
                    cwd=str(cwd) if cwd else None,
                    capture_output=True, text=True, timeout=3600,
                )
                combined = (proc.stdout + "\n" + proc.stderr).strip()
                last_rc, last_out = proc.returncode, combined
                if proc.returncode == 0:
                    return (0, f"[agy model={m_slug}]\n{combined}")
                lower_out = combined.lower()
                if is_quota_exhausted(combined) or any(s in lower_out for s in ("unknown model", "not available", "invalid model")):
                    continue
                return (last_rc, combined)
            return (last_rc, last_out)

        if engine == "codex":
            if not shutil.which("codex"):
                return (127, "codex CLI binary not found in PATH")
            agy_assist = task.get("engine") == "antigravity" and task.get("codex_role") == "assist"
            codex_model = self.select_codex_model(task, as_cross_review=False, agy_primary=agy_assist)
            codex_cmd = ["codex", "exec", "-m", codex_model, "--json"]
            if cwd is None:
                codex_cmd.append("--skip-git-repo-check")
            codex_cmd.append(full_prompt)
            proc = subprocess.run(codex_cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=3600)
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            if proc.returncode != 0 and "model" in combined.lower() and ("not found" in combined.lower() or "invalid" in combined.lower()):
                fb_cmd = ["codex", "exec", "--json"] + (["--skip-git-repo-check"] if cwd is None else []) + [full_prompt]
                proc2 = subprocess.run(fb_cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=3600)
                return (proc2.returncode, (proc2.stdout + "\n" + proc2.stderr).strip())
            return (proc.returncode, f"[codex model={codex_model}]\n{combined}")

        if engine == "hermes":
            hermes_bin = shutil.which("hermes") or str(pathlib.Path.home() / ".hermes" / "hermes-agent" / "venv" / "bin" / "hermes")
            if not pathlib.Path(hermes_bin).exists() and not shutil.which("hermes"):
                return (127, "hermes CLI binary not found")
            env_profile = os.environ.get("HERMES_DISPATCH_PROFILE", "").strip()
            profile = task.get("hermes_profile", "default")
            requested_profile = env_profile if (profile == "default" and env_profile) else self.host_cfg.get("hermes_profiles", {}).get(profile, profile)
            mapped_profile = self._resolve_hermes_profile_dir(requested_profile)
            hermes_model = os.environ.get("HERMES_DEV_MODEL", "auto").strip()
            use_auto_model = bool(hermes_model) and (cwd is not None or task.get("repo") or task.get("hermes_mode") == "auto")

            def _invoke(with_model: bool) -> subprocess.CompletedProcess[str]:
                cmd = [hermes_bin]
                run_env = dict(os.environ)
                if mapped_profile:
                    cmd.extend(["-p", mapped_profile])
                    run_env["HERMES_PROFILE"] = mapped_profile
                cmd.extend(["chat", "-q", full_prompt, "--quiet", "--source", "cli"])
                if with_model and hermes_model:
                    cmd.extend(["--model", hermes_model])
                if cwd is not None:
                    cmd.append("--worktree")
                return subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=run_env, capture_output=True, text=True, timeout=3600)

            proc = _invoke(use_auto_model)
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            if use_auto_model and proc.returncode != 0 and ("model" in combined.lower() or "unrecognized arguments" in combined.lower()):
                proc = _invoke(False)
                combined = (proc.stdout + "\n" + proc.stderr).strip()

            sid = self._extract_hermes_session_id(combined)
            if sid:
                try:
                    self._rename_hermes_session(hermes_bin, sid, task["title"], mapped_profile)
                except Exception:
                    pass
            return (proc.returncode, combined)

        if engine == "workbuddy":
            wb_model = os.environ.get("WORKBUDDY_MODEL", "hy4.1-flash")
            inbox_root = self.workspace_root / "workbuddy-inbox"
            slug = hashlib.sha1(task["dedup_key"].encode("utf-8")).hexdigest()[:10]
            job_dir = inbox_root / f"{dt.date.today().isoformat()}-{slug}"
            job_dir.mkdir(parents=True, exist_ok=True)
            brief_file = job_dir / "TASK_BRIEF.md"
            brief_file.write_text(
                f"# WorkBuddy Task Packet: {task['title']}\n\n"
                f"- **Dispatched At**: {dt.datetime.now(dt.timezone.utc).isoformat()}\n"
                f"- **Source**: {task['dedup_key']}\n"
                f"- **Required Model**: `{wb_model}` (Tencent Hy4.1 flash)\n"
                f"- **Output Folder**: `../workbuddy-outbox/{job_dir.name}/`\n\n"
                f"## Instructions\n\n{task['prompt']}\n",
                encoding="utf-8",
            )
            return (0, f"Staged WorkBuddy task packet (`model={wb_model}`) at {brief_file}.")

        return (2, f"Unsupported engine: {engine}")

    def run_codex_cross_review(self, wt_dir: pathlib.Path, task: Dict[str, Any]) -> str:
        if not shutil.which("codex"):
            return "Cross-review skipped: `codex` CLI not installed on this host."
        review_model = self.select_codex_model(task, as_cross_review=True, agy_primary=True)
        review_prompt = (
            "Perform a strict, independent read-only code review of `git diff origin/HEAD...HEAD` "
            f"for task '{task['title']}'. Do NOT edit files. Report: "
            "(1) Contract/schema breaking risks, (2) Edge-case bugs or missing tests, "
            "(3) Protected-path or security issues, (4) Verdict: APPROVE or REQUEST_CHANGES."
        )
        proc = subprocess.run(["codex", "exec", "-m", review_model, review_prompt], cwd=str(wt_dir), capture_output=True, text=True, timeout=900)
        out = (proc.stdout or proc.stderr).strip()
        return f"[model={review_model}]\n{out[:1450]}"

    def commit_push_and_open_pr(self, wt_dir: pathlib.Path, task: Dict[str, Any], engine_used: str) -> Optional[str]:
        status_proc = subprocess.run(["git", "-C", str(wt_dir), "status", "--porcelain"], capture_output=True, text=True)
        if status_proc.stdout.strip():
            subprocess.run(["git", "-C", str(wt_dir), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(wt_dir), "commit", "-m", f"feat({engine_used}): {task['title'][:65]}"], check=True)
        branch = task["work_branch"]
        subprocess.run(["git", "-C", str(wt_dir), "push", "-u", "origin", branch], check=True)
        pr_list = subprocess.run(["gh", "pr", "list", "--repo", task["repo"], "--head", branch, "--json", "url"], capture_output=True, text=True)
        if pr_list.returncode == 0 and pr_list.stdout.strip():
            existing = json.loads(pr_list.stdout)
            if existing:
                return existing[0]["url"]
        body = (
            f"Automated Draft PR generated by `{engine_used}` on `{self.host_id}` via FleetNexus.\n\n"
            f"- Source: {task.get('issue_url') or 'Notion Dispatch Queue'}\n"
            f"- Isolation: Dedicated Git Worktree (`{wt_dir.name}`)\n"
        )
        pr_create = subprocess.run(
            ["gh", "pr", "create", "--draft", "--repo", task["repo"], "--head", branch, "--title", f"[FleetNexus/{engine_used}] {task['title']}", "--body", body],
            capture_output=True, text=True,
        )
        return pr_create.stdout.strip().splitlines()[-1] if pr_create.returncode == 0 else None


def run_daemon_cycle(
    host_id: str,
    topology: Dict[str, Any],
    repos: List[str],
    workspace_root: pathlib.Path,
    dry_run: bool = False,
) -> None:
    policy = FleetPolicyEngine(topology)
    ledger = DualLedgerClient(host_id, topology, dry_run=dry_run, workspace_root=workspace_root)
    runner = EngineRunner(workspace_root, host_id, topology["hosts"][host_id])

    peer_heartbeats = ledger.send_heartbeat()
    queued_tasks = ledger.poll_queued_tasks(repos)

    state_file = workspace_root / f".dedup_{host_id.replace(':', '_')}.json"
    seen_today: Dict[str, str] = json.loads(state_file.read_text()) if state_file.is_file() else {}
    today_str = dt.date.today().isoformat()

    for task in queued_tasks:
        dedup_sig = f"{task['dedup_key']}::{today_str}::{host_id}"
        if seen_today.get(dedup_sig) == "completed":
            continue

        disposition, engine_chain = policy.validate_and_select_engines(
            host_id=host_id,
            requested_engine=task["engine"],
            workload_tags=task["workloads"],
            peer_heartbeats=peer_heartbeats,
        )
        if disposition == "hold_mutex":
            ledger.update_status(task, "status:waiting-boot", "Waiting Host Boot", "Peer dual-boot OS is active; holding safely.")
            continue
        if disposition == "reject_capability":
            ledger.update_status(task, "status:blocked", "Blocked", f"Rejected by `{host_id}` hardware/lightweight guardrails.")
            continue

        ledger.update_status(task, "status:running", "Coding", f"Claimed on `{host_id}`. Chain: `{' -> '.join(engine_chain)}`.")

        wt_dir: Optional[pathlib.Path] = None
        if task.get("repo") and engine_chain[0] != "workbuddy":
            wt_dir = runner.prepare_worktree(task["repo"], task["work_branch"])

        chosen_engine = engine_chain[0]
        rc, output = -1, ""
        for eng in engine_chain:
            chosen_engine = eng
            rc, output = runner.run_engine(eng, task, wt_dir)
            if rc == 0:
                break
            if rc == 127 or is_quota_exhausted(output):
                continue
            break

        if rc != 0:
            if is_quota_exhausted(output):
                meta = build_receipt_meta(task, host_id, chosen_engine, "COOLDOWN", "FALLBACK_RETRY")
                msg = f"{meta}All eligible engines ({', '.join(engine_chain)}) hit quota/rate limits."
                ledger.update_status(task, "status:cooldown", "Quota Cooldown", msg)
                ledger.emit_task_event(task, chosen_engine, "COOLDOWN", msg)
            else:
                meta = build_receipt_meta(task, host_id, chosen_engine, "BLOCKED", "STOP_FOR_HUMAN")
                msg = f"{meta}Engine `{chosen_engine}` exited with code {rc}:\n```\n{output[-800:]}\n```"
                ledger.update_status(task, "status:blocked", "Blocked", msg)
                ledger.emit_task_event(task, chosen_engine, "BLOCKED", msg)
            continue

        pr_url: Optional[str] = None
        review_note = ""
        if wt_dir is not None and task.get("repo"):
            pr_url = runner.commit_push_and_open_pr(wt_dir, task, chosen_engine)
            if task.get("cross_review") == "codex" and chosen_engine != "codex":
                ledger.update_status(task, "status:running", "Cross-Review", f"Running `codex` blind review...", pr_url=pr_url)
                review_note = "\n\n#### 🔍 Codex Blind Cross-Review\n" + runner.run_codex_cross_review(wt_dir, task)

        receipt_dir = workspace_root / "logs" / "receipts"
        receipt_dir.mkdir(parents=True, exist_ok=True)
        slug = hashlib.sha1(task["dedup_key"].encode("utf-8")).hexdigest()[:10]
        receipt_path = receipt_dir / f"{today_str}-{slug}.md"
        receipt_path.write_text(f"# {task['title']}\n\n- Host: `{host_id}`\n- Engine: `{chosen_engine}`\n\n{output}{review_note}\n", encoding="utf-8")

        next_hint = "ADVANCE" if task.get("auto_advance") == "Auto-Next on PASS" and task.get("next_task_spec") else "STOP_FOR_HUMAN"
        meta = build_receipt_meta(task, host_id, chosen_engine, "PASS", next_hint)
        prefix = f"{meta}Completed via `{chosen_engine}` on `{host_id}` (log: `{receipt_path.name}`).\n\n"
        max_body = max(400, 1850 - len(prefix) - len(review_note))
        clipped = output if len(output) <= max_body else ("...(truncated top)...\n" + output[-max_body:])
        final_summary = f"{prefix}{clipped}{review_note}"
        ledger.update_status(task, "status:review-ready", "Review Ready", final_summary, pr_url=pr_url)
        ledger.emit_task_event(task, chosen_engine, "PASS", final_summary, pr_url=pr_url)

        seen_today[dedup_sig] = "completed"
        state_file.write_text(json.dumps(seen_today, indent=2), encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="FleetNexus Multi-Agent Node Dispatcher")
    parser.add_argument("--host", required=True, help="Host ID from fleet_topology.yaml (e.g. host:linux-gpu)")
    parser.add_argument("--config", default=str(default_config_path()))
    parser.add_argument("--workspace", default=str(pathlib.Path.home() / "agent-hub"))
    parser.add_argument("--repos", nargs="*", default=[])
    parser.add_argument("--interval", type=int, default=30, help="Polling interval in seconds (0 for single pass)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    load_dotenv_files()
    topology = load_topology(pathlib.Path(args.config))
    if args.host not in topology.get("hosts", {}):
        sys.exit(f"Invalid --host '{args.host}'. Valid hosts: {list(topology['hosts'].keys())}")

    ws = pathlib.Path(args.workspace).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    repos = args.repos or [r.strip() for r in os.environ.get("DISPATCH_WATCH_REPOS", "").split(",") if r.strip()]

    LOG.info("Starting FleetNexus Dispatcher for %s | watching %d repo(s)", args.host, len(repos))
    while True:
        try:
            run_daemon_cycle(args.host, topology, repos, ws, dry_run=args.dry_run)
        except Exception as exc:
            LOG.exception("Cycle error: %s", exc)
        if args.interval <= 0:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
