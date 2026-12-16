from .providers import OpenAIProvider, CoHereProvider, FastEmbedProvider
from .enums import LLMEnums

class LLMProviderFactory():
    def __init__(self,config:dict):
        self.config=config

    def _resolve_openai_credentials(self, role: str | None) -> tuple[str | None, str | None]:
        if role == "generation":
            api_key = getattr(self.config, "GENERATION_API_KEY", None) or self.config.OPENAI_API_KEY
            api_url = getattr(self.config, "GENERATION_API_URL", None) or self.config.OPENAI_API_URL
            return api_key, api_url
        if role == "embedding":
            api_key = getattr(self.config, "EMBEDDING_API_KEY", None) or self.config.OPENAI_API_KEY
            api_url = getattr(self.config, "EMBEDDING_API_URL", None) or self.config.OPENAI_API_URL
            return api_key, api_url
        return self.config.OPENAI_API_KEY, self.config.OPENAI_API_URL

    def create(self, provider: str, role: str | None = None):
        if provider == LLMEnums.OPENAI.value:
            api_key, api_url = self._resolve_openai_credentials(role=role)
            return OpenAIProvider(
                api_key=api_key,
                api_url=api_url,
                default_input_max_characters=self.config.INPUT_DEFAULT_MAX_CHARACTERS,
                default_generation_max_output_tokens=self.config.GENERATION_DEFAULT_OUTPUT_TOKENS,
                default_generation_temperature=self.config.GENERATION_DEFAULT_TEMPERATURE
            )
        
        if provider == LLMEnums.COHERE.value:
            return CoHereProvider(
                api_key=self.config.COHERE_API_KEY,
                default_input_max_characters=self.config.INPUT_DEFAULT_MAX_CHARACTERS,
                default_generation_max_output_tokens=self.config.GENERATION_DEFAULT_OUTPUT_TOKENS,
                default_generation_temperature=self.config.GENERATION_DEFAULT_TEMPERATURE
            )

        if provider == LLMEnums.FASTEMBED.value:
            return FastEmbedProvider(
                default_input_max_characters=self.config.INPUT_DEFAULT_MAX_CHARACTERS,
            )
        
        return None

    
