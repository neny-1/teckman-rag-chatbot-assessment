from app.providers.llm.enums import DocumentTypeEnum


class VectorIndexingService:
    """Create embeddings for stored chunks and write them into Qdrant."""

    def __init__(self, vectordb_client, embedding_client):
        self.vectordb_client = vectordb_client
        self.embedding_client = embedding_client

    @staticmethod
    def collection_name(project_id: str) -> str:
        return f"collection_{project_id}".strip()

    def _embed_batch(self, texts: list[str]) -> list | None:
        if hasattr(self.embedding_client, "embed_texts"):
            return self.embedding_client.embed_texts(
                texts=texts,
                document_type=DocumentTypeEnum.DOCUMENT.value,
            )

        vectors = []
        for text in texts:
            vector = self.embedding_client.embed_text(
                text=text,
                document_type=DocumentTypeEnum.DOCUMENT.value,
            )
            if not vector:
                return None
            vectors.append(vector)
        return vectors

    def index_chunks(
        self,
        project,
        chunks_ids,
        data_chunks,
        do_reset: bool = False,
        batch_size: int = 50,
    ) -> bool:
        collection_name = self.collection_name(project.project_id)
        texts = [chunk.chunk_text for chunk in data_chunks]
        metadata = [chunk.chunk_metadata for chunk in data_chunks]

        vectors = []
        for start in range(0, len(texts), batch_size):
            batch_vectors = self._embed_batch(texts[start : start + batch_size])
            if not batch_vectors or len(batch_vectors) != len(texts[start : start + batch_size]):
                return False
            vectors.extend(batch_vectors)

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
