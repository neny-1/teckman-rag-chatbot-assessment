from enum import Enum

# Enum for DataBase
class DataBaseEnum(Enum):
    COLLECTION_PROJECT_NAME = "projects"
    COLLECTION_CHUNK_NAME="chunks"
    COLLECTION_ASSET_NAME = "assets"
    COLLECTION_USAGE_NAME = "llm_usage"
    COLLECTION_CONVERSATION_NAME = "conversations"
