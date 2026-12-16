import logging
import os
from typing import List, Optional

from app.core.paths import DATA_DIR
from ..enums import DocumentTypeEnum
from ..interface import LLMInterface


class FastEmbedProvider(LLMInterface):
    """Local open-source ONNX embedding provider powered by Qdrant's FastEmbed."""

    def __init__(
        self,
        default_input_max_characters: int = 8000,
        cache_dir: Optional[str] = None,
    ):
        self.default_input_max_characters = int(default_input_max_characters)
        self.cache_dir = cache_dir or str(DATA_DIR / "models" / "fastembed")
        self.embedding_model_id: Optional[str] = None
        self.embedding_size: Optional[int] = None
        self._model = None
        self.logger = logging.getLogger(__name__)

    def set_generation_model(self, model_id: str):
        self.logger.warning("FastEmbedProvider supports embeddings only, not text generation.")

    def set_embedding_model(self, model_id: str, embedding_size: int):
        if model_id != self.embedding_model_id:
            self._model = None
        self.embedding_model_id = model_id
        self.embedding_size = int(embedding_size)

    def _get_model(self):
        if self._model is None:
            if not self.embedding_model_id:
                raise ValueError("Embedding model for FastEmbed was not set")
            # Avoid hf_xet hangs and Windows symlink warnings on local model fetch.
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            from fastembed import TextEmbedding

            self._model = TextEmbedding(
                model_name=self.embedding_model_id,
                cache_dir=self.cache_dir,
            )
        return self._model

    def process_text(self, text: str) -> str:
        return (text or "")[: self.default_input_max_characters].strip()

    def _format_for_model(self, text: str, document_type: Optional[str]) -> str:
        cleaned = self.process_text(text)
        model_name = (self.embedding_model_id or "").lower()
        if "e5" in model_name:
            prefix = "query: " if document_type == DocumentTypeEnum.QUERY.value else "passage: "
            return prefix + cleaned
        return cleaned

    def generate_text(
        self,
        prompt: str,
        chat_history: list = None,
        max_output_tokens: int = None,
        temperature: float = None,
    ):
        self.logger.error("FastEmbedProvider does not support chat generation.")
        return None

    def embed_texts(self, texts: List[str], document_type: Optional[str] = None) -> Optional[List[List[float]]]:
        if not texts:
            return []
        if not self.embedding_model_id:
            self.logger.error("Embedding model for FastEmbed was not set")
            return None

        model = self._get_model()
        formatted = [self._format_for_model(text, document_type=document_type) for text in texts]
        if document_type == DocumentTypeEnum.QUERY.value and hasattr(model, "query_embed") and "e5" not in self.embedding_model_id.lower():
            raw_vectors = model.query_embed([self.process_text(text) for text in texts])
        elif document_type == DocumentTypeEnum.DOCUMENT.value and hasattr(model, "passage_embed") and "e5" not in self.embedding_model_id.lower():
            raw_vectors = model.passage_embed([self.process_text(text) for text in texts])
        else:
            raw_vectors = model.embed(formatted)

        vectors = [
            vec.tolist() if hasattr(vec, "tolist") else [float(x) for x in vec]
            for vec in raw_vectors
        ]
        if len(vectors) != len(texts):
            self.logger.error("FastEmbed returned unexpected vector count")
            return None
        return vectors

    def embed_text(self, text: str, document_type: Optional[str] = None) -> Optional[List[float]]:
        vectors = self.embed_texts([text], document_type=document_type)
        if not vectors:
            return None
        return vectors[0]

    def construct_prompt(self, prompt: str, role: str):
        return {"role": role, "content": prompt.strip()}
