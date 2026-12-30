# Abhi Portfolio

Server-rendered portfolio and AI chat interface for Abhishek Sharma, built with FastAPI, Jinja2, and vanilla CSS/JavaScript. The app runs locally with Python 3.12 and has no external service requirement for startup. Live chat can use shared Upstash Redis REST storage for M5 rate limits, provider-attempt quota, concurrency leases, and FAQ response caching.

## Local development

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
cp .env.example .env
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000`. An OpenRouter API key is optional; without `OPENROUTER_API_KEY`, the app still starts and `/api/health/ready` reports `llm: not_configured`.

The `/chat` interface is wired to `POST /api/chat` with SSE streaming, safe Markdown rendering, bounded `sessionStorage` history, and stop/retry/regenerate/clear controls. It stays unavailable while `CHAT_API_ENABLED=false` (the default).

Voice input uses the browser's `SpeechRecognition`/`webkitSpeechRecognition` API and places the transcript into the normal editable composer; the site does not record or store audio. The browser's speech provider may process microphone audio, as disclosed on the page. Browsers without speech recognition keep the text input and show a fallback notice, and microphone permission is allowed only on `/chat` through `Permissions-Policy`.

```bash
pytest
ruff check app tests
ruff format --check app tests
```

`pytest` includes the headless Chromium browser tests in `tests/e2e/`; they use a mocked streaming provider and a mocked voice recognition provider for deterministic checks, and make no real OpenRouter or speech-service calls. Install Chromium once with `python -m playwright install chromium` before running them.

## Configuration

Copy `.env.example` to `.env` for local development. Never commit real environment files or API keys.

| Variable | Local default | Vercel production |
| --- | --- | --- |
| `APP_ENV` | `development` | `production` |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated Vercel/custom hostnames, no scheme |
| `ENABLE_DOCS` | auto (`true` outside production) | `false` (recommended) |
| `OPENROUTER_API_KEY` | empty | Secret; required only for LLM responses |
| `OPENROUTER_MODEL` | `particle-ai/particle-1:free` | Optional; must be an explicit `:free` model ID or `openrouter/free` |
| `OPENROUTER_FALLBACK_MODELS` | `nvidia/nemotron-3-ultra-550b-a55b:free,nvidia/nemotron-3.5-super-vl:free` | Optional comma-separated `:free` model IDs |
| `OPENROUTER_TOTAL_TIMEOUT` | `45.0` | Optional; keep at or below function timeout |
| `OPENROUTER_MAX_TOKENS` | `1000` | Output token cap; kept within the existing total timeout budget |
| `CHAT_API_ENABLED` | `false` | Safety gate for `POST /api/chat`; enable only after Upstash Redis is configured and verified in production |
| `GITHUB_USERNAME` | `Abhishrmpy` | Optional GitHub login for contribution activity |
| `GITHUB_TOKEN` | empty | Optional secret; GitHub GraphQL token with `read:user` for contribution activity |
| `GITHUB_CACHE_TTL` | `1800` | Optional GitHub activity cache TTL in seconds |
| `UPSTASH_REDIS_REST_URL` | empty | Upstash Redis REST URL from the database Connect/REST API section |
| `UPSTASH_REDIS_REST_TOKEN` | empty | Upstash standard token (not read-only), stored as a secret |
| `UPSTASH_REDIS_TIMEOUT_SECONDS` | `5.0` | Timeout for each Upstash REST request |
| `TRUST_PROXY_HEADERS` | `false` | Set `true` on Vercel so per-client limits use the Vercel client IP headers |
| `RATE_LIMIT_PER_MINUTE` | `3` | Production per-client requests per rolling minute |
| `RATE_LIMIT_PER_DAY` | `10` | Production per-client requests per rolling 24 hours |
| `GLOBAL_DAILY_CALL_LIMIT` | `40` | Production global provider attempts per rolling 24 hours, including fallbacks |
| `DEVELOPMENT_RATE_LIMIT_PER_MINUTE` | `10` | Local development in-memory requests per rolling minute |
| `DEVELOPMENT_RATE_LIMIT_PER_DAY` | `50` | Local development in-memory requests per rolling 24 hours |
| `DEVELOPMENT_GLOBAL_DAILY_CALL_LIMIT` | `20` | Local development in-memory provider attempts per rolling 24 hours |
| `MAX_CONCURRENT_GENERATIONS` | `2` | Maximum simultaneous provider streams |
| `CONCURRENCY_LEASE_SECONDS` | `90` | Expiring provider-stream lease duration |
| `CACHE_ENABLED` | `true` | Enable approved FAQ response caching |
| `CACHE_TTL_SECONDS` | `3600` | FAQ cache entry TTL |

The OpenRouter integration is free-only: paid model IDs are rejected at startup, and requests send a zero-price `provider.max_price` restriction (`prompt`, `completion`, and `request` set to `0`). Explicit free models and fallbacks are used by default instead of relying on random `openrouter/free` routing. `POST /api/chat` is disabled by default and returns `503 chat_not_enabled` until `CHAT_API_ENABLED=true`. `GET /api/status` returns only non-sensitive provider, model, and knowledge status metadata. Assistant links are clickable only when they match verified portfolio knowledge, and responses cut off by the output limit are marked as incomplete instead of appearing finished.

Additional timeout, rate-limit, body-size, and cache settings are listed in `.env.example`.

### Shared chat protections (M5)

Production chat requires Upstash Redis REST storage. Without `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN`, production fails closed with `503 chat_unavailable` before any provider request. Non-production environments always use an isolated in-memory store with separate development quotas, even when Upstash credentials are present in the local environment; that store is per-process and is only for local development and tests.

To configure storage without entering payment details:

1. In the Upstash console, create a Free-plan Redis database in the region nearest the deployment.
2. Open the database's **Connect** / **REST API** section.
3. Copy the `UPSTASH_REDIS_REST_URL` and the standard `UPSTASH_REDIS_REST_TOKEN` (do not use a read-only token) into the target environment.
4. Set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` in `.env` locally, or add them as Vercel environment variables for Production and Preview. Keep the exact app variable names even if a Vercel marketplace integration creates `KV_*` names.
5. On Vercel, set `APP_ENV=production`, `TRUST_PROXY_HEADERS=true`, and `CHAT_API_ENABLED=true` after the credentials and deployment are verified.

Protection details:

- Redis Lua scripts atomically enforce each client's 3-request/minute and 10-request/day limits and the global 40-attempt/24-hour provider-attempt cap. Every outbound OpenRouter attempt counts, including fallbacks.
- At most two provider streams run simultaneously. Each stream holds an expiring 90-second lease released when the stream finishes, errors, or is cancelled.
- Only complete successful answers with `finish_reason=stop` for the four approved FAQ suggestions are cached, and only when request history is empty. Cache keys include the canonical messages (including knowledge-derived system prompt), model chain, and generation settings, so knowledge changes invalidate entries.
- Limited requests return HTTP `429` with the existing JSON error envelope (`code: rate_limited`, `retryable: true`) and `Retry-After`. The error message includes the actual remaining retry duration instead of vague wording. Missing or failing storage in production returns HTTP `503 chat_unavailable` with `Retry-After: 5`.
- Client identity is a hash of the request host. `TRUST_PROXY_HEADERS=true` uses trusted proxy headers (`x-vercel-forwarded-for`, `x-forwarded-for`, `x-real-ip`) and must only be enabled behind a proxy such as Vercel that overwrites them.

## Vercel deployment

Vercel's native FastAPI preset supports `app/main.py` directly because it exports a top-level `app` named `FastAPI`; no custom entrypoint or rewrite rules are required.

Project settings:

- **Root Directory:** repository root
- **Framework Preset:** FastAPI (auto-detected from `requirements.txt`)
- **Python version:** 3.12 (pinned by `.python-version`)
- **Install Command:** default (`pip install -r requirements.txt`)
- **Build Command / Output Directory:** leave empty
- **Function configuration:** `vercel.json` sets `maxDuration` to 60 seconds and excludes development-only files from the function bundle

Production environment variables:

```env
APP_ENV=production
ALLOWED_HOSTS=your-project.vercel.app,*.vercel.app,your-domain.com,www.your-domain.com
ENABLE_DOCS=false
OPENROUTER_API_KEY=<set as a secret in the Vercel dashboard>
GITHUB_TOKEN=<optional secret for GitHub contribution activity>
UPSTASH_REDIS_REST_URL=<set from the Upstash REST API section>
UPSTASH_REDIS_REST_TOKEN=<set as a secret in the Vercel dashboard>
TRUST_PROXY_HEADERS=true
CHAT_API_ENABLED=false
```

Set `APP_ENV=production`, `TRUST_PROXY_HEADERS=true`, and Upstash credentials before enabling `CHAT_API_ENABLED=true`. Production fails closed with `503 chat_unavailable` if Upstash is missing or unreachable. Free OpenRouter models still have provider-side request limits.

Use the exact production Vercel hostname and custom domains. Include `*.vercel.app` so preview deployment hostnames pass `TrustedHostMiddleware`. Do not add `https://` or trailing paths to `ALLOWED_HOSTS`.

Set the same variables for the Preview environment, using the preview domains you want to allow. Add `OPENROUTER_API_KEY` as a sensitive Vercel environment variable for Production and Preview as needed. The app boots without it.

Example CLI environment setup after linking the project (values are entered interactively or via the dashboard; do not commit `.env.local`):

```bash
vercel link
vercel env add APP_ENV production
vercel env add ALLOWED_HOSTS production
vercel env add ENABLE_DOCS production
vercel env add OPENROUTER_API_KEY production
vercel env add UPSTASH_REDIS_REST_URL production
vercel env add UPSTASH_REDIS_REST_TOKEN production
vercel env add TRUST_PROXY_HEADERS production
vercel env add CHAT_API_ENABLED production
vercel env pull .env.local
```

Deployment is intentionally not performed by this repository's setup. When ready, run `vercel deploy` for a preview, verify `/api/health`, `/api/health/ready`, `/api/status`, `/`, `/chat`, `/resume/view`, and static assets, then promote with `vercel deploy --prod`.

### Deployment notes

- `.vercelignore` excludes virtual environments, caches, logs, environment files, tests, and development assets. Required runtime files in `app/`, `templates/`, `static/`, and `knowledge/` are included.
- `TrustedHostMiddleware` rejects hostnames not listed in `ALLOWED_HOSTS` with HTTP 400.
- `SecurityHeadersMiddleware` adds HSTS and production headers when `APP_ENV=production`; docs endpoints are disabled unless `ENABLE_DOCS=true`. Microphone access is restricted to same-origin `/chat` (`microphone=(self)`); all other pages deny microphone access.
- Production rate limits, provider-attempt quota, concurrency leases, and FAQ response caching use shared Upstash Redis REST storage, so limits apply across serverless instances. The in-memory fallback used outside production is scoped to one process and is not a global quota.
- With `TRUST_PROXY_HEADERS=true` on Vercel, per-client limits use Vercel's client IP headers. Do not enable this setting on a deployment that does not overwrite those headers.
- Streaming and long requests require a Vercel plan/runtime that honors the configured 60-second function duration.
