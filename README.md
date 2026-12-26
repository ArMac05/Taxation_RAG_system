# Taxation_RAG_system

A chat assistant for US federal income tax and general personal finance questions. Answers come from IRS publications: each question is searched against 38 IRS publications, and Claude answers from the passages it finds, citing the publication and section.

- **Backend** (`backend/`): FastAPI, ChromaDB (vector search) and SQLite FTS5 (keyword search), with Claude through the Anthropic API.
- **Frontend** (`frontend/`): React, TypeScript and Vite. Chats are saved in the visitor's browser, not on the server.

See [docs/plan.md](docs/plan.md) for the design, decisions and progress.

## Run it locally

Start the backend and the frontend in two terminals.

**Terminal 1: backend** (http://localhost:8000). Run it from `backend/`, because it finds the database by a relative path.

```bash
cd backend
.venv/bin/uvicorn api:app --port 8000
```

**Terminal 2: frontend** (http://localhost:5173)

```bash
cd frontend
npm run dev
```

Then open http://localhost:5173.

This assumes the setup below is done. If the backend reports "address already in use", something else is using port 8000 (or 5173 for the frontend).

## First-time setup

You need Python 3.12 or later and Node.js 22 or later.

### 1. Backend environment

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Create `backend/.env`:

```
ANTHROPIC_API_KEY=your-api-key
ANTHROPIC_WORKSPACE_ID=your-workspace-id
ALLOWED_ORIGINS=http://localhost:5173
```

- `ANTHROPIC_API_KEY` and `ANTHROPIC_WORKSPACE_ID` come from the [Claude Console](https://platform.claude.com). The workspace ID is required.
- `ALLOWED_ORIGINS` lists the frontend addresses the API accepts requests from, separated by commas. Without the frontend's address, the browser blocks its requests.
- Never commit `.env`. It's ignored by git.

### 2. IRS publications

The EPUBs aren't in the repository. Download them from the [IRS eBook page](https://www.irs.gov/forms-pubs/ebook) (`https://www.irs.gov/pub/ebook/p{number}.epub`) into `backend/data/`. Ingestion reads every `.epub` at the top level of that folder; file names don't matter. See [docs/plan.md](docs/plan.md) for the list of publications in use and the ones left out.

### 3. Ingest

```bash
cd backend
.venv/bin/python ingest.py
```

This builds the vector database and the keyword index in `backend/db/` (about a minute). Re-run it after adding, removing or replacing EPUBs, or after changing the ingestion settings in `backend/config.py`.

### 4. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
```

`.env.local` sets `VITE_API_URL=http://localhost:8000`, the backend's address.

### 5. Test tools (optional)

The frontend's test tools come with `npm install`. For the backend:

```bash
cd backend
.venv/bin/pip install -r requirements-dev.txt
```

## Tests

These are free: they never call Claude, and need no API key, EPUBs or database.

```bash
cd backend
.venv/bin/python -m pytest tests
```

```bash
cd frontend
npm test
```

GitHub runs both, plus the linter and the frontend build, on every pull request and after every merge into `main` ([tests.yml](.github/workflows/tests.yml)).

The backend tests replace Claude, the embedding model and the vector database with fakes ([tests/fakes.py](backend/tests/fakes.py)). They check that the parts work together, not that the answers are good. That's what the answer evaluation is for:

### Answer evaluation (costs money)

```bash
cd backend
.venv/bin/python eval_answers.py --variant v5
```

This asks the real app 27 questions and has a second Claude model grade the answers, for about **$1 a run**. `--self-test` and `--summary` are free. Use a new variant name each time (`v5`, `v6`, ...), and see [step 7 of the plan](docs/plan.md) before the first run: it has to be approved with `--approve-harness`.

## Other commands

Run these from `backend/`.

| Command | What it does |
|---|---|
| `.venv/bin/python eval.py` | Checks search quality against `eval.json` (hybrid search). Add `vector` or `keyword` to test one search alone. Free: it doesn't call Claude. |
| `.venv/bin/python ask.py` | Asks single questions from the terminal. Calls Claude. |
| `.venv/bin/python find_section.py <phrase>` | Shows which publication, file and section contain a phrase. |

Run these from `frontend/`.

| Command | What it does |
|---|---|
| `npm run build` | Type-checks and builds the frontend into `dist/`. |
| `npm run lint` | Runs the linter. |

## API

| Endpoint | What it does |
|---|---|
| `POST /chat/stream` | Answers the last question of a conversation as server-sent events: sources first, then the answer as it's written. Used by the frontend. |
| `POST /chat` | The same, as one JSON response. |
| `POST /ask` | Answers a single question. |
| `GET /health` | Returns `{"status": "ok"}`. |

## Common problems

| What you see | Likely cause |
|---|---|
| "The AI service couldn't answer just now" or "The answer was interrupted" | Claude couldn't be reached. The backend's terminal shows the real reason, such as `Your credit balance is too low`. |
| "Can't reach the server" | The backend isn't running, or `ALLOWED_ORIGINS` doesn't include the frontend's address. |
| `Search queries not written` in the backend's terminal | The small model that rewrites questions failed, and the reason follows. Search still works, using the question as asked. |
| The backend hangs the first time it starts | It's downloading the embedding model (about 90 MB). After that it's kept, and starting needs no internet. |

## Limits

Requests are limited to 10 a minute and 100 a day per IP address, and a conversation to 10 questions.

## Docker (backend)

The backend's Dockerfile installs the dependencies and runs ingestion while building the image, so `backend/data/` must contain the EPUBs before you build.

```bash
cd backend
docker build -t tax-rag-backend .
docker run --env-file .env -p 8000:8000 tax-rag-backend
```
