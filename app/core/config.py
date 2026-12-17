from pathlib import Path
from typing import Dict, List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_CHAT_HISTORY_MESSAGES = 24


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Teckman RAG Chatbot"
    APP_VERSION: str = "1.0.0"
    FRONTEND_ORIGINS: List[str] = ["http://localhost:5173"]

    FILE_ALLOWED_TYPE: List[str] = ["application/pdf", "text/plain"]
    FILE_MAX_SIZE: int = 20
    FILE_DEFAULT_CHUNK_SIZE: int = 1024 * 1024

    INGESTION_UNICODE_NORMALIZATION: Optional[str] = "NFKC"
    INGESTION_STRIP_PATTERN: Optional[str] = r"(?:\[\d{1,3}\]|\]\d{1,3}\[)+"
    INGESTION_URL_PATTERN: Optional[str] = r"https?://[^\s<>\"'،؛\)\]]+"
    INGESTION_REGEX_REPLACEMENTS: List[List[str]] = [[r"ا([أإآ])ل", r"ال\1"]]
    INGESTION_TEXT_REPLACEMENTS: Dict[str, str] = {"اال": "الا", "عمالء": "عملاء"}

    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGODB_DATABASE: str = "teckman_rag_chatbot"

    # Optional Telegram integration; long polling works for local development.
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    TELEGRAM_PROJECT_ID: str = "teckman-interview-demo"
    TELEGRAM_POLLING_TIMEOUT_SECONDS: int = Field(default=25, ge=1, le=50)

    OPENAI_API_KEY: Optional[str] = None
    OPENAI_API_URL: Optional[str] = None
    GENERATION_API_KEY: Optional[str] = None
    GENERATION_API_URL: Optional[str] = None
    EMBEDDING_API_KEY: Optional[str] = None
    EMBEDDING_API_URL: Optional[str] = None
    COHERE_API_KEY: Optional[str] = None

    GENERATION_BACKEND: str = "OPENAI"
    EMBEDDING_BACKEND: str = "FASTEMBED"
    GENERATION_MODEL_ID: Optional[str] = None
    EMBEDDING_MODEL_ID: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    EMBEDDING_MODEL_SIZE: int = 384

    INPUT_DEFAULT_MAX_CHARACTERS: int = 8000
    GENERATION_DEFAULT_OUTPUT_TOKENS: int = 700
    GENERATION_DEFAULT_TEMPERATURE: float = 0.30
    CHAT_HISTORY_MAX_MESSAGES: int = Field(default=6, ge=0, le=MAX_CHAT_HISTORY_MESSAGES)
    RAG_MIN_RELEVANCE_SCORE: float = 0.30

    VECTOR_DB_BACKEND: str = "QDRANT"
    VECTOR_DB_PATH: str = "qdrant_db"
    VECTOR_DB_DISTANCE_METHOD: str = "cosine"

    DEFAULT_LANG: str = "en"
    PRIMARY_LANG: str = "ar"


def get_settings() -> Settings:
    return Settings()
