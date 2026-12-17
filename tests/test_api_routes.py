from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest

from datetime import datetime
from bson.objectid import ObjectId
from fastapi.testclient import TestClient
import httpx
from openai import AuthenticationError

from app.core.config import Settings
from app.core.dependencies import (
    get_asset_repository,
    get_chunk_repository,
    get_project_repository,
    get_rag_service,
)
from app.core.enums import ResponseSignal
from app.main import app
from app.repositories.schemas import Project, RetrievedDocument


@asynccontextmanager
async def _noop_lifespan(_app):
    yield


class _FakeProjectRepository:
    async def get_project_or_create_one(self, project_id: str):
        return Project(id=ObjectId(), project_id=project_id)


class _FakeRAGService:
    def __init__(self, search_results=None, answer_payload=None, collection_info=None):
        self._search_results = search_results
        self._answer_payload = answer_payload
        self._collection_info = collection_info
        self.reset_calls = 0

    def search_vector_db_collection(self, project, query: str, limit: int = 5):
        return self._search_results

    def answer_question(self, project, query: str, limit: int = 10, conversation_history=None):
        return self._answer_payload

    def get_vector_db_collection_info(self, project):
        return self._collection_info

    def reset_vector_db_collection(self, project):
        self.reset_calls += 1
        return True

    async def index_project_from_repository(self, project, chunk_repository, do_reset=False):
        self.reindex_calls = getattr(self, "reindex_calls", 0) + 1
        return True, 0


class _FakeAssetRepository:
    def __init__(self, assets=None):
        self._assets = list(assets or [])
        self.deleted_asset_ids = []

    async def get_all_project_assets(self, asset_project_id, asset_type):
        return self._assets

    async def get_asset_by_id(self, asset_project_id, asset_id: str):
        for asset in self._assets:
            if str(asset.id) == str(asset_id):
                return asset
        return None

    async def delete_asset_by_id(self, asset_project_id, asset_id: str):
        before = len(self._assets)
        self._assets = [a for a in self._assets if str(a.id) != str(asset_id)]
        deleted = before - len(self._assets)
        if deleted:
            self.deleted_asset_ids.append(str(asset_id))
        return deleted

    async def delete_assets_by_project_id(self, asset_project_id):
        count = len(self._assets)
        self._assets = []
        return count


class _FakeChunkRepository:
    def __init__(self, counts=None, total=0):
        self._counts = dict(counts or {})
        self._total = total
        self.deleted_asset_chunks = []
        self.deleted_project_calls = 0

    async def count_chunks_by_asset(self, project_id):
        return self._counts, self._total

    async def delete_chunks_by_asset_id(self, project_id, asset_id):
        removed = self._counts.pop(str(asset_id), 0)
        self._total = max(0, self._total - removed)
        self.deleted_asset_chunks.append(str(asset_id))
        return removed

    async def delete_chunks_by_project_id(self, project_id):
        removed = self._total
        self._total = 0
        self._counts.clear()
        self.deleted_project_calls += 1
        return removed


class APIRoutesTests(unittest.TestCase):
    def setUp(self):
        self._orig_lifespan = app.router.lifespan_context
        app.router.lifespan_context = _noop_lifespan
        app.dependency_overrides.clear()

    def tearDown(self):
        app.dependency_overrides.clear()
        app.router.lifespan_context = self._orig_lifespan

    def test_registered_api_routes_exclude_legacy_test_endpoint(self):
        paths = {route.path for route in app.routes}
        for expected in (
            "/api/",
            "/api/upload/{project_id}",
            "/api/process/{project_id}",
            "/api/documents/{project_id}",
            "/api/documents/{project_id}/{asset_id}",
            "/api/store/{project_id}",
            "/api/info/{project_id}",
            "/api/search/{project_id}",
            "/api/answer/{project_id}",
        ):
            self.assertIn(expected, paths)
        self.assertNotIn("/api/test/{file_id}", paths)

    def test_welcome_endpoint_uses_settings_dependency(self):
        from app.core.config import get_settings

        app.dependency_overrides[get_settings] = lambda: Settings(
            APP_NAME="Test RAG App",
            APP_VERSION="9.9.9",
        )
        with TestClient(app) as client:
            response = client.get("/api/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"app name :": "Test RAG App", "app version :": "9.9.9"},
        )

    def test_answer_endpoint_formats_citations_and_answer(self):
        docs = [
            RetrievedDocument(
                text="Evidence snippet",
                score=0.91234,
                metadata={"source": "C:\\files\\manual.pdf", "page": 2},
            )
        ]
        fake_rag = _FakeRAGService(
            answer_payload=("Grounded reply", "prompt", [], docs),
        )
        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_rag_service] = lambda: fake_rag

        with TestClient(app) as client:
            response = client.post(
                "/api/answer/demo1",
                json={"query": "What is inside?", "limit": 5, "conversation_history": []},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["Signal"], ResponseSignal.ANSWER_GENERATION_SUCCESS.value)
        self.assertEqual(body["answer"], "Grounded reply")
        self.assertEqual(
            body["sources"],
            [
                {
                    "label": "S1",
                    "source": "manual.pdf",
                    "page": 3,
                    "score": 0.9123,
                    "urls": [],
                    "excerpt": "Evidence snippet",
                }
            ],
        )

    def test_search_endpoint_handles_empty_results(self):
        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_rag_service] = lambda: _FakeRAGService(search_results=[])

        with TestClient(app) as client:
            response = client.post(
                "/api/search/demo1",
                json={"query": "Missing topic", "limit": 3},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["Signal"],
            ResponseSignal.VECTOR_SEARCH_FAILED.value,
        )

    def test_invalid_project_id_returns_422_validation_error(self):
        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_rag_service] = lambda: _FakeRAGService()

        with TestClient(app) as client:
            response = client.post(
                "/api/search/bad!id",
                json={"query": "hello", "limit": 3},
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("Invalid project_id", response.json()["detail"])

    def test_openai_error_returns_clean_status_and_redacts_keys(self):
        class _FailingRAGService:
            def answer_question(self, **kwargs):
                req = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
                resp = httpx.Response(401, request=req)
                raise AuthenticationError(
                    "Invalid key",
                    response=resp,
                    body={"error": {"message": "Incorrect API key: sk-secret12345"}},
                )

        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_rag_service] = lambda: _FailingRAGService()

        with TestClient(app) as client:
            response = client.post(
                "/api/answer/teckman-interview-demo",
                json={"query": "What is inside?", "limit": 3},
            )

        self.assertEqual(response.status_code, 401)
        detail = response.json()["detail"]
        self.assertIn("LLM provider error:", detail)
        self.assertNotIn("sk-secret12345", detail)
        self.assertIn("sk-***", detail)

    def test_documents_endpoint_reports_ready_when_vectors_exist(self):
        asset_id = ObjectId()
        fake_asset = SimpleNamespace(
            id=asset_id,
            asset_name="abc123_knowledge.pdf",
            asset_size=2048,
            asset_pushed_at=None,
        )
        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_asset_repository] = lambda: _FakeAssetRepository([fake_asset])
        app.dependency_overrides[get_chunk_repository] = lambda: _FakeChunkRepository(
            counts={str(asset_id): 12},
            total=12,
        )
        app.dependency_overrides[get_rag_service] = lambda: _FakeRAGService(
            collection_info={"points_count": 12},
        )

        with TestClient(app) as client:
            response = client.get("/api/documents/teckman-interview-demo")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ready"])
        self.assertEqual(body["indexed_vectors"], 12)
        self.assertEqual(body["documents"][0]["name"], "knowledge.pdf")

    def test_asset_default_timestamp_is_datetime_instance(self):
        from app.repositories.schemas.asset import Asset

        asset = Asset(
            asset_project_id=ObjectId(),
            asset_type="file",
            asset_name="abc_doc.pdf",
            asset_size=100,
        )
        self.assertIsInstance(asset.asset_pushed_at, datetime)

    def test_delete_store_clears_vector_index_only(self):
        fake_rag = _FakeRAGService()
        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_rag_service] = lambda: fake_rag

        with TestClient(app) as client:
            response = client.delete("/api/store/teckman-interview-demo")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_rag.reset_calls, 1)
        self.assertEqual(response.json()["Signal"], "vector_index_cleared")

    def test_answer_endpoint_exposes_source_urls(self):
        fake_docs = [
            RetrievedDocument(
                text="خدمات ما بعد البيع متوفرة على الموقع الرسمي.",
                score=0.92,
                metadata={
                    "source": "teckman_company_knowledge_ar.pdf",
                    "page": 7,
                    "urls": ["https://teckmance.com/after-sales/"],
                },
            )
        ]
        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_rag_service] = lambda: _FakeRAGService(
            answer_payload=("الإجابة موثقة [S1].", "prompt", [], fake_docs)
        )

        with TestClient(app) as client:
            response = client.post(
                "/api/answer/teckman-interview-demo",
                json={"query": "ما هي خدمات ما بعد البيع؟", "limit": 5},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["sources"][0]["source"], "teckman_company_knowledge_ar.pdf")
        self.assertEqual(body["sources"][0]["page"], 8)
        self.assertEqual(body["sources"][0]["urls"], ["https://teckmance.com/after-sales/"])
        self.assertEqual(body["sources"][0]["excerpt"], "خدمات ما بعد البيع متوفرة على الموقع الرسمي.")

    def test_delete_single_document_deletes_disk_mongo_and_refreshes_vectors(self):
        from pathlib import Path
        from app.core.paths import get_project_upload_dir

        project_id = "test-delete-doc"
        upload_dir = get_project_upload_dir(project_id)
        asset_id = ObjectId()
        asset_name = f"tmp_{asset_id}.txt"
        test_file = upload_dir / asset_name
        test_file.write_text("temporary content", encoding="utf-8")

        fake_asset = SimpleNamespace(
            id=asset_id,
            asset_name=asset_name,
            asset_size=17,
            asset_pushed_at=None,
        )
        asset_repo = _FakeAssetRepository([fake_asset])
        chunk_repo = _FakeChunkRepository(counts={str(asset_id): 4}, total=4)
        fake_rag = _FakeRAGService()

        app.dependency_overrides[get_project_repository] = lambda: _FakeProjectRepository()
        app.dependency_overrides[get_asset_repository] = lambda: asset_repo
        app.dependency_overrides[get_chunk_repository] = lambda: chunk_repo
        app.dependency_overrides[get_rag_service] = lambda: fake_rag

        try:
            with TestClient(app) as client:
                response = client.delete(f"/api/documents/{project_id}/{asset_id}")

            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body["signal"], "document_deleted")
            self.assertEqual(body["deleted_assets"], 1)
            self.assertEqual(body["deleted_chunks"], 4)
            self.assertEqual(body["indexed_vectors"], 0)
            self.assertFalse(test_file.exists())
            self.assertEqual(asset_repo.deleted_asset_ids, [str(asset_id)])
            self.assertEqual(chunk_repo.deleted_asset_chunks, [str(asset_id)])
            self.assertGreaterEqual(chunk_repo.deleted_project_calls, 1)
            self.assertEqual(fake_rag.reindex_calls, 1)
        finally:
            test_file.unlink(missing_ok=True)
            Path(upload_dir).rmdir() if upload_dir.exists() and not any(upload_dir.iterdir()) else None


if __name__ == "__main__":
    unittest.main()
