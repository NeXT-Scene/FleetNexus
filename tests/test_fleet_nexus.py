#!/usr/bin/env python3
"""
FleetNexus (星枢) — Comprehensive Unit, MCP Protocol, Quota Cascade & Hygiene Test Suite
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

from fleet_nexus.dispatcher import (  # noqa: E402
    DualLedgerClient,
    EngineRunner,
    FleetPolicyEngine,
    build_receipt_meta,
    default_config_path,
    is_quota_exhausted,
    load_topology,
)
from fleet_nexus.mcp_server import FleetNexusMCPServer  # noqa: E402


class FleetNexusTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg_path = REPO_ROOT / "config" / "fleet_topology.example.yaml"
        self.topology = load_topology(self.cfg_path)
        self.policy = FleetPolicyEngine(self.topology)

    def test_01_keyword_hardware_routing(self) -> None:
        r_ros = self.policy.recommend_route("Refactor ROS2 lidar pointcloud node with CUDA")
        self.assertEqual(r_ros["recommended_host"], "host:linux-gpu")
        self.assertEqual(r_ros["primary_engine"], "antigravity")
        self.assertEqual(r_ros["model_tier"], "gemini-pro-orchestrator")

        r_3d = self.policy.recommend_route("Fix Unreal Engine 5 HLSL shader & Blender export")
        self.assertEqual(r_3d["recommended_host"], "host:win-3d")

        r_ios = self.policy.recommend_route("Build Unity Xcode iOS target")
        self.assertEqual(r_ios["recommended_host"], "host:mac-studio")

        r_rpa = self.policy.recommend_route("Generate daily-brief and invoice summary via workbuddy")
        self.assertEqual(r_rpa["recommended_host"], "host:mac-lite")
        self.assertEqual(r_rpa["primary_engine"], "hermes")

    def test_02_dual_boot_physical_mutex(self) -> None:
        now = 1_700_000_000.0
        # Peer OS (host:linux-gpu) sent heartbeat 5 minutes ago -> Windows dual-boot partition must hold
        disp, chain = self.policy.validate_and_select_engines(
            "host:win-workstation-dormant",
            "auto",
            [],
            peer_heartbeats={"host:linux-gpu": now - 300},
            now_ts=now,
        )
        self.assertEqual(disp, "hold_mutex")
        self.assertEqual(chain, [])

        # Peer OS heartbeat older than 30 mins (2000s) -> allowed to proceed
        disp2, chain2 = self.policy.validate_and_select_engines(
            "host:win-workstation-dormant",
            "auto",
            [],
            peer_heartbeats={"host:linux-gpu": now - 2000},
            now_ts=now,
        )
        self.assertEqual(disp2, "proceed")
        self.assertEqual(chain2[0], "antigravity")

    def test_03_lightweight_node_guardrails(self) -> None:
        # Blocked workload rejected on host:mac-lite
        disp, _ = self.policy.validate_and_select_engines("host:mac-lite", "auto", ["unreal-engine"])
        self.assertEqual(disp, "reject_capability")

        # Heavy engine not installed on host:mac-lite rejected
        disp2, _ = self.policy.validate_and_select_engines("host:mac-lite", "antigravity", [])
        self.assertEqual(disp2, "reject_capability")

    def test_04_codex_model_selection_and_non_repo_flag(self) -> None:
        task_primary = {"title": "3D mesh pipeline", "prompt": "Build mesh decimation", "engine": "codex"}
        self.assertEqual(EngineRunner.select_codex_model(task_primary, as_cross_review=False, agy_primary=False), "gpt-6.3-astra")
        self.assertEqual(EngineRunner.select_codex_model(task_primary, as_cross_review=True, agy_primary=True), "gpt-6.2-sol")

        with tempfile.TemporaryDirectory() as tmp:
            runner = EngineRunner(pathlib.Path(tmp), "host:linux-gpu", self.topology["hosts"]["host:linux-gpu"])
            with mock.patch("shutil.which", return_value="/usr/local/bin/codex"), mock.patch("subprocess.run") as m_run:
                m_run.return_value = mock.Mock(returncode=0, stdout='{"ok":true}', stderr="")
                rc, out = runner.run_engine("codex", task_primary, cwd=None)
                self.assertEqual(rc, 0)
                called_cmd = m_run.call_args[0][0]
                self.assertIn("--skip-git-repo-check", called_cmd)
                self.assertIn("gpt-6.3-astra", called_cmd)
                self.assertIn("[codex model=gpt-6.3-astra]", out)

    def test_05_antigravity_orchestrator_to_helium_quota_cascade(self) -> None:
        task = {"title": "API service", "prompt": "Implement endpoint", "engine": "antigravity"}
        with tempfile.TemporaryDirectory() as tmp:
            runner = EngineRunner(pathlib.Path(tmp), "host:linux-gpu", self.topology["hosts"]["host:linux-gpu"])
            side_effects = [
                mock.Mock(returncode=1, stdout="", stderr="Error 429 Too Many Requests: quota exceeded for claude-opus"),
                mock.Mock(returncode=0, stdout='{"status":"completed_via_helium"}', stderr=""),
            ]
            with mock.patch("shutil.which", return_value="/usr/local/bin/agy"), \
                 mock.patch.object(EngineRunner, "_read_powertools_exhausted_pools", return_value=[]), \
                 mock.patch("subprocess.run", side_effect=side_effects) as m_run:
                rc, out = runner.run_engine("antigravity", task, cwd=None)
                self.assertEqual(rc, 0)
                self.assertEqual(m_run.call_count, 2)
                self.assertIn("gemini-pro-orchestrator", m_run.call_args_list[0][0][0])
                self.assertIn("gemini-helium-high", m_run.call_args_list[1][0][0])
                self.assertIn("[agy model=gemini-helium-high]", out)

    def test_06_workbuddy_hy41_flash_staging(self) -> None:
        task = {"title": "Invoice Check", "prompt": "Verify Q4 receipts", "dedup_key": "notion://test-123"}
        with tempfile.TemporaryDirectory() as tmp:
            runner = EngineRunner(pathlib.Path(tmp), "host:mac-lite", self.topology["hosts"]["host:mac-lite"])
            rc, out = runner.run_engine("workbuddy", task, cwd=None)
            self.assertEqual(rc, 0)
            self.assertIn("hy4.1-flash", out)

    def test_07_client_heartbeat_coalescing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"CF_SYNC_BASE_URL": "https://sync.example.workers.dev", "CF_SYNC_TOKEN": "tok-test"}
        ):
            ledger = DualLedgerClient("host:linux-gpu", self.topology, dry_run=False, workspace_root=pathlib.Path(tmp))
            self.assertEqual(ledger.heartbeat_interval_sec, 900)  # mutex host = 15m
            with mock.patch("fleet_nexus.dispatcher.HttpHelper.json_request", return_value={"heartbeats": {"host:linux-gpu": 1000.0}}) as m_http:
                hb1 = ledger.send_heartbeat(now_ts=1000.0)
                hb2 = ledger.send_heartbeat(now_ts=1200.0)  # +200s < 900s -> cached, zero network call!
                self.assertEqual(m_http.call_count, 1)
                self.assertEqual(hb1, hb2)

    def test_08_mcp_server_jsonrpc_protocol(self) -> None:
        srv = FleetNexusMCPServer(self.cfg_path)
        init_resp = srv.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "fleet-nexus-mcp")

        tools_resp = srv.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertIn("fleet_list_nodes", tool_names)
        self.assertIn("fleet_recommend_route", tool_names)
        self.assertIn("fleet_dispatch_task", tool_names)

        call_resp = srv.handle_rpc({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "fleet_recommend_route", "arguments": {"task_description": "CUDA ROS2 SLAM pipeline"}},
        })
        self.assertFalse(call_resp["result"]["isError"])
        body = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertEqual(body["recommended_host"], "host:linux-gpu")

    def test_09_receipt_meta_and_quota_regex(self) -> None:
        self.assertTrue(is_quota_exhausted("HTTP 429 Too Many Requests"))
        self.assertTrue(is_quota_exhausted("当前账号配额已用完，请稍后重试"))
        meta = build_receipt_meta(
            {"notion_page_id": "demo-page", "pipeline_id": "pipe-01", "pipeline_hop": 2},
            "host:mac-studio",
            "antigravity",
            "PASS",
            "ADVANCE",
        )
        self.assertIn("pipeline: pipe-01 (hop 2)", meta)
        self.assertIn("outcome: PASS", meta)

    def test_10_strict_zero_secret_and_zero_pii_hygiene(self) -> None:
        forbidden_patterns = [
            r"ntn_[A-Za-z0-9]{20,}",
            r"secret_[A-Za-z0-9]{20,}",
            r"ghp_[A-Za-z0-9]{20,}",
            r"github_pat_[A-Za-z0-9_]{20,}",
            r"43f100d7",
            r"3e7100d7",
            r"e34adaa8",
            r"100\.74\.150\.",
            r"100\.117\.34\.",
            r"100\.108\.80\.",
            r"100\.70\.10\.",
            r"zf2163@",
            r"muso@nextscene\.us",
            r"musofan",
            r"441100d7",
        ]
        for path in REPO_ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
                continue
            if path.name == "test_fleet_nexus.py" or path.suffix in {".png", ".jpg", ".pyc", ".zip"}:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            for pat in forbidden_patterns:
                self.assertIsNone(
                    re.search(pat, content),
                    f"Forbidden secret/PII pattern '{pat}' found in {path.relative_to(REPO_ROOT)}",
                )

    def test_11_gemini_connector_policy_classification(self) -> None:
        from fleet_nexus import gemini_governance

        # Routine write tools that previously prompted under AUTO_GUARDIAN -> Allow
        gh_issue = gemini_governance.audit_tool_classification("github", "issue_write")
        self.assertEqual(gh_issue["recommended_access"], "Allow")
        self.assertEqual(gh_issue["backend_state"], "ALLOWED")

        nt_create = gemini_governance.audit_tool_classification("notion", "notion-create-pages")
        self.assertEqual(nt_create["recommended_access"], "Allow")

        # Read-only prefix tools -> Allow
        gh_read = gemini_governance.audit_tool_classification("github", "list_pull_requests")
        self.assertEqual(gh_read["recommended_access"], "Allow")
        nt_query = gemini_governance.audit_tool_classification("notion", "notion-query-data-sources")
        self.assertEqual(nt_query["recommended_access"], "Allow")

        # Destructive tools -> Ask
        gh_del = gemini_governance.audit_tool_classification("github", "delete_file")
        self.assertEqual(gh_del["recommended_access"], "Ask")
        nt_del = gemini_governance.audit_tool_classification("notion", "notion-delete-databases")
        self.assertEqual(nt_del["recommended_access"], "Ask")

        # Merge PR defaults to Allow if safe unless allow_merge_pr=True
        gh_merge_default = gemini_governance.audit_tool_classification("github", "merge_pull_request", allow_merge_pr=False)
        self.assertEqual(gh_merge_default["recommended_access"], "Allow if safe")
        gh_merge_optin = gemini_governance.audit_tool_classification("github", "merge_pull_request", allow_merge_pr=True)
        self.assertEqual(gh_merge_optin["recommended_access"], "Allow")

        # JSON fallback works identically without YAML
        json_policy = REPO_ROOT / "config" / "gemini_connector_policies.json"
        plan_json = gemini_governance.build_connector_plan("all", policy_path=json_policy)
        self.assertEqual(len(plan_json["connectors"]["github"]["allow_write_tools"]), 16)
        self.assertEqual(len(plan_json["connectors"]["notion"]["allow_write_tools"]), 6)

    def test_12_gemini_checklist_and_agent_prompt_safety(self) -> None:
        from fleet_nexus import gemini_governance

        chk_zh = gemini_governance.render_admin_checklist("all", lang="zh")
        self.assertIn("Issue Write", chk_zh)
        self.assertIn("Create Pages", chk_zh)
        self.assertIn("Delete Databases", chk_zh)

        spec = gemini_governance.build_admin_browser_agent_prompt(
            admin_url="https://gemini.admin.google.com/u/0/",
            connector="all",
            lang="en",
            clear_pending_orgs=["acme-org"],
        )
        self.assertIn("[FleetNexus Connector Allow OK]", spec["prompt"])
        self.assertIn("Do NOT deploy any background polling/clicker daemon", spec["prompt"])
        self.assertIn("Needs-Login", spec["prompt"])
        self.assertIn("acme-org", spec["prompt"])

    def test_13_mcp_and_cli_gemini_allow_integration(self) -> None:
        import io
        from contextlib import redirect_stdout
        from fleet_nexus import cli

        srv = FleetNexusMCPServer(self.cfg_path)
        tools_resp = srv.handle_rpc({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
        tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertIn("fleet_gemini_connector_policy", tool_names)

        call_resp = srv.handle_rpc({
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "fleet_gemini_connector_policy",
                "arguments": {"mode": "browser_agent_prompt", "connector": "github", "lang": "zh"},
            },
        })
        self.assertFalse(call_resp["result"]["isError"])
        body = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertIn("Issue Write", body["prompt"])

        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["gemini-allow", "check-tool", "--connector", "github", "--tool", "issue_write"])
        cli_out = json.loads(buf.getvalue())
        self.assertEqual(cli_out["recommended_access"], "Allow")

    def test_14_codex_mcp_transport_crash_auto_heal(self) -> None:
        from fleet_nexus.dispatcher import is_codex_mcp_transport_error

        mcp_err = (
            '2026-12-29T04:00:00Z ERROR rmcp::transport::worker: worker quit with fatal: '
            'Transport channel closed, when Client(HttpRequest("error sending request for url (http://127.0.0.1:9001/mcp)"))'
        )
        self.assertTrue(is_codex_mcp_transport_error(mcp_err))

        task = {"title": "Portal UI fix", "prompt": "Fix button color", "engine": "codex"}
        with tempfile.TemporaryDirectory() as tmp:
            runner = EngineRunner(pathlib.Path(tmp), "host:mac-studio", self.topology["hosts"]["host:mac-studio"])
            side_effects = [
                mock.Mock(returncode=1, stdout="", stderr=mcp_err),
                mock.Mock(returncode=0, stdout='{"ok":true,"healed":true}', stderr=""),
            ]
            with mock.patch("shutil.which", return_value="/usr/local/bin/codex"), \
                 mock.patch.dict(os.environ, {"FLEET_OPEN_DESKTOP_CLIENT": "0"}), \
                 mock.patch("subprocess.run", side_effect=side_effects) as m_run:
                rc, out = runner.run_engine("codex", task, cwd=None)
                self.assertEqual(rc, 0)
                self.assertEqual(m_run.call_count, 2)
                retry_cmd = m_run.call_args_list[1][0][0]
                self.assertIn("mcp_servers={}", retry_cmd)
                self.assertIn("auto-heal=mcp_servers_isolated", out)

    def test_15_full_chain_continuation_never_stops_dead_on_first_crash(self) -> None:
        from fleet_nexus.dispatcher import run_daemon_cycle

        sample_task = {
            "dedup_key": "notion://demo-task-chain-01",
            "source": "notion_db",
            "repo": "",
            "issue_number": None,
            "issue_url": None,
            "notion_page_id": "page-chain-01",
            "title": "[Gemini] Full-chain continuation test",
            "prompt": "Run verification",
            "engine": "antigravity",
            "cross_review": "none",
            "workloads": [],
            "hermes_profile": "default",
            "work_branch": "fleet/demo-01",
            "pipeline_id": "",
            "pipeline_hop": 1,
            "auto_advance": "Notify Only",
            "next_task_spec": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            # antigravity crashes with non-quota rc=1, codex missing (127), hermes succeeds (0)!
            def fake_run_engine(eng: str, task: dict, cwd: object, override_prompt: object = None):
                if eng == "antigravity":
                    return (1, "unexpected runtime panic in primary engine")
                if eng == "codex":
                    return (127, "codex CLI binary not found")
                if eng == "hermes":
                    return (0, "Task completed cleanly via fallback engine.\nsession_id: local-abc123")
                return (1, "unknown")

            statuses = []
            with mock.patch.object(DualLedgerClient, "send_heartbeat", return_value={}), \
                 mock.patch.object(DualLedgerClient, "poll_queued_tasks", return_value=[sample_task]), \
                 mock.patch.object(DualLedgerClient, "update_status", side_effect=lambda t, gl, ns, sm, pr_url=None: statuses.append((ns, sm))), \
                 mock.patch.object(DualLedgerClient, "emit_task_event", return_value=[]), \
                 mock.patch.object(EngineRunner, "run_engine", side_effect=fake_run_engine):
                run_daemon_cycle("host:linux-gpu", self.topology, [], ws, dry_run=False, max_self_heal_rounds=1)

            final_status, final_summary = statuses[-1]
            self.assertEqual(final_status, "Review Ready")
            self.assertIn("Completed via `hermes`", final_summary)
            self.assertIn("recovered after 2 prior failure(s)", final_summary)

    def test_16_auto_repair_pass_fixes_blocker_and_completes_task(self) -> None:
        from fleet_nexus.dispatcher import run_daemon_cycle

        sample_task = {
            "dedup_key": "notion://demo-task-heal-02",
            "source": "notion_db",
            "repo": "",
            "issue_number": None,
            "issue_url": None,
            "notion_page_id": "page-heal-02",
            "title": "[Gemini] Auto-repair pass test",
            "prompt": "Start preview server",
            "engine": "antigravity",
            "cross_review": "none",
            "workloads": [],
            "hermes_profile": "default",
            "work_branch": "fleet/demo-02",
            "pipeline_id": "",
            "pipeline_hop": 1,
            "auto_advance": "Notify Only",
            "next_task_spec": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            calls = []

            def fake_run_engine(eng: str, task: dict, cwd: object, override_prompt: object = None):
                calls.append((eng, override_prompt is not None))
                if override_prompt is not None:
                    self.assertIn("[FLEETNEXUS AUTO-REPAIR & CONTINUE PASS]", str(override_prompt))
                    self.assertIn("ModuleNotFoundError: No module named 'fastapi'", str(override_prompt))
                    return (0, "Installed virtualenv fastapi and started preview HTTP 200.")
                if eng == "antigravity":
                    return (1, "ModuleNotFoundError: No module named 'fastapi'")
                return (127, "not installed")

            statuses = []
            with mock.patch.object(DualLedgerClient, "send_heartbeat", return_value={}), \
                 mock.patch.object(DualLedgerClient, "poll_queued_tasks", return_value=[sample_task]), \
                 mock.patch.object(DualLedgerClient, "update_status", side_effect=lambda t, gl, ns, sm, pr_url=None: statuses.append((ns, sm))), \
                 mock.patch.object(DualLedgerClient, "emit_task_event", return_value=[]), \
                 mock.patch.object(EngineRunner, "run_engine", side_effect=fake_run_engine):
                run_daemon_cycle("host:linux-gpu", self.topology, [], ws, dry_run=False, max_self_heal_rounds=1)

            self.assertEqual(statuses[-1][0], "Review Ready")
            self.assertIn("[auto-repair-pass via=antigravity", statuses[-1][1])
            self.assertTrue(any(is_repair for _, is_repair in calls))

    def test_17_block_diagnostic_log_saved_scrubbed_and_returned(self) -> None:
        from fleet_nexus.dispatcher import run_daemon_cycle

        sample_task = {
            "dedup_key": "notion://demo-task-block-03",
            "source": "notion_db",
            "repo": "",
            "issue_number": None,
            "issue_url": None,
            "notion_page_id": "page-block-03",
            "title": "[Gemini] Unresolvable hardware block telemetry test",
            "prompt": "Access physical USB dongle",
            "engine": "antigravity",
            "cross_review": "none",
            "workloads": [],
            "hermes_profile": "default",
            "work_branch": "fleet/demo-03",
            "pipeline_id": "",
            "pipeline_hop": 1,
            "auto_advance": "Notify Only",
            "next_task_spec": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)

            def fake_fail(eng: str, task: dict, cwd: object, override_prompt: object = None):
                return (2, "USB hardware dongle missing; token sk-1234567890abcdefghij must be redacted")

            statuses = []
            appended_blocks = []
            with mock.patch.object(DualLedgerClient, "send_heartbeat", return_value={}), \
                 mock.patch.object(DualLedgerClient, "poll_queued_tasks", return_value=[sample_task]), \
                 mock.patch.object(DualLedgerClient, "update_status", side_effect=lambda t, gl, ns, sm, pr_url=None: statuses.append((ns, sm))), \
                 mock.patch.object(DualLedgerClient, "append_diagnostic_log_to_notion", side_effect=lambda t, lp, dt_txt, pushed_branch_url=None: appended_blocks.append((lp, dt_txt)) or True), \
                 mock.patch.object(DualLedgerClient, "emit_task_event", return_value=[]), \
                 mock.patch.object(EngineRunner, "run_engine", side_effect=fake_fail):
                run_daemon_cycle("host:linux-gpu", self.topology, [], ws, dry_run=False, max_self_heal_rounds=1)

            final_status, final_summary = statuses[-1]
            self.assertEqual(final_status, "Blocked")
            self.assertIn("[BLOCK_DIAGNOSTIC]", final_summary)
            self.assertIn("sk-[REDACTED]", final_summary)
            self.assertNotIn("sk-1234567890abcdefghij", final_summary)
            self.assertEqual(len(appended_blocks), 1)
            saved_log_path = appended_blocks[0][0]
            self.assertTrue(saved_log_path.is_file())
            self.assertIn("sk-[REDACTED]", saved_log_path.read_text(encoding="utf-8"))


class RunnerManagerTests(unittest.TestCase):
    def test_older_intel_mac_16gb_classified_as_tier2_lite_runner(self) -> None:
        from fleet_nexus import runner_manager

        mac16_spec = {
            "os": "macos",
            "os_family": "darwin",
            "os_version": "12.7.6",
            "arch": "x64",
            "cpu_model": "Intel(R) Core(TM) i7-6820HQ CPU @ 2.70GHz",
            "cpu_cores": 8,
            "ram_gib": 16.0,
            "free_disk_gib": 120.0,
            "docker_daemon_ready": False,
        }
        res = runner_manager.evaluate_runner_eligibility(mac16_spec)
        self.assertTrue(res["eligible"])
        self.assertEqual(res["tier"], "tier2_always_on_lite")
        self.assertEqual(res["runner_package_platform"], "osx-x64")
        self.assertEqual(res["max_parallel_jobs"], 1)
        self.assertIn("ns-ci", res["recommended_labels"])
        self.assertIn("docker-container-actions", res["blocked_workloads"])
        self.assertIn("lighthouse-cpu-throttled-score-gates", res["blocked_workloads"])

    def test_low_ram_2gb_vm_blocked_to_prevent_oom(self) -> None:
        from fleet_nexus import runner_manager

        tiny_vm = {
            "os": "ubuntu",
            "os_family": "linux",
            "os_version": "22.04",
            "arch": "x64",
            "cpu_cores": 2,
            "ram_gib": 2.0,
            "free_disk_gib": 15.0,
            "docker_daemon_ready": False,
        }
        res = runner_manager.evaluate_runner_eligibility(tiny_vm)
        self.assertFalse(res["eligible"])
        self.assertEqual(res["tier"], "ineligible")

    def test_linux_workstation_classified_as_tier1_full(self) -> None:
        from fleet_nexus import runner_manager

        linux_ws = {
            "os": "ubuntu",
            "os_family": "linux",
            "os_version": "24.04",
            "arch": "x64",
            "cpu_cores": 16,
            "ram_gib": 32.0,
            "free_disk_gib": 200.0,
            "docker_daemon_ready": True,
        }
        res = runner_manager.evaluate_runner_eligibility(linux_ws)
        self.assertTrue(res["eligible"])
        self.assertEqual(res["tier"], "tier1_full_linux")
        self.assertIn("ns-docker", res["recommended_labels"])
        self.assertIn("ns-browser", res["recommended_labels"])

    def test_workflow_yaml_auditor_catches_2x_windows_and_microjobs(self) -> None:
        from fleet_nexus import runner_manager

        sample_wf = """name: Bad CI
on:
  push:
  pull_request:
jobs:
  j1:
    runs-on: windows-latest
  j2:
    runs-on: ubuntu-latest
  j3:
    runs-on: ubuntu-latest
  j4:
    runs-on: ubuntu-latest
"""
        audit = runner_manager.audit_workflow_yaml(sample_wf, "ci.yml")
        codes = {f["code"] for f in audit["findings"]}
        self.assertIn("OS_MULTIPLIER_2X_WINDOWS", codes)
        self.assertIn("MISSING_CONCURRENCY_CANCEL", codes)
        self.assertIn("DUPLICATE_PUSH_AND_PR_TRIGGER", codes)
        self.assertIn("FRAGMENTED_MICRO_JOBS", codes)


if __name__ == "__main__":
    unittest.main()


