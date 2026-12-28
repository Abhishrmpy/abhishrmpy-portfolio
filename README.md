# Abhi Portfolio

Server-rendered portfolio and AI chat interface for Abhishek Sharma, built with FastAPI, Jinja2, and vanilla CSS/JavaScript. The app runs locally with Python 3.12 and has no external service requirement for startup.

## Local development

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000`. An OpenRouter API key is optional; without `OPENROUTER_API_KEY`, the app still starts and `/api/health/ready` reports `llm: not_configured`.

```bash
pytest
ruff check app tests
ruff format --check app tests
```

## Configuration

Copy `.env.example` to `.env` for local development. Never commit real environment files or API keys.

| Variable | Local default | Vercel production |
| --- | --- | --- |
| `APP_ENV` | `development` | `production` |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated Vercel/custom hostnames, no scheme |
| `ENABLE_DOCS` | auto (`true` outside production) | `false` (recommended) |
| `OPENROUTER_API_KEY` | empty | Secret; required only for LLM responses |
| `OPENROUTER_MODEL` | `openrouter/free` | Optional override |
| `OPENROUTER_FALLBACK_MODELS` | empty | Optional comma-separated models |
| `OPENROUTER_TOTAL_TIMEOUT` | `60.0` | Optional; keep at or below function timeout |

Additional timeout, rate-limit, body-size, and cache settings are listed in `.env.example`.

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
```

Use the exact production Vercel hostname and custom domains. Include `*.vercel.app` so preview deployment hostnames pass `TrustedHostMiddleware`. Do not add `https://` or trailing paths to `ALLOWED_HOSTS`.

Set the same variables for the Preview environment, using the preview domains you want to allow. Add `OPENROUTER_API_KEY` as a sensitive Vercel environment variable for Production and Preview as needed. The app boots without it.

Example CLI environment setup after linking the project (values are entered interactively or via the dashboard; do not commit `.env.local`):

```bash
vercel link
vercel env add APP_ENV production
vercel env add ALLOWED_HOSTS production
vercel env add ENABLE_DOCS production
vercel env add OPENROUTER_API_KEY production
vercel env pull .env.local
```

Deployment is intentionally not performed by this repository's setup. When ready, run `vercel deploy` for a preview, verify `/api/health`, `/api/health/ready`, `/`, `/chat`, `/resume/view`, and static assets, then promote with `vercel deploy --prod`.

### Deployment notes

- `.vercelignore` excludes virtual environments, caches, logs, environment files, tests, and development assets. Required runtime files in `app/`, `templates/`, `static/`, and `knowledge/` are included.
- `TrustedHostMiddleware` rejects hostnames not listed in `ALLOWED_HOSTS` with HTTP 400.
- `SecurityHeadersMiddleware` adds HSTS and production headers when `APP_ENV=production`; docs endpoints are disabled unless `ENABLE_DOCS=true`.
- In-memory rate limits and response caches are scoped to each function instance. They are not a globally shared quota across serverless instances.
- Streaming and long requests require a Vercel plan/runtime that honors the configured 60-second function duration.
