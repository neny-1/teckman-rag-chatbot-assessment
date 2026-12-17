import re


_CITED_SOURCE_PATTERN = re.compile(r"(?<![A-Za-z0-9_])S(\d+)\b")
_GHOST_CITATION_TAG_PATTERN = re.compile(r"\s*\[S(\d+)\]")


class AnsweringService:
    """Build an evidence-grounded prompt and generate the final answer."""

    def __init__(self, generation_client, template_parser, settings):
        self.generation_client = generation_client
        self.template_parser = template_parser
        self.settings = settings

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
        for message in (conversation_history or [])[-12:]:
            chat_history.append(
                self.generation_client.construct_prompt(
                    prompt=message.content,
                    role=(
                        self.generation_client.enums.USER.value
                        if message.role == "user"
                        else self.generation_client.enums.ASSISTANT.value
                    ),
                )
            )

        full_prompt = "\n\n".join([document_prompts, footer_prompt])
        answer = self.generation_client.generate_text(
            prompt=full_prompt,
            chat_history=chat_history,
            max_output_tokens=self.settings.GENERATION_DEFAULT_OUTPUT_TOKENS,
            temperature=self.settings.GENERATION_DEFAULT_TEMPERATURE,
        )
        if not answer:
            return no_answer, full_prompt, chat_history, []

        answer = answer.strip()
        answer = _GHOST_CITATION_TAG_PATTERN.sub(
            lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(relevant_documents) else "",
            answer,
        ).strip()
        answer, sources = self._extract_cited_documents(answer, relevant_documents)
        return answer, full_prompt, chat_history, sources
