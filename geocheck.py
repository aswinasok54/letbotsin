#!/usr/bin/env python3
"""
geocheck — AI search readiness checker.

Audits a website for how visible it is to AI search engines and LLM crawlers
(ChatGPT, Claude, Perplexity, Gemini, ...) and prints a scored Markdown report.

Usage:
    python geocheck.py example.com
    python geocheck.py example.com another.com --out report.md
    python geocheck.py example.com --json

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

__version__ = "0.1.0"

USER_AGENT = f"geocheck/{__version__} (+https://github.com/aswinasok54/geocheck)"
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
    rep.checks.append(Check(
        "AI crawler access (robots.txt)",
        "pass" if not blocked_any else ("fail" if blocked_critical else "warn"),
        pts, 30,
        ("All AI crawlers allowed." if not blocked_any else f"Blocked: {', '.join(blocked_any)}.")
        + ("" if has_robots else " (No robots.txt found — everything allowed by default.)"),
        "" if not blocked_critical else
        "Allow AI *search* bots (OAI-SearchBot, Claude-SearchBot, PerplexityBot, Bingbot) "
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
        st, pts, d = "fail", 0, f"Only {words} words in the raw HTML ({p.scripts} scripts) — content likely rendered by JavaScript."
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
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check how ready a website is for AI search engines.")
    ap.add_argument("sites", nargs="+", help="Domains or URLs, e.g. example.com")
    ap.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    ap.add_argument("--out", help="Write the report to this file")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    reports = []
    for s in args.sites:
        print(f"Checking {s} …", file=sys.stderr)
        reports.append(check_site(s))

    if args.json:
        text = json.dumps([asdict(r) for r in reports], indent=2, ensure_ascii=False)
    else:
        text = "# geocheck report\n\n" + "\n---\n\n".join(to_markdown(r) for r in reports)
        if len(reports) > 1:
            text += "\n## Summary\n\n| Site | Score | Grade |\n|---|---|---|\n" + "\n".join(
                f"| {r.site} | {r.score} | {r.grade or '—'} |"
                for r in sorted(reports, key=lambda r: -r.score))
            text += "\n"

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Saved to {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
