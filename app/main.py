from contextlib import asynccontextmanager
from pathlib import Path
import re

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from motor.motor_asyncio import AsyncIOMotorClient
from openai import OpenAIError

from app.api.routes import base, data, monitoring, nlp
from app.core.config import Settings, get_settings
from app.integrations.telegram import TelegramPollingBot
from app.prompts.template_parser import TemplateParser
from app.providers.llm.factory import LLMProviderFactory
from app.providers.vector_db.factory import VectorDBProviderFactory

app_settings = get_settings()


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Initialize database, LLM, vector store, and prompt templates for app lifetime."""
    settings: Settings = get_settings()
    mongo_conn = AsyncIOMotorClient(settings.MONGODB_URL)
    vectordb_client = None
    telegram_bot = None
    try:
        db_client = mongo_conn[settings.MONGODB_DATABASE]
        llm_provider_factory = LLMProviderFactory(settings)
        vectordb_provider_factory = VectorDBProviderFactory(settings)

        generation_client = llm_provider_factory.create(
            provider=settings.GENERATION_BACKEND,
            role="generation",
        )
        generation_client.set_generation_model(model_id=settings.GENERATION_MODEL_ID)

        embedding_client = llm_provider_factory.create(
            provider=settings.EMBEDDING_BACKEND,
            role="embedding",
        )
        embedding_client.set_embedding_model(
            model_id=settings.EMBEDDING_MODEL_ID,
            embedding_size=settings.EMBEDDING_MODEL_SIZE,
        )

        vectordb_client = vectordb_provider_factory.create(provider=settings.VECTOR_DB_BACKEND)
        vectordb_client.connect()

        template_parser = TemplateParser(
            language=settings.PRIMARY_LANG,
            default_language=settings.DEFAULT_LANG,
        )

        application.state.mongo_conn = mongo_conn
        application.state.db_client = db_client
        application.state.generation_client = generation_client
        application.state.embedding_client = embedding_client
        application.state.vectordb_client = vectordb_client
        application.state.template_parser = template_parser

        telegram_token = (settings.TELEGRAM_BOT_TOKEN or "").strip()
        if telegram_token:
            telegram_bot = TelegramPollingBot(
                token=telegram_token,
                project_id=settings.TELEGRAM_PROJECT_ID,
                polling_timeout=settings.TELEGRAM_POLLING_TIMEOUT_SECONDS,
                db_client=db_client,
                generation_client=generation_client,
                embedding_client=embedding_client,
                vectordb_client=vectordb_client,
                template_parser=template_parser,
                history_limit=settings.CHAT_HISTORY_MAX_MESSAGES,
            )
            await telegram_bot.start()
            application.state.telegram_bot = telegram_bot

        yield
    finally:
        if telegram_bot is not None:
            await telegram_bot.stop()
        mongo_conn.close()
        if vectordb_client is not None:
            vectordb_client.disconnect()


app = FastAPI(
    title=app_settings.APP_NAME,
    version=app_settings.APP_VERSION,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.FRONTEND_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)

app.include_router(base.base_router, prefix="/api")
app.include_router(data.data_router, prefix="/api")
app.include_router(nlp.nlp_router, prefix="/api")
app.include_router(monitoring.monitoring_router, prefix="/api")


@app.middleware("http")
async def add_spa_cache_headers(request: Request, call_next):
    """Ensure index.html isn't stale-cached after frontend rebuilds while hashed assets cache normally."""
    response = await call_next(request)
    if request.url.path in {"/", "/index.html"}:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response

_KEY_REDACTION_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_*-]+")


def _extract_llm_error_message(exc: OpenAIError) -> str:
    body = getattr(exc, "body", None)
    raw = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            raw = err.get("message")
        raw = raw or body.get("message")
    message = str(raw or exc)
    return _KEY_REDACTION_PATTERN.sub("sk-***", message)


@app.exception_handler(OpenAIError)
async def handle_openai_error(_request: Request, exc: OpenAIError):
    """Return actionable provider error details to the UI instead of an opaque 500."""
    upstream_status = getattr(exc, "status_code", None)
    status_code = upstream_status if upstream_status in {400, 401, 402, 403, 404, 422, 429} else 502
    return JSONResponse(
        status_code=status_code,
        content={"detail": f"LLM provider error: {_extract_llm_error_message(exc)}"},
    )

# Vite writes the production React build here. API routes are registered first,
# so this catch-all static mount only handles the UI and its assets.
static_dir = Path(__file__).resolve().parent / "static"
app.mount(
    "/",
    StaticFiles(directory=str(static_dir), html=True, check_dir=False),
    name="frontend",
)
