// Let Bots In — Cloudflare Worker
//   GET /api/check?url=example.com  -> JSON report
//   GET /                           -> small standalone checker page
import { checkSite, VERSION } from "./checks.js";
import PAGE from "./page.html";

const PRIVATE_HOST = /^(localhost|.*\.local|.*\.internal|0\.0\.0\.0|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.|\[?::1\]?|\[?f[cd][0-9a-f]{2}:)/i;

function corsHeaders(req, env) {
  const origin = req.headers.get("Origin") || "";
  const allowed = (env.ALLOWED_ORIGINS || "").split(",").map(s => s.trim()).filter(Boolean);
  const ok = allowed.includes("*") || allowed.includes(origin);
  return ok ? { "Access-Control-Allow-Origin": origin, "Vary": "Origin" } : {};
}

function json(data, status, extra = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...extra },
  });
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    const cors = corsHeaders(req, env);

    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: { ...cors, "Access-Control-Allow-Methods": "GET", "Access-Control-Max-Age": "86400" } });
    }

    if (url.pathname === "/" && req.method === "GET") {
      return new Response(PAGE, { headers: { "Content-Type": "text/html; charset=utf-8" } });
    }

    if (url.pathname === "/api/health") return json({ ok: true, version: VERSION }, 200, cors);

    if (url.pathname !== "/api/check" || req.method !== "GET") return json({ error: "Not found" }, 404, cors);

    const target = (url.searchParams.get("url") || "").trim().slice(0, 300);
    if (!target) return json({ error: "Add a website address, e.g. ?url=example.com" }, 400, cors);

    let host;
    let cacheHost;
    try { const u = new URL(/^https?:\/\//i.test(target) ? target : "https://" + target); host = u.hostname; cacheHost = u.host; }
    catch { return json({ error: "That doesn't look like a valid website address." }, 400, cors); }
    if (!host.includes(".")) return json({ error: "That doesn't look like a website address. Try something like example.com." }, 400, cors);
    if (PRIVATE_HOST.test(host) && env.ALLOW_LOCAL !== "1") {
      return json({ error: "Please enter a public website address." }, 400, cors);
    }

    // Rate limit per visitor IP (not stored). Binding is optional so local dev still works.
    const ip = req.headers.get("CF-Connecting-IP") || "local";
    if (env.RATE_LIMITER) {
      try {
        const { success } = await env.RATE_LIMITER.limit({ key: ip });
        if (!success) return json({ error: "Too many checks in a short time. Please wait a minute and try again." }, 429, cors);
      } catch { /* fail open */ }
    }

    // Cache each site's result for 10 minutes to stay fast and polite to the checked site.
    const cache = caches.default;
    const cacheKey = new Request(`https://letbotsin.cache/${encodeURIComponent(cacheHost.toLowerCase())}`);
    const hit = await cache.match(cacheKey);
    if (hit) {
      const body = await hit.text();
      return new Response(body, { headers: { "Content-Type": "application/json; charset=utf-8", "X-Cache": "HIT", ...cors } });
    }

    const report = await checkSite(target);
    const res = json(report, report.error ? 422 : 200, cors);
    if (!report.error) {
      ctx.waitUntil(cache.put(cacheKey, new Response(JSON.stringify(report), { headers: { "Cache-Control": "max-age=600" } })));
    }
    return res;
  },
};
