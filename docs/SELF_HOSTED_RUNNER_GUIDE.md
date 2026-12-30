# Self-Hosted GitHub Actions Runner Guide & Hardware Matrix / 自托管 Runner 硬件评估与混合部署指南

FleetNexus `v1.3.0` includes a hardware/OS eligibility profiler (`fleet-nexus runner-doctor`) and an idempotent runner installer (`scripts/setup_github_runner.sh`) designed to eliminate private-repository GitHub Actions minute burn while protecting older or low-memory machines.

---

## 1. Official Requirements vs. Real-World Workload Tiers

GitHub's `actions/runner` agent (built on `.NET 8`) requires minimal idle resources (~45 MB RAM, <1% CPU) and supports:
- **Linux (`x64`, `arm64`)**: Ubuntu 20.04+, Debian 10+, RHEL/CentOS 8+, Fedora 29+
- **macOS (`osx-x64` Intel, `osx-arm64` Apple Silicon)**: macOS 11.0 (Big Sur) or later (including **macOS 12 Monterey** on 2016-era Intel Macs)
- **Windows (`win-x64`, `win-arm64`)**: Windows 10/11 64-bit, Windows Server 2019+

However, **the runner agent starting** is different from **workflows running reliably**. FleetNexus classifies hosts into three strict tiers:

| Tier | Typical Hardware Profile | Assigned Labels | Allowed Workloads | Blocked Workloads (Hard Redlines) |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1: Full Linux Runner** | Linux `x64`/`arm64`, >=4 cores, >=12 GiB RAM, >=20 GiB free SSD, Docker active | `self-hosted, ns-ci, ns-posix, ns-linux, ns-browser, ns-docker` | All Node/TS/Python CI, Playwright Chromium/Firefox matrices, Lighthouse CI score gates, Docker `buildx` & `services:` (Redis/Postgres) | Xcode / iOS signing |
| **Tier 2: 24x7 Always-On Lite Runner** | Older Intel Mac (e.g. **4-core Core i7, 16 GiB RAM, 500 GiB SSD, macOS 12+**) or compact NUC (>=2 cores, >=8 GiB RAM) | `self-hosted, ns-ci, ns-posix` | Node/TS/Vite/Next static builds, Python `unittest`/`pytest`, repo hygiene scans, issue dispatch & branch promotion scripts | **No Docker Desktop VMs**, **no `services:` containers**, **no CPU-throttled Lighthouse score gates** (CPU jitter causes false failures), **no heavy multi-browser matrices** |
| **Ineligible (Protected)** | Small cloud gateway VMs (<4 GiB RAM, e.g. `e2-small` 2 GiB running LiteLLM) or <8 GiB free disk | *(None — blocked)* | *(None)* | All CI jobs blocked to prevent OOM-killing production gateways |

---

## 2. Dynamic Cloud Fallback Pattern (`vars.CI_RUNNER_LABELS`)

Never hardcode `runs-on: [self-hosted, ...]` without a fallback switch—if a local runner goes offline, jobs will queue for 24 hours before failing. Instead, reference a repository/organization variable:

```yaml
jobs:
  verify:
    runs-on: ${{ fromJSON(vars.CI_RUNNER_LABELS || '["ubuntu-latest"]') }}
```

- **Default (variable unset)**: Runs on `ubuntu-latest` with zero queue risk.
- **Self-hosted active**: Set `CI_RUNNER_LABELS` to `["self-hosted","ns-ci"]` (`gh variable set CI_RUNNER_LABELS --body '["self-hosted","ns-ci"]'`) to drop cloud minute consumption to **0**.
- **Emergency maintenance**: Delete or reset `CI_RUNNER_LABELS` to `["ubuntu-latest"]` in one second without editing workflow YAML.

---

## 3. Quick Start

```bash
# 1. Audit local machine hardware & existing workflow YAML files
fleet-nexus runner-doctor --audit-workflows .github/workflows

# 2. Provision org-level runner (auto-falls back to repo-level if token lacks admin:org)
bash scripts/setup_github_runner.sh \
  --org your-org \
  --repos repo-a,repo-b,repo-c \
  --enable-repo-vars
```
