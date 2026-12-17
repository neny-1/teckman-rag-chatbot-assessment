from app.core.config import get_settings
from app.repositories.schemas import Project
from app.services.answering import AnsweringService
from app.services.indexing import VectorIndexingService
from app.services.retrieval import RetrievalService
import json
import uuid

class RAGService:

    def __init__(self, vectordb_client, generation_client, 
                 embedding_client, template_parser):
        self.app_settings = get_settings()

        self.vectordb_client = vectordb_client
        self.generation_client = generation_client
        self.embedding_client = embedding_client
        self.template_parser = template_parser
        self.indexing_service = VectorIndexingService(
            vectordb_client=vectordb_client,
            embedding_client=embedding_client,
        )
        self.retrieval_service = RetrievalService(
            vectordb_client=vectordb_client,
            embedding_client=embedding_client,
        )
        self.answering_service = AnsweringService(
            generation_client=generation_client,
            template_parser=template_parser,
            settings=self.app_settings,
        )

    def create_collection_name(self, project_id: str)->str:
        return f"collection_{project_id}".strip()

    def reset_vector_db_collection(self, project: Project)->str:
        collection_name = self.create_collection_name(project_id=project.project_id)
        return self.vectordb_client.delete_collection(collection_name=collection_name)
    
    def get_vector_db_collection_info(self, project: Project):
        collection_name = self.create_collection_name(project_id=project.project_id)
        collection_info = self.vectordb_client.get_collection_info(collection_name=collection_name)
        if collection_info is None:
            return None

        return json.loads(
            json.dumps(collection_info, default=lambda o: o.__dict__) # convert object to dict for json serialization
        )

    def index_into_vector_db(self, project, chunks_ids, data_chunks, do_reset: bool = False):
        return self.indexing_service.index_chunks(
            project=project,
            chunks_ids=chunks_ids,
            data_chunks=data_chunks,
            do_reset=do_reset,
        )

    async def index_project_from_repository(
        self,
        project: Project,
        chunk_repository,
        do_reset: bool = False,
    ) -> tuple[bool, int]:
        """Paginate stored MongoDB chunks for a project and index them into Qdrant."""
        page_no = 1
        inserted_items_count = 0

        while True:
            page_chunks = await chunk_repository.get_project_chunks(
                project_id=project.id,
                page_num=page_no,
            )
            if not page_chunks:
                break

            page_no += 1
            chunks_ids = [
                str(uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{project.project_id}:{chunk.id}",
                ))
                for chunk in page_chunks
            ]
            inserted = self.index_into_vector_db(
                project=project,
                chunks_ids=chunks_ids,
                data_chunks=page_chunks,
                do_reset=bool(do_reset and inserted_items_count == 0),
            )
            if not inserted:
                return False, inserted_items_count
            inserted_items_count += len(page_chunks)

        if inserted_items_count == 0 and do_reset:
            self.reset_vector_db_collection(project=project)

        return True, inserted_items_count
    
    # search_vector_db_collection for search route in nlp.py
    def search_vector_db_collection(self, project: Project, query: str, limit: int = 5)->str:
        return self.retrieval_service.search(project=project, query=query, limit=limit)

    def _contextualize_query(self, query: str, conversation_history: list | None) -> str:
        """Rewrite follow-up questions into standalone search queries using recent chat turns."""
        if not conversation_history or not self.generation_client:
            return query

        recent_turns = "\n".join(
            f"{'User' if getattr(m, 'role', '') == 'user' else 'Assistant'}: {getattr(m, 'content', '')}"
            for m in conversation_history[-6:]
        )
        rewrite_system = (
            "Rewrite the latest user message into a concise standalone search query in its original language "
            "by resolving pronouns/references from the conversation history. "
            "If the message is already standalone, greeting/small talk, or asks about personal details the user shared, "
            "return it unchanged. Output only the rewritten query text."
        )
        try:
            rewritten = self.generation_client.generate_text(
                prompt=f"Conversation:\n{recent_turns}\n\nLatest message: {query}",
                chat_history=[
                    self.generation_client.construct_prompt(
                        prompt=rewrite_system,
                        role=self.generation_client.enums.SYSTEM.value,
                    )
                ],
                max_output_tokens=120,
                temperature=0.0,
            )
            cleaned = (rewritten or "").strip()
            return cleaned if cleaned else query
        except Exception:
            return query

    def answer_question(
        self,
        project: Project,
        query: str,
        limit: int = 10,
        conversation_history: list = None,
    )->str:
        search_query = self._contextualize_query(query=query, conversation_history=conversation_history)
        search_limit = max(limit * 6, 30)
        retrieved_documents = self.retrieval_service.search(
            project=project,
            query=search_query,
            limit=search_limit,
        )
        return self.answering_service.answer(
            query=query,
            retrieved_documents=retrieved_documents,
            conversation_history=conversation_history,
            max_documents=limit,
        )
