from app.providers.llm.enums import DocumentTypeEnum
from app.services.indexing import VectorIndexingService


class RetrievalService:
    """Embed a question and retrieve its closest document chunks."""

    def __init__(self, vectordb_client, embedding_client):
        self.vectordb_client = vectordb_client
        self.embedding_client = embedding_client

    def search(self, project, query: str, limit: int = 5):
        vector = self.embedding_client.embed_text(
            text=query,
            document_type=DocumentTypeEnum.QUERY.value,
        )
        if not vector:
            return []

        results = self.vectordb_client.search_by_vector(
            collection_name=VectorIndexingService.collection_name(project.project_id),
            vector=vector,
            limit=limit,
        )
        return results or []
