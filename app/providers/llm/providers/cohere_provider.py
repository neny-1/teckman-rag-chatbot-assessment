from ..interface import LLMInterface
from ..enums import CoHereEnum, DocumentTypeEnum
import cohere
import logging

class CoHereProvider(LLMInterface):

    def __init__(self, api_key: str,
                       default_input_max_characters:int=1000,
                       default_generation_max_output_tokens:int=1000,
                       default_generation_temperature:float=0.1):
        
        self.api_key = api_key

        self.default_input_max_characters = int(default_input_max_characters)
        self.default_generation_max_output_tokens = default_generation_max_output_tokens
        self.default_generation_temperature = default_generation_temperature

        self.generation_model_id = None

        self.embedding_model_id = None
        self.embedding_size = None

        self.client = cohere.Client(api_key=self.api_key)
        self.enums =CoHereEnum
        self.logger = logging.getLogger(__name__)

    def set_generation_model(self, model_id: str):
        self.generation_model_id = model_id

    def set_embedding_model(self, model_id: str, embedding_size: int):
        self.embedding_model_id = model_id
        self.embedding_size = embedding_size

    def process_text(self, text: str):
        return text[:self.default_input_max_characters].strip()


    def generate_text(self, prompt: str, chat_history: list=[], max_output_tokens: int=None,
                            temperature: float = None):
        text, _ = self.generate_text_with_usage(
            prompt=prompt,
            chat_history=chat_history,
            max_output_tokens=max_output_tokens,
            temperature=temperature,
        )
        return text

    def generate_text_with_usage(self, prompt: str, chat_history: list=None, max_output_tokens: int=None,
                                 temperature: float=None):

        if not self.client:
            self.logger.error("CoHere client was not set")
            return None, self._unavailable_usage()

        if not self.generation_model_id:
            self.logger.error("Generation model for CoHere was not set")
            return None, self._unavailable_usage()
        
        max_output_tokens = max_output_tokens if max_output_tokens is not None else self.default_generation_max_output_tokens
        temperature = temperature if temperature is not None else self.default_generation_temperature

        response = self.client.chat(
            model = self.generation_model_id,
            chat_history = chat_history or [],
            message = self.process_text(prompt),
            temperature = temperature,
            max_tokens = max_output_tokens
        )

        if not response or not response.text:
            self.logger.error("Error while generating text with CoHere")
            return None, self._unavailable_usage()
        
        usage = getattr(response, "usage", None)
        meta = getattr(response, "meta", None)
        token_usage = self._get(usage, "tokens") or self._get(meta, "tokens")
        billed_units = self._get(meta, "billed_units")
        input_tokens = self._get(token_usage, "input_tokens")
        output_tokens = self._get(token_usage, "output_tokens")
        if input_tokens is None:
            input_tokens = self._get(billed_units, "input_tokens")
        if output_tokens is None:
            output_tokens = self._get(billed_units, "output_tokens")
        available = input_tokens is not None and output_tokens is not None
        input_tokens = int(input_tokens or 0)
        output_tokens = int(output_tokens or 0)
        return response.text, {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "reported_calls": 1 if available else 0,
            "unreported_calls": 0 if available else 1,
            "available": available,
            "model": self.generation_model_id,
            "provider": "cohere",
        }

    @staticmethod
    def _get(value, key):
        return value.get(key) if isinstance(value, dict) else getattr(value, key, None)

    @staticmethod
    def _unavailable_usage():
        return {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "reported_calls": 0,
            "unreported_calls": 1,
            "available": False,
            "provider": "cohere",
        }
    
    def embed_text(self, text: str, document_type: str = None):
        if not self.client:
            self.logger.error("CoHere client was not set")
            return None
        
        if not self.embedding_model_id:
            self.logger.error("Embedding model for CoHere was not set")
            return None
        
        input_type = CoHereEnum.DOCUMENT
        if document_type == DocumentTypeEnum.QUERY:
            input_type = CoHereEnum.QUERY

        response = self.client.embed(
            model = self.embedding_model_id,
            texts = [self.process_text(text)],
            input_type = input_type,
            embedding_types=['float'],
        )

        if not response or not response.embeddings or not response.embeddings.float:
            self.logger.error("Error while embedding text with CoHere")
            return None
        
        return response.embeddings.float[0]
    
    def construct_prompt(self, prompt: str, role: str):
        return {
            "role": role,
            "text": self.process_text(prompt)
        }
