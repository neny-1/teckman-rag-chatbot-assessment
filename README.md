# Teckman RAG Chatbot Assessment

A document question-answering demo built with FastAPI, React, MongoDB, Qdrant, and an LLM provider. The app extracts text from PDF and TXT files, retrieves relevant passages, answers from that evidence, and returns source citations.

## Architecture

This project is a **modular monolith**: one repository and one Python application, with clear internal layers. React remains a separate source project because Vite compiles JSX and browser assets. In production, FastAPI serves the generated React files from `app/static/` alongside the API.

```mermaid
flowchart LR
    Browser[React UI] -->|/api requests| API[FastAPI]
    API -->|Long polling and replies| Telegram[Telegram Bot API]
    API --> S[Application services]
    S --> Mongo[(MongoDB: projects, file metadata, chunks, conversations, usage totals)]
    S --> Q[(Qdrant: embeddings)]
    S --> LLM[Embedding and chat provider]
    API --> UI[Built UI in app/static]
```

| Area | Responsibility |
| --- | --- |
| `app/api/` | HTTP routes and request schemas |
| `app/core/` | Settings, FastAPI dependencies, enums, and shared paths |
| `app/services/` | File ingestion, RAG, retrieval, indexing, and answering logic |
| `app/repositories/` | MongoDB persistence, token usage summaries, and document schemas |
| `app/providers/` | LLM, embeddings, and vector database integrations |
| `app/integrations/` | External channels, including the optional Telegram bot |
| `app/prompts/` | Localized prompt templates |
| `frontend/` | React source and Vite configuration |
| `app/static/` | Generated frontend build; do not edit by hand |
| `data/` | Local uploads and Qdrant data; ignored by Git |
| `docs/` | Sample Arabic knowledge PDF, Postman collection, and Telegram bot avatar |
| `tests/` | Unit and API tests (`unittest` / `pytest`) |

## Requirements

- Python 3.10–3.12 (recommended; `uv` can manage Python 3.10 automatically)
- Node.js 18 or newer and npm (needed to build or develop the React UI)
- MongoDB running locally
- An LLM provider API key and a model available to that account

Qdrant runs in embedded local mode inside the Python app, and embeddings default to `FastEmbed` (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, `384` dimensions) running locally via ONNX—so only one LLM chat API key is required. Embedded Qdrant takes an exclusive lock on `data/database/qdrant_db`, so run only one app process against that folder (one Uvicorn worker). If you need concurrent API workers, use Qdrant Server instead. If you switch `EMBEDDING_BACKEND` or `EMBEDDING_MODEL_ID`, keep `EMBEDDING_MODEL_SIZE` in sync and re-index.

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

To control how much earlier conversation the model can use, set `CHAT_HISTORY_MAX_MESSAGES` in the root `.env`. The allowed range is `0`–`24`; the default `6` means up to six individual user/assistant messages (roughly three exchanges). Set it to `0` to disable chat history. Restart FastAPI after changing it; no frontend rebuild is needed.

```dotenv
CHAT_HISTORY_MAX_MESSAGES=6
```

### Connect Telegram (optional)

The bot uses Telegram **long polling**, so local development does not need a public HTTPS URL or webhook. The FastAPI process must stay running and have internet access to Telegram.

1. In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot`, and follow its instructions. Keep the token private; it gives control of the bot.
2. Put the token in the root `.env` file, not in React code or Git:

   ```dotenv
   TELEGRAM_BOT_TOKEN=your_bot_token_from_botfather
   TELEGRAM_PROJECT_ID=teckman-interview-demo
   TELEGRAM_POLLING_TIMEOUT_SECONDS=25
   ```

   `TELEGRAM_PROJECT_ID` should match the website's project ID (`teckman-interview-demo`) so both channels use the same uploaded documents and Qdrant index.
3. Restart FastAPI. Open the bot link provided by BotFather, press **Start**, and send a text question. `/new` or `/reset` clears its current context and starts a new usage conversation.

The bot accepts text in private chats, runs it through the same RAG service as the website, and returns formatted answers with cited source filenames and page numbers when evidence is available. Telegram conversation context is stored in MongoDB's `conversations` collection; the model receives up to `CHAT_HISTORY_MAX_MESSAGES` prior messages. Token totals and the Telegram channel/display name are recorded in `llm_usage` for the dashboard. The website transcript remains in browser `localStorage`, so the website and Telegram share the knowledge base and answer pipeline, but not one cross-channel conversation thread. Sharing a single thread would require adding website conversation APIs and linking each visitor to a Telegram identity.

Only run one Uvicorn process against the embedded local Qdrant folder. The optional Telegram poller starts inside that same process when `TELEGRAM_BOT_TOKEN` is set; without a token, the website behaves as before. Polling and webhook delivery are mutually exclusive, so do not configure a webhook for this bot while using local polling.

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

## Run tests

Run the offline unit and API route test suite from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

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

### Admin and usage monitoring

The **الإدارة والمراقبة** tab holds the knowledge-file uploader, indexed-document controls, and usage dashboard. Uploads are checked by SHA-256 content hash so identical files are rejected even if their filenames differ. The dashboard identifies whether a usage record came from the website or Telegram and shows the Telegram sender name when available. Chat and evaluation requests report provider-reported prompt/completion token counts when available; aggregate totals are stored in MongoDB without conversation text in the usage collection. Telegram's bounded recent context is stored separately in `conversations`. Embeddings produced locally by FastEmbed are not included, and providers that omit usage are marked as unreported rather than assigned an estimated token count. The UI restores the last selected top-level tab after a page reload in the same browser.

## Main API routes

All API routes use the `/api` prefix.

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/` | Basic service status |
| `POST` | `/api/upload/{project_id}` | Upload a PDF or text file |
| `POST` | `/api/process/{project_id}` | Extract text and save chunks |
| `GET` | `/api/documents/{project_id}` | List uploaded documents and index status |
| `DELETE` | `/api/documents/{project_id}` | Delete all uploaded documents, chunks, and vectors |
| `DELETE` | `/api/documents/{project_id}/{asset_id}` | Delete one document and refresh the vector index |
| `POST` | `/api/store/{project_id}` | Embed chunks and index them in Qdrant |
| `DELETE` | `/api/store/{project_id}` | Clear Qdrant embeddings while keeping uploaded files |
| `GET` | `/api/info/{project_id}` | Read vector collection information |
| `POST` | `/api/search/{project_id}` | Inspect semantic retrieval results |
| `POST` | `/api/answer/{project_id}` | Generate an evidence-grounded answer with sources |
| `GET` | `/api/monitoring/{project_id}` | Read aggregate questions and provider-reported token usage |

## Current scope

- Supports text-based PDF and plain text. Scanned PDFs need OCR, which is not included.
- Uses one demo project. Website conversation history is stored in browser `localStorage`; Telegram's bounded recent context is stored in MongoDB. The two channels do not share an individual conversation thread.
- Ingestion runs synchronously and is intended for a small technical assessment, not production-scale workloads.
- Authentication, authorization, background jobs, rate limiting, and production observability are not included.
- Similarity scores rank retrieved passages; they are not calibrated probabilities or proof that an answer is correct.
- The relevance threshold is a starting point and should be evaluated against representative answerable and unanswerable questions.
- Do not expose the demo publicly with real customer files or production credentials without adding access controls and operational safeguards.
