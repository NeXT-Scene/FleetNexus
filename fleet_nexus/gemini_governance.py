#!/usr/bin/env python3
"""
FleetNexus (星枢) — Gemini Business / Team / Enterprise Connector Governance
============================================================================
Helps Gemini Business, Gemini Team, and Gemini Enterprise administrators & teams
eliminate repetitive `Agent needs your permission -> Allow` confirmation popups
for routine Dual-Ledger orchestration (GitHub + Notion + Google Workspace) while
keeping destructive actions (`delete_file`, `delete-pages`, `create_repository`)
behind mandatory `Ask` human gates.

Capabilities:
  1. Loads the declarative per-tool policy matrix (`config/gemini_connector_policies.yaml`
     with automatic zero-dependency `.json` fallback).
  2. Computes exact `Allow` (`ALLOWED`), `Ask`, and `Allow if safe` (`AUTO_GUARDIAN`)
     classifications for any GitHub or Notion MCP tool.
  3. Renders a fast 2-minute Admin Console (`gemini.admin.google.com`) checklist in
     English or Simplified Chinese using the bulk `Set all tools -> Allow if safe`
     shortcut.
  4. Generates a safe, one-shot Admin Browser-Agent Task Prompt (for Hermes +
     ego-browser, Playwright MCP, Claude Computer Use, etc.) to apply and verify
     the matrix inside an isolated browser session without logging credentials or
     running persistent background DOM-clicker loops.
"""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Any, Dict, List, Optional

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


def default_connector_policy_path() -> pathlib.Path:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    yaml_path = repo_root / "config" / "gemini_connector_policies.yaml"
    json_path = repo_root / "config" / "gemini_connector_policies.json"
    if yaml is not None and yaml_path.exists():
        return yaml_path
    return json_path if json_path.exists() else yaml_path


def load_connector_policies(policy_path: Optional[pathlib.Path] = None) -> Dict[str, Any]:
    path = policy_path or default_connector_policy_path()
    if path.suffix in {".yaml", ".yml"}:
        if yaml is not None and path.exists():
            return yaml.safe_load(path.read_text(encoding="utf-8"))
        json_fallback = path.with_suffix(".json")
        if json_fallback.exists():
            return json.loads(json_fallback.read_text(encoding="utf-8"))
        raise RuntimeError(f"PyYAML not installed and JSON fallback not found at {json_fallback}")
    return json.loads(path.read_text(encoding="utf-8"))


def audit_tool_classification(
    connector: str,
    tool_name: str,
    allow_merge_pr: bool = False,
    policy_path: Optional[pathlib.Path] = None,
) -> Dict[str, str]:
    """Return the recommended Gemini Admin Console permission tier for a specific tool."""
    policies = load_connector_policies(policy_path)
    conn_key = connector.strip().lower()
    if conn_key not in policies.get("connectors", {}):
        raise ValueError(f"Unsupported connector '{connector}'. Choose from: {list(policies.get('connectors', {}).keys())}")

    spec = policies["connectors"][conn_key]
    slug = tool_name.strip()
    slug_norm = slug.lower().replace(" ", "_")

    # Check Ask list first (safety takes precedence)
    for item in spec.get("ask_tools", []):
        if slug == item["slug"] or slug_norm == item["slug"].lower() or slug.lower() == item["ui_label"].lower():
            return {
                "connector": conn_key,
                "tool": slug,
                "recommended_access": "Ask",
                "backend_state": "ASK",
                "reason": item.get("reason", "Destructive or org-structural action kept under human confirmation."),
            }

    # Optional promotion of Merge Pull Request
    if conn_key == "github" and allow_merge_pr and slug_norm in {"merge_pull_request", "merge_pull_requests"}:
        return {
            "connector": conn_key,
            "tool": slug,
            "recommended_access": "Allow",
            "backend_state": "ALLOWED",
            "reason": "Promoted via allow_merge_pr=True for autonomous PR merge workflows.",
        }

    # Check explicit Allow write tools
    for item in spec.get("allow_write_tools", []):
        if slug == item["slug"] or slug_norm == item["slug"].lower() or slug.lower() == item["ui_label"].lower():
            return {
                "connector": conn_key,
                "tool": slug,
                "recommended_access": "Allow",
                "backend_state": "ALLOWED",
                "reason": f"Routine {item.get('category', 'collaboration')} write tool; 'Allow if safe' (AUTO_GUARDIAN) otherwise prompts on mutative calls.",
            }

    # Check read-only prefixes and exact matches
    for exact in spec.get("allow_read_exact", []):
        if slug == exact or slug_norm == exact.lower():
            return {
                "connector": conn_key,
                "tool": slug,
                "recommended_access": "Allow",
                "backend_state": "ALLOWED",
                "reason": "Read-only lookup/query tool safe for zero-popup execution.",
            }

    for prefix in spec.get("allow_read_prefixes", []):
        if slug.startswith(prefix) or slug_norm.startswith(prefix.lower()):
            return {
                "connector": conn_key,
                "tool": slug,
                "recommended_access": "Allow",
                "backend_state": "ALLOWED",
                "reason": f"Matches read-only tool prefix '{prefix}'.",
            }

    return {
        "connector": conn_key,
        "tool": slug,
        "recommended_access": "Allow if safe",
        "backend_state": "AUTO_GUARDIAN",
        "reason": "Non-routine or secondary write action covered by Gemini AUTO_GUARDIAN dynamic review.",
    }


def build_connector_plan(
    connector: str = "all",
    allow_merge_pr: bool = False,
    policy_path: Optional[pathlib.Path] = None,
) -> Dict[str, Any]:
    """Return structured summary & per-connector action tables for Admin Console setup."""
    raw = copy.deepcopy(load_connector_policies(policy_path))
    selected = connector.strip().lower()
    valid = {"all", "github", "notion", "workspace"}
    if selected not in valid:
        raise ValueError(f"Invalid connector '{connector}'. Expected one of {sorted(valid)}.")

    result: Dict[str, Any] = {
        "schema_version": raw.get("schema_version", "1.1"),
        "root_cause_note": (
            "Workspace data permissions only cover Google Workspace apps (Gmail/Drive/Docs/Calendar), "
            "and setting external MCP write tools (e.g. GitHub issue_write, Notion notion-create-pages) "
            "to 'Allow if safe' (AUTO_GUARDIAN) still prompts for confirmation on state-mutating calls. "
            "Routine orchestration write tools must be set to 'Allow' (ALLOWED) in Library -> Connectors -> Manage access."
        ),
    }

    if selected in {"all", "workspace"}:
        result["workspace_data_permissions"] = raw.get("workspace_data_permissions", {})

    conn_out: Dict[str, Any] = {}
    for key in ("github", "notion"):
        if selected not in {"all", key}:
            continue
        spec = raw["connectors"][key]
        allow_writes = list(spec.get("allow_write_tools", []))
        allow_if_safe = list(spec.get("allow_if_safe_tools", []))
        if key == "github" and allow_merge_pr:
            allow_writes.append({
                "slug": "merge_pull_request",
                "ui_label": "Merge Pull Request",
                "category": "code_and_pr",
            })
            allow_if_safe = [x for x in allow_if_safe if x.get("slug") != "merge_pull_request"]

        conn_out[key] = {
            "display_name": spec["display_name"],
            "navigation_path": spec["navigation_path"],
            "scope": spec["scope"],
            "reference_tool_count": spec["reference_tool_count"],
            "new_tools_default": spec["new_tools_default"],
            "bulk_baseline_step": spec["bulk_baseline_step"],
            "allow_write_tools": allow_writes,
            "allow_read_rules": {
                "prefixes": spec.get("allow_read_prefixes", []),
                "exact": spec.get("allow_read_exact", []),
            },
            "ask_tools": spec.get("ask_tools", []),
            "allow_if_safe_tools": allow_if_safe,
        }

    if conn_out:
        result["connectors"] = conn_out
    return result


def render_admin_checklist(
    connector: str = "all",
    lang: str = "en",
    allow_merge_pr: bool = False,
    policy_path: Optional[pathlib.Path] = None,
) -> str:
    """Render a step-by-step human or agent checklist in English or Simplified Chinese."""
    plan = build_connector_plan(connector=connector, allow_merge_pr=allow_merge_pr, policy_path=policy_path)
    lines: List[str] = []

    if lang == "zh":
        lines.append("# Gemini Business / Team / Enterprise 零弹窗连接器配置清单 (FleetNexus)")
        lines.append("")
        lines.append("> **核心原理解析**：`Workspace data permissions` 仅作用于 Google 全家桶；而第三方 MCP 连接器（GitHub / Notion）")
        lines.append("> 若保持未配置（默认 `Ask`）或将写入工具设为 `Allow if safe`（`AUTO_GUARDIAN`），遇到创建 Issue、写 Notion 派单表等")
        lines.append("> 状态变更请求时**仍会弹出 `Agent needs your permission` 确认卡**。必须在 `gemini.admin.google.com` 的")
        lines.append("> `Library -> Connectors -> Manage access` 中将高频协作写入工具显式设为 **`Allow`（`ALLOWED`）**，并将删库/删页锁在 **`Ask`**。")
        lines.append("")

        if "workspace_data_permissions" in plan:
            ws = plan["workspace_data_permissions"]
            rec = ws["recommended_settings"]
            lines.append(f"## 1. Google Workspace 数据权限 (`{ws['navigation_path']}`)")
            lines.append(f"- **Internal sharing**: `{rec['internal_sharing']}`")
            lines.append(f"- **Access to internal data**: `{rec['access_to_internal_data']}`")
            lines.append(f"- **Access to external data**: `{rec['access_to_external_data']}`")
            ext = rec["external_sharing"]
            lines.append(f"- **External sharing**: `{ext['mode']}`（勾选 `{', '.join(ext['exemptions'])}`）")
            lines.append("")

        for key, spec in plan.get("connectors", {}).items():
            lines.append(f"## Connector: {spec['display_name']} (`{spec['navigation_path']}` · Scope: `{spec['scope']}`)")
            lines.append(f"1. **批量打底（省去 80% 点击）**：点击顶部 **Set all tools** -> 选择 **`Allow if safe`**，并将底部 **Access for new tools** 设为 **`{spec['new_tools_default']}`**。")
            write_labels = ", ".join(f"`{t['ui_label']}` (`{t['slug']}`)" for t in spec["allow_write_tools"])
            lines.append(f"2. **高频研发与双账本派单写入设为 `Allow`（免审批直通，共 {len(spec['allow_write_tools'])} 项写工具 + 全部只读查询工具）**：")
            lines.append(f"   - 写入工具：{write_labels}")
            prefixes = ", ".join(f"`{p}*`" for p in spec["allow_read_rules"]["prefixes"])
            lines.append(f"   - 只读检索工具：所有匹配 {prefixes} 及只读详情/列表查询的工具全部设为 **`Allow`**。")
            ask_labels = ", ".join(f"`{t['ui_label']}` (`{t['slug']}`)" for t in spec["ask_tools"])
            lines.append(f"3. **高危破坏性工具强制设为 `Ask`（人工确认兜底，共 {len(spec['ask_tools'])} 项）**：{ask_labels}")
            lines.append("4. 点击 **Save** 等待提示 `Connector settings saved.`，重开弹窗确认目标项状态已持久化为 **`Allow`**（数分钟内全局生效，新建对话即可免弹窗直通）。")
            lines.append("")
    else:
        lines.append("# Gemini Business / Team / Enterprise Zero-Popup Connector Checklist (FleetNexus)")
        lines.append("")
        lines.append("> **Why popups still happen**: `Workspace data permissions` only govern Google Workspace apps, and setting")
        lines.append("> external MCP write tools (such as GitHub `issue_write` or Notion `notion-create-pages`) to `Allow if safe`")
        lines.append("> (`AUTO_GUARDIAN`) still triggers `Agent needs your permission` cards on state-mutating writes. Set routine")
        lines.append("> orchestration tools explicitly to **`Allow` (`ALLOWED`)** under `Library -> Connectors -> Manage access`,")
        lines.append("> while locking destructive tools to **`Ask`**.")
        lines.append("")

        if "workspace_data_permissions" in plan:
            ws = plan["workspace_data_permissions"]
            rec = ws["recommended_settings"]
            lines.append(f"## 1. Google Workspace Data Permissions (`{ws['navigation_path']}`)")
            lines.append(f"- **Internal sharing**: `{rec['internal_sharing']}`")
            lines.append(f"- **Access to internal data**: `{rec['access_to_internal_data']}`")
            lines.append(f"- **Access to external data**: `{rec['access_to_external_data']}`")
            ext = rec["external_sharing"]
            lines.append(f"- **External sharing**: `{ext['mode']}` (check `{', '.join(ext['exemptions'])}`)")
            lines.append("")

        for key, spec in plan.get("connectors", {}).items():
            lines.append(f"## Connector: {spec['display_name']} (`{spec['navigation_path']}` · Scope: `{spec['scope']}`)")
            lines.append(f"1. **Fast Bulk Baseline**: Click **Set all tools** -> **`Allow if safe`**, and set **Access for new tools** -> **`{spec['new_tools_default']}`**.")
            write_labels = ", ".join(f"`{t['ui_label']}` (`{t['slug']}`)" for t in spec["allow_write_tools"])
            lines.append(f"2. **Promote Routine Orchestration & Dev Tools to `Allow` ({len(spec['allow_write_tools'])} write tools + all read/query tools)**:")
            lines.append(f"   - Write tools: {write_labels}")
            prefixes = ", ".join(f"`{p}*`" for p in spec["allow_read_rules"]["prefixes"])
            lines.append(f"   - Read tools: Set all read/search/query tools matching {prefixes} (and read-only fetch/get/list tools) to **`Allow`**.")
            ask_labels = ", ".join(f"`{t['ui_label']}` (`{t['slug']}`)" for t in spec["ask_tools"])
            lines.append(f"3. **Lock High-Risk / Destructive Tools to `Ask` ({len(spec['ask_tools'])} tools)**: {ask_labels}")
            lines.append("4. Click **Save**, wait for `Connector settings saved.`, and reopen `Manage access` once to verify `Allow` persistence.")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_admin_browser_agent_prompt(
    admin_url: str = "https://gemini.admin.google.com/u/0/",
    web_url: str = "https://enterprise.gemini.google.com/u/0/",
    connector: str = "all",
    lang: str = "en",
    allow_merge_pr: bool = False,
    clear_pending_orgs: Optional[List[str]] = None,
    policy_path: Optional[pathlib.Path] = None,
) -> Dict[str, str]:
    """
    Build a strictly bounded, one-shot Admin Console setup prompt for a local
    browser-capable agent (e.g. Hermes + ego-browser, Playwright MCP, Computer Use)
    running in an isolated browser Space under an already signed-in admin profile.
    """
    plan = build_connector_plan(connector=connector, allow_merge_pr=allow_merge_pr, policy_path=policy_path)
    orgs = [o.strip() for o in (clear_pending_orgs or []) if o.strip()]
    orgs_clause_en = (
        f"strictly targeting owned GitHub orgs/users {orgs} or the team's Notion workspace"
        if orgs
        else "strictly targeting the organization's own repositories and Notion dispatch queue"
    )
    orgs_clause_zh = (
        f"且目标明确属于自有 GitHub 组织/账号 {orgs} 或团队 Notion 工作区"
        if orgs
        else "且目标明确属于团队自有 GitHub 仓库与 Notion 派单工作区"
    )

    gh_spec = plan.get("connectors", {}).get("github")
    nt_spec = plan.get("connectors", {}).get("notion")
    gh_allow = ", ".join(t["ui_label"] for t in gh_spec["allow_write_tools"]) if gh_spec else ""
    gh_ask = ", ".join(t["ui_label"] for t in gh_spec["ask_tools"]) if gh_spec else ""
    nt_allow = ", ".join(t["ui_label"] for t in nt_spec["allow_write_tools"]) if nt_spec else ""
    nt_ask = ", ".join(t["ui_label"] for t in nt_spec["ask_tools"]) if nt_spec else ""

    if lang == "zh":
        title = "[FleetNexus] Gemini Business/Enterprise 连接器工具级 Allow 免审批一键配置"
        sections = [
            f"{title}",
            "STRICT SAFETY & EXECUTION RULES:",
            "1. 在本地独立隔离的浏览器后台 Space / Context 中运行（复用当前已登录的管理员会话，不抢占前台焦点），严禁部署任何后台常驻点击轮询守护进程。",
            "2. 安全红线：严禁读取、打印或写入任何 Cookie / OAuth Token / 密码 / API 密钥；严禁注册新账号、发起付费或点击同意任何服务条款弹窗。若打开页面遇到未登录或 2FA 验证拦截，立即停止操作并回报 `Needs-Login`。",
            "3. 完成后输出精简回执（以 `[FleetNexus Connector Allow OK]` 开头，控制在 1500 字以内）。",
            "",
        ]
        step_idx = 1
        if "workspace_data_permissions" in plan:
            sections.append(
                f"Step {step_idx} (Workspace Data Permissions): 打开 {admin_url} -> Configurations -> Google Workspace -> Workspace data permissions："
                "将 Internal sharing、Access to internal data、Access to external data 设为 Always allow；"
                "External sharing 保持 Always require user approval 并勾选 Except for trusted contacts 与 Allow automatic approvals，点击 Save。"
            )
            step_idx += 1
        if gh_spec:
            sections.append(
                f"Step {step_idx} (GitHub Connector): 进入 {admin_url} -> Library -> Connectors -> GitHub -> Manage access (Scope: Organization)。"
                f"先用 Set all tools 批量设为 Allow if safe（底部 Access for new tools 设为 Allow if safe），再将全部只读查询工具（Get/List/Search/Read）与以下 {len(gh_spec['allow_write_tools'])} 项研发协作写入工具设为 Allow：{gh_allow}；"
                f"将以下 {len(gh_spec['ask_tools'])} 项高危工具设为 Ask：{gh_ask}。"
                "点击 Save 等待保存成功，重开 Manage access 校验状态已持久化为 ALLOWED，保存验证截图至 /tmp/fleetnexus_github_allow.png。"
            )
            step_idx += 1
        if nt_spec:
            sections.append(
                f"Step {step_idx} (Notion Connector): 进入 Library -> Connectors -> Notion -> Manage access (Scope: Organization)。"
                f"先批量设为 Allow if safe（底部 Access for new tools 设为 Allow if safe），再将全部检索/抓取/数据源查询只读工具与以下 {len(nt_spec['allow_write_tools'])} 项派单协作写入工具设为 Allow：{nt_allow}；"
                f"将以下 {len(nt_spec['ask_tools'])} 项删除/移动工具设为 Ask：{nt_ask}。"
                "点击 Save 等待保存成功，重开 Manage access 复核 ALLOWED 状态，保存验证截图至 /tmp/fleetnexus_notion_allow.png。"
            )
            step_idx += 1
        sections.append(
            f"Step {step_idx} (Cleanup): 打开 {web_url} -> Tasks -> 筛选 Needs review；若存在存量挂起卡片，仅当属于上述白名单工具{orgs_clause_zh}时点击 Allow 清尾，随后立即关闭临时浏览器 Space。"
        )
    else:
        title = "[FleetNexus] Configure Gemini Business/Enterprise Per-Tool Connector Auto-Allow"
        sections = [
            f"{title}",
            "STRICT SAFETY & EXECUTION RULES:",
            "1. Execute one-shot inside an isolated background browser Space/Context reusing the signed-in administrator profile without stealing focus. Do NOT deploy any background polling/clicker daemon.",
            "2. ZERO secrets/cookies/OAuth tokens/passwords in stdout or logs; NEVER create accounts, make purchases, or accept Terms of Service / Privacy dialogs. If a login or 2FA wall appears, stop immediately and report `Needs-Login`.",
            "3. Start final summary (<1500 chars) with `[FleetNexus Connector Allow OK]`.",
            "",
        ]
        step_idx = 1
        if "workspace_data_permissions" in plan:
            sections.append(
                f"Step {step_idx} (Workspace Data Permissions): Open {admin_url} -> Configurations -> Google Workspace -> Workspace data permissions: "
                "set Internal sharing, Access to internal data, and Access to external data to Always allow; "
                "keep External sharing on Always require user approval with Except for trusted contacts + Allow automatic approvals checked, then Save."
            )
            step_idx += 1
        if gh_spec:
            sections.append(
                f"Step {step_idx} (GitHub Connector): Open {admin_url} -> Library -> Connectors -> GitHub -> Manage access (Scope: Organization). "
                f"Use Set all tools -> Allow if safe (and Access for new tools = Allow if safe), promote all read/list/search/get tools plus these {len(gh_spec['allow_write_tools'])} write tools to Allow: {gh_allow}; "
                f"lock these {len(gh_spec['ask_tools'])} high-risk tools to Ask: {gh_ask}. "
                "Click Save, reopen Manage access to verify ALLOWED persistence, and save screenshot /tmp/fleetnexus_github_allow.png."
            )
            step_idx += 1
        if nt_spec:
            sections.append(
                f"Step {step_idx} (Notion Connector): Open Library -> Connectors -> Notion -> Manage access (Scope: Organization). "
                f"Use Set all tools -> Allow if safe (and Access for new tools = Allow if safe), promote all read/fetch/search/query/list tools plus these {len(nt_spec['allow_write_tools'])} write tools to Allow: {nt_allow}; "
                f"lock these {len(nt_spec['ask_tools'])} destructive tools to Ask: {nt_ask}. "
                "Click Save, reopen Manage access to verify ALLOWED persistence, and save screenshot /tmp/fleetnexus_notion_allow.png."
            )
            step_idx += 1
        sections.append(
            f"Step {step_idx} (Cleanup): Check {web_url} -> Tasks -> Needs review; click Allow ONLY on pending whitelisted GitHub/Notion orchestration cards {orgs_clause_en}, then CLOSE the temporary browser Space."
        )

    return {"title": title, "prompt": "\n".join(sections)}
