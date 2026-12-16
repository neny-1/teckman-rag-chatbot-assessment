"""Shared paths and small filesystem helpers for the application."""

from pathlib import Path
import random
import string


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
DATABASE_DIR = DATA_DIR / "database"


def get_uploads_dir() -> Path:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    return UPLOADS_DIR


def get_project_upload_dir(project_id: str) -> Path:
    project_dir = get_uploads_dir() / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir


def get_database_path(database_name: str) -> str:
    database_path = DATABASE_DIR / database_name
    database_path.mkdir(parents=True, exist_ok=True)
    return str(database_path)


def generate_random_string(length: int = 12) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "".join(random.choices(alphabet, k=length))
