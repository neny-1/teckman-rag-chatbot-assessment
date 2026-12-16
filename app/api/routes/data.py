from fastapi import APIRouter,Depends,UploadFile,status,Request,File
from fastapi.responses import JSONResponse
from app.core.enums import ResponseSignal, AssetTypeEnum
import aiofiles  
import os
import logging
from app.core.config import get_settings, Settings
from app.services.files import FileService
from app.services.ingestion import DocumentIngestionService
from app.api.schemas.process_request import ProcessRequest
from app.repositories.mongo import AssetRepository, ChunkRepository, ProjectRepository
from app.repositories.schemas import DataChunks, Asset

logger: logging.Logger = logging.getLogger('uvicorn.error')

data_router = APIRouter()

# Reuse stateless file validation and path helpers for each request.
file_service = FileService()

@data_router.post("/upload/{project_id}") # endpoint
async def upload_data(request:Request,project_id:str,file:UploadFile,app_settings:Settings =Depends(get_settings)):
    
    project_repository = await ProjectRepository.create_instance(db_client=request.app.db_client)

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
    asset_repository = await AssetRepository.create_instance(
        db_client=request.app.db_client
    )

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
async def process_endpoint(request: Request, project_id: str, process_request: ProcessRequest):

    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset = process_request.do_reset

    project_repository = await ProjectRepository.create_instance(
        db_client=request.app.db_client
    )

    project = await project_repository.get_project_or_create_one(
        project_id=project_id
    )

    asset_repository = await AssetRepository.create_instance(
            db_client=request.app.db_client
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

    chunk_repository = await ChunkRepository.create_instance(
                        db_client=request.app.db_client
                    )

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
# tast function for test 
@data_router.post("/test/{file_id}")
async def create_upload_file(file: UploadFile=File(...)):
    return {"filename": file.filename}
  
