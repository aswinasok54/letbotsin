# Let Bots In: web version

The same checks as the CLI, running as a Cloudflare Worker. Visitors enter a URL and get the report in the browser. No signup, no email, nothing stored.

- `GET /`: standalone checker page (supports `?url=example.com` for shareable links)
- `GET /api/check?url=example.com`: JSON report (used by the widget on aswinasok.com)
- `GET /api/health`: health check

## Deploy (one-time setup)

1. In the Cloudflare dashboard go to **Workers & Pages → Create → Import a repository**.
2. Connect GitHub and pick **aswinasok54/letbotsin**.
3. Set:
   - **Project name:** `letbotsin` (must match `name` in `wrangler.jsonc`)
   - **Root directory:** `/web`
   - **Build command:** leave empty
   - **Deploy command:** `npx wrangler deploy`
4. Click **Deploy**. The checker goes live at `https://letbotsin.<your-subdomain>.workers.dev`.

Every push to `main` deploys automatically after that.

## Settings

| Setting | Where | Default |
|---|---|---|
| `ALLOWED_ORIGINS` | `wrangler.jsonc` → `vars` | `https://aswinasok.com,https://www.aswinasok.com` |
| Rate limit | `wrangler.jsonc` → `ratelimits` | 10 checks per minute per visitor IP |
| Result cache | `src/index.js` | 10 minutes per site |

## Local development

```bash
cd web
npm install
npx wrangler dev --var ALLOWED_ORIGINS:"*"
# open http://localhost:8787/?url=example.com
```

## Privacy

The Worker sees the URL that's entered and the visitor's IP (only for the rate limit). It doesn't store either one. Results are cached per site for 10 minutes.
