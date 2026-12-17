from datetime import datetime
import asyncio
from pathlib import Path
from bson.objectid import ObjectId
from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse
from app.core.enums import ResponseSignal, AssetTypeEnum
import aiofiles  
import os
import logging
from pymongo.errors import DuplicateKeyError
from app.core.config import get_settings, Settings
from app.core.dependencies import (
    get_asset_repository,
    get_chunk_repository,
    get_file_service,
    get_project_repository,
    get_rag_service,
    validate_project_id,
)
from app.services.files import FileService
from app.services.ingestion import DocumentIngestionService
from app.services.projects import ProjectFilesService
from app.services.rag import RAGService
from app.api.schemas.process_request import ProcessRequest
from app.repositories.mongo import AssetRepository, ChunkRepository, ProjectRepository
from app.repositories.schemas import DataChunks, Asset

logger: logging.Logger = logging.getLogger('uvicorn.error')

data_router = APIRouter()

@data_router.post("/upload/{project_id}") # endpoint
async def upload_data(
    file: UploadFile,
    project_id: str = Depends(validate_project_id),
    app_settings: Settings = Depends(get_settings),
    project_repository: ProjectRepository = Depends(get_project_repository),
    asset_repository: AssetRepository = Depends(get_asset_repository),
    file_service: FileService = Depends(get_file_service),
):
    project = await project_repository.get_project_or_create_one(project_id=project_id)

    # validate the uploaded file 
    is_valid,result_signal = file_service.validate_uploaded_file(file=file)
    if not is_valid:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "signal": str(result_signal.value),
            }
        )
    
    content_sha256 = await file_service.sha256_upload(file)
    existing_assets = await asset_repository.get_all_project_assets(
        asset_project_id=project.id,
        asset_type=AssetTypeEnum.FILE.value,
    )
    project_dir = Path(ProjectFilesService().get_project_path(project_id=project_id))
    for existing_asset in existing_assets:
        existing_hash = getattr(existing_asset, "content_sha256", None)
        legacy_path = project_dir / existing_asset.asset_name
        if not existing_hash and legacy_path.is_file():
            existing_hash = await asyncio.to_thread(file_service.sha256_path, str(legacy_path))
            try:
                await asset_repository.set_content_sha256(existing_asset.id, existing_hash)
            except DuplicateKeyError:
                # Legacy libraries may already contain duplicate files. Continue
                # checking without interrupting a valid new upload.
                pass
        if existing_hash and existing_hash == content_sha256:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "signal": "duplicate_file",
                    "detail": f"هذا الملف موجود بالفعل باسم «{existing_asset.asset_name.split('_', 1)[-1]}». لم يتم رفع نسخة ثانية.",
                    "existing_document": existing_asset.asset_name.split("_", 1)[-1],
                },
            )

    # 
    file_path,file_id = file_service.generate_unique_filename(
        orig_file_name=file.filename,
        project_id=project_id
    )
    try:
        async with aiofiles.open(file_path, "wb") as f:
            # read the file in chunks 
            while chunk := await file.read(app_settings.FILE_DEFAULT_CHUNK_SIZE):
                await f.write(chunk)      

    # error while uploading the file                 
        asset_resource = Asset(
            asset_project_id=project.id,
            asset_type=AssetTypeEnum.FILE.value,
            asset_name=file_id,
            asset_size=os.path.getsize(file_path),
            content_sha256=content_sha256,
        )
        await asset_repository.create_asset(asset=asset_resource)
    except DuplicateKeyError:
        Path(file_path).unlink(missing_ok=True)
        duplicate = await asset_repository.get_asset_by_content_sha256(project.id, content_sha256)
        existing_name = duplicate.asset_name.split("_", 1)[-1] if duplicate else file.filename
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "signal": "duplicate_file",
                "detail": f"هذا الملف موجود بالفعل باسم «{existing_name}». لم يتم رفع نسخة ثانية.",
                "existing_document": existing_name,
            },
        )
    except Exception as e:
        Path(file_path).unlink(missing_ok=True)
        logger.error(f"error while uploading the file :{e}")
        return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.FILL_FAILED_upload.value
                }
        )

    return JSONResponse(
            content={
                "signal": ResponseSignal.FILL_Success_upload.value,
            }
        )

# new endpoint
@data_router.post("/process/{project_id}")
async def process_endpoint(
    process_request: ProcessRequest,
    project_id: str = Depends(validate_project_id),
    app_settings: Settings = Depends(get_settings),
    project_repository: ProjectRepository = Depends(get_project_repository),
    asset_repository: AssetRepository = Depends(get_asset_repository),
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
):

    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset = process_request.do_reset

    project = await project_repository.get_project_or_create_one(
        project_id=project_id
    )

    project_files_ids = {}
    if process_request.file_id:
        asset_record = await asset_repository.get_asset_record(
            asset_project_id=project.id,
            asset_name=process_request.file_id
        )

        if asset_record is None:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.FILE_ID_ERROR.value,
                }
            )

        project_files_ids = {
            asset_record.id: asset_record.asset_name
        }
    
    else:
        
        project_files = await asset_repository.get_all_project_assets(
            asset_project_id=project.id,
            asset_type=AssetTypeEnum.FILE.value,
        )

        project_files_ids = {
            record.id: record.asset_name
            for record in project_files
        }

    if len(project_files_ids) == 0:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "signal": ResponseSignal.NO_FILES_ERROR.value,
            }
        )
    
    ingestion_service = DocumentIngestionService(project_id=project_id, settings=app_settings)

    no_records = 0
    no_files = 0

    if do_reset == 1:
        _ = await chunk_repository.delete_chunks_by_project_id(
            project_id=project.id
        )

    for asset_id, file_id in project_files_ids.items():

        file_content = ingestion_service.get_file_content(file_id=file_id)

        if file_content is None:
            logger.error(f"Error while processing file: {file_id}")
            continue

        file_chunks = ingestion_service.process_file_content(
            file_content=file_content,
            file_id=file_id,
            chunk_size=chunk_size,
            chunk_overlap=overlap_size
        )

        if file_chunks is None or len(file_chunks) == 0:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.PROCESSING_FAILED.value
                }
            )

        file_chunks_records = [
            DataChunks(
                chunk_text=chunk.page_content,
                chunk_metadata={
                    **chunk.metadata,
                    # Keep a user-facing file name instead of leaking the local path.
                    "source": file_id.split("_", 1)[-1],
                    "urls": ingestion_service.extract_urls(chunk.page_content)
                    or chunk.metadata.get("urls", []),
                },
                chunk_order=i+1,
                chunk_project_id=project.id,
                chunk_asset_id=asset_id
            )
            for i, chunk in enumerate(file_chunks)
        ]

        no_records += await chunk_repository.insert_many_chunks(chunks=file_chunks_records)
        no_files += 1

    return JSONResponse(
        content={
            "signal": ResponseSignal.PROCESSING_SUCCESS.value,
            "inserted_chunks": no_records,
            "processed_files": no_files
        }
    )


@data_router.get("/documents/{project_id}")
async def list_project_documents(
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    asset_repository: AssetRepository = Depends(get_asset_repository),
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    """Return uploaded documents, chunk counts, and Qdrant index readiness for a project."""
    project = await project_repository.get_project_or_create_one(project_id=project_id)
    assets = await asset_repository.get_all_project_assets(
        asset_project_id=project.id,
        asset_type=AssetTypeEnum.FILE.value,
    )
    chunk_counts, total_chunks = await chunk_repository.count_chunks_by_asset(project_id=project.id)
    collection_info = rag_service.get_vector_db_collection_info(project=project)
    indexed_vectors = int((collection_info or {}).get("points_count") or 0)

    documents = [
        {
            "id": str(asset.id),
            "file_id": asset.asset_name,
            "name": asset.asset_name.split("_", 1)[-1],
            "size_bytes": asset.asset_size or 0,
            "chunks_count": chunk_counts.get(str(asset.id), 0),
            "uploaded_at": asset.asset_pushed_at.isoformat() if isinstance(asset.asset_pushed_at, datetime) else None,
        }
        for asset in reversed(assets)
    ]

    return {
        "project_id": project_id,
        "documents": documents,
        "total_chunks": total_chunks,
        "indexed_vectors": indexed_vectors,
        "ready": indexed_vectors > 0,
    }


@data_router.delete("/documents/{project_id}")
async def clear_project_documents(
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    asset_repository: AssetRepository = Depends(get_asset_repository),
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    """Delete all uploaded files, chunks, and Qdrant embeddings for a project."""
    project = await project_repository.get_project_or_create_one(project_id=project_id)
    rag_service.reset_vector_db_collection(project=project)
    deleted_chunks = await chunk_repository.delete_chunks_by_project_id(project_id=project.id)
    deleted_assets = await asset_repository.delete_assets_by_project_id(asset_project_id=project.id)

    project_dir = Path(ProjectFilesService().get_project_path(project_id=project_id))
    if project_dir.exists():
        for file_path in project_dir.iterdir():
            if file_path.is_file():
                file_path.unlink(missing_ok=True)

    return {
        "signal": "project_documents_cleared",
        "deleted_assets": deleted_assets,
        "deleted_chunks": deleted_chunks,
    }


@data_router.delete("/documents/{project_id}/{asset_id}")
async def delete_project_document(
    asset_id: str,
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    asset_repository: AssetRepository = Depends(get_asset_repository),
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    """Delete one uploaded document, its chunks, and refresh the vector index."""
    if not ObjectId.is_valid(asset_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid asset_id format.",
        )

    project = await project_repository.get_project_or_create_one(project_id=project_id)
    asset = await asset_repository.get_asset_by_id(asset_project_id=project.id, asset_id=asset_id)
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    project_dir = Path(ProjectFilesService().get_project_path(project_id=project_id))
    file_path = project_dir / asset.asset_name
    if file_path.is_file():
        file_path.unlink(missing_ok=True)

    deleted_chunks = await chunk_repository.delete_chunks_by_asset_id(
        project_id=project.id,
        asset_id=asset.id,
    )
    deleted_assets = await asset_repository.delete_asset_by_id(
        asset_project_id=project.id,
        asset_id=asset.id,
    )
    remaining_assets = await asset_repository.get_all_project_assets(
        asset_project_id=project.id,
        asset_type=AssetTypeEnum.FILE.value,
    )
    if not remaining_assets:
        deleted_chunks += await chunk_repository.delete_chunks_by_project_id(
            project_id=project.id
        )

    ok, indexed_vectors = await rag_service.index_project_from_repository(
        project=project,
        chunk_repository=chunk_repository,
        do_reset=True,
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Deleted document, but failed to refresh vector index.",
        )

    return {
        "signal": "document_deleted",
        "deleted_assets": deleted_assets,
        "deleted_chunks": deleted_chunks,
        "indexed_vectors": indexed_vectors,
    }
  
