import logging

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.dependencies import get_usage_repository, validate_project_id
from app.repositories.mongo import UsageRepository


logger = logging.getLogger("uvicorn.error")
monitoring_router = APIRouter()


@monitoring_router.get("/monitoring/{project_id}")
async def get_project_monitoring(
    project_id: str = Depends(validate_project_id),
    usage_repository: UsageRepository = Depends(get_usage_repository),
):
    try:
        return await usage_repository.get_project_summary(project_id)
    except Exception as exc:
        logger.exception("Could not read LLM usage metrics")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="تعذر تحميل مؤشرات الاستخدام. تحقق من اتصال MongoDB.",
        ) from exc
