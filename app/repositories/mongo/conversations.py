"""MongoDB persistence for channel conversation context."""

from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ASCENDING, ReturnDocument

from app.core.enums.database import DataBaseEnum
from app.repositories.mongo.base import MongoRepository


class ConversationRepository(MongoRepository):
    """Persist a bounded recent transcript for each external chat channel."""

    def __init__(self, db_client):
        super().__init__(db_client)
        self.collection = self.db_client[DataBaseEnum.COLLECTION_CONVERSATION_NAME.value]

    async def init_collection(self):
        await self.collection.create_index(
            [("project_id", ASCENDING), ("channel", ASCENDING), ("channel_chat_id", ASCENDING)],
            name="project_channel_chat_unique",
            unique=True,
        )

    async def get_or_create(
        self,
        project_id: str,
        channel: str,
        channel_chat_id: str,
    ) -> dict:
        now = datetime.now(timezone.utc)
        return await self.collection.find_one_and_update(
            {
                "project_id": project_id,
                "channel": channel,
                "channel_chat_id": channel_chat_id,
            },
            {
                "$setOnInsert": {
                    "project_id": project_id,
                    "channel": channel,
                    "channel_chat_id": channel_chat_id,
                    "conversation_id": f"{channel}-{uuid4().hex}",
                    "messages": [],
                    "created_at": now,
                    "updated_at": now,
                }
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )

    async def get_recent_messages(
        self,
        project_id: str,
        channel: str,
        channel_chat_id: str,
        limit: int,
    ) -> list[dict]:
        if limit <= 0:
            return []
        conversation = await self.get_or_create(project_id, channel, channel_chat_id)
        return conversation.get("messages", [])[-limit:]

    async def append_exchange(
        self,
        project_id: str,
        channel: str,
        channel_chat_id: str,
        user_message: str,
        assistant_message: str,
        retained_messages: int,
    ) -> dict:
        conversation = await self.get_or_create(project_id, channel, channel_chat_id)
        now = datetime.now(timezone.utc)
        keep_count = max(2, retained_messages)
        await self.collection.update_one(
            {"_id": conversation["_id"]},
            {
                "$push": {
                    "messages": {
                        "$each": [
                            {"role": "user", "content": user_message, "created_at": now},
                            {"role": "assistant", "content": assistant_message, "created_at": now},
                        ],
                        "$slice": -keep_count,
                    }
                },
                "$set": {"updated_at": now},
            },
        )
        return conversation

    async def start_new(
        self,
        project_id: str,
        channel: str,
        channel_chat_id: str,
    ) -> dict:
        await self.get_or_create(project_id, channel, channel_chat_id)
        now = datetime.now(timezone.utc)
        return await self.collection.find_one_and_update(
            {
                "project_id": project_id,
                "channel": channel,
                "channel_chat_id": channel_chat_id,
            },
            {
                "$set": {
                    "conversation_id": f"{channel}-{uuid4().hex}",
                    "messages": [],
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
