#!/usr/bin/env bash
# ==============================================================================
# FleetNexus — Idempotent GitHub Actions Self-Hosted Runner Provisioner (v1.3.3)
# Supports macOS (osx-x64 Intel / osx-arm64 Apple Silicon) & Linux (x64 / arm64)
#
# Key Features:
#   1. Hardware & RAM safety check via `fleet_nexus.runner_manager` (blocks <4 GiB VMs).
#   2. Automatic Org-level registration (`/orgs/<ORG>/actions/runners/registration-token`),
#      with seamless Repo-level fallback (`/repos/<ORG>/<REPO>/actions/runners/registration-token`)
#      when the local `gh` token has `repo`+`workflow` scopes without `admin:org`.
#   3. Safe 24x7 operation on older Intel Macs (e.g., 2016 MacBook Pro 16 GB):
#      - Single-job lock serialization across multi-repo listeners (`/tmp/fleetnexus-runner-slot.lock`)
#      - Post-job `_work` disk-space guard (<20 GiB free triggers automatic cache prune)
#      - Headless-SSH listener fallback (`nohup ./run.sh`) when macOS Aqua `launchctl`
#        or non-interactive `sudo -n` prevents `svc.sh` from starting immediately.
# ==============================================================================
set -euo pipefail

ORG=""
REPOS_CSV=""
RUNNER_PREFIX="$(hostname -s | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9-')"
BASE_DIR="${HOME}/actions-runners"
RUNNER_VERSION="${RUNNER_VERSION:-2.322.0}"
EXTRA_LABELS=""
SET_REPO_VARS="false"
DRY_RUN="false"

usage() {
  cat <<'USAGE'
Usage:
  bash scripts/setup_github_runner.sh \
    --org <github-org> \
    [--repos <repo1,repo2,...>] \
    [--name-prefix <prefix>] \
    [--labels <comma-labels>] \
    [--base-dir ~/actions-runners] \
    [--enable-repo-vars] \
    [--dry-run]
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --org) ORG="$2"; shift 2 ;;
    --repos) REPOS_CSV="$2"; shift 2 ;;
    --name-prefix) RUNNER_PREFIX="$2"; shift 2 ;;
    --labels) EXTRA_LABELS="$2"; shift 2 ;;
    --base-dir) BASE_DIR="$2"; shift 2 ;;
    --enable-repo-vars) SET_REPO_VARS="true"; shift ;;
    --dry-run) DRY_RUN="true"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown flag: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ -z "$ORG" ]]; then
  echo "ERROR: --org <github-org> is required." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "==> [1/5] Probing local hardware & OS eligibility..."
EVAL_JSON="$(PYTHONPATH="${REPO_ROOT}" python3 - <<'PY'
import json
from fleet_nexus.runner_manager import probe_local_runner_hardware, evaluate_runner_eligibility
spec = probe_local_runner_hardware()
ev = evaluate_runner_eligibility(spec)
print(json.dumps({"spec": spec, "eval": ev}, ensure_ascii=False))
PY
)"
echo "$EVAL_JSON" | python3 -m json.tool

ELIGIBLE="$(echo "$EVAL_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["eval"]["eligible"])')"
if [[ "$ELIGIBLE" != "True" ]]; then
  echo "ERROR: Host failed FleetNexus self-hosted runner safety check. Aborting." >&2
  exit 2
fi

PKG_PLATFORM="$(echo "$EVAL_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["eval"]["runner_package_platform"])')"
REC_LABELS="$(echo "$EVAL_JSON" | python3 -c 'import json,sys; print(",".join(json.load(sys.stdin)["eval"]["recommended_labels"]))')"
MAX_PARALLEL="$(echo "$EVAL_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["eval"].get("max_parallel_jobs", 1))')"
FINAL_LABELS="${EXTRA_LABELS:-$REC_LABELS}"

if [[ "$DRY_RUN" == "true" ]]; then
  echo "==> [DRY-RUN] Eligible (${PKG_PLATFORM}) with labels: ${FINAL_LABELS}"
  exit 0
fi

command -v gh >/dev/null 2>&1 || { echo "ERROR: gh CLI is required and must be authenticated." >&2; exit 1; }

mkdir -p "${BASE_DIR}/_cache" "${BASE_DIR}/_hooks"

# Pre-job hook: serialize concurrent multi-repo listeners on single-concurrency Tier-2 hosts (e.g. mac16)
START_HOOK_SCRIPT="${BASE_DIR}/_hooks/job-started-lock.sh"
cat > "${START_HOOK_SCRIPT}" <<'STARTHOOK'
#!/usr/bin/env bash
set -u
LOCK_DIR="/tmp/fleetnexus-runner-slot.lock"
WAITED=0
while ! mkdir "${LOCK_DIR}" 2>/dev/null; do
  if [[ -f "${LOCK_DIR}/pid" ]]; then
    HOLDER_PID="$(cat "${LOCK_DIR}/pid" 2>/dev/null || true)"
    if [[ -n "${HOLDER_PID}" ]] && ! kill -0 "${HOLDER_PID}" 2>/dev/null; then
      rm -rf "${LOCK_DIR}" 2>/dev/null || true
      continue
    fi
  fi
  (( WAITED >= 600 )) && break
  sleep 2
  WAITED=$((WAITED + 2))
done
echo "${PPID:-$$}" > "${LOCK_DIR}/pid" 2>/dev/null || true
exit 0
STARTHOOK
chmod +x "${START_HOOK_SCRIPT}"

# Post-job hook: release single-job lock & prune stale caches if free disk drops under 20 GiB
HOOK_SCRIPT="${BASE_DIR}/_hooks/job-completed-cleanup.sh"
cat > "${HOOK_SCRIPT}" <<'HOOK'
#!/usr/bin/env bash
set -u
rm -rf "/tmp/fleetnexus-runner-slot.lock" 2>/dev/null || true
FREE_KB="$(df -k "${HOME}" | awk 'NR==2 {print $4}')"
# 20 GiB = 20971520 KB
if [[ -n "${FREE_KB}" && "${FREE_KB}" -lt 20971520 ]]; then
  echo "[FleetNexus Runner Guard] Free disk < 20 GiB; pruning stale _temp and npm caches..."
  if [[ -n "${GITHUB_WORKSPACE:-}" && -d "${GITHUB_WORKSPACE}" ]]; then
    rm -rf "${GITHUB_WORKSPACE}/node_modules/.cache" "${GITHUB_WORKSPACE}/.lighthouseci" "${GITHUB_WORKSPACE}/playwright-report" 2>/dev/null || true
  fi
fi
exit 0
HOOK
chmod +x "${HOOK_SCRIPT}"

# Discover latest actions/runner release asset dynamically via GitHub API (fallback to pinned version)
echo "==> [2/5] Resolving actions/runner binary for ${PKG_PLATFORM}..."
ASSET_URL="$(gh api /repos/actions/runner/releases/latest --jq ".assets[] | select(.name | test(\"actions-runner-${PKG_PLATFORM}-[0-9.]+\\\\.tar\\\\.gz$\")) | .browser_download_url" 2>/dev/null | head -n 1 || true)"
if [[ -z "${ASSET_URL}" ]]; then
  ASSET_URL="https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-${PKG_PLATFORM}-${RUNNER_VERSION}.tar.gz"
fi
TARBALL="${BASE_DIR}/_cache/$(basename "${ASSET_URL}")"
if [[ ! -s "${TARBALL}" ]]; then
  echo "Downloading ${ASSET_URL}..."
  curl -fL --retry 3 -o "${TARBALL}.tmp" "${ASSET_URL}"
  mv "${TARBALL}.tmp" "${TARBALL}"
fi

listener_running_for_dir() {
  local dir="$1"
  ps ax -o command= 2>/dev/null | grep -F "${dir}" | grep -E "Runner\.Listener|run\.sh|runsvc\.sh" | grep -v grep >/dev/null 2>&1
}

install_instance() {
  local target_url="$1"
  local reg_token="$2"
  local inst_slug="$3"
  local inst_dir="${BASE_DIR}/${inst_slug}"
  local runner_name="${RUNNER_PREFIX}-${inst_slug}"

  mkdir -p "${inst_dir}"
  if [[ ! -f "${inst_dir}/config.sh" ]]; then
    tar -xzf "${TARBALL}" -C "${inst_dir}"
  fi

  # Inject PATH + lifecycle hooks into runner .env
  {
    echo "PATH=/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    if [[ "${MAX_PARALLEL}" -le 1 ]]; then
      echo "ACTIONS_RUNNER_HOOK_JOB_STARTED=${START_HOOK_SCRIPT}"
    fi
    echo "ACTIONS_RUNNER_HOOK_JOB_COMPLETED=${HOOK_SCRIPT}"
    echo "LANG=en_US.UTF-8"
  } > "${inst_dir}/.env"

  if [[ ! -f "${inst_dir}/.runner" ]]; then
    rm -f "${inst_dir}/.credentials" "${inst_dir}/.credentials_rsaparams" 2>/dev/null || true
    echo "Configuring runner '${runner_name}' -> ${target_url} [${FINAL_LABELS}]..."
    (
      cd "${inst_dir}"
      ./config.sh --unattended \
        --url "${target_url}" \
        --token "${reg_token}" \
        --name "${runner_name}" \
        --labels "${FINAL_LABELS}" \
        --work "_work" \
        --replace </dev/null
    )
  else
    echo "Runner '${runner_name}' already configured at ${inst_dir}."
  fi

  echo "Installing & starting background service for '${runner_name}'..."
  (
    cd "${inst_dir}"
    if [[ "$(uname -s)" == "Darwin" ]]; then
      mkdir -p "${HOME}/Library/LaunchAgents"
      ./svc.sh install </dev/null >/dev/null 2>&1 || true
      ./svc.sh start </dev/null >/dev/null 2>&1 || true
    else
      sudo -n ./svc.sh install "${USER}" </dev/null >/dev/null 2>&1 || true
      sudo -n ./svc.sh start </dev/null >/dev/null 2>&1 || true
    fi
  )

  sleep 2
  if listener_running_for_dir "${inst_dir}"; then
    echo "  [OK] Service listener active for '${runner_name}'."
  else
    echo "  [Fallback] Starting detached background listener (nohup run.sh) for '${runner_name}'..."
    if [[ "${MAX_PARALLEL}" -le 1 ]]; then
      nohup nice -n 10 "${inst_dir}/run.sh" >> "${inst_dir}/runner-nohup.log" 2>&1 </dev/null &
    else
      nohup "${inst_dir}/run.sh" >> "${inst_dir}/runner-nohup.log" 2>&1 </dev/null &
    fi
    sleep 2
    if listener_running_for_dir "${inst_dir}"; then
      echo "  [OK] Detached listener online for '${runner_name}'."
    else
      echo "  [WARN] Listener for '${runner_name}' did not stay up; inspect ${inst_dir}/runner-nohup.log" >&2
    fi
  fi
}

extract_reg_token() {
  local endpoint="$1"
  local raw=""
  if raw="$(gh api -X POST "${endpoint}" 2>/dev/null)"; then
    printf '%s' "${raw}" | python3 -c 'import json,sys; d=json.load(sys.stdin); t=d.get("token") or ""; print(t if isinstance(t,str) and len(t)>10 else "")' 2>/dev/null || true
  fi
}

echo "==> [3/5] Attempting Organization-level runner registration on '${ORG}'..."
ORG_TOKEN="$(extract_reg_token "/orgs/${ORG}/actions/runners/registration-token")"

if [[ -n "${ORG_TOKEN}" ]]; then
  echo "Organization registration token acquired! Provisioning unified org runner..."
  install_instance "https://github.com/${ORG}" "${ORG_TOKEN}" "org-${ORG}"
else
  echo "Note: Token lacks 'admin:org' scope; falling back to repository-level registration via 'repo' scope..."
  if [[ -z "${REPOS_CSV}" ]]; then
    echo "ERROR: Org registration unavailable and --repos was not provided for repo-level fallback." >&2
    exit 3
  fi
  IFS=',' read -r -a REPO_ARR <<< "${REPOS_CSV}"
  for rp in "${REPO_ARR[@]}"; do
    rp="$(echo "$rp" | xargs)"
    [[ -z "$rp" ]] && continue
    R_TOK="$(extract_reg_token "/repos/${ORG}/${rp}/actions/runners/registration-token")"
    if [[ -z "${R_TOK}" ]]; then
      echo "ERROR: Could not acquire registration token for ${ORG}/${rp} (check 'repo' scope on gh auth status)." >&2
      exit 4
    fi
    install_instance "https://github.com/${ORG}/${rp}" "${R_TOK}" "repo-${rp}"
  done
fi

if [[ "${SET_REPO_VARS}" == "true" && -n "${REPOS_CSV}" ]]; then
  echo "==> [4/5] Setting CI_RUNNER_LABELS='[\"self-hosted\",\"ns-ci\"]' on target repositories..."
  IFS=',' read -r -a REPO_ARR <<< "${REPOS_CSV}"
  for rp in "${REPO_ARR[@]}"; do
    rp="$(echo "$rp" | xargs)"
    [[ -z "$rp" ]] && continue
    gh variable set CI_RUNNER_LABELS --repo "${ORG}/${rp}" --body '["self-hosted","ns-ci"]'
    echo "  Updated ${ORG}/${rp}: CI_RUNNER_LABELS=[\"self-hosted\",\"ns-ci\"]"
  done
fi

echo "==> [5/5] Self-hosted runner provisioning complete."
