from fastapi import APIRouter, Depends, UploadFile, status
from fastapi.responses import JSONResponse
from app.core.enums import ResponseSignal, AssetTypeEnum
import aiofiles  
import os
import logging
from app.core.config import get_settings, Settings
from app.core.dependencies import (
    get_asset_repository,
    get_chunk_repository,
    get_file_service,
    get_project_repository,
    validate_project_id,
)
from app.services.files import FileService
from app.services.ingestion import DocumentIngestionService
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
    except Exception as e:
        logger.error(f"error while uploading the file :{e}")
        return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "signal": ResponseSignal.FILL_FAILED_upload.value
                }
        )

    # store the assets into the database
    asset_resource = Asset(
        asset_project_id=project.id,
        asset_type=AssetTypeEnum.FILE.value,
        asset_name=file_id,
        asset_size=os.path.getsize(file_path)
    )

    asset_record = await asset_repository.create_asset(asset=asset_resource)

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
    
    ingestion_service = DocumentIngestionService(project_id=project_id)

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
  
