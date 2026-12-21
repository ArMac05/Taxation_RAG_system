# Taxation_RAG_system

A chat assistant for US federal income tax and general personal finance questions. Answers come from IRS publications: each question is searched against 38 IRS publications, and Claude answers from the passages it finds, citing the publication and section.

- **Backend** (`backend/`): FastAPI, ChromaDB (vector search) and SQLite FTS5 (keyword search), with Claude through the Anthropic API.
- **Frontend** (`frontend/`): React, TypeScript and Vite.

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

## Other commands

Run these from `backend/`.

| Command | What it does |
|---|---|
| `.venv/bin/python eval.py` | Checks search quality against `eval.json` (hybrid search). Add `vector` or `keyword` to test one search alone. Free: it doesn't call Claude. |
| `.venv/bin/python ask.py` | Asks single questions from the terminal. |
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

Requests are limited to 10 a minute and 100 a day per IP address, and a conversation to 10 questions.

## Docker (backend)

The backend's Dockerfile installs the dependencies and runs ingestion while building the image, so `backend/data/` must contain the EPUBs before you build.

```bash
cd backend
docker build -t tax-rag-backend .
docker run --env-file .env -p 8000:8000 tax-rag-backend
```
