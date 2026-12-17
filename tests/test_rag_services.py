from types import SimpleNamespace
import unittest

from bson.objectid import ObjectId

from app.core.config import Settings
from app.prompts.template_parser import TemplateParser
from app.providers.llm.factory import LLMProviderFactory
from app.providers.llm.providers.fastembed_provider import FastEmbedProvider
from app.providers.llm.providers.openai_provider import OpenAIProvider
from app.repositories.schemas import DataChunks, Project, RetrievedDocument
from app.services.answering import AnsweringService
from app.services.indexing import VectorIndexingService
from app.services.ingestion import DocumentIngestionService
from app.services.rag import RAGService
from app.services.retrieval import RetrievalService


class _FakeGenerationClient:
    enums = SimpleNamespace(
        SYSTEM=SimpleNamespace(value="system"),
        USER=SimpleNamespace(value="user"),
        ASSISTANT=SimpleNamespace(value="assistant"),
    )

    def __init__(self, response="Test grounded answer", responses=None):
        self.response = response
        self.responses = list(responses or [])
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
        if self.responses:
            return self.responses.pop(0)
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
            CHAT_HISTORY_MAX_MESSAGES=12,
        )
        self.template_parser = TemplateParser(language="en", default_language="en")
        self.generation_client = _FakeGenerationClient()
        self.service = AnsweringService(
            generation_client=self.generation_client,
            template_parser=self.template_parser,
            settings=self.settings,
        )

    def test_social_reply_uses_current_language_and_warmer_generation_settings(self):
        self.service.answer_conversation_with_usage(
            query="how are you",
            conversation_history=[],
        )
        call = self.generation_client.calls[0]
        system_prompt = call["chat_history"][0]["content"]
        self.assertEqual(call["prompt"], "how are you")
        self.assertEqual(call["temperature"], 0.5)
        self.assertIn("same language", system_prompt)
        self.assertIn("genuinely glad to talk", system_prompt)

    def test_returns_no_answer_fallback_when_generation_returns_none(self):
        self.generation_client.response = None
        answer, full_prompt, chat_history, sources = self.service.answer(
            query="What is the price?",
            retrieved_documents=[],
        )
        self.assertIn("couldn't find an answer", answer)
        self.assertIsNotNone(full_prompt)
        self.assertEqual(sources, [])

    def test_excludes_chunks_below_threshold_from_prompt_and_sources(self):
        docs = [
            RetrievedDocument(text="Weak snippet", score=0.20, metadata={"source": "doc.pdf", "page": 0}),
        ]
        self.generation_client.response = "Test grounded answer [S1]"
        answer, full_prompt, chat_history, sources = self.service.answer(
            query="What is the price?",
            retrieved_documents=docs,
        )
        self.assertEqual(answer, "Test grounded answer")
        self.assertNotIn("Weak snippet", full_prompt)
        self.assertIn("No relevant document excerpts matched", full_prompt)
        self.assertEqual(sources, [])

    def test_filters_out_low_scoring_chunks_and_formats_sources(self):
        docs = [
            RetrievedDocument(text="Noise chunk", score=0.15, metadata={"source": "a/b/noise.pdf", "page": 4}),
            RetrievedDocument(text="Relevant chunk", score=0.82, metadata={"source": "C:\\docs\\guide.pdf", "page": 1}),
        ]
        self.generation_client.response = "Grounded reply [S1]"
        answer, full_prompt, chat_history, sources = self.service.answer(
            query="How does it work?",
            retrieved_documents=docs,
        )
        self.assertEqual(answer, "Grounded reply [S1]")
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

    def test_omits_sources_when_answer_cites_no_passages(self):
        docs = [
            RetrievedDocument(text="Some chunk", score=0.45, metadata={"source": "guide.pdf", "page": 0}),
        ]
        self.generation_client.response = "أهلاً بك! كيف يمكنني مساعدتك؟"
        answer, _, _, sources = self.service.answer(
            query="عامل ايه",
            retrieved_documents=docs,
        )
        self.assertEqual(answer, "أهلاً بك! كيف يمكنني مساعدتك؟")
        self.assertEqual(sources, [])

    def test_deduplicates_identical_passages_before_prompting(self):
        docs = [
            RetrievedDocument(text="Repeated  chunk", score=0.90, metadata={"source": "a/doc.pdf", "page": 2}),
            RetrievedDocument(text="Repeated chunk", score=0.80, metadata={"source": "doc.pdf", "page": 2}),
            RetrievedDocument(text="Distinct chunk", score=0.70, metadata={"source": "doc.pdf", "page": 4}),
        ]
        self.generation_client.response = "Grounded [S1] and [S2]"
        _, full_prompt, _, sources = self.service.answer(
            query="What is inside?",
            retrieved_documents=docs,
        )
        self.assertEqual(full_prompt.count("Repeated"), 1)
        self.assertIn("[S2]: doc.pdf, page 5", full_prompt)
        self.assertEqual([s.text for s in sources], ["Repeated  chunk", "Distinct chunk"])

    def test_renumbers_skipped_citations_to_match_returned_sources(self):
        docs = [
            RetrievedDocument(text="Chunk 1", score=0.90, metadata={"source": "doc.pdf", "page": 0}),
            RetrievedDocument(text="Chunk 2", score=0.80, metadata={"source": "doc.pdf", "page": 1}),
            RetrievedDocument(text="Chunk 3", score=0.70, metadata={"source": "doc.pdf", "page": 2}),
        ]
        self.generation_client.response = "Support info [S3] and quote details [S2]."
        answer, _, _, sources = self.service.answer(
            query="What support exists?",
            retrieved_documents=docs,
        )
        self.assertEqual(answer, "Support info [S1] and quote details [S2].")
        self.assertEqual([s.text for s in sources], ["Chunk 3", "Chunk 2"])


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

    def test_rag_service_uses_contextual_router_query_when_history_present(self):
        gen = _FakeGenerationClient(
            responses=[
                '{"route":"company","search_query":"ما مواصفات JCB 3CX؟","input_mode":"normal"}',
                "JCB 3CX details [S1]",
            ]
        )
        emb = _SingleEmbeddingClient()
        vectordb = _FakeVectorDB(
            search_results=[
                RetrievedDocument(text="JCB 3CX details [S1]", score=0.85, metadata={"source": "doc.pdf", "page": 2})
            ]
        )
        rag = RAGService(
            vectordb_client=vectordb,
            generation_client=gen,
            embedding_client=emb,
            template_parser=TemplateParser("en", "en"),
        )
        history = [
            SimpleNamespace(role="user", content="What JCB models exist?"),
            SimpleNamespace(role="assistant", content="JCB 1CX, 3CX, and 4CX."),
        ]
        rag.answer_question(
            project=self.project,
            query="What are its specs?",
            limit=3,
            conversation_history=history,
        )
        self.assertEqual(emb.single_calls[0][0], "ما مواصفات JCB 3CX؟")
        self.assertIn("What are its specs?", gen.calls[1]["prompt"])

    def test_rag_service_uses_router_interpretation_for_wrong_keyboard_layout(self):
        gen = _FakeGenerationClient(
            responses=[
                '{"route":"company","search_query":"انت تقدر تساعدني في ايه","input_mode":"arabic_keyboard"}',
                "Teckman products and services [S1]",
            ]
        )
        emb = _SingleEmbeddingClient()
        vectordb = _FakeVectorDB(
            search_results=[
                RetrievedDocument(text="Teckman products and services", score=0.85, metadata={"source": "doc.pdf", "page": 0})
            ]
        )
        rag = RAGService(
            vectordb_client=vectordb,
            generation_client=gen,
            embedding_client=emb,
            template_parser=TemplateParser("ar", "ar"),
        )
        rag.answer_question(
            project=self.project,
            query="hkj jr]v jshu]kd td hdi",
            limit=3,
            conversation_history=[SimpleNamespace(role="user", content="السلام عليكم")],
        )
        self.assertEqual(emb.single_calls[0][0], "انت تقدر تساعدني في ايه")

    def test_arabic_user_message_stays_arabic_if_router_rewrites_search_query_in_english(self):
        gen = _FakeGenerationClient(
            responses=[
                '{"route":"company","search_query":"What types of JCB equipment does Teckman offer?","input_mode":"normal"}',
                "تعرض تيكمان معدات JCB مثل الحفارات واللودرات [S1].",
            ]
        )
        emb = _SingleEmbeddingClient()
        vectordb = _FakeVectorDB(
            search_results=[
                RetrievedDocument(text="JCB excavators and loaders", score=0.85, metadata={"source": "doc.pdf", "page": 0})
            ]
        )
        rag = RAGService(
            vectordb_client=vectordb,
            generation_client=gen,
            embedding_client=emb,
            template_parser=TemplateParser("ar", "en"),
        )
        rag.answer_question(
            project=self.project,
            query="إيه أنواع معدات JCB؟",
            limit=3,
        )
        self.assertIn("إيه أنواع معدات JCB؟", gen.calls[1]["prompt"])
        self.assertNotIn("What types of JCB equipment", gen.calls[1]["prompt"])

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

    def test_llm_factory_supports_per_role_overrides_and_fallback(self):
        settings = Settings(
            _env_file=None,
            OPENAI_API_KEY="shared-key",
            OPENAI_API_URL="https://shared.example/v1",
            GENERATION_API_KEY="gen-key",
            GENERATION_API_URL="https://gen.example/v1",
            EMBEDDING_API_KEY=None,
            EMBEDDING_API_URL="https://emb.example/v1",
        )
        factory = LLMProviderFactory(settings)
        gen = factory.create("OPENAI", role="generation")
        emb = factory.create("OPENAI", role="embedding")

        self.assertEqual(gen.api_key, "gen-key")
        self.assertEqual(gen.api_url, "https://gen.example/v1")
        self.assertEqual(emb.api_key, "shared-key")
        self.assertEqual(emb.api_url, "https://emb.example/v1")

    def test_fastembed_provider_batches_and_formats_e5_prefixes(self):
        factory = LLMProviderFactory(Settings(_env_file=None))
        provider = factory.create("FASTEMBED", role="embedding")
        self.assertIsInstance(provider, FastEmbedProvider)

        recorded = []

        class _FakeModel:
            def embed(self, inputs):
                recorded.append(list(inputs))
                return [[0.1, 0.2, 0.3] for _ in inputs]

        provider.set_embedding_model("intfloat/multilingual-e5-large", 3)
        provider._model = _FakeModel()

        doc_vecs = provider.embed_texts(["Arabic text"], document_type="document")
        query_vec = provider.embed_text("Arabic query", document_type="query")

        self.assertEqual(recorded[0], ["passage: Arabic text"])
        self.assertEqual(recorded[1], ["query: Arabic query"])
        self.assertEqual(doc_vecs, [[0.1, 0.2, 0.3]])
        self.assertEqual(query_vec, [0.1, 0.2, 0.3])

    def test_ingestion_clean_text_strips_footnotes_and_normalizes_ligatures(self):
        service = DocumentIngestionService("demo", settings=Settings(_env_file=None))
        raw = "ا\ufef9جابة عن األسعار ]16[ وتدريب العمالء على االستخدام اآلمن ]2[]1[ والمراجع [12] المتوفرة."
        cleaned = service.clean_text(raw)
        self.assertEqual(cleaned, "الإجابة عن الأسعار وتدريب العملاء على الاستخدام الآمن والمراجع المتوفرة.")

    def test_ingestion_extract_urls_returns_clean_unique_links(self):
        service = DocumentIngestionService("demo", settings=Settings(_env_file=None))
        text = (
            "راجع https://teckmance.com/ar/، وكذلك "
            "https://teckmance.com/after-sales/؛ ومرة أخرى https://teckmance.com/ar/."
        )
        urls = service.extract_urls(text)
        self.assertEqual(
            urls,
            ["https://teckmance.com/ar/", "https://teckmance.com/after-sales/"],
        )

    def test_ingestion_uses_configured_patterns_from_settings(self):
        custom_settings = Settings(
            _env_file=None,
            INGESTION_STRIP_PATTERN=r"\{NOTE-\d+\}",
            INGESTION_REGEX_REPLACEMENTS=[[r"v(\d+)", r"version \1"]],
            INGESTION_TEXT_REPLACEMENTS={"foo": "bar"},
            INGESTION_URL_PATTERN=r"https://custom\.example/\S+",
        )
        service = DocumentIngestionService("demo", settings=custom_settings)
        self.assertEqual(service.clean_text("foo {NOTE-1} v2"), "bar version 2")
        self.assertEqual(
            service.extract_urls("Visit https://other.com and https://custom.example/docs"),
            ["https://custom.example/docs"],
        )

    def test_rag_prompts_encourage_natural_followup_without_dropping_grounding(self):
        for lang, expected_phrases in (
            ("ar", ("لغة رسالة المستخدم الحالية هي لغة الرد", "تمهيد محادثي قصير", "لا تحوّل قائمة خدمات إلى تسلسل زمني", "[S1]")),
            ("en", ("Human, natural voice", "language of the user's latest message", "brief natural lead-in", "Do not turn a list of services into a timeline", "[S1]")),
        ):
            parser = TemplateParser(language=lang, default_language="en")
            system_text = parser.get_template(group="rag", key="system_prompt")
            footer_text = parser.get_template(group="rag", key="footer_prompt", vars={"query": "hello"})
            for phrase in expected_phrases:
                self.assertIn(phrase, system_text)
            self.assertNotIn("محمد", system_text)
            self.assertIn("hello", footer_text)


if __name__ == "__main__":
    unittest.main()
