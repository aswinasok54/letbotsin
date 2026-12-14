// letbotsin — AI search readiness checks (JavaScript port of letbotsin.py).
// Runs inside a Cloudflare Worker. Same checks and scoring as the CLI.

export const VERSION = "0.2.0";
const UA = `letbotsin/${VERSION} (+https://github.com/aswinasok54/letbotsin)`;
const TIMEOUT_MS = 10000;
const MAX_BYTES = 3_000_000;

export const AI_BOTS = [
  ["GPTBot", "OpenAI", "training"],
  ["OAI-SearchBot", "OpenAI", "ChatGPT search"],
  ["ChatGPT-User", "OpenAI", "live browsing"],
  ["ClaudeBot", "Anthropic", "training"],
  ["Claude-SearchBot", "Anthropic", "Claude search"],
  ["Claude-User", "Anthropic", "live browsing"],
  ["PerplexityBot", "Perplexity", "search index"],
  ["Perplexity-User", "Perplexity", "live browsing"],
  ["Google-Extended", "Google", "Gemini / AI training"],
  ["Applebot-Extended", "Apple", "Apple Intelligence"],
  ["CCBot", "Common Crawl", "open dataset used by many LLMs"],
  ["Bingbot", "Microsoft", "Bing index (feeds Copilot & ChatGPT search)"],
];
const SEARCH_CRITICAL = new Set(["OAI-SearchBot", "Claude-SearchBot", "PerplexityBot", "Bingbot", "ChatGPT-User"]);
const USEFUL_SCHEMA = new Set(["Organization", "LocalBusiness", "Person", "WebSite", "Product", "SoftwareApplication",
  "Article", "BlogPosting", "FAQPage", "HowTo", "Service", "BreadcrumbList"]);

// ------------------------------------------------------------------ fetching

async function fetchText(url) {
  try {
    const res = await fetch(url, {
      headers: { "User-Agent": UA, Accept: "*/*" },
      redirect: "follow",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    let body = "";
    if (res.body) {
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let total = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        total += value.byteLength;
        body += dec.decode(value, { stream: true });
        if (total >= MAX_BYTES) { await reader.cancel(); break; }
      }
    }
    return { url: res.url || url, status: res.status, contentType: res.headers.get("content-type") || "", body };
  } catch (e) {
    return null;
  }
}

export function normalise(target) {
  let t = String(target || "").trim();
  if (!/^https?:\/\//i.test(t)) t = "https://" + t;
  const u = new URL(t);
  return `${u.protocol}//${u.host}/`;
}

// --------------------------------------------------------------- robots.txt
// Google-style matching: most specific user-agent group, longest path match wins, Allow wins ties.

export function parseRobots(text) {
  const groups = [];
  const sitemaps = [];
  let current = null;
  let lastWasAgent = false;
  for (let raw of text.split(/\r?\n/)) {
    const line = raw.replace(/#.*$/, "").trim();
    if (!line) continue;
    const idx = line.indexOf(":");
    if (idx < 0) continue;
    const key = line.slice(0, idx).trim().toLowerCase();
    const val = line.slice(idx + 1).trim();
    if (key === "user-agent") {
      if (!current || !lastWasAgent) { current = { agents: [], rules: [] }; groups.push(current); }
      current.agents.push(val.toLowerCase());
      lastWasAgent = true;
    } else {
      lastWasAgent = false;
      if (key === "sitemap") sitemaps.push(val);
      else if ((key === "allow" || key === "disallow") && current) current.rules.push({ allow: key === "allow", path: val });
    }
  }
  return { groups, sitemaps };
}

function patternMatches(pattern, path) {
  if (!pattern) return false;
  const anchored = pattern.endsWith("$");
  const p = anchored ? pattern.slice(0, -1) : pattern;
  const re = new RegExp("^" + p.split("*").map(s => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*") + (anchored ? "$" : ""));
  return re.test(path);
}

export function isAllowed(robots, agent, path = "/") {
  const a = agent.toLowerCase();
  let rules = robots.groups.filter(g => g.agents.includes(a)).flatMap(g => g.rules);
  if (!robots.groups.some(g => g.agents.includes(a))) {
    rules = robots.groups.filter(g => g.agents.includes("*")).flatMap(g => g.rules);
  }
  let best = null;
  for (const r of rules) {
    if (!r.path) continue; // empty Disallow = allow everything
    if (patternMatches(r.path, path)) {
      if (!best || r.path.length > best.path.length || (r.path.length === best.path.length && r.allow)) best = r;
    }
  }
  return best ? best.allow : true;
}

// --------------------------------------------------------------------- HTML

async function parseHtml(html) {
  const p = { lang: "", title: "", meta: {}, canonical: "", h1: [], jsonld: [], scripts: 0 };
  let titleBuf = null, h1Buf = null, ldBuf = null;
  const rw = new HTMLRewriter()
    .on("html", { element(e) { p.lang = e.getAttribute("lang") || ""; } })
    .on("title", {
      element(e) { titleBuf = ""; e.onEndTag(() => { if (!p.title) p.title = titleBuf.trim(); titleBuf = null; }); },
      text(t) { if (titleBuf !== null) titleBuf += t.text; },
    })
    .on("meta", { element(e) {
      const k = (e.getAttribute("name") || e.getAttribute("property") || "").toLowerCase();
      if (k) p.meta[k] = e.getAttribute("content") || "";
    } })
    .on("link", { element(e) {
      if ((e.getAttribute("rel") || "").toLowerCase().split(/\s+/).includes("canonical")) p.canonical = e.getAttribute("href") || "";
    } })
    .on("h1", {
      element(e) { h1Buf = ""; e.onEndTag(() => { p.h1.push(h1Buf.replace(/\s+/g, " ").trim()); h1Buf = null; }); },
      text(t) { if (h1Buf !== null) h1Buf += t.text; },
    })
    .on("script", { element(e) {
      p.scripts++;
      if ((e.getAttribute("type") || "").toLowerCase() === "application/ld+json") {
        ldBuf = ""; e.onEndTag(() => { p.jsonld.push(ldBuf); ldBuf = null; });
      }
    }, text(t) { if (ldBuf !== null) ldBuf += t.text; } });
  await rw.transform(new Response(html)).text();

  const text = html
    .replace(/<(script|style|noscript|template)[\s\S]*?<\/\1>/gi, " ")
    .replace(/<head[\s\S]*?<\/head>/i, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&[a-z#0-9]+;/gi, " ");
  p.words = (text.match(/[\p{L}\p{N}_]+/gu) || []).length;
  return p;
}

function schemaTypes(blocks) {
  const types = new Set();
  let bad = 0;
  const walk = n => {
    if (Array.isArray(n)) return n.forEach(walk);
    if (n && typeof n === "object") {
      const t = n["@type"];
      if (typeof t === "string") types.add(t);
      else if (Array.isArray(t)) t.forEach(x => types.add(String(x)));
      Object.values(n).forEach(walk);
    }
  };
  for (const b of blocks) { try { walk(JSON.parse(b)); } catch { bad++; } }
  return { types: [...types].sort(), bad };
}

// ------------------------------------------------------------------- checks

export async function checkSite(target) {
  let base;
  try { base = normalise(target); } catch { return { site: String(target), error: "That doesn't look like a valid website address." }; }
  const rep = { site: base, score: 0, grade: "", checks: [], bots: [], snippets: [], error: "" };

  const home = await fetchText(base);
  if (!home || home.status >= 400) {
    rep.error = `Could not load the homepage (${home ? "HTTP " + home.status : "no response"}).`;
    return rep;
  }
  base = normalise(home.url);
  rep.site = base;
  const add = (name, status, points, max, detail, fix = "") => rep.checks.push({ name, status, points: Math.max(points, 0), max_points: max, detail, fix });

  // robots.txt + sitemap + llms.txt fetched in parallel
  const [robotsRes, llms] = await Promise.all([fetchText(new URL("/robots.txt", base)), fetchText(new URL("/llms.txt", base))]);
  const hasRobots = !!(robotsRes && robotsRes.status === 200 && !robotsRes.contentType.includes("html"));
  const robots = parseRobots(hasRobots ? robotsRes.body : "");

  // AI crawler access (30)
  const blockedCritical = [], blockedAny = [];
  for (const [ua, op, purpose] of AI_BOTS) {
    const allowed = isAllowed(robots, ua, "/");
    rep.bots.push({ bot: ua, operator: op, purpose, allowed });
    if (!allowed) { blockedAny.push(ua); if (SEARCH_CRITICAL.has(ua)) blockedCritical.push(ua); }
  }
  let pts = Math.round(20 * (SEARCH_CRITICAL.size - blockedCritical.length) / SEARCH_CRITICAL.size);
  pts += blockedAny.some(b => !SEARCH_CRITICAL.has(b)) ? 5 : 10;
  if (blockedCritical.length) {
    rep.snippets.push({ title: "robots.txt — remove the Disallow rules for these bots and use this instead", lang: "text",
      code: blockedCritical.map(b => `User-agent: ${b}\nAllow: /`).join("\n\n") });
  }
  add("AI crawler access (robots.txt)", !blockedAny.length ? "pass" : blockedCritical.length ? "fail" : "warn", pts, 30,
    (blockedAny.length ? `Blocked: ${blockedAny.join(", ")}.` : "All AI crawlers allowed.") + (hasRobots ? "" : " (No robots.txt found — everything allowed by default.)"),
    blockedCritical.length ? "Allow AI search bots (OAI-SearchBot, Claude-SearchBot, PerplexityBot, Bingbot) even if you block training bots — otherwise you can't be cited in AI answers." : "");

  // llms.txt (10)
  const llmsOk = !!(llms && llms.status === 200 && !llms.contentType.toLowerCase().includes("html") && llms.body.trim());
  add("llms.txt", llmsOk ? "pass" : "warn", llmsOk ? 10 : 0, 10,
    llmsOk ? `Found (${llms.body.trim().split(/\n/).length} lines).` : "No /llms.txt file.",
    llmsOk ? "" : "Add a /llms.txt with a short Markdown summary of the site and links to your most important pages (see llmstxt.org).");

  // sitemap (5)
  const smUrl = robots.sitemaps[0] || new URL("/sitemap.xml", base).href;
  const sm = await fetchText(smUrl);
  const smOk = !!(sm && sm.status === 200 && /<urlset|<sitemapindex/.test(sm.body));
  const sitemapUrls = smOk ? [...sm.body.matchAll(/<loc>\s*([^<\s]+)\s*<\/loc>/g)].map(m => m[1]) : [];
  if (!smOk) rep.snippets.push({ title: "robots.txt — point crawlers to your sitemap", lang: "text", code: `Sitemap: ${new URL("/sitemap.xml", base).href}` });
  add("XML sitemap", smOk ? "pass" : "warn", smOk ? 5 : 0, 5,
    smOk ? `Found at ${smUrl}.` : "No sitemap found in robots.txt or /sitemap.xml.",
    smOk ? "" : "Publish a sitemap.xml and reference it in robots.txt.");

  // page-level
  const p = await parseHtml(home.body);

  // Content without JavaScript (20)
  const w = p.words;
  if (w >= 300) add("Content readable without JavaScript", "pass", 20, 20, `${w} words of text in the raw HTML.`);
  else add("Content readable without JavaScript", w >= 100 ? "warn" : "fail", w >= 100 ? 10 : 0, 20,
    w >= 100 ? `Only ${w} words in the raw HTML.` : `Only ${w} word${w === 1 ? "" : "s"} in the raw HTML (${p.scripts} scripts) — content likely rendered by JavaScript.`,
    "Most AI crawlers don't run JavaScript. Use server-side rendering or static generation for key content.");

  // Structured data (15)
  const { types, bad } = schemaTypes(p.jsonld);
  const hits = types.filter(t => USEFUL_SCHEMA.has(t));
  const sdStatus = hits.length && !bad ? "pass" : types.length ? "warn" : "fail";
  add("Structured data (JSON-LD)", sdStatus, sdStatus === "pass" ? 15 : sdStatus === "warn" ? 8 : 0, 15,
    (types.length ? `Types: ${types.join(", ")}.` : "No JSON-LD found.") + (bad ? ` ${bad} block(s) contain invalid JSON.` : ""),
    sdStatus === "pass" ? "" : "Add Organization/Person + WebSite schema on the homepage, and Article/FAQPage on content pages, so AI models can identify who you are and what you offer.");

  // Title & meta description (10)
  const desc = p.meta["description"] || "";
  const issues = [];
  if (!p.title) issues.push("missing <title>");
  else if (p.title.length < 15 || p.title.length > 65) issues.push(`title is ${p.title.length} chars (aim for 15–65)`);
  if (!desc) issues.push("missing meta description");
  else if (desc.length < 50 || desc.length > 165) issues.push(`meta description is ${desc.length} chars (aim for 50–165)`);
  const tp = 10 - 5 * issues.filter(i => i.startsWith("missing")).length - 2 * issues.filter(i => !i.startsWith("missing")).length;
  add("Title & meta description", !issues.length ? "pass" : tp <= 0 ? "fail" : "warn", tp, 10,
    issues.length ? issues.join("; ").replace(/^./, c => c.toUpperCase()) + "." : `Title: "${p.title}"`,
    issues.length ? "Write a clear title and a one-sentence description of what you do — AI engines often quote these directly." : "");

  // Single H1 (5)
  const h1ok = p.h1.length === 1 && p.h1[0];
  add("Single H1 heading", h1ok ? "pass" : "warn", h1ok ? 5 : 0, 5,
    h1ok ? `H1: "${p.h1[0].slice(0, 80)}"` : `${p.h1.length} H1 tags found.`,
    h1ok ? "" : "Use exactly one H1 that states the page's main topic.");

  // Canonical, lang, OG (5)
  const misses = [["canonical", p.canonical], ["html lang", p.lang], ["og:title", p.meta["og:title"]]].filter(([, v]) => !v).map(([n]) => n);
  add("Canonical, language & Open Graph", misses.length ? "warn" : "pass", misses.length < 3 ? 5 - 2 * misses.length : 0, 5,
    misses.length ? `Missing: ${misses.join(", ")}.` : "All present.",
    misses.length ? "Add a canonical link, <html lang>, and Open Graph tags." : "");

  // Snippets: JSON-LD + llms.txt drafts
  const host = new URL(base).host;
  const name = (p.meta["og:site_name"] || p.title.split(/\s[|–—-]\s/)[0] || host).trim();
  const d = desc || p.meta["og:description"] || "";
  if (!types.some(t => ["Organization", "LocalBusiness", "Person"].includes(t))) {
    const org = { "@context": "https://schema.org", "@type": "Organization", name, url: base,
      description: d || "TODO: one sentence on what you do", logo: new URL("/logo.png", base).href,
      sameAs: ["https://www.linkedin.com/company/TODO"] };
    rep.snippets.push({ title: "JSON-LD — paste inside <head> on your homepage", lang: "html",
      code: `<script type="application/ld+json">\n${JSON.stringify(org, null, 2)}\n</script>` });
  }
  if (!llmsOk) {
    const links = sitemapUrls.filter(u => { try { return new URL(u).host === host; } catch { return false; } }).slice(0, 15);
    const lines = [`# ${name}`, "", `> ${d || "TODO: one-sentence summary of what you do and for whom"}`, "", "## Key pages", ""];
    for (const u of (links.length ? links : [base])) {
      const slug = new URL(u).pathname.replace(/\/+$/, "").split("/").pop().replace(/[-_]/g, " ");
      lines.push(`- [${slug ? slug.replace(/\b\w/g, c => c.toUpperCase()) : "Home"}](${u}): TODO short description`);
    }
    rep.snippets.push({ title: "llms.txt — save as /llms.txt at your site root (draft)", lang: "markdown", code: lines.join("\n") });
  }

  rep.score = rep.checks.reduce((s, c) => s + c.points, 0);
  rep.grade = rep.score >= 85 ? "A" : rep.score >= 70 ? "B" : rep.score >= 55 ? "C" : rep.score >= 40 ? "D" : "F";
  return rep;
}
