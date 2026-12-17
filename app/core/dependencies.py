"""FastAPI dependency providers for shared application resources."""

from fastapi import Depends, HTTPException, Request, status

from app.repositories.mongo import AssetRepository, ChunkRepository, ProjectRepository, UsageRepository
from app.repositories.schemas.project import PROJECT_ID_PATTERN
from app.services.files import FileService
from app.services.rag import RAGService


def validate_project_id(project_id: str) -> str:
    """Validate path project_id early so malformed IDs return 422 instead of 500."""
    if not PROJECT_ID_PATTERN.fullmatch(project_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid project_id: use only letters, numbers, hyphens (-), or underscores (_).",
        )
    return project_id


def _get_app_attr(request: Request, name: str):
    if hasattr(request.app.state, name):
        return getattr(request.app.state, name)
    return getattr(request.app, name, None)


def get_db_client(request: Request):
    """Return the active MongoDB database client initialized in app lifespan."""
    return _get_app_attr(request, "db_client")


def get_rag_service(request: Request) -> RAGService:
    """Build a RAGService wired to the application's initialized AI/vector clients."""
    return RAGService(
        vectordb_client=_get_app_attr(request, "vectordb_client"),
        generation_client=_get_app_attr(request, "generation_client"),
        embedding_client=_get_app_attr(request, "embedding_client"),
        template_parser=_get_app_attr(request, "template_parser"),
    )


async def get_project_repository(db_client=Depends(get_db_client)) -> ProjectRepository:
    """Provide an initialized ProjectRepository for MongoDB operations."""
    return await ProjectRepository.create_instance(db_client=db_client)


async def get_asset_repository(db_client=Depends(get_db_client)) -> AssetRepository:
    """Provide an initialized AssetRepository for MongoDB operations."""
    return await AssetRepository.create_instance(db_client=db_client)


async def get_chunk_repository(db_client=Depends(get_db_client)) -> ChunkRepository:
    """Provide an initialized ChunkRepository for MongoDB operations."""
    return await ChunkRepository.create_instance(db_client=db_client)


def get_usage_repository(db_client=Depends(get_db_client)) -> UsageRepository:
    """Provide the privacy-minimized LLM usage repository."""
    return UsageRepository(db_client=db_client)


def get_file_service() -> FileService:
    """Provide a stateless FileService for upload validation and path generation."""
    return FileService()
