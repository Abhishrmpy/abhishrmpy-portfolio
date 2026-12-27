# Abhi — AI Portfolio

A local FastAPI app with the existing conversational portfolio and real OpenRouter integration. No Node.js or database is needed.

## Run in VS Code (Windows PowerShell)

1. Extract the ZIP and open the **Abhi-AI-Portfolio** folder in VS Code.
2. Open Terminal → New Terminal. Run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks activation, use the venv Python directly:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --reload
```

## Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

## Enable AI

1. Create an API key at https://openrouter.ai/keys.
2. Open the local .env file and paste your key after OPENROUTER_API_KEY=.
3. Leave OPENROUTER_MODEL=openrouter/free to use the free-model router (availability and rate limits may vary), or choose a model at https://openrouter.ai/models. Paid models may incur charges.
4. Start the development server:

```bash
python -m uvicorn app:app --reload
```

Open http://127.0.0.1:8000 in your browser. API documentation: http://127.0.0.1:8000/docs.

Without a key, the frontend still works in local guided mode. Suggested topics use curated answers; typed questions use the LLM when configured. Questions, recent chat history, and profile content are sent to OpenRouter when AI is enabled. The secret stays server-side. Restart the server after modifying .env.

## Files

- app.py: FastAPI server, input validation, server-side model calls
- profile.json: the factual knowledge base used by the LLM (review and personalize)
- static/index.html: portfolio UI and curated topic cards (edit these as well when updating your profile)
- .env.example: key and model configuration template
- requirements.txt: Python dependencies
- test_app.py: basic local and mocked-provider tests

## Test

```bash
python -m unittest -v
```

Live model inference requires your own API key. Tests use a mocked provider; no actual API requests or charges occur.

This is a local development starter, not a hardened public API. Before making it public, add rate limiting, usage caps, abuse protection, and hosting secrets. Never commit the .env file. The app does not persist chats on a server and does not request visitor personal information.
