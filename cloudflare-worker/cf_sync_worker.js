/**
 * FleetNexus (星枢) — Cloudflare Edge Sync & Event Bus Worker (v1.0)
 * ===================================================================
 * Zero-Actions-Cost edge control plane connecting GitHub Webhooks,
 * Node Heartbeats (with KV write coalescing), Notion Dispatch Queue DB,
 * Feishu/Lark OpenAPI Bots + Google Chat/Slack/WeCom Webhooks, and
 * bounded `Auto-Next on PASS` autonomous pipeline chaining.
 *
 * Required Secrets (`npx wrangler secret put <KEY>`):
 *   - CF_SYNC_TOKEN
 *   - GITHUB_WEBHOOK_SECRET
 *   - NOTION_API_KEY
 *   - NOTION_DISPATCH_DB_ID
 * Optional Notification Secrets:
 *   - FEISHU_APP_ID, FEISHU_APP_SECRET, FEISHU_RECEIVE_ID, FEISHU_DOMAIN ("feishu"|"lark")
 *   - FEISHU_WEBHOOK_URL, GOOGLE_CHAT_WEBHOOK_URL, SLACK_WEBHOOK_URL, WECOM_WEBHOOK_URL
 * Optional KV Binding:
 *   - FLEET_KV (stores coalesced `heartbeats` JSON + dual-boot peer tracking)
 */

const NOTION_VERSION = "2022-06-28";
const MAX_PIPELINE_HOPS = 5;
const HIGH_RISK_KEYWORDS = [
  "rm -rf", "drop table", "delete production", "force push",
  "payment", "wire transfer", "sign contract", "publish release"
];

function jsonResp(data, status = 200) {
  return new Response(JSON.stringify(data, null, 2), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

async function verifyGitHubHmac(secret, rawBody, signatureHeader) {
  if (!secret || !signatureHeader || !signatureHeader.startsWith("sha256=")) {
    return false;
  }
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sigBuf = await crypto.subtle.sign("HMAC", key, enc.encode(rawBody));
  const hex = Array.from(new Uint8Array(sigBuf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  return `sha256=${hex}` === signatureHeader;
}

async function notionRequest(env, path, method = "GET", body = null) {
  const resp = await fetch(`https://api.notion.com/v1${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${env.NOTION_API_KEY}`,
      "Notion-Version": NOTION_VERSION,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : null,
  });
  const text = await resp.text();
  if (!resp.ok) {
    throw new Error(`Notion HTTP ${resp.status}: ${text.slice(0, 300)}`);
  }
  return text ? JSON.parse(text) : {};
}

async function sendFeishuBotMessage(env, textMsg) {
  const appId = (env.FEISHU_APP_ID || "").trim();
  const appSecret = (env.FEISHU_APP_SECRET || "").trim();
  const receiveRaw = (env.FEISHU_RECEIVE_ID || "").trim();
  if (!appId || !appSecret || !receiveRaw) return false;

  const receiveId = receiveRaw.split(",")[0].trim();
  const base =
    (env.FEISHU_DOMAIN || "feishu").toLowerCase() === "lark"
      ? "https://open.larksuite.com"
      : "https://open.feishu.cn";
  const idType = receiveId.startsWith("oc_")
    ? "chat_id"
    : receiveId.startsWith("ou_")
    ? "open_id"
    : receiveId.includes("@")
    ? "email"
    : "user_id";

  const tokResp = await fetch(`${base}/open-apis/auth/v3/tenant_access_token/internal`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ app_id: appId, app_secret: appSecret }),
  });
  const tokJson = await tokResp.json();
  if (!tokJson.tenant_access_token) return false;

  const msgResp = await fetch(`${base}/open-apis/im/v1/messages?receive_id_type=${idType}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${tokJson.tenant_access_token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      receive_id: receiveId,
      msg_type: "text",
      content: JSON.stringify({ text: textMsg }),
    }),
  });
  const msgJson = await msgResp.json();
  return msgJson.code === 0;
}

async function fanoutNotifications(env, textMsg) {
  const delivered = [];
  try {
    if (await sendFeishuBotMessage(env, textMsg)) delivered.push("feishu_bot");
  } catch (_) {}

  const hooks = [
    ["FEISHU_WEBHOOK_URL", "feishu_webhook", { msg_type: "text", content: { text: textMsg } }],
    ["GOOGLE_CHAT_WEBHOOK_URL", "google_chat_webhook", { text: textMsg }],
    ["SLACK_WEBHOOK_URL", "slack_webhook", { text: textMsg }],
    ["WECOM_WEBHOOK_URL", "wecom_webhook", { msgtype: "markdown", content: { content: textMsg } }],
  ];
  for (const [key, name, payload] of hooks) {
    const url = (env[key] || "").trim();
    if (!url) continue;
    try {
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (r.ok) delivered.push(name);
    } catch (_) {}
  }
  return delivered;
}

function parseNextTaskSpec(rawSpec, currentHop, pipelineId, prevTitle) {
  if (!rawSpec || !rawSpec.trim()) return null;
  const nextHop = (Number(currentHop) || 1) + 1;
  if (nextHop > MAX_PIPELINE_HOPS) return { blockedReason: `Max pipeline hops (${MAX_PIPELINE_HOPS}) reached` };

  const lower = rawSpec.toLowerCase();
  for (const kw of HIGH_RISK_KEYWORDS) {
    if (lower.includes(kw)) {
      return { blockedReason: `High-risk keyword '${kw}' triggered Human Gate` };
    }
  }
  try {
    const parsed = JSON.parse(rawSpec);
    return {
      title: parsed.title || `[Hop ${nextHop}] Follow-up: ${prevTitle}`,
      target_host: parsed.target_host || "host:cloud-worker",
      primary_engine: parsed.primary_engine || "engine:auto",
      cross_review: parsed.cross_review || "review:codex",
      priority: parsed.priority || "P1 High",
      prompt: parsed.prompt || rawSpec,
      repo: parsed.repo || "",
      auto_advance: parsed.auto_advance || "Notify Only",
      next_task_spec: parsed.next_task_spec ? JSON.stringify(parsed.next_task_spec) : "",
      pipeline_id: pipelineId || `pipe-${Date.now().toString(36)}`,
      pipeline_hop: nextHop,
    };
  } catch (_) {
    return {
      title: `[Hop ${nextHop}] ${prevTitle}`.slice(0, 160),
      target_host: "host:cloud-worker",
      primary_engine: "engine:auto",
      cross_review: "review:codex",
      priority: "P1 High",
      prompt: rawSpec,
      repo: "",
      auto_advance: "Notify Only",
      next_task_spec: "",
      pipeline_id: pipelineId || `pipe-${Date.now().toString(36)}`,
      pipeline_hop: nextHop,
    };
  }
}

async function handleHeartbeat(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.CF_SYNC_TOKEN || auth !== `Bearer ${env.CF_SYNC_TOKEN}`) {
    return jsonResp({ error: "Unauthorized" }, 401);
  }
  let state = { heartbeats: {}, last_kv_write: {} };
  if (env.FLEET_KV) {
    const raw = await env.FLEET_KV.get("fleet_state");
    if (raw) {
      try {
        state = JSON.parse(raw);
      } catch (_) {}
    }
  }
  if (request.method === "GET") {
    return jsonResp({ ok: true, heartbeats: state.heartbeats || {} });
  }
  const body = await request.json();
  const hostId = String(body.host_id || "");
  const nowSec = Math.floor(Date.now() / 1000);
  if (!hostId.startsWith("host:")) {
    return jsonResp({ error: "host_id must start with 'host:'" }, 400);
  }

  state.heartbeats = state.heartbeats || {};
  state.last_kv_write = state.last_kv_write || {};
  state.heartbeats[hostId] = nowSec;

  // KV Write Coalescing: stay comfortably below Cloudflare KV 1,000 writes/day free cap
  const minInterval = body.mutex_group ? 900 : 3600;
  const prevWrite = Number(state.last_kv_write[hostId] || 0);
  const shouldPersist = nowSec - prevWrite >= minInterval;

  if (env.FLEET_KV && shouldPersist) {
    state.last_kv_write[hostId] = nowSec;
    await env.FLEET_KV.put("fleet_state", JSON.stringify(state));
  }
  return jsonResp({ ok: true, persisted: shouldPersist, heartbeats: state.heartbeats });
}

async function handleTaskEvent(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.CF_SYNC_TOKEN || auth !== `Bearer ${env.CF_SYNC_TOKEN}`) {
    return jsonResp({ error: "Unauthorized" }, 401);
  }
  const ev = await request.json();
  const icon = ev.outcome === "PASS" ? "✅" : ev.outcome === "BLOCKED" ? "❌" : "⚠️";
  const cleanSummary = String(ev.summary || "").replace(/^\[RECEIPT_META\][\s\S]*?\n\n/, "").trim();

  let autoNextNote = "";
  if (
    ev.outcome === "PASS" &&
    ev.auto_advance === "Auto-Next on PASS" &&
    ev.next_task_spec &&
    env.NOTION_API_KEY &&
    env.NOTION_DISPATCH_DB_ID
  ) {
    const spec = parseNextTaskSpec(ev.next_task_spec, ev.pipeline_hop, ev.pipeline_id, ev.title);
    if (spec && spec.blockedReason) {
      autoNextNote = `\n⏸ Auto-Advance paused: ${spec.blockedReason}`;
    } else if (spec) {
      const created = await notionRequest(env, "/pages", "POST", {
        parent: { database_id: env.NOTION_DISPATCH_DB_ID },
        properties: {
          "Task Title": { title: [{ text: { content: `[FleetNexus] ${spec.title}`.slice(0, 180) } }] },
          Status: { select: { name: "Queued" } },
          Priority: { select: { name: spec.priority } },
          "Target Host": { select: { name: spec.target_host } },
          "Primary Engine": { select: { name: spec.primary_engine } },
          "Cross Review": { select: { name: spec.cross_review } },
          "Sync State": { select: { name: "Edge-Auto-Chained" } },
          "Auto-Advance": { select: { name: spec.auto_advance } },
          "Pipeline ID": { rich_text: [{ text: { content: spec.pipeline_id } }] },
          "Pipeline Hop": { number: spec.pipeline_hop },
          "Prompt & Acceptance": { rich_text: [{ text: { content: spec.prompt.slice(0, 1900) } }] },
        },
      });
      autoNextNote = `\n🔗 Auto-Dispatched Hop ${spec.pipeline_hop} -> ${spec.target_host} (${created.url || created.id})`;
    }
  }

  const msg =
    `${icon} [FleetNexus · ${ev.host_id || "node"}/${ev.engine || "agent"}] ${ev.title || "Task"}\n` +
    `Outcome: ${ev.outcome}${ev.pr_url ? `\nPR: ${ev.pr_url}` : ""}\n` +
    `${cleanSummary.slice(0, 360)}${autoNextNote}`;

  const delivered = await fanoutNotifications(env, msg);

  if (ev.notion_page_id && env.NOTION_API_KEY && delivered.length > 0) {
    try {
      await notionRequest(env, `/pages/${ev.notion_page_id}`, "PATCH", {
        properties: { Notified: { checkbox: true } },
      });
    } catch (_) {}
  }
  return jsonResp({ ok: true, delivered, auto_next: Boolean(autoNextNote) });
}

async function handleGitHubWebhook(request, env) {
  const rawBody = await request.text();
  const sig = request.headers.get("X-Hub-Signature-256") || "";
  if (!(await verifyGitHubHmac(env.GITHUB_WEBHOOK_SECRET, rawBody, sig))) {
    return jsonResp({ error: "Invalid webhook signature" }, 401);
  }
  const eventType = request.headers.get("X-GitHub-Event") || "";
  const payload = JSON.parse(rawBody);
  if (eventType !== "issues" || !payload.issue || !env.NOTION_API_KEY || !env.NOTION_DISPATCH_DB_ID) {
    return jsonResp({ ok: true, ignored: true });
  }

  const issue = payload.issue;
  const labels = (issue.labels || []).map((l) => l.name || "");
  const hostLabel = labels.find((l) => l.startsWith("host:"));
  if (!hostLabel) return jsonResp({ ok: true, ignored: "no host:* label" });

  const engineLabel = labels.find((l) => l.startsWith("engine:")) || "engine:auto";
  const statusMap = {
    "status:queued": "Queued",
    "status:running": "Coding",
    "status:review-ready": "Review Ready",
    "status:blocked": "Blocked",
    "status:cooldown": "Quota Cooldown",
  };
  const matchedStatusKey = labels.find((l) => statusMap[l]);
  const notionStatus = issue.state === "closed" ? "Done" : statusMap[matchedStatusKey] || "Queued";

  // Upsert by GitHub Issue URL
  const existing = await notionRequest(env, `/databases/${env.NOTION_DISPATCH_DB_ID}/query`, "POST", {
    filter: { property: "GitHub Issue URL", url: { equals: issue.html_url } },
    page_size: 1,
  });

  const props = {
    "Task Title": { title: [{ text: { content: issue.title.slice(0, 180) } }] },
    Status: { select: { name: notionStatus } },
    "Target Host": { select: { name: hostLabel } },
    "Primary Engine": { select: { name: engineLabel } },
    "GitHub Repo": { rich_text: [{ text: { content: payload.repository?.full_name || "" } }] },
    "GitHub Issue URL": { url: issue.html_url },
    "Sync State": { select: { name: "GitHub-Synced" } },
    "Prompt & Acceptance": { rich_text: [{ text: { content: String(issue.body || "").slice(0, 1900) } }] },
  };

  if (existing.results && existing.results.length > 0) {
    await notionRequest(env, `/pages/${existing.results[0].id}`, "PATCH", { properties: props });
    return jsonResp({ ok: true, action: "updated", page_id: existing.results[0].id });
  }
  const created = await notionRequest(env, "/pages", "POST", {
    parent: { database_id: env.NOTION_DISPATCH_DB_ID },
    properties: props,
  });
  return jsonResp({ ok: true, action: "created", page_id: created.id });
}

async function runWatchdogSweep(env) {
  if (!env.NOTION_API_KEY || !env.NOTION_DISPATCH_DB_ID) return { swept: 0 };
  const q = await notionRequest(env, `/databases/${env.NOTION_DISPATCH_DB_ID}/query`, "POST", {
    filter: {
      and: [
        { property: "Notified", checkbox: { equals: false } },
        {
          or: [
            { property: "Status", select: { equals: "Review Ready" } },
            { property: "Status", select: { equals: "Blocked" } },
            { property: "Status", select: { equals: "Quota Cooldown" } },
          ],
        },
      ],
    },
    page_size: 15,
  });

  let swept = 0;
  for (const page of q.results || []) {
    const p = page.properties || {};
    const title = (p["Task Title"]?.title || []).map((t) => t.plain_text).join("");
    const status = p.Status?.select?.name || "Updated";
    const host = p["Target Host"]?.select?.name || "node";
    const summary = (p["Receipt Summary"]?.rich_text || []).map((t) => t.plain_text).join("");
    const prUrl = p["PR URL"]?.url || "";
    const msg = `🔔 [FleetNexus Watchdog · ${host}] ${title}\nStatus: ${status}${prUrl ? `\nPR: ${prUrl}` : ""}${summary ? `\n${summary.slice(0, 300)}` : ""}`;
    const delivered = await fanoutNotifications(env, msg);
    if (delivered.length > 0) {
      await notionRequest(env, `/pages/${page.id}`, "PATCH", {
        properties: { Notified: { checkbox: true } },
      });
      swept += 1;
    }
  }
  return { swept };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") {
      return jsonResp({ ok: true, service: "fleet-nexus-edge-sync", version: "1.0.0" });
    }
    if (url.pathname === "/api/heartbeat" && (request.method === "GET" || request.method === "POST")) {
      return handleHeartbeat(request, env);
    }
    if (url.pathname === "/api/task-event" && request.method === "POST") {
      return handleTaskEvent(request, env);
    }
    if (url.pathname === "/webhooks/github" && request.method === "POST") {
      return handleGitHubWebhook(request, env);
    }
    return jsonResp({ error: "Not Found" }, 404);
  },

  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runWatchdogSweep(env));
  },
};
