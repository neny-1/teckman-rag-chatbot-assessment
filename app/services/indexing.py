from app.providers.llm.enums import DocumentTypeEnum


class VectorIndexingService:
    """Create embeddings for stored chunks and write them into Qdrant."""

    def __init__(self, vectordb_client, embedding_client):
        self.vectordb_client = vectordb_client
        self.embedding_client = embedding_client

    @staticmethod
    def collection_name(project_id: str) -> str:
        return f"collection_{project_id}".strip()

    def index_chunks(self, project, chunks_ids, data_chunks, do_reset: bool = False) -> bool:
        collection_name = self.collection_name(project.project_id)
        texts = [chunk.chunk_text for chunk in data_chunks]
        metadata = [chunk.chunk_metadata for chunk in data_chunks]

        vectors = []
        for text in texts:
            vector = self.embedding_client.embed_text(
                text=text,
                document_type=DocumentTypeEnum.DOCUMENT.value,
            )
            if not vector:
                return False
            vectors.append(vector)

        self.vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=self.embedding_client.embedding_size,
            do_reset=do_reset,
        )
        return bool(self.vectordb_client.insert_many(
            collection_name=collection_name,
            texts=texts,
            vectors=vectors,
            metadata=metadata,
            record_ids=chunks_ids,
        ))
