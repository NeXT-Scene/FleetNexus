#!/usr/bin/env python3
"""
FleetNexus Self-Hosted GitHub Actions Runner Profiler & Workflow Auditor
========================================================================
Evaluates heterogeneous machines (including older 24x7 Intel Macs, Linux
workstations, and low-RAM cloud VMs) against official GitHub Actions
`actions/runner` (.NET 8) OS/CPU/RAM/disk requirements, assigns safe runner
labels & concurrency/cleanup guardrails, and audits `.github/workflows/*.yml`
files for common minute-burn anti-patterns.
"""

from __future__ import annotations

import os
import pathlib
import platform
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple


MIN_MACOS_MAJOR = 11  # GitHub Actions runner (.NET 8 osx-x64 / osx-arm64) minimum: macOS 11.0 Big Sur+
MIN_UBUNTU_VERSION = (20, 4)  # Ubuntu 20.04 LTS+
MIN_DEBIAN_MAJOR = 10  # Debian 10+
MIN_RAM_GIB_ABSOLUTE = 4.0  # Below 4 GiB risks OOM-killing co-located daemons (e.g. 2 GB LiteLLM VMs)
MIN_DISK_GIB_ABSOLUTE = 8.0


def _run_text(cmd: List[str], timeout: float = 4.0) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def probe_local_runner_hardware() -> Dict[str, Any]:
    """Collect read-only local OS, CPU, RAM, disk, and toolchain capabilities."""
    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else ("x64" if machine in {"x86_64", "amd64"} else machine)
    cpu_cores = os.cpu_count() or 1
    cpu_model = platform.processor() or "unknown"
    os_version = platform.release()
    os_distro = sys_name

    ram_bytes = 0
    if sys_name == "darwin":
        os_distro = "macos"
        ver = _run_text(["sw_vers", "-productVersion"])
        if ver:
            os_version = ver
        brand = _run_text(["sysctl", "-n", "machdep.cpu.brand_string"])
        if brand:
            cpu_model = brand
        mem_str = _run_text(["sysctl", "-n", "hw.memsize"])
        if mem_str.isdigit():
            ram_bytes = int(mem_str)
    elif sys_name == "linux":
        try:
            os_rel = pathlib.Path("/etc/os-release").read_text(encoding="utf-8", errors="ignore")
            m_id = re.search(r"^ID=([^\s\"']+)", os_rel, re.M)
            m_ver = re.search(r'^VERSION_ID="?([^"\n]+)"?', os_rel, re.M)
            if m_id:
                os_distro = m_id.group(1).lower()
            if m_ver:
                os_version = m_ver.group(1).strip()
        except Exception:
            pass
        try:
            meminfo = pathlib.Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore")
            m_mem = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.M)
            if m_mem:
                ram_bytes = int(m_mem.group(1)) * 1024
        except Exception:
            pass
        try:
            cpuinfo = pathlib.Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore")
            m_model = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.M)
            if m_model:
                cpu_model = m_model.group(1).strip()
        except Exception:
            pass

    ram_gib = round(ram_bytes / (1024 ** 3), 2) if ram_bytes > 0 else 0.0
    try:
        du = shutil.disk_usage(pathlib.Path.home())
        free_disk_gib = round(du.free / (1024 ** 3), 2)
        total_disk_gib = round(du.total / (1024 ** 3), 2)
    except Exception:
        free_disk_gib = 0.0
        total_disk_gib = 0.0

    docker_ok = False
    if shutil.which("docker"):
        docker_ok = bool(_run_text(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=3.0))

    return {
        "os": os_distro,
        "os_family": sys_name,
        "os_version": os_version,
        "arch": arch,
        "cpu_model": cpu_model,
        "cpu_cores": cpu_cores,
        "ram_gib": ram_gib,
        "free_disk_gib": free_disk_gib,
        "total_disk_gib": total_disk_gib,
        "docker_daemon_ready": docker_ok,
        "installed_tools": {
            t: bool(shutil.which(t))
            for t in ("git", "gh", "node", "npm", "pnpm", "python3", "docker")
        },
    }


def _parse_major_minor(version_str: str) -> Tuple[int, int]:
    nums = [int(x) for x in re.findall(r"\d+", str(version_str or ""))[:2]]
    if len(nums) == 0:
        return (0, 0)
    if len(nums) == 1:
        return (nums[0], 0)
    return (nums[0], nums[1])


def evaluate_runner_eligibility(spec: Dict[str, Any]) -> Dict[str, Any]:
    """
    Classify a host's GitHub Actions self-hosted runner suitability & guardrails.

    Tiers:
      - `tier1_full_linux`: Linux x64/arm64 with >=4 cores, >=12 GiB RAM, >=20 GiB free disk.
        Supports Docker actions, `services:` containers, Playwright E2E, and Lighthouse CI.
      - `tier2_always_on_lite`: Older 24x7 Intel/ARM macOS (>=11.0) or modest Linux box
        with >=2 cores, >=8 GiB RAM, >=15 GiB free disk (e.g. 2016 MacBook Pro i7 16 GB).
        Ideal 24x7 zero-cost runner for Node/TS builds, Python unit tests, static hygiene,
        and issue/PR automation; blocks Docker container actions & CPU-jitter-sensitive Lighthouse.
      - `ineligible`: Insufficient RAM (<4 GiB), low disk (<8 GiB), or unsupported OS/arch.
    """
    os_family = str(spec.get("os_family", "")).lower()
    os_distro = str(spec.get("os", os_family)).lower()
    os_version = str(spec.get("os_version", ""))
    arch = str(spec.get("arch", "")).lower()
    cores = int(spec.get("cpu_cores", 0) or 0)
    ram_gib = float(spec.get("ram_gib", 0.0) or 0.0)
    free_disk_gib = float(spec.get("free_disk_gib", 0.0) or 0.0)
    docker_ready = bool(spec.get("docker_daemon_ready", False))
    cpu_model = str(spec.get("cpu_model", ""))

    blockers: List[str] = []
    warnings: List[str] = []
    major, minor = _parse_major_minor(os_version)

    if arch not in {"x64", "arm64"}:
        blockers.append(f"Unsupported CPU architecture '{arch}' (actions/runner requires x64 or arm64).")

    if os_family == "darwin" or os_distro == "macos":
        if major > 0 and major < MIN_MACOS_MAJOR:
            blockers.append(
                f"macOS {os_version} is older than minimum supported macOS {MIN_MACOS_MAJOR}.0 (Big Sur) for .NET 8 actions/runner."
            )
    elif os_family == "linux":
        if os_distro == "ubuntu" and major > 0 and (major, minor) < MIN_UBUNTU_VERSION:
            blockers.append(f"Ubuntu {os_version} is older than minimum supported Ubuntu 20.04 LTS.")
        elif os_distro == "debian" and major > 0 and major < MIN_DEBIAN_MAJOR:
            blockers.append(f"Debian {os_version} is older than minimum supported Debian 10.")

    if ram_gib < MIN_RAM_GIB_ABSOLUTE:
        blockers.append(
            f"RAM ({ram_gib} GiB) is below the {MIN_RAM_GIB_ABSOLUTE} GiB safety floor; installing a runner risks OOM-killing resident services."
        )
    if free_disk_gib < MIN_DISK_GIB_ABSOLUTE:
        blockers.append(
            f"Free disk ({free_disk_gib} GiB) is below the {MIN_DISK_GIB_ABSOLUTE} GiB minimum for `_work` checkouts and toolcaches."
        )

    if blockers:
        return {
            "eligible": False,
            "tier": "ineligible",
            "runner_package_platform": None,
            "recommended_labels": [],
            "max_parallel_jobs": 0,
            "allowed_workloads": [],
            "blocked_workloads": ["all"],
            "blockers": blockers,
            "warnings": warnings,
            "operational_guardrails": [
                "Keep this node runner-free; route CI jobs to a >=8 GiB RAM workstation or cloud worker."
            ],
        }

    pkg_os = "osx" if (os_family == "darwin" or os_distro == "macos") else ("win" if os_family == "windows" else "linux")
    runner_pkg = f"{pkg_os}-{arch}"

    is_older_intel_mac = (pkg_os == "osx" and arch == "x64")
    if (
        pkg_os == "linux"
        and cores >= 4
        and ram_gib >= 12.0
        and free_disk_gib >= 20.0
    ):
        labels = ["self-hosted", "ns-ci", "ns-posix", "ns-linux", "ns-browser"]
        if docker_ready:
            labels.append("ns-docker")
        else:
            warnings.append("Docker daemon is not active; enable Docker before routing container/service jobs.")
        return {
            "eligible": True,
            "tier": "tier1_full_linux",
            "runner_package_platform": runner_pkg,
            "recommended_labels": labels,
            "max_parallel_jobs": 2 if cores >= 8 and ram_gib >= 24.0 else 1,
            "allowed_workloads": [
                "node-ts-build",
                "python-unittest-pytest",
                "playwright-e2e-chromium",
                "lighthouse-ci",
                "docker-buildx-and-services" if docker_ready else "native-linux-ci",
            ],
            "blocked_workloads": [] if docker_ready else ["docker-container-actions", "service-containers"],
            "blockers": [],
            "warnings": warnings,
            "operational_guardrails": [
                "Pre-install Node 22/24, pnpm, Python 3.12, and Playwright Chromium to eliminate cold downloads.",
                "Prune `_work` build caches older than 14 days via post-job cleanup hook.",
            ],
        }

    # Tier-2 Always-On Lite Runner (e.g., 2016 Intel Core i7 MacBook Pro 16 GB RAM, or modest 8 GB Linux/Mac mini)
    if is_older_intel_mac:
        warnings.append(
            f"Intel macOS ({cpu_model or 'x64'}) has no native Linux kernel: never run Docker Desktop VM or CPU-throttled Lighthouse score gates here."
        )
    elif pkg_os == "osx":
        warnings.append("macOS self-hosted runners do not support GitHub Docker container actions or `services:` blocks.")

    guardrails = [
        "Enforce single-job concurrency (`max_parallel_jobs = 1`) via global lockfile `/tmp/fleetnexus-runner.lock` and `nice -n 10` CPU priority.",
        "Configure automatic post-job `_work` cleanup when free disk drops below 20 GiB.",
        "Pre-install Node 22/24, pnpm, and Python 3.12 locally so `setup-node`/`setup-python` hit local cache or system PATH.",
    ]
    if pkg_os == "osx":
        guardrails.append(
            "Prevent AC-power sleep (`sudo pmset -c sleep 0 disksleep 0 disablesleep 1`) and run `svc.sh` under user LaunchAgents with `/usr/local/bin:/opt/homebrew/bin` in PATH."
        )

    return {
        "eligible": True,
        "tier": "tier2_always_on_lite",
        "runner_package_platform": runner_pkg,
        "recommended_labels": ["self-hosted", "ns-ci", "ns-posix"],
        "max_parallel_jobs": 1,
        "allowed_workloads": [
            "node-ts-build",
            "vite-nextjs-static-build",
            "python-unittest-pytest",
            "miniprogram-static-verify",
            "issue-dispatch-and-promotion-scripts",
            "lightweight-single-tab-chrome-smoke",
        ],
        "blocked_workloads": [
            "docker-container-actions",
            "service-containers-redis-postgres",
            "lighthouse-cpu-throttled-score-gates",
            "multi-browser-playwright-matrices",
            "unreal-unity-blender-heavy-builds",
        ],
        "blockers": [],
        "warnings": warnings,
        "operational_guardrails": guardrails,
    }


def audit_workflow_yaml(yaml_text: str, workflow_name: str = "workflow.yml") -> Dict[str, Any]:
    """Scan a GitHub Actions workflow YAML for minute-burn anti-patterns."""
    findings: List[Dict[str, str]] = []

    if re.search(r"runs-on:\s*windows-", yaml_text):
        findings.append({
            "code": "OS_MULTIPLIER_2X_WINDOWS",
            "severity": "high",
            "detail": "Uses `windows-*` (2x billing multiplier). Switch cross-platform Python/Node jobs to Linux or `vars.CI_RUNNER_LABELS`.",
        })
    if re.search(r"runs-on:\s*macos-", yaml_text):
        findings.append({
            "code": "OS_MULTIPLIER_10X_MACOS",
            "severity": "critical",
            "detail": "Uses `macos-*` (10x billing multiplier). Reserve hosted macOS strictly for Xcode/iOS signing or move to a local Mac runner.",
        })
    if "concurrency:" not in yaml_text and ("pull_request" in yaml_text or "push:" in yaml_text):
        findings.append({
            "code": "MISSING_CONCURRENCY_CANCEL",
            "severity": "medium",
            "detail": "Missing top-level `concurrency` with `cancel-in-progress: true` for superseded PR/branch commits.",
        })
    if re.search(r"^\s*push:\s*$", yaml_text, re.M) and "pull_request" in yaml_text:
        findings.append({
            "code": "DUPLICATE_PUSH_AND_PR_TRIGGER",
            "severity": "high",
            "detail": "Unscoped `push` alongside `pull_request` runs every PR branch commit twice. Scope `push` to default/integration branches.",
        })
    runs_on_matches = re.findall(r"^\s*runs-on:\s*(.+)$", yaml_text, re.M)
    if len(runs_on_matches) >= 4:
        findings.append({
            "code": "FRAGMENTED_MICRO_JOBS",
            "severity": "medium",
            "detail": f"Defines {len(runs_on_matches)} separate jobs; GitHub rounds each job up to whole minutes (`ceil(s/60)`). Consolidate fast checks.",
        })
    if runs_on_matches and "CI_RUNNER_LABELS" not in yaml_text and "self-hosted" not in yaml_text:
        findings.append({
            "code": "HARDCODED_HOSTED_RUNNER",
            "severity": "low",
            "detail": "Hardcodes GitHub-hosted runners; use `${{ fromJSON(vars.CI_RUNNER_LABELS || '[\"ubuntu-latest\"]') }}` for zero-downtime self-hosted toggle.",
        })

    return {
        "workflow": workflow_name,
        "job_count_estimate": len(runs_on_matches),
        "finding_count": len(findings),
        "findings": findings,
    }
