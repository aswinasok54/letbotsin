# Let Bots In — is your website letting AI search in?

More and more buyers ask ChatGPT, Perplexity, Claude or Gemini instead of Google. If those engines can't crawl, read or understand your site, you don't get cited, even if you rank well in classic SEO.

**Let Bots In** (`letbotsin`) is a small command-line tool that audits a website for **GEO (Generative Engine Optimization)** readiness. In about 5 seconds you get a scored report and **copy-paste fixes**: robots.txt rules, a JSON-LD block and an `llms.txt` draft built from your sitemap.

```bash
python letbotsin.py yourdomain.com
```

No API keys. No dependencies. No signup. Just Python 3.9+.

> Block AI *training* bots if you want to. But let the AI *search* bots in, or you won't be cited in AI answers.

---

## What it checks

| Check | Why it matters for AI search | Points |
|---|---|---|
| **AI crawler access** | Parses `robots.txt` for 12 AI bots (GPTBot, OAI-SearchBot, ClaudeBot, Claude-SearchBot, PerplexityBot, Google-Extended, CCBot, Bingbot …). Blocking the *search* bots means you can't be cited in answers. | 30 |
| **Content without JavaScript** | Most AI crawlers don't execute JS. A React/Vue site with an empty HTML shell looks blank to them. | 20 |
| **Structured data (JSON-LD)** | Organization, Person, Product, Article, FAQPage schema help models understand *who you are* and *what you offer*. | 15 |
| **llms.txt** | The emerging [llms.txt](https://llmstxt.org) standard: a Markdown map of your site written for LLMs. | 10 |
| **Title & meta description** | Often quoted directly in AI answers and link previews. | 10 |
| **XML sitemap** | Helps crawlers discover all your pages. | 5 |
| **Single H1** | Clear topical signal for the page. | 5 |
| **Canonical, lang, Open Graph** | Avoids duplicate-content confusion and gives clean previews. | 5 |

Score → grade: **A** ≥ 85 · **B** ≥ 70 · **C** ≥ 55 · **D** ≥ 40 · **F** below.

## Example output

```
## AI search readiness: https://spa-example.com/

Score: 20/100 · Grade F

| ❌ | AI crawler access (robots.txt)       | 17/30 | Blocked: GPTBot, OAI-SearchBot, PerplexityBot. |
| ❌ | Content readable without JavaScript  |  0/20 | Only 1 words in the raw HTML — content likely rendered by JavaScript. |
| ❌ | Structured data (JSON-LD)            |  0/15 | No JSON-LD found. |
| ⚠️ | llms.txt                             |  0/10 | No /llms.txt file. |
...

### Top fixes
- Content readable without JavaScript — Use server-side rendering or static generation for key content.
- Structured data — Add Organization/Person + WebSite schema on the homepage …
- AI crawler access — Allow AI *search* bots even if you block training bots …
```

### Copy-paste fixes

Every failed check comes with a fix you can paste straight in. For example, an `llms.txt` draft built from your sitemap, or this Organization schema filled in from your page:

```html
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Organization",
  "name": "Your Company",
  "url": "https://yoursite.com/",
  "description": "…taken from your meta description…"
}
</script>
```

Full samples: [Markdown](examples/sample-report.md) · [HTML, dark](examples/sample-report.html) · [HTML, light](examples/sample-report-light.html)

## Web version

Don't want to use a terminal? The same checks run in the browser: enter a URL, get the report and the copy-paste fixes. The code is in [`web/`](web/) (a Cloudflare Worker).

## Usage

```bash
# Single site
python letbotsin.py example.com

# Compare competitors — adds a ranked summary table
python letbotsin.py yoursite.com competitor1.com competitor2.com

# Save as Markdown (paste into Notion, a client doc, a GitHub issue …)
python letbotsin.py example.com --out report.md

# Email-ready HTML report with a call-to-action button
python letbotsin.py example.com --html report.html \
  --cta-url "https://calendly.com/you/strategy-call" \
  --cta-text "Book a free audit walkthrough" \
  --theme light            # default is dark

# JSON for dashboards or spreadsheets
python letbotsin.py example.com --json > report.json
```

### HTML report

`--html` creates a self-contained, email-safe report (tables and inline styles only, so it renders in Gmail and Outlook). It includes a grade badge, the prioritised fixes, code snippets and a call-to-action button. Point the button anywhere with `--cta-url`. You can send it to a client after a call or attach it to a proposal.

Two themes: **dark** (default; terminal style, monospace, one yellow accent) and **light** (for email apps that recolour dark emails).

![HTML report call-to-action](examples/html-report-cta.png)

## Who it's for

- **Marketers & SEOs** running a quick GEO audit before a client call
- **Founders** checking whether their new site is blocking AI crawlers by accident (common with default Cloudflare / CMS settings)
- **Agencies** benchmarking a client against competitors

## Limitations

- Checks the **homepage only** (v0.1). Multi-page crawling is on the roadmap.
- It measures *technical readiness*, not whether AI engines actually mention you. That's a separate question about brand visibility and content.
- `robots.txt` rules are checked against the homepage path. Firewall or CDN-level bot blocking (e.g. Cloudflare's "Block AI bots") isn't detected yet.

## Roadmap

- [ ] Crawl top N pages from the sitemap
- [ ] Detect Cloudflare / WAF bot blocking by testing real AI user-agents
- [x] `llms.txt` draft from the sitemap
- [x] HTML report with call-to-action
- [ ] Web version: enter a URL, get the report by email (double opt-in)
- [ ] README score badge
- [ ] FAQ / question-style heading detection (answer-friendly content)

## About

Built by [Aswin Asok](https://aswinasok.com), a digital marketer working on SEO, content and AI search visibility.
Want a full GEO audit for your startup? [Book a free strategy call](https://aswinasok.com).

MIT licensed. PRs and ideas welcome.
