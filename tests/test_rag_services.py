from types import SimpleNamespace
import unittest

from bson.objectid import ObjectId

from app.prompts.template_parser import TemplateParser
from app.providers.llm.providers.openai_provider import OpenAIProvider
from app.repositories.schemas import DataChunks, Project, RetrievedDocument
from app.services.answering import AnsweringService
from app.services.indexing import VectorIndexingService
from app.services.retrieval import RetrievalService


class _FakeGenerationClient:
    enums = SimpleNamespace(
        SYSTEM=SimpleNamespace(value="system"),
        USER=SimpleNamespace(value="user"),
        ASSISTANT=SimpleNamespace(value="assistant"),
    )

    def __init__(self, response="Test grounded answer"):
        self.response = response
        self.calls = []

    def construct_prompt(self, prompt: str, role: str):
        return {"role": role, "content": prompt.strip()}

    def generate_text(self, prompt: str, chat_history=None, max_output_tokens=None, temperature=None):
        self.calls.append(
            {
                "prompt": prompt,
                "chat_history": list(chat_history or []),
                "max_output_tokens": max_output_tokens,
                "temperature": temperature,
            }
        )
        return self.response


class _BatchEmbeddingClient:
    embedding_size = 3

    def __init__(self, fail=False):
        self.fail = fail
        self.batch_calls = []

    def embed_texts(self, texts, document_type=None):
        self.batch_calls.append((list(texts), document_type))
        if self.fail:
            return None
        return [[0.1, 0.2, 0.3] for _ in texts]

    def embed_text(self, text, document_type=None):
        return None if self.fail else [0.1, 0.2, 0.3]


class _SingleEmbeddingClient:
    embedding_size = 3

    def __init__(self):
        self.single_calls = []

    def embed_text(self, text, document_type=None):
        self.single_calls.append((text, document_type))
        return [0.4, 0.5, 0.6]


class _FakeVectorDB:
    def __init__(self, search_results=None):
        self.created_collections = []
        self.inserted = []
        self.search_calls = []
        self.search_results = search_results

    def create_collection(self, collection_name, embedding_size, do_reset=False):
        self.created_collections.append((collection_name, embedding_size, do_reset))
        return True

    def insert_many(self, collection_name, texts, vectors, metadata=None, record_ids=None):
        self.inserted.append(
            {
                "collection_name": collection_name,
                "texts": list(texts),
                "vectors": list(vectors),
                "metadata": list(metadata or []),
                "record_ids": list(record_ids or []),
            }
        )
        return True

    def search_by_vector(self, collection_name, vector, limit=5):
        self.search_calls.append((collection_name, vector, limit))
        return self.search_results


class AnsweringServiceTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            RAG_MIN_RELEVANCE_SCORE=0.30,
            GENERATION_DEFAULT_OUTPUT_TOKENS=500,
            GENERATION_DEFAULT_TEMPERATURE=0.1,
        )
        self.template_parser = TemplateParser(language="en", default_language="en")
        self.generation_client = _FakeGenerationClient()
        self.service = AnsweringService(
            generation_client=self.generation_client,
            template_parser=self.template_parser,
            settings=self.settings,
        )

    def test_returns_no_answer_when_no_documents_retrieved(self):
        answer, full_prompt, chat_history, sources = self.service.answer(
            query="What is the price?",
            retrieved_documents=[],
        )
        self.assertIn("couldn't find an answer", answer)
        self.assertIsNone(full_prompt)
        self.assertEqual(chat_history, [])
        self.assertEqual(sources, [])
        self.assertEqual(self.generation_client.calls, [])

    def test_returns_no_answer_when_all_scores_below_threshold(self):
        docs = [
            RetrievedDocument(text="Weak snippet", score=0.20, metadata={"source": "doc.pdf", "page": 0}),
        ]
        answer, full_prompt, chat_history, sources = self.service.answer(
            query="What is the price?",
            retrieved_documents=docs,
        )
        self.assertIn("couldn't find an answer", answer)
        self.assertIsNone(full_prompt)
        self.assertEqual(sources, [])
        self.assertEqual(self.generation_client.calls, [])

    def test_filters_out_low_scoring_chunks_and_formats_sources(self):
        docs = [
            RetrievedDocument(text="Noise chunk", score=0.15, metadata={"source": "a/b/noise.pdf", "page": 4}),
            RetrievedDocument(text="Relevant chunk", score=0.82, metadata={"source": "C:\\docs\\guide.pdf", "page": 1}),
        ]
        answer, full_prompt, chat_history, sources = self.service.answer(
            query="How does it work?",
            retrieved_documents=docs,
        )
        self.assertEqual(answer, "Test grounded answer")
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0].text, "Relevant chunk")
        self.assertIn("guide.pdf, page 2", full_prompt)
        self.assertNotIn("Noise chunk", full_prompt)
        self.assertEqual(chat_history[0]["role"], "system")

    def test_caps_conversation_history_to_last_twelve_messages(self):
        docs = [
            RetrievedDocument(text="Relevant chunk", score=0.90, metadata={"source": "guide.pdf", "page": 0}),
        ]
        history = [
            SimpleNamespace(role="user" if i % 2 == 0 else "assistant", content=f"msg-{i}")
            for i in range(15)
        ]
        _, _, chat_history, _ = self.service.answer(
            query="Follow up",
            retrieved_documents=docs,
            conversation_history=history,
        )
        # 1 system prompt + last 12 conversation messages
        self.assertEqual(len(chat_history), 13)
        self.assertEqual(chat_history[1]["content"], "msg-3")
        self.assertEqual(chat_history[-1]["content"], "msg-14")


class VectorIndexingAndRetrievalTests(unittest.TestCase):
    def setUp(self):
        project_oid = ObjectId()
        self.project = Project(_id=project_oid, project_id="demo1")
        self.chunks = [
            DataChunks(
                chunk_text=f"Chunk {i}",
                chunk_metadata={"source": "doc.pdf", "page": i},
                chunk_order=i + 1,
                chunk_project_id=project_oid,
            )
            for i in range(3)
        ]

    def test_indexing_uses_batch_embeddings_when_supported(self):
        embedding_client = _BatchEmbeddingClient()
        vectordb = _FakeVectorDB()
        service = VectorIndexingService(vectordb_client=vectordb, embedding_client=embedding_client)

        ok = service.index_chunks(
            project=self.project,
            chunks_ids=["id-1", "id-2", "id-3"],
            data_chunks=self.chunks,
            do_reset=True,
        )
        self.assertTrue(ok)
        self.assertEqual(len(embedding_client.batch_calls), 1)
        self.assertEqual(vectordb.created_collections, [("collection_demo1", 3, True)])
        self.assertEqual(len(vectordb.inserted[0]["vectors"]), 3)

    def test_indexing_falls_back_to_single_embed_and_handles_failure(self):
        single_client = _SingleEmbeddingClient()
        vectordb = _FakeVectorDB()
        service = VectorIndexingService(vectordb_client=vectordb, embedding_client=single_client)
        self.assertTrue(service.index_chunks(self.project, ["a", "b", "c"], self.chunks))
        self.assertEqual(len(single_client.single_calls), 3)

        failing_client = _BatchEmbeddingClient(fail=True)
        failing_db = _FakeVectorDB()
        failing_service = VectorIndexingService(vectordb_client=failing_db, embedding_client=failing_client)
        self.assertFalse(failing_service.index_chunks(self.project, ["a", "b", "c"], self.chunks))
        self.assertEqual(failing_db.inserted, [])

    def test_retrieval_returns_empty_list_on_embedding_failure(self):
        embedding_client = _BatchEmbeddingClient(fail=True)
        vectordb = _FakeVectorDB()
        service = RetrievalService(vectordb_client=vectordb, embedding_client=embedding_client)

        self.assertEqual(service.search(project=self.project, query="hello"), [])
        self.assertEqual(vectordb.search_calls, [])

    def test_retrieval_queries_expected_collection(self):
        expected = [RetrievedDocument(text="Match", score=0.88, metadata={"source": "a.pdf", "page": 0})]
        embedding_client = _BatchEmbeddingClient()
        vectordb = _FakeVectorDB(search_results=expected)
        service = RetrievalService(vectordb_client=vectordb, embedding_client=embedding_client)

        results = service.search(project=self.project, query="hello", limit=4)
        self.assertEqual(results, expected)
        self.assertEqual(vectordb.search_calls[0][0], "collection_demo1")
        self.assertEqual(vectordb.search_calls[0][2], 4)

    def test_openai_provider_batch_embeddings_preserve_order(self):
        provider = OpenAIProvider(api_key="test-key", default_input_max_characters=5)
        provider.set_embedding_model("text-embedding-3-small", 3)

        recorded = {}

        def fake_create(model, input):
            recorded["model"] = model
            recorded["input"] = input
            return SimpleNamespace(
                data=[
                    SimpleNamespace(index=1, embedding=[0.2, 0.2, 0.2]),
                    SimpleNamespace(index=0, embedding=[0.1, 0.1, 0.1]),
                ]
            )

        provider.client = SimpleNamespace(
            embeddings=SimpleNamespace(create=fake_create),
        )
        vectors = provider.embed_texts(["first text", "second text"])
        self.assertEqual(recorded["model"], "text-embedding-3-small")
        self.assertEqual(recorded["input"], ["first", "secon"])
        self.assertEqual(vectors, [[0.1, 0.1, 0.1], [0.2, 0.2, 0.2]])

    def test_openai_provider_batch_embeddings_handle_none_indices(self):
        provider = OpenAIProvider(api_key="test-key", default_input_max_characters=20)
        provider.set_embedding_model("gemini-embedding-001", 3)
        provider.client = SimpleNamespace(
            embeddings=SimpleNamespace(
                create=lambda model, input: SimpleNamespace(
                    data=[
                        SimpleNamespace(index=None, embedding=[0.1, 0.2, 0.3]),
                        SimpleNamespace(index=None, embedding=[0.4, 0.5, 0.6]),
                    ]
                )
            )
        )
        vectors = provider.embed_texts(["alpha", "beta"])
        self.assertEqual(vectors, [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]])

    def test_project_id_allows_hyphens_and_rejects_path_traversal(self):
        valid = Project(project_id="teckman-interview-demo")
        self.assertEqual(valid.project_id, "teckman-interview-demo")
        with self.assertRaises(ValueError):
            Project(project_id="../escape")


if __name__ == "__main__":
    unittest.main()
