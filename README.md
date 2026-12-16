# Teckman RAG Chatbot Assessment

A document question-answering demo built with FastAPI, React, MongoDB, Qdrant, and an LLM provider. The app extracts text from PDF and TXT files, retrieves relevant passages, answers from that evidence, and returns source citations.

## Architecture

This project is a **modular monolith**: one repository and one Python application, with clear internal layers. React remains a separate source project because Vite compiles JSX and browser assets. In production, FastAPI serves the generated React files from `app/static/` alongside the API.

```mermaid
flowchart LR
    Browser[React UI] -->|/api requests| API[FastAPI]
    API --> S[Application services]
    S --> Mongo[(MongoDB: projects, files, chunks)]
    S --> Q[(Qdrant: embeddings)]
    S --> LLM[Embedding and chat provider]
    API --> UI[Built UI in app/static]
```

| Area | Responsibility |
| --- | --- |
| `app/api/` | HTTP routes and request schemas |
| `app/core/` | Settings, enums, and shared paths |
| `app/services/` | File ingestion, RAG, retrieval, indexing, and answering logic |
| `app/repositories/` | MongoDB persistence and document schemas |
| `app/providers/` | LLM, embeddings, and vector database integrations |
| `app/prompts/` | Localized prompt templates |
| `frontend/` | React source and Vite configuration |
| `app/static/` | Generated frontend build; do not edit by hand |
| `data/` | Local uploads and Qdrant data; ignored by Git |
| `tests/` | Unit and API tests (`unittest` / `pytest`) |

## Requirements

- Python 3.10–3.12 (recommended; `uv` can manage Python 3.10 automatically)
- Node.js 18 or newer and npm (needed to build or develop the React UI)
- MongoDB running locally
- An LLM provider API key and a model available to that account

Qdrant runs in embedded local mode inside the Python app. The sample embedding model is `text-embedding-3-small` with 1536 dimensions; keep the configured model and dimension in sync if you change it.

## How the old Mini-QA-App folders map to this project

The old MVC-style names were reorganized by responsibility. The code was not removed just because its old folder names disappeared.

| Old project | New location | What changed |
| --- | --- | --- |
| `src/controllers/BaseController.py` | `app/main.py`, `app/api/routes/base.py` | Application startup and HTTP endpoints are separated. |
| `src/controllers/DataController.py` | `app/api/routes/data.py`, `app/services/files.py` | Routes handle HTTP; file operations live in services. |
| `src/controllers/ProcessController.py` | `app/api/routes/data.py`, `app/services/ingestion.py` | Ingestion and chunking are handled by a focused service. |
| `src/controllers/ProjectController.py` | `app/services/projects.py`, `app/repositories/mongo/projects.py` | Project rules are separate from MongoDB queries. |
| `src/controllers/NLPController.py` | `app/api/routes/nlp.py`, `app/services/rag.py`, `app/services/retrieval.py`, `app/services/answering.py` | The route validates the request; RAG, search, and answer generation have separate jobs. |
| `src/models/AssetModel.py`, `BaseDataModel.py`, `ChunkModel.py`, `ProjectModel.py` | `app/repositories/schemas/`, `app/repositories/mongo/` | Data shapes and database access are separated. For example, `ChunkModel.py` maps to `schemas/data_chunks.py` and `mongo/chunks.py`. |
| `src/models/enums/` | `app/core/enums/` and provider-specific `enums.py` files | Shared app values and provider values live near the code that uses them. |
| `src/stores/llm/` | `app/providers/llm/` | LLM interfaces, provider implementations, and factory. |
| `src/stores/vectordb/` | `app/providers/vector_db/` | Vector database interface, Qdrant implementation, and factory. |
| No React source in the old layout | `frontend/`; generated files in `app/static/` | Vite builds React; FastAPI serves that build in the combined app. |

The request flow is now `React UI → API route → service → repository/provider`. `backend/` is not a source-code layer in this version; the local Python environment belongs at the repository root as `.venv/` and is excluded from Git.

## Run locally on Windows

Run commands from the repository root unless a step says otherwise.

### 1. Start MongoDB

Install MongoDB Community Server locally and start its Windows service. Set `MONGODB_URL` in `.env` to the local connection URL, usually `mongodb://localhost:27017`. Docker is not required.

### 2. Configure Python and environment variables

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

*(If your default `python` is 3.13/3.14, create the environment with Python 3.10 using `uv venv .venv --python 3.10`, then activate it and run `uv pip install -r requirements.txt`.)*

If `.env` already exists, edit it in place; do not overwrite existing settings with the example file.

Edit the root `.env` and set at least:

```dotenv
OPENAI_API_KEY=your_real_key
GENERATION_MODEL_ID=your_available_chat_model
```

Keep the real API key in `.env`. It is excluded from Git. Never put it in the React app or commit it.

### 3. Build the frontend

```powershell
Set-Location .\frontend
npm install
npm run build
Set-Location ..
```

Vite writes the generated files into `app/static/`. Those files are build output; edit the React source in `frontend/src/` and rebuild after changes.

### 4. Run the application

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Open the application at [http://127.0.0.1:8000](http://127.0.0.1:8000) and the API documentation at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

### Frontend development mode

When actively changing the React UI, leave FastAPI running on port `8000`, then open another terminal:

```powershell
Set-Location .\frontend
npm run dev
```

Open the Vite URL, usually [http://localhost:5173](http://localhost:5173). Vite proxies `/api` calls to FastAPI. In this mode, UI edits appear without rebuilding; use the production build steps above when you want FastAPI to serve the UI from port `8000`.

## Demo flow

1. Upload a text-based PDF or `.txt` file. The Arabic Teckman knowledge reference is [`docs/teckman_company_knowledge_ar.pdf`](docs/teckman_company_knowledge_ar.pdf).
2. Process it to extract text and create overlapping chunks.
3. Index the chunks in Qdrant.
4. Ask a question supported by the document and inspect the cited source and page.
5. Ask a follow-up question to demonstrate conversation context.
6. Ask something absent from the document to show the no-answer behavior.

### Evaluate answer quality

Open **تقييم الإجابات** in the top navigation after indexing the knowledge PDF. The assessment includes 31 Arabic benchmark questions about the company, product families, specifications, parts, after-sales, and cases where the system must abstain (such as unpublished prices or stock). Each test question is sent independently without its reference answer; open the answer key and source, compare the evidence, then mark the answer **correct** (1), **partial** (0.5), or **incorrect** (0).

The displayed score is `(correct + 0.5 × partial) ÷ manually graded cases × 100`. It measures only cases you have run and graded in the current browser, and does not count unanswered benchmark cases as correct. Grades are saved in browser `localStorage`; successful re-indexing clears them. This is a human-reviewed benchmark, not a claim that the chatbot is already 100% accurate. Add more questions from actual customer requests before treating a score as representative.

The PDF is a demo knowledge source compiled from public Teckman pages. Published prices and live stock were not found in the reviewed pages, so the reference instructs the chatbot to disclose when these details are unavailable and direct users to request confirmation. Check specifications and product availability with the company before using them commercially.

## Main API routes

All API routes use the `/api` prefix.

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/` | Basic service status |
| `POST` | `/api/upload/{project_id}` | Upload a PDF or text file |
| `POST` | `/api/process/{project_id}` | Extract text and save chunks |
| `POST` | `/api/store/{project_id}` | Embed chunks and index them in Qdrant |
| `GET` | `/api/info/{project_id}` | Read vector collection information |
| `POST` | `/api/search/{project_id}` | Inspect semantic retrieval results |
| `POST` | `/api/answer/{project_id}` | Generate an evidence-grounded answer with sources |

## Current scope

- Supports text-based PDF and plain text. Scanned PDFs need OCR, which is not included.
- Uses one demo project; conversation history lives in the browser and is not persisted.
- Ingestion runs synchronously and is intended for a small technical assessment, not production-scale workloads.
- Authentication, authorization, background jobs, rate limiting, and production observability are not included.
- Similarity scores rank retrieved passages; they are not calibrated probabilities or proof that an answer is correct.
- The relevance threshold is a starting point and should be evaluated against representative answerable and unanswerable questions.
- Do not expose the demo publicly with real customer files or production credentials without adding access controls and operational safeguards.

## Original project notes

The previous project's README is preserved as [`README.original.md`](README.original.md) for reference. The Postman collection is in [`docs/postman_collection.json`](docs/postman_collection.json).
