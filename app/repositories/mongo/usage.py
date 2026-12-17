from datetime import datetime, timezone

from app.core.enums.database import DataBaseEnum
from app.repositories.mongo.base import MongoRepository


class UsageRepository(MongoRepository):
    """Store token totals only; conversation text is never written here."""

    def __init__(self, db_client):
        super().__init__(db_client)
        self.collection = self.db_client[DataBaseEnum.COLLECTION_USAGE_NAME.value]

    async def init_collection(self):
        await self.collection.create_index(
            [("project_id", 1), ("conversation_id", 1), ("usage_type", 1)],
            name="project_conversation_usage_unique",
            unique=True,
        )

    async def record_answer_usage(
        self,
        project_id: str,
        conversation_id: str,
        usage_type: str,
        usage: dict,
        channel: str = "web",
        conversation_title: str | None = None,
    ) -> None:
        await self.init_collection()
        now = datetime.now(timezone.utc)
        prompt_tokens = max(0, int(usage.get("prompt_tokens") or 0))
        completion_tokens = max(0, int(usage.get("completion_tokens") or 0))
        total_tokens = max(0, int(usage.get("total_tokens") or (prompt_tokens + completion_tokens)))
        reported_calls = max(0, int(usage.get("reported_calls") or 0))
        unreported_calls = max(0, int(usage.get("unreported_calls") or 0))

        update_fields = {
            "updated_at": now,
            "model": usage.get("model"),
            "provider": usage.get("provider"),
            "channel": channel,
        }
        if conversation_title:
            update_fields["conversation_title"] = conversation_title[:160]

        await self.collection.update_one(
            {
                "project_id": project_id,
                "conversation_id": conversation_id,
                "usage_type": usage_type,
            },
            {
                "$setOnInsert": {
                    "project_id": project_id,
                    "conversation_id": conversation_id,
                    "usage_type": usage_type,
                    "created_at": now,
                },
                "$set": update_fields,
                "$inc": {
                    "questions": 1,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                    "reported_calls": reported_calls,
                    "unreported_calls": unreported_calls,
                },
            },
            upsert=True,
        )

    async def get_project_summary(self, project_id: str) -> dict:
        cursor = self.collection.find({"project_id": project_id}).sort("updated_at", -1)
        records = await cursor.to_list(length=None)
        serialized = []
        for record in records:
            serialized.append({
                "conversation_id": record.get("conversation_id", ""),
                "usage_type": record.get("usage_type", "chat"),
                "channel": record.get("channel", "web"),
                "conversation_title": record.get("conversation_title"),
                "questions": int(record.get("questions", 0)),
                "prompt_tokens": int(record.get("prompt_tokens", 0)),
                "completion_tokens": int(record.get("completion_tokens", 0)),
                "total_tokens": int(record.get("total_tokens", 0)),
                "reported_calls": int(record.get("reported_calls", 0)),
                "unreported_calls": int(record.get("unreported_calls", 0)),
                "model": record.get("model"),
                "provider": record.get("provider"),
                "created_at": record.get("created_at").isoformat() if record.get("created_at") else None,
                "updated_at": record.get("updated_at").isoformat() if record.get("updated_at") else None,
            })

        chat_records = [record for record in serialized if record["usage_type"] == "chat"]
        evaluation_records = [record for record in serialized if record["usage_type"] == "evaluation"]

        def totals(items):
            return {
                "questions": sum(item["questions"] for item in items),
                "prompt_tokens": sum(item["prompt_tokens"] for item in items),
                "completion_tokens": sum(item["completion_tokens"] for item in items),
                "total_tokens": sum(item["total_tokens"] for item in items),
                "reported_calls": sum(item["reported_calls"] for item in items),
                "unreported_calls": sum(item["unreported_calls"] for item in items),
            }

        chat_totals = totals(chat_records)
        evaluation_totals = totals(evaluation_records)
        all_totals = totals(serialized)
        return {
            "summary": {
                **all_totals,
                "conversations": len(chat_records),
                "evaluation_cases": len(evaluation_records),
                "chat_questions": chat_totals["questions"],
                "chat_tokens": chat_totals["total_tokens"],
                "evaluation_questions": evaluation_totals["questions"],
                "evaluation_tokens": evaluation_totals["total_tokens"],
                "usage_complete": all_totals["unreported_calls"] == 0,
            },
            "conversations": chat_records,
            "evaluations": evaluation_records,
        }

