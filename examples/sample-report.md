# Let Bots In report

## AI search readiness: https://good-example.com/

**Score: 95/100 · Grade A**

| | Check | Points | Details |
|---|---|---|---|
| ⚠️ | AI crawler access (robots.txt) | 25/30 | Blocked: GPTBot. |
| ✅ | llms.txt | 10/10 | Found (3 lines). |
| ✅ | XML sitemap | 5/5 | Found at https://good-example.com/sitemap.xml. |
| ✅ | Content readable without JavaScript | 20/20 | 405 words of text in the raw HTML. |
| ✅ | Structured data (JSON-LD) | 15/15 | Types: Organization, WebSite. |
| ✅ | Title & meta description | 10/10 | Title: "Acme Analytics – Product analytics for SaaS" |
| ✅ | Single H1 heading | 5/5 | H1: "Product analytics for SaaS teams" |
| ✅ | Canonical, language & Open Graph | 5/5 | All present. |

### AI crawler access

| Bot | Operator | Used for | Access |
|---|---|---|---|
| `GPTBot` | OpenAI | training | ❌ blocked |
| `OAI-SearchBot` | OpenAI | ChatGPT search | ✅ allowed |
| `ChatGPT-User` | OpenAI | live browsing | ✅ allowed |
| `ClaudeBot` | Anthropic | training | ✅ allowed |
| `Claude-SearchBot` | Anthropic | Claude search | ✅ allowed |
| `Claude-User` | Anthropic | live browsing | ✅ allowed |
| `PerplexityBot` | Perplexity | search index | ✅ allowed |
| `Perplexity-User` | Perplexity | live browsing | ✅ allowed |
| `Google-Extended` | Google | Gemini / AI training | ✅ allowed |
| `Applebot-Extended` | Apple | Apple Intelligence | ✅ allowed |
| `CCBot` | Common Crawl | open dataset used by many LLMs | ✅ allowed |
| `Bingbot` | Microsoft | Bing index (feeds Copilot & ChatGPT search) | ✅ allowed |

---

## AI search readiness: https://spa-example.com/

**Score: 20/100 · Grade F**

| | Check | Points | Details |
|---|---|---|---|
| ❌ | AI crawler access (robots.txt) | 17/30 | Blocked: GPTBot, OAI-SearchBot, PerplexityBot. |
| ⚠️ | llms.txt | 0/10 | No /llms.txt file. |
| ⚠️ | XML sitemap | 0/5 | No sitemap found in robots.txt or /sitemap.xml. |
| ❌ | Content readable without JavaScript | 0/20 | Only 1 word in the raw HTML (2 scripts) — content likely rendered by JavaScript. |
| ❌ | Structured data (JSON-LD) | 0/15 | No JSON-LD found. |
| ⚠️ | Title & meta description | 3/10 | Title is 3 chars (aim for 15–65); missing meta description. |
| ⚠️ | Single H1 heading | 0/5 | 2 H1 tags found. |
| ⚠️ | Canonical, language & Open Graph | 0/5 | Missing: canonical, html lang, og:title. |

### AI crawler access

| Bot | Operator | Used for | Access |
|---|---|---|---|
| `GPTBot` | OpenAI | training | ❌ blocked |
| `OAI-SearchBot` | OpenAI | ChatGPT search | ❌ blocked |
| `ChatGPT-User` | OpenAI | live browsing | ✅ allowed |
| `ClaudeBot` | Anthropic | training | ✅ allowed |
| `Claude-SearchBot` | Anthropic | Claude search | ✅ allowed |
| `Claude-User` | Anthropic | live browsing | ✅ allowed |
| `PerplexityBot` | Perplexity | search index | ❌ blocked |
| `Perplexity-User` | Perplexity | live browsing | ✅ allowed |
| `Google-Extended` | Google | Gemini / AI training | ✅ allowed |
| `Applebot-Extended` | Apple | Apple Intelligence | ✅ allowed |
| `CCBot` | Common Crawl | open dataset used by many LLMs | ✅ allowed |
| `Bingbot` | Microsoft | Bing index (feeds Copilot & ChatGPT search) | ✅ allowed |

### Top fixes

- **Content readable without JavaScript** — Most AI crawlers don't run JavaScript. Use server-side rendering or static generation for key content.
- **Structured data (JSON-LD)** — Add Organization/Person + WebSite schema on the homepage, and Article/FAQPage on content pages, so AI models can identify who you are and what you offer.
- **AI crawler access (robots.txt)** — Allow AI search bots (OAI-SearchBot, Claude-SearchBot, PerplexityBot, Bingbot) even if you block training bots — otherwise you can't be cited in AI answers.
- **llms.txt** — Add a /llms.txt with a short Markdown summary of the site and links to your most important pages (see llmstxt.org).
- **Title & meta description** — Write a clear title and a one-sentence description of what you do — AI engines often quote these directly.
- **XML sitemap** — Publish a sitemap.xml and reference it in robots.txt.
- **Single H1 heading** — Use exactly one H1 that states the page's main topic.
- **Canonical, language & Open Graph** — Add a canonical link, <html lang>, and Open Graph tags.

### Copy-paste fixes

**robots.txt — remove the Disallow rules for these bots and use this instead**

```text
User-agent: OAI-SearchBot
Allow: /

User-agent: PerplexityBot
Allow: /
```

**robots.txt — point crawlers to your sitemap**

```text
Sitemap: https://spa-example.com/sitemap.xml
```

**JSON-LD — paste inside <head> on your homepage**

```html
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Organization",
  "name": "App",
  "url": "https://spa-example.com/",
  "description": "TODO: one sentence on what you do",
  "logo": "https://spa-example.com/logo.png",
  "sameAs": [
    "https://www.linkedin.com/company/TODO"
  ]
}
</script>
```

**llms.txt — save as /llms.txt at your site root (draft)**

```markdown
# App

> TODO: one-sentence summary of what you do and for whom

## Key pages

- [Home](https://spa-example.com/): TODO short description
```


## Summary

| Site | Score | Grade |
|---|---|---|
| https://good-example.com/ | 95 | A |
| https://spa-example.com/ | 20 | F |
