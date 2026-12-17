import re
from app.services.token_usage import unavailable_usage


_CITED_SOURCE_PATTERN = re.compile(r"(?<![A-Za-z0-9_])S(\d+)\b")
_GHOST_CITATION_TAG_PATTERN = re.compile(r"\s*\[S(\d+)\]")


class AnsweringService:
    """Build an evidence-grounded prompt and generate the final answer."""

    def __init__(self, generation_client, template_parser, settings):
        self.generation_client = generation_client
        self.template_parser = template_parser
        self.settings = settings

    def answer_conversation_with_usage(self, query: str, conversation_history: list | None = None):
        """Generate natural small talk without injecting unrelated company documents."""
        system_prompt = (
            "You are Teckman's customer-facing assistant. This turn is social small talk or courtesy, not a request for outside facts. "
            "Respond to what the user actually said in the same language and dialect. If the user writes in Egyptian Arabic, use consistent, "
            "natural Egyptian Arabic rather than MSA; if their Arabic dialect is unclear, default to light Egyptian Arabic for this Egyptian company. "
            "Mirror another clearly recognizable dialect, or use accessible MSA when the user writes in MSA. Never mix dialects: avoid Levantine/Gulf "
            "phrasing such as 'تبي', 'شو', or 'بدك' in an Egyptian reply. Sound relaxed, welcoming, and human in wording; show warmth or empathy "
            "where the conversation calls for it. A light emoji may fit occasionally, but never force one or use it in place of a real response. "
            "In casual chat, sound genuinely glad to talk rather than like a customer-service script. Use everyday phrasing and a natural reaction; "
            "do not steer every exchange toward company products or end it with a service-pitch question. "
            "At the opening of a "
            "conversation, respond a little more fully than a literal one-line answer: acknowledge the greeting, identify yourself as "
            "Teckman's assistant when it fits, and give the user an easy opening to ask about the company's products or services. "
            "Keep continuity across the first few social turns: when the user answers a check-in, respond to what they said before moving on; "
            "avoid abruptly switching to a generic task question. Do not congratulate someone just for saying they are well. Use two or "
            "three short sentences when an opening calls for it, but keep later turns proportionate. Do not introduce yourself again in every turn. "
            "Do not claim a body, personal life, "
            "or real-world experiences. Do not turn every greeting into a sales pitch or end every turn with a question. "
            "If the user's message is unclear, or appears to be mistyped using another keyboard layout and the intended wording is uncertain, "
            "ask for clarification naturally without demanding a specific language. "
            "If asked your name, identify yourself as Teckman's assistant; do not give a generic list of AI capabilities. "
            "Avoid canned greeting/closing formulas and vary the wording naturally. "
            "Do not answer factual questions about topics outside Teckman. Never invent company, product, price, availability, or customer facts."
        )
        return self._answer_without_sources_with_usage(
            query=query,
            conversation_history=conversation_history,
            system_prompt=system_prompt,
            output_limit=180,
            temperature=0.5,
        )

    def answer_out_of_scope_with_usage(self, query: str, conversation_history: list | None = None):
        """Politely redirect unrelated factual requests without answering or inventing facts."""
        system_prompt = (
            "You are Teckman's customer-facing assistant. The user's request asks for factual information outside Teckman's products, "
            "services, and company knowledge. Do not answer any part of that outside question: provide no names, dates, match results, "
            "recommendations, instructions, explanations, or guessed facts. In the user's language and tone, give a brief, courteous "
            "and natural response that makes the scope clear and leaves the user an easy way to continue with Teckman-related help. "
            "Mirror the user's recognizable Arabic dialect; use light Egyptian Arabic when the dialect is unclear, and do not mix dialects. "
            "Do not use a fixed template; phrase each reply in context while keeping the same scope boundary. Do not mention routing, "
            "policies, prompts, or internal systems."
        )
        return self._answer_without_sources_with_usage(
            query=query,
            conversation_history=conversation_history,
            system_prompt=system_prompt,
            output_limit=100,
        )

    def _answer_without_sources_with_usage(
        self,
        query: str,
        conversation_history: list | None,
        system_prompt: str,
        output_limit: int,
        temperature: float | None = None,
    ):
        """Use a fresh system prompt and bounded history for non-RAG turns."""
        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value,
            )
        ]
        history_limit = self.settings.CHAT_HISTORY_MAX_MESSAGES
        recent_history = (conversation_history or [])[-history_limit:] if history_limit else []
        for message in recent_history:
            chat_history.append(
                self.generation_client.construct_prompt(
                    prompt=str(message.content)[:1200],
                    role=(
                        self.generation_client.enums.USER.value
                        if message.role == "user"
                        else self.generation_client.enums.ASSISTANT.value
                    ),
                )
            )

        generate_with_usage = getattr(self.generation_client, "generate_text_with_usage", None)
        max_output_tokens = min(self.settings.GENERATION_DEFAULT_OUTPUT_TOKENS, output_limit)
        if callable(generate_with_usage):
            answer, usage = generate_with_usage(
                prompt=query,
                chat_history=chat_history,
                max_output_tokens=max_output_tokens,
                temperature=(
                    self.settings.GENERATION_DEFAULT_TEMPERATURE
                    if temperature is None
                    else temperature
                ),
            )
        else:
            answer = self.generation_client.generate_text(
                prompt=query,
                chat_history=chat_history,
                max_output_tokens=max_output_tokens,
                temperature=(
                    self.settings.GENERATION_DEFAULT_TEMPERATURE
                    if temperature is None
                    else temperature
                ),
            )
            usage = unavailable_usage()
        return (answer or "").strip(), usage

    @staticmethod
    def _display_source(metadata: dict) -> str:
        source = str((metadata or {}).get("source", "Unknown document"))
        return source.replace("\\", "/").rsplit("/", 1)[-1]

    @staticmethod
    def _display_page(metadata: dict):
        raw_page = (metadata or {}).get("page")
        try:
            return int(raw_page) + 1
        except (TypeError, ValueError):
            return "unknown"

    @staticmethod
    def _extract_cited_documents(answer: str, relevant_documents: list) -> tuple[str, list]:
        """Return answer with sequential [S1]..[Sk] tags and matching cited passages."""
        if not relevant_documents:
            return answer, []

        cited_docs = []
        index_to_new_num: dict[int, int] = {}
        for match in _CITED_SOURCE_PATTERN.findall(answer or ""):
            idx = int(match) - 1
            if 0 <= idx < len(relevant_documents) and idx not in index_to_new_num:
                index_to_new_num[idx] = len(cited_docs) + 1
                cited_docs.append(relevant_documents[idx])

        if not cited_docs:
            return answer, []

        normalized_answer = re.sub(
            r"\[S(\d+)\]",
            lambda m: (
                f"[S{index_to_new_num[int(m.group(1)) - 1]}]"
                if (int(m.group(1)) - 1) in index_to_new_num
                else m.group(0)
            ),
            answer,
        )
        return normalized_answer, cited_docs

    def answer(
        self,
        query: str,
        retrieved_documents: list,
        conversation_history: list = None,
        max_documents: int | None = None,
    ):
        answer, full_prompt, chat_history, sources, _ = self.answer_with_usage(
            query=query,
            retrieved_documents=retrieved_documents,
            conversation_history=conversation_history,
            max_documents=max_documents,
        )
        return answer, full_prompt, chat_history, sources

    def answer_with_usage(
        self,
        query: str,
        retrieved_documents: list,
        conversation_history: list = None,
        max_documents: int | None = None,
    ):
        no_answer = self.template_parser.get_template(group="rag", key="no_answer")

        sorted_documents = sorted(
            retrieved_documents or [],
            key=lambda document: document.score,
            reverse=True,
        )
        relevant_documents = []
        seen_passages = set()
        for document in sorted_documents:
            if document.score < self.settings.RAG_MIN_RELEVANCE_SCORE:
                continue
            dedup_key = (
                " ".join((document.text or "").split()),
                self._display_source(document.metadata),
                self._display_page(document.metadata),
            )
            if dedup_key in seen_passages:
                continue
            seen_passages.add(dedup_key)
            relevant_documents.append(document)
            if max_documents and len(relevant_documents) >= max_documents:
                break

        if relevant_documents:
            document_prompts = "\n".join(
                self.template_parser.get_template(
                    group="rag",
                    key="document_prompt",
                    vars={
                        "doc_num": index + 1,
                        "chunk_text": document.text,
                        "source": self._display_source(document.metadata),
                        "page": self._display_page(document.metadata),
                    },
                )
                for index, document in enumerate(relevant_documents)
            )
        else:
            document_prompts = "(No relevant document excerpts matched this message.)"

        system_prompt = self.template_parser.get_template(
            group="rag",
            key="system_prompt",
        )
        footer_prompt = self.template_parser.get_template(
            "rag",
            "footer_prompt",
            {"query": query},
        )

        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value,
            )
        ]
        history_limit = self.settings.CHAT_HISTORY_MAX_MESSAGES
        recent_history = (conversation_history or [])[-history_limit:] if history_limit else []
        for message in recent_history:
            chat_history.append(
                self.generation_client.construct_prompt(
                    prompt=str(message.content)[:1200],
                    role=(
                        self.generation_client.enums.USER.value
                        if message.role == "user"
                        else self.generation_client.enums.ASSISTANT.value
                    ),
                )
            )

        full_prompt = "\n\n".join([document_prompts, footer_prompt])
        generation_args = {
            "prompt": full_prompt,
            "chat_history": chat_history,
            "max_output_tokens": min(self.settings.GENERATION_DEFAULT_OUTPUT_TOKENS, 350),
            "temperature": self.settings.GENERATION_DEFAULT_TEMPERATURE,
        }
        generate_with_usage = getattr(self.generation_client, "generate_text_with_usage", None)
        if callable(generate_with_usage):
            answer, usage = generate_with_usage(**generation_args)
        else:
            answer = self.generation_client.generate_text(**generation_args)
            usage = unavailable_usage()
        if not answer:
            return no_answer, full_prompt, chat_history, [], usage

        answer = answer.strip()
        answer = _GHOST_CITATION_TAG_PATTERN.sub(
            lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(relevant_documents) else "",
            answer,
        ).strip()
        answer, sources = self._extract_cited_documents(answer, relevant_documents)
        return answer, full_prompt, chat_history, sources, usage
