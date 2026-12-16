from app.core.config import get_settings
from app.repositories.schemas import Project
from app.services.answering import AnsweringService
from app.services.indexing import VectorIndexingService
from app.services.retrieval import RetrievalService
import json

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
    
    def get_vector_db_collection_info(self, project: Project)->str:
        collection_name = self.create_collection_name(project_id=project.project_id)
        collection_info = self.vectordb_client.get_collection_info(collection_name=collection_name)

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
    
    # search_vector_db_collection for search route in nlp.py
    def search_vector_db_collection(self, project: Project, query: str, limit: int = 5)->str:
        return self.retrieval_service.search(project=project, query=query, limit=limit)

    def answer_question(
        self,
        project: Project,
        query: str,
        limit: int = 10,
        conversation_history: list = None,
    )->str:

        retrieved_documents = self.retrieval_service.search(
            project=project,
            query=query,
            limit=limit,
        )
        return self.answering_service.answer(
            query=query,
            retrieved_documents=retrieved_documents,
            conversation_history=conversation_history,
        )
