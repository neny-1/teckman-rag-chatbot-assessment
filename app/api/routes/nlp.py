from fastapi import APIRouter,Request,status
from fastapi.responses import JSONResponse
from app.core.enums import ResponseSignal
from app.api.schemas.nlp import PushRequest, SearchRequest
from app.repositories.mongo import ChunkRepository, ProjectRepository
from app.services.rag import RAGService
import logging
import uuid
logger = logging.getLogger('uvicorn.error')

nlp_router = APIRouter()

@nlp_router.post("/store/{project_id}") # endpoint
async def index_project(request:Request,project_id:str,push_request:PushRequest):

    project_repository = await ProjectRepository.create_instance(db_client=request.app.db_client)
    chunk_repository = await ChunkRepository.create_instance(db_client=request.app.db_client)

    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })
    
    rag_service = RAGService(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser
    )

    has_records = True
    page_no = 1
    inserted_items_count = 0

    while has_records:

        # get all chunks for this project id =>use pagination
        page_chunks = await chunk_repository.get_project_chunks(project_id=project.id,page_num=page_no)
        if len(page_chunks):
            page_no += 1
        if not page_chunks or len(page_chunks) == 0:
            has_records = False
            break

        chunks_ids = [
            str(uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"{project.project_id}:{chunk.id}",
            ))
            for chunk in page_chunks
        ]
        
        # store chunks or index into vector db
        inserted = rag_service.index_into_vector_db(
            project=project,
            chunks_ids=chunks_ids,
            data_chunks=page_chunks,
        # Reset only on the first page. Resetting every batch would erase
        # chunks indexed from the previous page.
        do_reset=bool(push_request.do_reset and inserted_items_count == 0)
        )

        if not inserted:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "Signal":ResponseSignal.INSERT_INTO_VECTOR_DB_FAILED.value
                })
        inserted_items_count += len(page_chunks)
    return JSONResponse(
        content={
            "Signal":ResponseSignal.INSERT_INTO_VECTOR_DB_SUCCESS.value,
            "inserted_items_count":inserted_items_count
        })

@nlp_router.get("/info/{project_id}") # endpoint
async def get_project_index_info(request:Request,project_id:str):

    project_repository = await ProjectRepository.create_instance(db_client=request.app.db_client)

    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })
    
    rag_service = RAGService(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser
    )

    collection_info = rag_service.get_vector_db_collection_info(project=project)

    return JSONResponse(
        content={
            "Signal":ResponseSignal.GET_COLLECTION_INFO_SUCCESS.value,
            "collection_info":collection_info
        })

@nlp_router.post("/search/{project_id}") # endpoint
async def search_project(request:Request,project_id:str,search_request:SearchRequest):

    project_repository = await ProjectRepository.create_instance(db_client=request.app.db_client)

    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })
    
    rag_service = RAGService(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser
    )

    search_results = rag_service.search_vector_db_collection(
        project=project,
        query=search_request.query,
        limit=search_request.limit
    )

    if not search_results:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.VECTOR_SEARCH_FAILED.value
            })
    return JSONResponse(
        content={
            "Signal":ResponseSignal.VECTOR_SEARCH_SUCCESS.value,
            "search_results":[result.dict() for result in search_results]
        })
    
@nlp_router.post("/answer/{project_id}") # endpoint
async def search_project(request:Request,project_id:str,search_request:SearchRequest):

    project_repository = await ProjectRepository.create_instance(db_client=request.app.db_client)

    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })
    
    rag_service = RAGService(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser
    )

    answer,full_prompt,chat_history,documents_with_scores = rag_service.answer_question(
        project=project,
        query=search_request.query,
        limit=search_request.limit,
        conversation_history=search_request.conversation_history,
    )

    if not answer:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.ANSWER_GENERATION_FAILED.value
            })
    
    # Prepare documents with their scores for the response
    documents_info = []
    for index, doc in enumerate(documents_with_scores, start=1):
        metadata = doc.metadata or {}
        source_path = str(metadata.get("source", "Unknown document"))
        source = source_path.replace("\\", "/").rsplit("/", 1)[-1]
        raw_page = metadata.get("page")
        page = int(raw_page) + 1 if raw_page is not None else None
        documents_info.append({
            "label": f"S{index}",
            "source": source,
            "page": page,
            "score": round(float(doc.score), 4),
        })
    
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "Signal":ResponseSignal.ANSWER_GENERATION_SUCCESS.value,
            "answer":answer,
            "sources":documents_info,
        })
