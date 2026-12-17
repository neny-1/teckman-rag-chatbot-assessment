from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from app.core.dependencies import (
    get_chunk_repository,
    get_project_repository,
    get_rag_service,
    get_usage_repository,
    validate_project_id,
)
from app.core.enums import ResponseSignal
from app.api.schemas.nlp import PushRequest, SearchRequest
from app.repositories.mongo import ChunkRepository, ProjectRepository, UsageRepository
from app.services.rag import RAGService
from app.services.token_usage import unavailable_usage
import logging
logger = logging.getLogger('uvicorn.error')

nlp_router = APIRouter()

@nlp_router.post("/store/{project_id}") # endpoint
async def index_project(
    push_request: PushRequest,
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })

    ok, inserted_items_count = await rag_service.index_project_from_repository(
        project=project,
        chunk_repository=chunk_repository,
        do_reset=bool(push_request.do_reset),
    )
    if not ok:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal": ResponseSignal.INSERT_INTO_VECTOR_DB_FAILED.value
            },
        )
    return JSONResponse(
        content={
            "Signal":ResponseSignal.INSERT_INTO_VECTOR_DB_SUCCESS.value,
            "inserted_items_count":inserted_items_count
        })

@nlp_router.delete("/store/{project_id}")
async def clear_project_embeddings(
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    """Clear only Qdrant vector embeddings for a project while keeping uploaded files/chunks."""
    project = await project_repository.get_project_or_create_one(project_id=project_id)
    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"Signal": ResponseSignal.PROJECT_NOT_FOUND.value},
        )

    rag_service.reset_vector_db_collection(project=project)
    return JSONResponse(
        content={
            "Signal": "vector_index_cleared",
            "project_id": project_id,
        }
    )

@nlp_router.get("/info/{project_id}") # endpoint
async def get_project_index_info(
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })

    collection_info = rag_service.get_vector_db_collection_info(project=project)

    return JSONResponse(
        content={
            "Signal":ResponseSignal.GET_COLLECTION_INFO_SUCCESS.value,
            "collection_info":collection_info
        })

@nlp_router.post("/search/{project_id}") # endpoint
async def search_project(
    search_request: SearchRequest,
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    rag_service: RAGService = Depends(get_rag_service),
):
    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })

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
async def answer_project(
    search_request: SearchRequest,
    project_id: str = Depends(validate_project_id),
    project_repository: ProjectRepository = Depends(get_project_repository),
    rag_service: RAGService = Depends(get_rag_service),
    usage_repository: UsageRepository = Depends(get_usage_repository),
):
    project = await project_repository.get_project_or_create_one(project_id=project_id)

    if not project:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.PROJECT_NOT_FOUND.value
            })

    answer_with_usage = getattr(rag_service, "answer_question_with_usage", None)
    answer_route = None
    router_route = None
    retrieval_diagnostics = []
    if callable(answer_with_usage):
        result = answer_with_usage(
            project=project,
            query=search_request.query,
            limit=search_request.limit,
            conversation_history=search_request.conversation_history,
            include_diagnostics=search_request.usage_type == "evaluation",
        )
        if len(result) == 8:
            answer, full_prompt, chat_history, documents_with_scores, usage, answer_route, retrieved_candidates, router_route = result
            retrieval_diagnostics = [
                {
                    "source": str((doc.metadata or {}).get("source", "Unknown document")).replace("\\", "/").rsplit("/", 1)[-1],
                    "page": int((doc.metadata or {}).get("page")) + 1 if (doc.metadata or {}).get("page") is not None else None,
                    "score": round(float(doc.score), 4),
                    "excerpt": " ".join((doc.text or "").split())[:240],
                }
                for doc in retrieved_candidates
            ]
        elif len(result) == 7:
            answer, full_prompt, chat_history, documents_with_scores, usage, answer_route, retrieved_candidates = result
            router_route = answer_route
        elif len(result) == 6:
            answer, full_prompt, chat_history, documents_with_scores, usage, answer_route = result
            router_route = answer_route
        else:
            answer, full_prompt, chat_history, documents_with_scores, usage = result
            router_route = answer_route
    else:
        answer, full_prompt, chat_history, documents_with_scores = rag_service.answer_question(
            project=project,
            query=search_request.query,
            limit=search_request.limit,
            conversation_history=search_request.conversation_history,
        )
        usage = unavailable_usage()

    if not answer:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal":ResponseSignal.ANSWER_GENERATION_FAILED.value
            })

    if search_request.conversation_id:
        try:
            await usage_repository.record_answer_usage(
                project_id=project_id,
                conversation_id=search_request.conversation_id,
                usage_type=search_request.usage_type,
                usage=usage,
                channel="web",
            )
        except Exception:
            # Metrics are best effort and must not turn a valid answer into an error.
            logger.exception("Could not persist token usage metrics")
    
    # Prepare documents with their scores for the response
    documents_info = []
    for index, doc in enumerate(documents_with_scores, start=1):
        metadata = doc.metadata or {}
        source_path = str(metadata.get("source", "Unknown document"))
        source = source_path.replace("\\", "/").rsplit("/", 1)[-1]
        raw_page = metadata.get("page")
        page = int(raw_page) + 1 if raw_page is not None else None
        raw_excerpt = " ".join((doc.text or "").split())
        excerpt = raw_excerpt[:240] + ("..." if len(raw_excerpt) > 240 else "")
        documents_info.append({
            "label": f"S{index}",
            "source": source,
            "page": page,
            "score": round(float(doc.score), 4),
            "urls": metadata.get("urls") or [],
            "excerpt": excerpt,
        })
    
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "Signal":ResponseSignal.ANSWER_GENERATION_SUCCESS.value,
            "answer":answer,
            "sources":documents_info,
            "usage": usage,
            "route": answer_route,
            "router_route": router_route or answer_route,
            "retrieval_diagnostics": retrieval_diagnostics,
        })
