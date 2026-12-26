# Contributing to FleetNexus · 贡献与安全规范

Thank you for your interest in contributing to **FleetNexus (星枢)**!  
感谢你参与 **FleetNexus（星枢）** 开源项目建设！

## 1. Development & Test Workflow / 本地开发与测试流程

```bash
pip install -e .
python3 -m unittest discover -s tests -v
```

Every Pull Request must pass all unit tests in `tests/test_fleet_nexus.py`, including:
- Hardware routing, physical dual-boot mutex, and lightweight node guardrails;
- Four-engine model selection & quota cascade (`antigravity`, `codex`, `hermes`, `workbuddy`);
- MCP JSON-RPC 2.0 protocol conformance;
- **Strict Zero-Secret & Zero-PII Hygiene Scan** (`test_10_strict_zero_secret_and_zero_pii_hygiene`).

## 2. Security & Sanitization Rules / 安全与脱敏红线

- **NEVER** commit real API keys (`ntn_...`, `ghp_...`), webhook URLs, private Notion database/page UUIDs, internal Tailscale/LAN IPs (`100.x.y.z` outside RFC 6598 documentation examples like `100.64.0.x`), or personal email addresses.
- Keep both English (`README.md`) and Simplified Chinese (`README.zh-CN.md`) documentation synchronized when adding new CLI flags, MCP tools, or topology fields.
