#!/usr/bin/env python3
"""
Let Bots In (letbotsin) — AI search readiness checker.

Audits a website for how visible it is to AI search engines and LLM crawlers
(ChatGPT, Claude, Perplexity, Gemini, ...) and prints a scored Markdown report.

Usage:
    python letbotsin.py example.com
    python letbotsin.py example.com another.com --out report.md
    python letbotsin.py example.com --json

Standard library only. No API keys.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field, asdict
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

__version__ = "0.2.0"

USER_AGENT = f"letbotsin/{__version__} (+https://github.com/aswinasok54/letbotsin)"
TIMEOUT = 15

# AI crawlers worth checking. (user-agent token, operator, purpose)
AI_BOTS = [
    ("GPTBot", "OpenAI", "training"),
    ("OAI-SearchBot", "OpenAI", "ChatGPT search"),
    ("ChatGPT-User", "OpenAI", "live browsing"),
    ("ClaudeBot", "Anthropic", "training"),
    ("Claude-SearchBot", "Anthropic", "Claude search"),
    ("Claude-User", "Anthropic", "live browsing"),
    ("PerplexityBot", "Perplexity", "search index"),
    ("Perplexity-User", "Perplexity", "live browsing"),
    ("Google-Extended", "Google", "Gemini / AI training"),
    ("Applebot-Extended", "Apple", "Apple Intelligence"),
    ("CCBot", "Common Crawl", "open dataset used by many LLMs"),
    ("Bingbot", "Microsoft", "Bing index (feeds Copilot & ChatGPT search)"),
]
# Bots whose access directly drives citations in AI answers.
SEARCH_CRITICAL = {"OAI-SearchBot", "Claude-SearchBot", "PerplexityBot", "Bingbot", "ChatGPT-User"}


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #

@dataclass
class Response:
    url: str
    status: int
    content_type: str
    body: str


def fetch(url: str) -> Response | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read(3_000_000)
            charset = r.headers.get_content_charset() or "utf-8"
            return Response(r.geturl(), r.status, r.headers.get("Content-Type", ""),
                            raw.decode(charset, errors="replace"))
    except urllib.error.HTTPError as e:
        return Response(url, e.code, e.headers.get("Content-Type", "") if e.headers else "", "")
    except Exception:
        return None


def normalise(target: str) -> str:
    if not re.match(r"^https?://", target):
        target = "https://" + target
    p = urlparse(target)
    return f"{p.scheme}://{p.netloc}/"


# --------------------------------------------------------------------------- #
# HTML parsing
# --------------------------------------------------------------------------- #

class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang = ""
        self.title = ""
        self.meta: dict[str, str] = {}
        self.canonical = ""
        self.h1: list[str] = []
        self.jsonld: list[str] = []
        self.scripts = 0
        self.text_parts: list[str] = []
        self.img_total = 0
        self.img_no_alt = 0
        self._stack: list[str] = []
        self._buf = ""

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "")
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key:
                self.meta[key] = a.get("content", "")
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.canonical = a.get("href", "")
        elif tag == "img":
            self.img_total += 1
            if not a.get("alt", "").strip():
                self.img_no_alt += 1
        elif tag == "script":
            self.scripts += 1
            if a.get("type", "").lower() == "application/ld+json":
                tag = "jsonld"
        if tag in ("title", "h1", "jsonld", "script", "style", "noscript"):
            self._stack.append(tag)
            self._buf = ""

    def handle_endtag(self, tag):
        if not self._stack:
            return
        top = self._stack[-1]
        if tag == top or (tag == "script" and top == "jsonld"):
            self._stack.pop()
            if top == "title":
                self.title = self._buf.strip()
            elif top == "h1":
                self.h1.append(" ".join(self._buf.split()))
            elif top == "jsonld":
                self.jsonld.append(self._buf)
            self._buf = ""

    def handle_data(self, data):
        if self._stack:
            self._buf += data
            if self._stack[-1] in ("h1",):
                self.text_parts.append(data)
        else:
            self.text_parts.append(data)

    @property
    def visible_words(self) -> int:
        return len(re.findall(r"\w+", " ".join(self.text_parts)))


def schema_types(blocks: list[str]) -> tuple[list[str], int]:
    """Return (@type values, number of invalid JSON-LD blocks)."""
    types: list[str] = []
    bad = 0

    def walk(node):
        if isinstance(node, dict):
            t = node.get("@type")
            if isinstance(t, str):
                types.append(t)
            elif isinstance(t, list):
                types.extend(str(x) for x in t)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for b in blocks:
        try:
            walk(json.loads(b))
        except json.JSONDecodeError:
            bad += 1
    return sorted(set(types)), bad


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #

@dataclass
class Check:
    name: str
    status: str          # pass | warn | fail
    points: int
    max_points: int
    detail: str
    fix: str = ""


@dataclass
class Report:
    site: str
    score: int = 0
    grade: str = ""
    checks: list[Check] = field(default_factory=list)
    bots: list[dict] = field(default_factory=list)
    snippets: dict = field(default_factory=dict)   # ready-to-paste fixes
    error: str = ""


def check_site(target: str) -> Report:
    base = normalise(target)
    rep = Report(site=base)

    home = fetch(base)
    if home is None or home.status >= 400:
        rep.error = f"Could not load homepage ({home.status if home else 'no response'})."
        return rep
    base = normalise(home.url)  # follow redirects (e.g. to www.)
    rep.site = base

    # --- robots.txt & AI crawler access (30) --------------------------------
    robots = fetch(urljoin(base, "/robots.txt"))
    rp = urllib.robotparser.RobotFileParser()
    has_robots = bool(robots and robots.status == 200 and "html" not in robots.content_type)
    rp.parse(robots.body.splitlines() if has_robots else [])
    blocked_critical, blocked_any = [], []
    for ua, op, purpose in AI_BOTS:
        allowed = rp.can_fetch(ua, base)
        rep.bots.append({"bot": ua, "operator": op, "purpose": purpose, "allowed": allowed})
        if not allowed:
            blocked_any.append(ua)
            if ua in SEARCH_CRITICAL:
                blocked_critical.append(ua)
    crit_total = len(SEARCH_CRITICAL)
    pts = round(20 * (crit_total - len(blocked_critical)) / crit_total)
    pts += 10 if not [b for b in blocked_any if b not in SEARCH_CRITICAL] else 5
    if blocked_critical:
        rep.snippets["robots.txt — remove the Disallow rules for these bots and use this instead"] = (
            "text", "\n\n".join(f"User-agent: {b}\nAllow: /" for b in blocked_critical))
    rep.checks.append(Check(
        "AI crawler access (robots.txt)",
        "pass" if not blocked_any else ("fail" if blocked_critical else "warn"),
        pts, 30,
        ("All AI crawlers allowed." if not blocked_any else f"Blocked: {', '.join(blocked_any)}.")
        + ("" if has_robots else " (No robots.txt found — everything allowed by default.)"),
        "" if not blocked_critical else
        "Allow AI search bots (OAI-SearchBot, Claude-SearchBot, PerplexityBot, Bingbot) "
        "even if you block training bots — otherwise you can't be cited in AI answers.",
    ))

    # --- llms.txt (10) -------------------------------------------------------
    llms = fetch(urljoin(base, "/llms.txt"))
    ok = bool(llms and llms.status == 200 and "html" not in llms.content_type.lower()
              and llms.body.strip())
    rep.checks.append(Check(
        "llms.txt", "pass" if ok else "warn", 10 if ok else 0, 10,
        f"Found ({len(llms.body.splitlines())} lines)." if ok else "No /llms.txt file.",
        "" if ok else "Add a /llms.txt with a short Markdown summary of the site and links "
                      "to your most important pages (see llmstxt.org).",
    ))

    # --- sitemap (5) ---------------------------------------------------------
    sitemaps = rp.site_maps() or [urljoin(base, "/sitemap.xml")]
    sm = fetch(sitemaps[0])
    ok = bool(sm and sm.status == 200 and ("<urlset" in sm.body or "<sitemapindex" in sm.body))
    sitemap_urls = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sm.body) if ok else []
    if not ok:
        rep.snippets["robots.txt — point crawlers to your sitemap"] = (
            "text", f"Sitemap: {urljoin(base, '/sitemap.xml')}")
    rep.checks.append(Check(
        "XML sitemap", "pass" if ok else "warn", 5 if ok else 0, 5,
        f"Found at {sitemaps[0]}." if ok else "No sitemap found in robots.txt or /sitemap.xml.",
        "" if ok else "Publish a sitemap.xml and reference it in robots.txt.",
    ))

    # --- page-level checks ---------------------------------------------------
    p = PageParser()
    p.feed(home.body)

    # Content visible without JavaScript (20)
    words = p.visible_words
    if words >= 300:
        st, pts, d = "pass", 20, f"{words} words of text in the raw HTML."
    elif words >= 100:
        st, pts, d = "warn", 10, f"Only {words} words in the raw HTML."
    else:
        st, pts, d = "fail", 0, f"Only {words} word{'' if words == 1 else 's'} in the raw HTML ({p.scripts} scripts) — content likely rendered by JavaScript."
    rep.checks.append(Check(
        "Content readable without JavaScript", st, pts, 20, d,
        "" if st == "pass" else "Most AI crawlers don't run JavaScript. Use server-side "
                                "rendering or static generation for key content.",
    ))

    # Structured data (15)
    types, bad = schema_types(p.jsonld)
    useful = {"Organization", "LocalBusiness", "Person", "WebSite", "Product", "SoftwareApplication",
              "Article", "BlogPosting", "FAQPage", "HowTo", "Service", "BreadcrumbList"}
    hits = [t for t in types if t in useful]
    if hits and not bad:
        st, pts = "pass", 15
    elif types:
        st, pts = "warn", 8
    else:
        st, pts = "fail", 0
    rep.checks.append(Check(
        "Structured data (JSON-LD)", st, pts, 15,
        (f"Types: {', '.join(types)}." if types else "No JSON-LD found.")
        + (f" {bad} block(s) contain invalid JSON." if bad else ""),
        "" if st == "pass" else "Add Organization/Person + WebSite schema on the homepage, "
                                "and Article/FAQPage on content pages, so AI models can "
                                "identify who you are and what you offer.",
    ))

    # Title & meta description (10)
    desc = p.meta.get("description", "")
    issues = []
    if not p.title:
        issues.append("missing <title>")
    elif not 15 <= len(p.title) <= 65:
        issues.append(f"title is {len(p.title)} chars (aim for 15–65)")
    if not desc:
        issues.append("missing meta description")
    elif not 50 <= len(desc) <= 165:
        issues.append(f"meta description is {len(desc)} chars (aim for 50–165)")
    pts = 10 - 5 * sum(1 for i in issues if i.startswith("missing")) - 2 * sum(
        1 for i in issues if not i.startswith("missing"))
    rep.checks.append(Check(
        "Title & meta description", "pass" if not issues else ("fail" if pts <= 0 else "warn"),
        max(pts, 0), 10, "; ".join(issues).capitalize() + "." if issues else f'Title: "{p.title}"',
        "" if not issues else "Write a clear title and a one-sentence description of what you do — "
                              "AI engines often quote these directly.",
    ))

    # Single clear H1 (5)
    ok = len(p.h1) == 1 and p.h1[0]
    rep.checks.append(Check(
        "Single H1 heading", "pass" if ok else "warn", 5 if ok else 0, 5,
        f'H1: "{p.h1[0][:80]}"' if ok else f"{len(p.h1)} H1 tags found.",
        "" if ok else "Use exactly one H1 that states the page's main topic.",
    ))

    # Canonical, lang, Open Graph (5)
    misses = [n for n, v in (("canonical", p.canonical), ("html lang", p.lang),
                             ("og:title", p.meta.get("og:title"))) if not v]
    rep.checks.append(Check(
        "Canonical, language & Open Graph", "pass" if not misses else "warn",
        5 - 2 * len(misses) if len(misses) < 3 else 0, 5,
        "All present." if not misses else f"Missing: {', '.join(misses)}.",
        "" if not misses else "Add a canonical link, <html lang>, and Open Graph tags.",
    ))

    name = (p.meta.get("og:site_name") or re.split(r"\s[|–—-]\s", p.title)[0] or urlparse(base).netloc).strip()
    desc = p.meta.get("description") or p.meta.get("og:description") or ""
    if not any(t in types for t in ("Organization", "LocalBusiness", "Person")):
        org = {"@context": "https://schema.org", "@type": "Organization", "name": name, "url": base,
               "description": desc or "TODO: one sentence on what you do",
               "logo": urljoin(base, "/logo.png"), "sameAs": ["https://www.linkedin.com/company/TODO"]}
        rep.snippets["JSON-LD — paste inside <head> on your homepage"] = (
            "html", '<script type="application/ld+json">\n' + json.dumps(org, indent=2, ensure_ascii=False) + "\n</script>")
    if not any(c.name == "llms.txt" and c.status == "pass" for c in rep.checks):
        links = [u for u in sitemap_urls if urlparse(u).netloc == urlparse(base).netloc][:15] or [base]
        lines = [f"# {name}", "", f"> {desc or 'TODO: one-sentence summary of what you do and for whom'}", "",
                 "## Key pages", ""]
        for u in links:
            slug = urlparse(u).path.strip("/").split("/")[-1].replace("-", " ").replace("_", " ")
            lines.append(f"- [{slug.title() or 'Home'}]({u}): TODO short description")
        rep.snippets["llms.txt — save as /llms.txt at your site root (draft)"] = ("markdown", "\n".join(lines))

    rep.score = sum(c.points for c in rep.checks)
    rep.grade = ("A" if rep.score >= 85 else "B" if rep.score >= 70 else
                 "C" if rep.score >= 55 else "D" if rep.score >= 40 else "F")
    return rep


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #

ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌"}


def to_markdown(rep: Report) -> str:
    out = [f"## AI search readiness: {rep.site}\n"]
    if rep.error:
        return out[0] + f"\n**Error:** {rep.error}\n"
    out.append(f"**Score: {rep.score}/100 · Grade {rep.grade}**\n")
    out.append("| | Check | Points | Details |\n|---|---|---|---|")
    for c in rep.checks:
        out.append(f"| {ICON[c.status]} | {c.name} | {c.points}/{c.max_points} | {c.detail} |")
    out.append("\n### AI crawler access\n")
    out.append("| Bot | Operator | Used for | Access |\n|---|---|---|---|")
    for b in rep.bots:
        out.append(f"| `{b['bot']}` | {b['operator']} | {b['purpose']} | "
                   f"{'✅ allowed' if b['allowed'] else '❌ blocked'} |")
    fixes = [c for c in rep.checks if c.fix]
    if fixes:
        out.append("\n### Top fixes\n")
        for c in sorted(fixes, key=lambda c: c.points - c.max_points):
            out.append(f"- **{c.name}** — {c.fix}")
    if rep.snippets:
        out.append("\n### Copy-paste fixes\n")
        for title, (lang, code) in rep.snippets.items():
            out.append(f"**{title}**\n\n```{lang}\n{code}\n```\n")
    return "\n".join(out) + "\n"


DEFAULT_CTA_URL = "https://aswinasok.com/#book"
DEFAULT_CTA_TEXT = "Book a free, no-frills strategy call"

THEMES = {
    # Default: terminal look (black, off-white, one yellow accent, monospace)
    "dark": {"page": "#000000", "card": "#000000", "panel": "#0B0B0B", "fg": "#F2F2F2", "dim": "#8C8C8C",
             "line": "#2A2A2A", "mark": "#F5D547", "on_mark": "#000000", "fail": "#E5484D"},
    # Light: safer for clients whose email apps recolour dark emails
    "light": {"page": "#F4F4F4", "card": "#FFFFFF", "panel": "#F5F5F5", "fg": "#111111", "dim": "#666666",
              "line": "#E5E5E5", "mark": "#111111", "on_mark": "#FFFFFF", "fail": "#C62828"},
}


def to_html(reports: list[Report], cta_url: str = DEFAULT_CTA_URL, cta_text: str = DEFAULT_CTA_TEXT,
            theme: str = "dark") -> str:
    """Self-contained, email-safe HTML (tables + inline styles), with a CTA button."""
    from html import escape as e
    t = THEMES.get(theme, THEMES["dark"])
    mono = "font-family:'JetBrains Mono',ui-monospace,'SF Mono',Menlo,Consolas,monospace;"
    tag_color = {"pass": t["dim"], "warn": t["mark"] if theme == "dark" else "#B7791F", "fail": t["fail"]}

    def tag(status):
        return (f'<span style="{mono}font-size:12px;font-weight:700;color:{tag_color[status]};'
                f'white-space:nowrap">[{status.upper()}]</span>')

    def label(text):
        return (f'<p style="{mono}font-size:12px;letter-spacing:.08em;text-transform:uppercase;'
                f'color:{t["dim"]};margin:32px 0 10px">// {e(text)}</p>')

    blocks = []
    for r in reports:
        if r.error:
            blocks.append(f'<p style="{mono}font-size:16px;font-weight:700;color:{t["fg"]};margin:36px 0 6px">'
                          f'&gt; {e(r.site)}</p><p style="{mono}font-size:13px;color:{t["fail"]}">'
                          f'[ERROR] {e(r.error)}</p>')
            continue
        rows = "".join(
            f'<tr><td valign="top" style="padding:12px 10px 12px 0;border-bottom:1px solid {t["line"]};width:58px">{tag(c.status)}</td>'
            f'<td style="padding:12px 0;border-bottom:1px solid {t["line"]};{mono}font-size:13px;line-height:1.5">'
            f'<span style="color:{t["fg"]};font-weight:700">{e(c.name)}</span><br>'
            f'<span style="color:{t["dim"]}">{e(c.detail)}</span></td>'
            f'<td valign="top" style="padding:12px 0 12px 10px;border-bottom:1px solid {t["line"]};{mono}font-size:13px;'
            f'color:{t["fg"]};text-align:right;white-space:nowrap">{c.points}/{c.max_points}</td></tr>'
            for c in r.checks)
        fixes = "".join(
            f'<tr><td valign="top" style="{mono}font-size:13px;color:{t["mark"] if theme == "dark" else t["fg"]};'
            f'font-weight:700;padding:0 10px 10px 0;width:24px">{i:02d}</td>'
            f'<td style="{mono}font-size:13px;line-height:1.55;color:{t["dim"]};padding:0 0 10px">'
            f'<span style="color:{t["fg"]};font-weight:700">{e(c.name)}.</span> {e(c.fix)}</td></tr>'
            for i, c in enumerate(sorted([c for c in r.checks if c.fix], key=lambda c: c.points - c.max_points), 1))
        snippets = "".join(
            f'<p style="{mono}font-size:13px;font-weight:700;color:{t["fg"]};margin:18px 0 6px">{e(title)}</p>'
            f'<pre style="{mono}font-size:12px;line-height:1.5;background:{t["panel"]};color:{t["fg"]};'
            f'border:1px solid {t["line"]};padding:14px;white-space:pre-wrap;word-break:break-word;margin:0">{e(code)}</pre>'
            for title, (_, code) in r.snippets.items())
        blocked = [b["bot"] for b in r.bots if not b["allowed"]]
        blocks.append(f"""
<p style="{mono}font-size:16px;font-weight:700;color:{t["fg"]};margin:40px 0 14px">&gt; {e(r.site)}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 8px"><tr>
 <td style="background:{t["mark"]};color:{t["on_mark"]};{mono}font-size:30px;font-weight:800;padding:10px 18px">{r.grade}</td>
 <td style="padding-left:16px;{mono}font-size:13px;color:{t["dim"]}"><span style="font-size:24px;font-weight:800;color:{t["fg"]}">{r.score}/100</span><br>AI search readiness</td>
</tr></table>
{label("checks")}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;border-top:1px solid {t["line"]}">{rows}</table>
<p style="{mono}font-size:12px;color:{t["dim"]};margin:12px 0 0">AI crawlers blocked: <span style="color:{t["fail"] if blocked else t["fg"]}">{e(', '.join(blocked)) if blocked else 'none'}</span></p>
{(label("fix these first") + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{fixes}</table>') if fixes else ''}
{(label("copy-paste fixes") + snippets) if snippets else ''}""")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="{'dark' if theme == 'dark' else 'light'}"><meta name="supported-color-schemes" content="{'dark' if theme == 'dark' else 'light'}">
<title>AI search readiness report</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700;800&display=swap" rel="stylesheet">
</head>
<body style="margin:0;background:{t["page"]}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{t["page"]}"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;background:{t["card"]};border:1px solid {t["line"]}">
<tr><td style="padding:32px 28px 12px">
<p style="{mono}font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:{t["dim"]};margin:0">$ letbotsin --report</p>
<h1 style="{mono}font-size:24px;line-height:1.3;font-weight:800;margin:10px 0 10px;color:{t["fg"]}">Is your site visible to <span style="{'color:' + t['mark'] if theme == 'dark' else 'text-decoration:underline'}">AI search</span>?</h1>
<p style="{mono}font-size:13px;color:{t["dim"]};line-height:1.6;margin:0">How ready your site is to be crawled, understood and cited by ChatGPT, Perplexity, Claude and Gemini, plus the fixes that matter most.</p>
{"".join(blocks)}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:40px;background:{t["panel"]};border:1px solid {t["line"]}">
<tr><td style="padding:24px">
<p style="{mono}font-size:15px;font-weight:700;margin:0 0 8px;color:{t["fg"]}">Want help turning this into AI citations?</p>
<p style="{mono}font-size:13px;line-height:1.6;color:{t["dim"]};margin:0 0 20px">30 minutes. No pitch deck, no obligation. We go through your report and agree on the 3 changes worth making first.</p>
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="background:{t["mark"]};border:1px solid {t["mark"]}">
<a href="{e(cta_url)}" style="display:inline-block;padding:13px 20px;{mono}font-size:14px;font-weight:700;color:{t["on_mark"]};text-decoration:none">{e(cta_text)} &rarr;</a>
</td></tr></table>
</td></tr></table>
<p style="{mono}font-size:11px;color:{t["dim"]};margin:28px 0 8px">generated with <a href="https://github.com/aswinasok54/letbotsin" style="color:{t["dim"]}">Let Bots In</a></p>
</td></tr></table></td></tr></table></body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check how ready a website is for AI search engines.")
    ap.add_argument("sites", nargs="+", help="Domains or URLs, e.g. example.com")
    ap.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    ap.add_argument("--out", help="Write the report to this file")
    ap.add_argument("--html", metavar="FILE", help="Also write an email-ready HTML report to FILE")
    ap.add_argument("--cta-url", default=DEFAULT_CTA_URL, help="Booking link for the HTML report's button")
    ap.add_argument("--cta-text", default=DEFAULT_CTA_TEXT, help="Button text for the HTML report")
    ap.add_argument("--theme", choices=["dark", "light"], default="dark", help="HTML report theme (default: dark)")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    reports = []
    for s in args.sites:
        print(f"Checking {s} …", file=sys.stderr)
        reports.append(check_site(s))

    if args.json:
        text = json.dumps([asdict(r) for r in reports], indent=2, ensure_ascii=False)
    else:
        text = "# Let Bots In report\n\n" + "\n---\n\n".join(to_markdown(r) for r in reports)
        if len(reports) > 1:
            text += "\n## Summary\n\n| Site | Score | Grade |\n|---|---|---|\n" + "\n".join(
                f"| {r.site} | {r.score} | {r.grade or '—'} |"
                for r in sorted(reports, key=lambda r: -r.score))
            text += "\n"

    if args.html:
        with open(args.html, "w", encoding="utf-8") as f:
            f.write(to_html(reports, args.cta_url, args.cta_text, args.theme))
        print(f"HTML report saved to {args.html}", file=sys.stderr)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Saved to {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
