# AGENTS.md — FleetNexus Headless Multi-Agent Repository Contract

This repository participates in a **FleetNexus** multi-machine, multi-agent cluster. Any autonomous coding agent (`antigravity`, `codex`, `hermes`, `workbuddy`) operating here MUST obey these non-negotiable rules:

## 1. Branch & Worktree Isolation
- **Never commit or push directly to `main` or `master`.**
- Perform all edits inside your assigned Git worktree (`fleet/*`) and open a **Draft Pull Request** when tests pass.
- Never run `git push --force`, `git reset --hard` outside your worktree, or delete untracked user asset directories.

## 2. Non-Interactive Execution
- Do not block waiting for interactive terminal prompts or GUI browser popups.
- If a task requires missing hardware, credentials, or human approval, document the exact blocker clearly in `DISPATCH_RECEIPT.md` and exit cleanly.

## 3. Verification & Blind Cross-Review Gate
- Run the repository's unit/lint test suite before committing.
- Include exact test output commands and pass counts in the PR description so the independent blind reviewer (`review:codex` / `gpt-6.2-sol`) can verify contract safety.

## 4. Zero-Secret Hygiene
- Never hardcode API keys, `.env` secrets, private database IDs, or internal IP addresses in tracked files. Read configuration exclusively from environment variables.
