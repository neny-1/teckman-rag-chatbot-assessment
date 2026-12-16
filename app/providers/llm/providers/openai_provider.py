from ..interface import LLMInterface
from ..enums import OpenAIEnum
from openai import OpenAI
import logging


class OpenAIProvider(LLMInterface):

    # if we want to use openai as a provider for LLM we have to implement the LLMInterface
    def __init__(self,api_key:str,api_url:str=None,
                    default_input_max_characters:int=1000,
                    default_generation_max_output_tokens:int=1000,
                    default_generation_temperature:float=0.1):
        
        self.api_key=api_key
        self.api_url=api_url
        self.default_input_max_characters = default_input_max_characters
        self.default_generation_max_output_tokens = default_generation_max_output_tokens
        self.default_generation_temperature = default_generation_temperature

        self.generation_model_id =None
        self.embedding_model_id = None
        self.embedding_size=None

        self.client=OpenAI(
            api_key=self.api_key,
            base_url=self.api_url if self.api_url and len(self.api_url) else None
        )

        self.enums=OpenAIEnum
        self.logger=logging.getLogger(__name__)

    def set_generation_model(self,model_id:str):
        self.generation_model_id = model_id

    def set_embedding_model(self,model_id:str,embedding_size:int):
        self.embedding_model_id = model_id
        self.embedding_size = int(embedding_size)

    def process_text(self,text:str):
        return text[:self.default_input_max_characters].strip()
    
    # in case we use openai provider in embedding not generation but we have to call LLMInterface as the structure
    def generate_text(self,prompt:str,chat_history:list=None,max_output_tokens:int=None,temperature:float=None):
        if not self.client:
            self.logger.error("OpenAi client was not set")
            return None
        if not self.generation_model_id:
            self.logger.error("Gneration model for openai was not set")
            return None
        
        # here if max_output_tokens,temperature was not comp from user we will set are as thir defualt value
        max_output_tokens = max_output_tokens if max_output_tokens else self.default_generation_max_output_tokens
        temperature = temperature if temperature else self.default_generation_temperature

        messages = list(chat_history or [])
        messages.append(
            self.construct_prompt(prompt=prompt, role=OpenAIEnum.USER.value)
        )

        response = self.client.chat.completions.create(
            model = self.generation_model_id,
            messages = messages,
            max_tokens = max_output_tokens,
            temperature = temperature
        )

        if not response or not response.choices or len(response.choices) == 0 or not response.choices[0].message:
            self.logger.error("Error while generating text with OpenAI")
            return None

        return response.choices[0].message.content

    
    def embed_texts(self, texts: list[str], document_type: str = None):
        """Embed a batch of texts in a single API call while preserving order."""
        if not texts:
            return []

        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None

        if not self.embedding_model_id:
            self.logger.error("Embedding model for OpenAI was not set")
            return None

        processed_inputs = [self.process_text(text) for text in texts]
        response = self.client.embeddings.create(
            model=self.embedding_model_id,
            input=processed_inputs,
        )

        if not response or not response.data or len(response.data) != len(processed_inputs):
            self.logger.error("Error while embedding text batch with OpenAI")
            return None

        ordered_items = [
            item
            for _, item in sorted(
                enumerate(response.data),
                key=lambda pair: (
                    pair[1].index
                    if getattr(pair[1], "index", None) is not None
                    else pair[0]
                ),
            )
        ]
        vectors = [item.embedding for item in ordered_items]
        if any(not vector for vector in vectors):
            self.logger.error("Received empty embedding in OpenAI batch response")
            return None

        return vectors

    def embed_text(self, text: str, document_type: str = None):
        vectors = self.embed_texts([text], document_type=document_type)
        if not vectors:
            return None
        return vectors[0]

    def construct_prompt(self, prompt: str, role: str):
        return {
            "role": role,
            # Do not apply the embedding input limit to generation prompts.
            # RAG prompts contain retrieved evidence that must reach the model.
            "content": prompt.strip()
        }


        


