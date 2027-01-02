#!/usr/bin/env python3
"""
FleetNexus (星枢) — Node Supervisor & Dual-Ledger Dispatcher (v1.2.0)
=====================================================================
Runs on Linux (systemd), macOS (LaunchAgent), Windows (Scheduled Task), and Cloud VMs.

Core Capabilities:
1. Zero GitHub Actions Cost: Dual-polls GitHub Issues (`gh` CLI) + Notion Dispatch Queue DB.
2. Hardware-Aware Guardrails:
   - Enforces physical dual-boot mutex groups (`Waiting Host Boot` when peer OS is active).
   - Enforces lightweight node constraints (blocks heavy engines/workloads on low-compute nodes).
   - Protects sensitive local directory paths defined per host.
3. Client-Visible & Isolated Workspaces + Single-Writer Daily Deduplication.
4. Four-Engine Model Routing, Full-Chain Continuation & Self-Healing Auto-Repair (v1.2.0):
   - Google Antigravity (`agy`): First-class primary engine (`gemini-pro-orchestrator`: Carbon planner +
     Claude Opus 5.5 / Helium executor), automatic app-bundle CLI discovery on macOS/Linux/Windows,
     read-only `agy-powertools` quota pre-check, and intra-engine downgrade (`-> gemini-helium-high`).
   - OpenAI Codex (`codex`): `-m gpt-6.3-astra` for 3D modeling / primary dev; `-m gpt-6.2-sol` for
     blind cross-review; automatic self-heal retry with `-c mcp_servers={}` when broken local MCP
     endpoints cause `rmcp::transport` / OAuth startup crashes.
   - Hermes Agent (`hermes`): Profile-aware `-p <profile> --source cli --model auto` + session tagging.
   - WorkBuddy (`workbuddy`): Controlled drop-folder inbox/outbox protocol (`hy4.1-flash`).
   - Never-Stop-Dead Continuation: Non-zero engine crashes no longer abort the fallback chain early;
     FleetNexus runs a bounded `[AUTO-REPAIR & CONTINUE]` self-healing pass, cascades across all
     remaining execution engines, and if genuinely blocked, scrubs, commits/pushes, and returns full
     structured `[BLOCK_DIAGNOSTIC]` logs to Notion, GitHub, and Feishu.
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
2. DO NOT ask interactive clarifying questions or launch interactive browser/AppleEvents permission modals.
3. Stay strictly inside the assigned workspace. NEVER force-push or delete untracked user directories.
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

CODEX_MCP_ERROR_PATTERNS = [
    r"rmcp::transport",
    r"transport\s+channel\s+closed",
    r"authrequirederror",
    r"error\s+sending\s+request\s+for\s+url\s*\([^)]*/mcp\)",
    r"mcp_servers",
]

SECRET_SCRUB_PATTERNS = [
    (re.compile(r"(ntn_[A-Za-z0-9]{12,})"), "ntn_[REDACTED]"),
    (re.compile(r"(secret_[A-Za-z0-9]{12,})"), "secret_[REDACTED]"),
    (re.compile(r"(ghp_[A-Za-z0-9]{12,})"), "ghp_[REDACTED]"),
    (re.compile(r"(github_pat_[A-Za-z0-9_]{12,})"), "github_pat_[REDACTED]"),
    (re.compile(r"(sk-[A-Za-z0-9_-]{16,})"), "sk-[REDACTED]"),
    (re.compile(r"(Bearer\s+[A-Za-z0-9._\-]{16,})", re.IGNORECASE), "Bearer [REDACTED]"),
]


def scrub_secrets(text: str) -> str:
    """Redacts API tokens, bearer credentials, and secret keys before persisting or returning logs."""
    cleaned = text
    for pat, repl in SECRET_SCRUB_PATTERNS:
        cleaned = pat.sub(repl, cleaned)
    return cleaned


def ensure_standard_tool_paths() -> None:
    """Prepends standard user/system tool directories so headless LaunchAgent/systemd services find CLIs."""
    home = pathlib.Path.home()
    candidates = [
        home / ".local" / "bin",
        home / ".hermes" / "hermes-agent" / "venv" / "bin",
        pathlib.Path("/Applications/Antigravity.app/Contents/Resources/app/bin"),
        pathlib.Path("/opt/homebrew/bin"),
        pathlib.Path("/usr/local/bin"),
    ]
    if platform.system().lower().startswith("win"):
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            candidates.insert(0, pathlib.Path(appdata) / "npm")
        candidates.insert(0, home / "scoop" / "shims")

    existing = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
    prepended: List[str] = []
    for cand in candidates:
        s = str(cand)
        if cand.is_dir() and s not in existing and s not in prepended:
            prepended.append(s)
    if prepended:
        os.environ["PATH"] = os.pathsep.join(prepended + existing)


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


def is_codex_mcp_transport_error(output_text: str) -> bool:
    lowered = output_text.lower()
    return any(re.search(pat, lowered) for pat in CODEX_MCP_ERROR_PATTERNS)


def classify_failure_reason(rc: int, output_text: str) -> str:
    if rc == 127:
        return "binary_not_found"
    if rc == 124:
        return "execution_timeout"
    if is_quota_exhausted(output_text):
        return "quota_or_rate_limit"
    if is_codex_mcp_transport_error(output_text):
        return "mcp_transport_or_auth_error"
    lowered = output_text.lower()
    if "permission denied" in lowered or "operation not permitted" in lowered:
        return "permission_error"
    if "modulenotfounderror" in lowered or "cannot find module" in lowered or "command not found" in lowered:
        return "missing_dependency_or_env"
    return f"exit_code_{rc}"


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
            "User-Agent": "FleetNexus-Dispatcher/1.2 (+https://github.com/NeXT-Scene/FleetNexus)",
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
        safe_summary = scrub_secrets(summary)
        if self.dry_run:
            LOG.info("[DRY-RUN] Status -> %s / %s: %s", gh_status_label, notion_status, safe_summary)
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
            comment_body = f"### 🤖 FleetNexus Node `{self.host_id}` Receipt (`{notion_status}`)\n\n{safe_summary}"
            if pr_url:
                comment_body += f"\n\n- **Pull Request**: {pr_url}"
            subprocess.run(
                ["gh", "issue", "comment", num, "--repo", repo, "--body", comment_body],
                capture_output=True, text=True,
            )

        if self.notion_token and task.get("notion_page_id"):
            props: Dict[str, Any] = {
                "Status": {"select": {"name": notion_status}},
                "Receipt Summary": {"rich_text": [{"text": {"content": safe_summary[:1900]}}]},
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

    def append_diagnostic_log_to_notion(
        self,
        task: Dict[str, Any],
        log_file_path: pathlib.Path,
        diagnostic_text: str,
        pushed_branch_url: Optional[str] = None,
    ) -> bool:
        """Appends a scrubbed structured diagnostic log block directly to the Notion task page body on block."""
        if self.dry_run or not self.notion_token or not task.get("notion_page_id"):
            return False
        safe_diag = scrub_secrets(diagnostic_text)[-1800:]
        header_text = f"FleetNexus Block Diagnostic ({self.host_id}) — log: {log_file_path.name}"
        if pushed_branch_url:
            header_text += f" | branch log: {pushed_branch_url}"
        children = [
            {
                "object": "block",
                "type": "heading_3",
                "heading_3": {"rich_text": [{"type": "text", "text": {"content": header_text[:200]}}]},
            },
            {
                "object": "block",
                "type": "code",
                "code": {
                    "language": "plain text",
                    "rich_text": [{"type": "text", "text": {"content": safe_diag}}],
                },
            },
        ]
        try:
            HttpHelper.json_request(
                "PATCH",
                f"https://api.notion.com/v1/blocks/{task['notion_page_id']}/children",
                headers={
                    "Authorization": f"Bearer {self.notion_token}",
                    "Notion-Version": "2022-06-28",
                },
                payload={"children": children},
                timeout=15,
            )
            return True
        except Exception as exc:
            LOG.warning("Notion diagnostic block append skipped (%s).", exc)
            return False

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
        safe_summary = scrub_secrets(summary)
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
            "summary": safe_summary[:800],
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
        clean_body = re.sub(r"^\[RECEIPT_META\][\s\S]*?\n\n", "", safe_summary).strip()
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


def format_block_diagnostic_report(
    task: Dict[str, Any],
    host_id: str,
    attempt_logs: List[Dict[str, Any]],
    log_path: pathlib.Path,
    pushed_log_url: Optional[str] = None,
) -> str:
    """Builds a structured, human- & agent-readable [BLOCK_DIAGNOSTIC] summary when all attempts fail."""
    last_eng = attempt_logs[-1]["engine"] if attempt_logs else (task.get("engine") or "unknown")
    meta = build_receipt_meta(task, host_id, last_eng, "BLOCKED", "STOP_FOR_HUMAN")
    lines = [
        meta.rstrip(),
        "",
        "[BLOCK_DIAGNOSTIC]",
        f"log_file: {log_path}",
    ]
    if pushed_log_url:
        lines.append(f"remote_branch_log: {pushed_log_url}")
    lines.append(f"attempts_count: {len(attempt_logs)}")
    for idx, att in enumerate(attempt_logs, 1):
        stage = att.get("stage", "primary")
        lines.append(
            f"  {idx}. [{stage}] engine={att['engine']} rc={att['rc']} reason={att['reason']}"
        )
    if attempt_logs:
        tail = scrub_secrets(attempt_logs[-1].get("output", ""))[-700:]
        lines.extend(["", "Last error tail:", "```", tail, "```"])
    return "\n".join(lines)


class EngineRunner:
    """Executes tasks across Antigravity, Codex, Hermes, or WorkBuddy with self-healing & client visibility."""

    def __init__(self, workspace_root: pathlib.Path, host_id: str, host_cfg: Dict[str, Any]) -> None:
        self.workspace_root = workspace_root
        self.host_id = host_id
        self.host_cfg = host_cfg
        self.worktree_base = workspace_root / ".agy-worktrees"
        self.worktree_base.mkdir(parents=True, exist_ok=True)
        self.engine_timeout_sec = int(os.environ.get("FLEET_ENGINE_TIMEOUT_SEC", "900"))

    def prepare_worktree(self, repo_full_name: str, branch: str) -> pathlib.Path:
        repo_name = repo_full_name.split("/")[-1]
        client_repos_env = os.environ.get("FLEET_CLIENT_REPOS_DIR", "").strip()
        if client_repos_env:
            client_root = pathlib.Path(client_repos_env).expanduser()
            canonical = client_root / repo_name
            if (canonical / ".git").exists():
                subprocess.run(["git", "-C", str(canonical), "fetch", "origin", "--prune"], capture_output=True, text=True)
                safe_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", branch)
                sib_wt = client_root / f"{repo_name}-wt-{safe_slug}"
                if sib_wt.exists():
                    return sib_wt
                head_proc = subprocess.run(
                    ["git", "-C", str(canonical), "symbolic-ref", "refs/remotes/origin/HEAD"],
                    capture_output=True, text=True,
                )
                base_ref = head_proc.stdout.strip().replace("refs/remotes/", "") if head_proc.returncode == 0 else "origin/main"
                subprocess.run(["git", "-C", str(canonical), "worktree", "prune"], capture_output=True, text=True)
                subprocess.run(
                    ["git", "-C", str(canonical), "worktree", "add", "-B", branch, str(sib_wt), base_ref],
                    check=True,
                )
                return sib_wt

        base_clone = self.workspace_root / "repos" / repo_name
        base_clone.parent.mkdir(parents=True, exist_ok=True)
        if not (base_clone / ".git").exists():
            subprocess.run(["gh", "repo", "clone", repo_full_name, str(base_clone)], check=True)
        else:
            subprocess.run(["git", "-C", str(base_clone), "fetch", "origin", "--prune"], check=True)
            subprocess.run(["git", "-C", str(base_clone), "worktree", "prune"], capture_output=True, text=True)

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
    def _resolve_agy_binary() -> Optional[str]:
        found = shutil.which("agy")
        if found:
            return found
        home = pathlib.Path.home()
        fallbacks = [
            home / ".local" / "bin" / "agy",
            pathlib.Path("/Applications/Antigravity.app/Contents/Resources/app/bin/agy"),
            pathlib.Path("/opt/homebrew/bin/agy"),
            pathlib.Path("/usr/local/bin/agy"),
        ]
        for cand in fallbacks:
            if cand.is_file() and os.access(str(cand), os.X_OK):
                return str(cand)
        return None

    @staticmethod
    def _open_desktop_client_nonblocking(engine: str, cwd: Optional[pathlib.Path]) -> None:
        if cwd is None or platform.system().lower() != "darwin":
            return
        if os.environ.get("FLEET_OPEN_DESKTOP_CLIENT", "1") == "0":
            return
        app_map = {
            "antigravity": "Antigravity",
            "codex": "Codex",
            "workbuddy": "WorkBuddy",
        }
        app_name = app_map.get(engine)
        if not app_name or not pathlib.Path(f"/Applications/{app_name}.app").exists():
            return
        try:
            subprocess.Popen(
                ["open", "-g", "-a", app_name, str(cwd)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
        except Exception:
            pass

    @staticmethod
    def _run_subprocess_bounded(
        cmd: List[str],
        cwd: Optional[pathlib.Path],
        timeout_sec: int,
        env: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, str]:
        import signal
        import tempfile

        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd) if cwd else None,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_f,
                stderr=err_f,
                start_new_session=(os.name != "nt"),
            )
            timed_out = False
            try:
                proc.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                timed_out = True
                if os.name != "nt":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    proc.kill()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    pass

            out_f.seek(0)
            err_f.seek(0)
            out_part = out_f.read().decode("utf-8", errors="ignore")
            err_part = err_f.read().decode("utf-8", errors="ignore")
            if timed_out:
                combined = f"[TIMEOUT after {timeout_sec}s] {' '.join(cmd[:3])}\n{out_part}\n{err_part}".strip()
                return (124, combined)
            combined = (out_part + "\n" + err_part).strip()
            return (int(proc.returncode or 0), combined)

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
        subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)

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

    def run_engine(
        self,
        engine: str,
        task: Dict[str, Any],
        cwd: Optional[pathlib.Path],
        override_prompt: Optional[str] = None,
    ) -> Tuple[int, str]:
        tagged_title = task["title"] if task["title"].startswith(("[FleetNexus]", "[Gemini]")) else f"[FleetNexus] {task['title']}"
        body_prompt = override_prompt if override_prompt is not None else task["prompt"]
        full_prompt = f"{HEADLESS_SAFETY_PREAMBLE}\n\n# {tagged_title}\n\n{body_prompt}"

        if engine == "antigravity":
            agy_bin = self._resolve_agy_binary()
            if not agy_bin:
                return (127, "agy CLI binary not found in PATH or standard app bundle locations")
            self._open_desktop_client_nonblocking("antigravity", cwd)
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
                rc, combined = self._run_subprocess_bounded(
                    [agy_bin, "-p", full_prompt, "--model", m_slug, "--output-format", "json"],
                    cwd=cwd,
                    timeout_sec=self.engine_timeout_sec,
                )
                last_rc, last_out = rc, combined
                if rc == 0:
                    return (0, f"[agy model={m_slug}]\n{combined}")
                lower_out = combined.lower()
                if is_quota_exhausted(combined) or any(
                    s in lower_out for s in ("unknown model", "not available", "invalid model", "eof", "connection reset")
                ):
                    continue
                return (last_rc, combined)
            return (last_rc, last_out)

        if engine == "codex":
            codex_bin = shutil.which("codex")
            if not codex_bin:
                return (127, "codex CLI binary not found in PATH")
            self._open_desktop_client_nonblocking("codex", cwd)
            agy_assist = task.get("engine") == "antigravity" and task.get("codex_role") == "assist"
            codex_model = self.select_codex_model(task, as_cross_review=False, agy_primary=agy_assist)
            codex_cmd = [
                "codex", "exec", "-m", codex_model, "--json",
                "--full-auto", "-c", 'approval_policy="never"',
            ]
            if cwd is None:
                codex_cmd.append("--skip-git-repo-check")
            codex_cmd.append(full_prompt)
            rc, combined = self._run_subprocess_bounded(codex_cmd, cwd=cwd, timeout_sec=self.engine_timeout_sec)

            # Intra-engine Auto-Heal #1: Bypass broken user MCP servers (e.g. dead localhost MCP or expired Figma OAuth)
            mcp_isolated = False
            if rc != 0 and is_codex_mcp_transport_error(combined):
                mcp_isolated = True
                heal_cmd = [
                    "codex", "exec", "-m", codex_model, "--json",
                    "--full-auto", "-c", 'approval_policy="never"', "-c", "mcp_servers={}",
                ]
                if cwd is None:
                    heal_cmd.append("--skip-git-repo-check")
                heal_cmd.append(full_prompt)
                rc, combined = self._run_subprocess_bounded(heal_cmd, cwd=cwd, timeout_sec=self.engine_timeout_sec)

            # Intra-engine Auto-Heal #2: Fallback to account default model if custom model slug rejected (e.g. ChatGPT OAuth model_not_found)
            low_out = combined.lower()
            if rc != 0 and "model" in low_out and (
                "not found" in low_out or "model_not_found" in low_out or "not supported" in low_out or "invalid" in low_out
            ):
                fb_cmd = [
                    "codex", "exec", "--json",
                    "--full-auto", "-c", 'approval_policy="never"', "-c", "mcp_servers={}",
                ] + (["--skip-git-repo-check"] if cwd is None else []) + [full_prompt]
                rc2, combined2 = self._run_subprocess_bounded(fb_cmd, cwd=cwd, timeout_sec=self.engine_timeout_sec)
                return (rc2, f"[codex model=default auto-heal=model_fallback]\n{combined2}")

            tag = f"[codex model={codex_model}{' auto-heal=mcp_servers_isolated' if mcp_isolated else ''}]"
            return (rc, f"{tag}\n{combined}")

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

            def _invoke(with_model: bool) -> Tuple[int, str]:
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
                return self._run_subprocess_bounded(cmd, cwd=cwd, timeout_sec=self.engine_timeout_sec, env=run_env)

            rc, combined = _invoke(use_auto_model)
            if use_auto_model and rc != 0 and ("model" in combined.lower() or "unrecognized arguments" in combined.lower()):
                rc, combined = _invoke(False)

            sid = self._extract_hermes_session_id(combined)
            if sid:
                try:
                    self._rename_hermes_session(hermes_bin, sid, task["title"], mapped_profile)
                except Exception:
                    pass
            return (rc, combined)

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

    def run_self_heal_repair_pass(
        self,
        engine: str,
        task: Dict[str, Any],
        cwd: Optional[pathlib.Path],
        failed_engine: str,
        failed_rc: int,
        failed_output: str,
    ) -> Tuple[int, str]:
        """Runs an automated repair-and-continue pass instead of stopping dead on a recoverable blocker."""
        diag_snippet = scrub_secrets(failed_output)[-1600:]
        repair_prompt = (
            "[FLEETNEXUS AUTO-REPAIR & CONTINUE PASS]\n"
            f"The previous execution attempt on engine `{failed_engine}` failed with exit code `{failed_rc}`.\n"
            "DO NOT stop merely to report this error if it is locally fixable (e.g., missing virtualenv/dependency, "
            "stale port/process lock, broken local config, PATH/symlink issue, or failing unit test).\n"
            "1. Diagnose and fix the root cause shown in the error log below.\n"
            "2. Immediately continue and complete the ORIGINAL TASK & verification checks.\n"
            "3. Only exit non-zero if blocked by an external human credential or missing physical hardware.\n\n"
            f"--- PREVIOUS ERROR LOG ---\n{diag_snippet}\n--- END ERROR LOG ---\n\n"
            f"--- ORIGINAL TASK ---\n{task['prompt']}"
        )
        rc, out = self.run_engine(engine, task, cwd, override_prompt=repair_prompt)
        return (rc, f"[auto-repair-pass via={engine} after={failed_engine}:rc={failed_rc}]\n{out}")

    def persist_and_optionally_commit_block_log(
        self,
        task: Dict[str, Any],
        today_str: str,
        attempt_logs: List[Dict[str, Any]],
        wt_dir: Optional[pathlib.Path],
    ) -> Tuple[pathlib.Path, Optional[str]]:
        """Persists full scrubbed logs to disk and optionally commits/pushes them to the task work branch."""
        blocked_dir = self.workspace_root / "logs" / "blocked"
        blocked_dir.mkdir(parents=True, exist_ok=True)
        slug = hashlib.sha1(task["dedup_key"].encode("utf-8")).hexdigest()[:10]
        log_path = blocked_dir / f"{today_str}-{slug}.log"

        sections = [
            f"# FleetNexus Blocked Task Diagnostic Log",
            f"title: {task.get('title', '')}",
            f"host: {self.host_id}",
            f"dedup_key: {task.get('dedup_key', '')}",
            f"timestamp_utc: {dt.datetime.now(dt.timezone.utc).isoformat()}",
            f"attempts: {len(attempt_logs)}",
            "",
        ]
        for idx, att in enumerate(attempt_logs, 1):
            sections.extend([
                f"=== Attempt #{idx} [{att.get('stage', 'primary')}] engine={att['engine']} rc={att['rc']} reason={att['reason']} ===",
                scrub_secrets(att.get("output", "")),
                "",
            ])
        full_log_text = "\n".join(sections)
        log_path.write_text(full_log_text, encoding="utf-8")

        pushed_url: Optional[str] = None
        branch = (task.get("work_branch") or "").strip()
        commit_logs_enabled = os.environ.get("FLEET_COMMIT_BLOCK_LOGS", "1") != "0"
        if (
            commit_logs_enabled
            and wt_dir is not None
            and (wt_dir / ".git").exists()
            and task.get("repo")
            and branch
            and branch not in ("main", "master")
        ):
            try:
                rel_log_dir = wt_dir / "logs" / "blocked"
                rel_log_dir.mkdir(parents=True, exist_ok=True)
                wt_log_file = rel_log_dir / log_path.name
                wt_log_file.write_text(full_log_text, encoding="utf-8")
                subprocess.run(["git", "-C", str(wt_dir), "add", str(wt_log_file)], check=True, capture_output=True, text=True)
                subprocess.run(
                    ["git", "-C", str(wt_dir), "commit", "-m", f"chore(fleet-diagnostics): blocked log {log_path.name}"],
                    check=True, capture_output=True, text=True,
                )
                push_proc = subprocess.run(
                    ["git", "-C", str(wt_dir), "push", "-u", "origin", branch],
                    capture_output=True, text=True, timeout=60,
                )
                if push_proc.returncode == 0:
                    pushed_url = f"https://github.com/{task['repo']}/blob/{branch}/logs/blocked/{log_path.name}"
            except Exception as exc:
                LOG.warning("Optional block-log branch push skipped (%s).", exc)

        return (log_path, pushed_url)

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
        rc, out = self._run_subprocess_bounded(
            ["codex", "exec", "-m", review_model, "-c", "mcp_servers={}", review_prompt],
            cwd=wt_dir,
            timeout_sec=600,
        )
        return f"[model={review_model} rc={rc}]\n{out[:1450]}"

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
    max_self_heal_rounds: Optional[int] = None,
) -> None:
    ensure_standard_tool_paths()
    policy = FleetPolicyEngine(topology)
    ledger = DualLedgerClient(host_id, topology, dry_run=dry_run, workspace_root=workspace_root)
    runner = EngineRunner(workspace_root, host_id, topology["hosts"][host_id])
    heal_budget = (
        max_self_heal_rounds
        if max_self_heal_rounds is not None
        else int(os.environ.get("FLEET_MAX_SELF_HEAL_ROUNDS", "1"))
    )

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

        # Exclude drop-folder `workbuddy` from automatic coding failover unless explicitly requested
        active_chain = (
            engine_chain
            if task.get("engine") == "workbuddy" or engine_chain == ["workbuddy"]
            else [e for e in engine_chain if e != "workbuddy"]
        ) or engine_chain

        ledger.update_status(task, "status:running", "Coding", f"Claimed on `{host_id}`. Chain: `{' -> '.join(active_chain)}`.")

        wt_dir: Optional[pathlib.Path] = None
        if task.get("repo") and active_chain[0] != "workbuddy":
            try:
                wt_dir = runner.prepare_worktree(task["repo"], task["work_branch"])
            except Exception as wt_exc:
                err_txt = f"Failed to prepare git worktree for `{task['repo']}` (`{task['work_branch']}`): {wt_exc}"
                attempt_logs = [{"stage": "worktree_init", "engine": active_chain[0], "rc": 1, "reason": "git_worktree_error", "output": err_txt}]
                log_path, _ = runner.persist_and_optionally_commit_block_log(task, today_str, attempt_logs, None)
                diag = format_block_diagnostic_report(task, host_id, attempt_logs, log_path)
                ledger.append_diagnostic_log_to_notion(task, log_path, err_txt)
                ledger.update_status(task, "status:blocked", "Blocked", diag)
                ledger.emit_task_event(task, active_chain[0], "BLOCKED", diag)
                continue

        chosen_engine = active_chain[0]
        rc, output = -1, ""
        attempt_logs: List[Dict[str, Any]] = []
        available_live_engines: List[str] = []

        # Pass 1: Full-Chain Continuation (never abort early on a single engine crash!)
        for idx, eng in enumerate(active_chain):
            chosen_engine = eng
            rc, output = runner.run_engine(eng, task, wt_dir)
            if rc == 0:
                break

            reason = classify_failure_reason(rc, output)
            attempt_logs.append({
                "stage": "primary",
                "engine": eng,
                "rc": rc,
                "reason": reason,
                "output": output,
            })
            if rc != 127 and not is_quota_exhausted(output):
                available_live_engines.append(eng)

            if idx + 1 < len(active_chain):
                next_eng = active_chain[idx + 1]
                ledger.update_status(
                    task,
                    "status:running",
                    "Coding",
                    f"[Auto-Failover] `{eng}` failed (`{reason}`, rc={rc}); continuing with `{next_eng}`...",
                )

        # Pass 2: Self-Healing Auto-Repair & Continue Pass (fix local blocker & resume task before marking Blocked!)
        if rc != 0 and heal_budget > 0 and available_live_engines:
            repair_eng = available_live_engines[0]
            last_fail = next((a for a in reversed(attempt_logs) if a["rc"] != 127), attempt_logs[-1])
            for round_idx in range(1, heal_budget + 1):
                ledger.update_status(
                    task,
                    "status:running",
                    "Coding",
                    f"[Auto-Repair {round_idx}/{heal_budget}] Running self-healing pass via `{repair_eng}` to fix `{last_fail['reason']}` and continue task...",
                )
                chosen_engine = repair_eng
                rc, output = runner.run_self_heal_repair_pass(
                    engine=repair_eng,
                    task=task,
                    cwd=wt_dir,
                    failed_engine=last_fail["engine"],
                    failed_rc=last_fail["rc"],
                    failed_output=last_fail["output"],
                )
                if rc == 0:
                    break
                reason = classify_failure_reason(rc, output)
                attempt_logs.append({
                    "stage": f"auto_repair_{round_idx}",
                    "engine": repair_eng,
                    "rc": rc,
                    "reason": reason,
                    "output": output,
                })
                last_fail = attempt_logs[-1]

        if rc != 0:
            all_quota = bool(attempt_logs) and all(att["reason"] == "quota_or_rate_limit" for att in attempt_logs)
            if all_quota or (not attempt_logs and is_quota_exhausted(output)):
                meta = build_receipt_meta(task, host_id, chosen_engine, "COOLDOWN", "FALLBACK_RETRY")
                msg = f"{meta}All eligible engines ({', '.join(active_chain)}) hit quota/rate limits."
                ledger.update_status(task, "status:cooldown", "Quota Cooldown", msg)
                ledger.emit_task_event(task, chosen_engine, "COOLDOWN", msg)
            else:
                log_path, pushed_log_url = runner.persist_and_optionally_commit_block_log(
                    task, today_str, attempt_logs, wt_dir
                )
                diag = format_block_diagnostic_report(
                    task, host_id, attempt_logs, log_path, pushed_log_url=pushed_log_url
                )
                ledger.append_diagnostic_log_to_notion(
                    task,
                    log_path,
                    "\n\n".join(f"[{a['stage']}:{a['engine']} rc={a['rc']}]\n{a['output'][-600:]}" for a in attempt_logs),
                    pushed_branch_url=pushed_log_url,
                )
                ledger.update_status(task, "status:blocked", "Blocked", diag)
                ledger.emit_task_event(task, chosen_engine, "BLOCKED", diag)
            continue

        pr_url: Optional[str] = None
        review_note = ""
        if wt_dir is not None and task.get("repo"):
            pr_url = runner.commit_push_and_open_pr(wt_dir, task, chosen_engine)
            if task.get("cross_review") == "codex" and chosen_engine != "codex":
                ledger.update_status(task, "status:running", "Cross-Review", "Running `codex` blind review...", pr_url=pr_url)
                review_note = "\n\n#### 🔍 Codex Blind Cross-Review\n" + runner.run_codex_cross_review(wt_dir, task)

        receipt_dir = workspace_root / "logs" / "receipts"
        receipt_dir.mkdir(parents=True, exist_ok=True)
        slug = hashlib.sha1(task["dedup_key"].encode("utf-8")).hexdigest()[:10]
        receipt_path = receipt_dir / f"{today_str}-{slug}.md"
        safe_out = scrub_secrets(output)
        receipt_path.write_text(f"# {task['title']}\n\n- Host: `{host_id}`\n- Engine: `{chosen_engine}`\n\n{safe_out}{review_note}\n", encoding="utf-8")

        next_hint = "ADVANCE" if task.get("auto_advance") == "Auto-Next on PASS" and task.get("next_task_spec") else "STOP_FOR_HUMAN"
        meta = build_receipt_meta(task, host_id, chosen_engine, "PASS", next_hint)
        heal_badge = f" (recovered after {len(attempt_logs)} prior failure(s))" if attempt_logs else ""
        prefix = f"{meta}Completed via `{chosen_engine}` on `{host_id}`{heal_badge} (log: `{receipt_path.name}`).\n\n"
        max_body = max(400, 1850 - len(prefix) - len(review_note))
        clipped = safe_out if len(safe_out) <= max_body else ("...(truncated top)...\n" + safe_out[-max_body:])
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
    ensure_standard_tool_paths()
    load_dotenv_files()
    topology = load_topology(pathlib.Path(args.config))
    if args.host not in topology.get("hosts", {}):
        sys.exit(f"Invalid --host '{args.host}'. Valid hosts: {list(topology['hosts'].keys())}")

    ws = pathlib.Path(args.workspace).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    repos = args.repos or [r.strip() for r in os.environ.get("DISPATCH_WATCH_REPOS", "").split(",") if r.strip()]

    LOG.info("Starting FleetNexus Dispatcher v1.2.0 for %s | watching %d repo(s)", args.host, len(repos))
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
