"""Telegram long-polling adapter for the existing Teckman RAG service."""

import asyncio
import html
import logging
import re

import httpx

from app.api.schemas.nlp import ChatMessage
from app.repositories.mongo import ConversationRepository, ProjectRepository, UsageRepository
from app.services.rag import RAGService

logger = logging.getLogger("uvicorn.error")
TELEGRAM_MESSAGE_LIMIT = 3900


class TelegramPollingBot:
    """Receive private text messages and answer through the same RAG pipeline."""

    def __init__(
        self,
        *,
        token: str,
        project_id: str,
        polling_timeout: int,
        db_client,
        generation_client,
        embedding_client,
        vectordb_client,
        template_parser,
        history_limit: int,
    ):
        self.token = token
        self.project_id = project_id
        self.polling_timeout = polling_timeout
        self.history_limit = max(0, history_limit)
        self.conversation_repository = ConversationRepository(db_client)
        self.project_repository = None
        self.usage_repository = UsageRepository(db_client)
        self.db_client = db_client
        self.generation_client = generation_client
        self.embedding_client = embedding_client
        self.vectordb_client = vectordb_client
        self.template_parser = template_parser
        self.http: httpx.AsyncClient | None = None
        self.task: asyncio.Task | None = None
        self.offset: int | None = None
        self.bot_verified = False

    async def start(self) -> None:
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(float(max(40, self.polling_timeout + 10)))
        )
        self.project_repository = await ProjectRepository.create_instance(self.db_client)
        await self.conversation_repository.init_collection()
        self.task = asyncio.create_task(self._poll_forever(), name="telegram-long-polling")

    async def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        if self.http is not None:
            await self.http.aclose()

    async def _api(self, method: str, payload: dict | None = None):
        if self.http is None:
            raise RuntimeError("Telegram HTTP client is not started")
        response = await self.http.post(
            f"https://api.telegram.org/bot{self.token}/{method}",
            json=payload or {},
        )
        response.raise_for_status()
        result = response.json()
        if not result.get("ok"):
            # Avoid logging Bot API URLs or the secret bot token.
            raise RuntimeError(f"Telegram Bot API rejected {method}")
        return result.get("result")

    async def _poll_forever(self) -> None:
        backoff = 2
        while True:
            try:
                if not self.bot_verified:
                    bot = await self._api("getMe")
                    self.bot_verified = True
                    logger.info("Telegram polling connected as @%s", bot.get("username", "unknown"))
                payload = {
                    "timeout": self.polling_timeout,
                    "allowed_updates": ["message"],
                }
                if self.offset is not None:
                    payload["offset"] = self.offset
                updates = await self._api("getUpdates", payload)
                backoff = 2
                for update in updates or []:
                    try:
                        await self._handle_update(update)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        # Exception text can contain request URLs, which include the bot token.
                        logger.error("Could not process a Telegram update (%s)", type(exc).__name__)
                        message = update.get("message") or {}
                        chat = message.get("chat") or {}
                        if chat.get("type") == "private" and chat.get("id") is not None:
                            try:
                                await self._send_text(
                                    str(chat["id"]),
                                    "حصلت مشكلة مؤقتة أثناء تجهيز الرد. جرّب إرسال سؤالك مرة أخرى بعد قليل.",
                                )
                            except Exception as send_exc:
                                logger.warning(
                                    "Could not send Telegram error reply (%s)",
                                    type(send_exc).__name__,
                                )
                    finally:
                        self.offset = int(update["update_id"]) + 1
            except asyncio.CancelledError:
                raise
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                if status_code == 401:
                    problem = "check TELEGRAM_BOT_TOKEN"
                elif status_code == 409:
                    problem = "check for an active webhook or another poller using this bot"
                else:
                    problem = "check network access and Telegram Bot API availability"
                logger.warning(
                    "Telegram Bot API returned HTTP %s; %s. Retrying in %s seconds",
                    status_code,
                    problem,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
            except Exception as exc:
                logger.warning(
                    "Telegram polling is temporarily unavailable (%s); retrying in %s seconds",
                    type(exc).__name__,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    async def _handle_update(self, update: dict) -> None:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private":
            return

        chat_id = str(chat.get("id", ""))
        text = (message.get("text") or "").strip()
        if not chat_id or not text:
            return
        sender = message.get("from") or {}
        sender_name = " ".join(
            part for part in (sender.get("first_name"), sender.get("last_name")) if part
        ).strip()
        sender_name = re.sub(r"\s+", " ", sender_name)[:80]
        username = str(sender.get("username") or "").strip()[:32] or None
        conversation_title = (
            f"{sender_name} (@{username})" if sender_name and username
            else f"@{username}" if username
            else sender_name or "مستخدم Telegram"
        )

        command = text.split(maxsplit=1)[0].split("@", maxsplit=1)[0].lower()
        if command == "/start":
            await self.conversation_repository.get_or_create(self.project_id, "telegram", chat_id)
            await self._send_text(
                chat_id,
                "أهلاً بيك في مساعد تيكمان الذكي 👋\n"
                "ابعتلي سؤالك عن الشركة أو منتجاتها وخدماتها، وهساعدك بالمعلومات المتاحة.\n\n"
                "لو حابب تبدأ شات جديد، ابعت /new.",
            )
            return
        if command in {"/new", "/reset"}:
            await self.conversation_repository.start_new(self.project_id, "telegram", chat_id)
            await self._send_text(chat_id, "تمام، بدأنا شات جديد. ابعت سؤالك وقت ما تحب.")
            return
        if text.startswith("/"):
            return

        if len(text) > 4000:
            await self._send_text(chat_id, "الرسالة طويلة شوية؛ اختصرها لـ 4000 حرف أو أقل وابعتها تاني.")
            return

        await self._api("sendChatAction", {"chat_id": chat_id, "action": "typing"})
        conversation = await self.conversation_repository.get_or_create(
            self.project_id, "telegram", chat_id
        )
        saved_history = await self.conversation_repository.get_recent_messages(
            self.project_id,
            "telegram",
            chat_id,
            self.history_limit,
        )
        history = [ChatMessage(role=item["role"], content=item["content"]) for item in saved_history]
        project = await self.project_repository.get_project_or_create_one(self.project_id)
        rag_service = RAGService(
            vectordb_client=self.vectordb_client,
            generation_client=self.generation_client,
            embedding_client=self.embedding_client,
            template_parser=self.template_parser,
        )

        # Keep this synchronous call on the event loop, as the current HTTP route
        # does, so embedded local Qdrant is not accessed concurrently by threads.
        result = rag_service.answer_question_with_usage(
            project=project,
            query=text,
            limit=3,
            conversation_history=history,
        )
        answer, _prompt, _chat_history, sources, usage, *_ = result
        if not answer:
            raise RuntimeError("RAG returned an empty answer")
        display_answer, formatted_answer = self._format_answer(answer, sources or [])

        try:
            await self.usage_repository.record_answer_usage(
                project_id=self.project_id,
                conversation_id=conversation["conversation_id"],
                usage_type="chat",
                usage=usage,
                channel="telegram",
                conversation_title=conversation_title,
            )
        except Exception:
            logger.error("Could not persist Telegram token usage metrics")

        try:
            await self.conversation_repository.append_exchange(
                project_id=self.project_id,
                channel="telegram",
                channel_chat_id=chat_id,
                user_message=text,
                assistant_message=display_answer,
                retained_messages=self.history_limit,
            )
        except Exception:
            logger.error("Could not persist Telegram conversation context")

        await self._send_formatted_answer(chat_id, formatted_answer, display_answer)

    @staticmethod
    def _format_answer(answer: str, sources: list) -> tuple[str, str]:
        # [S1] citations are clickable in the web UI but only add noise in Telegram.
        message = re.sub(r"\s*\[S\d+\]", "", answer or "").strip()
        message = re.sub(r"```[^\n]*\n?", "", message).replace("```", "")
        message = re.sub(r"[ \t]{2,}", " ", message)
        plain_message = re.sub(r"\*\*(.+?)\*\*", r"\1", message, flags=re.DOTALL)
        plain_message = re.sub(r"__(.+?)__", r"\1", plain_message, flags=re.DOTALL)
        plain_message = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", plain_message)
        plain_message = re.sub(r"~~(.+?)~~", r"\1", plain_message, flags=re.DOTALL)
        plain_message = re.sub(r"(?m)^\s*#{1,6}\s*", "", plain_message)
        plain_message = re.sub(r"(?m)^\s*[-*]\s+", "• ", plain_message)
        plain_message = re.sub(r"`{1,3}|\*{1,2}|_{2}|~{2}", "", plain_message).strip()

        # Escape content first, then translate the small, common Markdown subset
        # into Telegram-supported HTML tags for readable bold labels and lists.
        formatted_message = html.escape(message, quote=False)
        formatted_message = re.sub(r"(?m)^\s*#{1,6}\s*(.+)$", r"<b>\1</b>", formatted_message)
        formatted_message = re.sub(r"(?m)^\s*[-*]\s+", "• ", formatted_message)
        formatted_message = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", formatted_message, flags=re.DOTALL)
        formatted_message = re.sub(r"__(.+?)__", r"<b>\1</b>", formatted_message, flags=re.DOTALL)
        formatted_message = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", formatted_message)
        formatted_message = re.sub(r"~~(.+?)~~", r"<s>\1</s>", formatted_message, flags=re.DOTALL)
        formatted_message = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", formatted_message)
        formatted_message = re.sub(r"\*{1,2}", "", formatted_message)
        formatted_message = re.sub(r"_{2}", "", formatted_message)
        formatted_message = re.sub(r"~{2}", "", formatted_message)

        citations = []
        for source in sources:
            metadata = getattr(source, "metadata", {}) or {}
            source_name = str(metadata.get("source", "مصدر معرفي")).replace("\\", "/").rsplit("/", 1)[-1]
            raw_page = metadata.get("page")
            page = int(raw_page) + 1 if raw_page is not None else None
            citation = f"• {source_name}"
            if page is not None:
                citation += f" — صفحة {page}"
            citations.append(citation)
        if citations:
            plain_message += "\n\n📚 المصادر المستخدمة\n" + "\n".join(citations)
            safe_citations = [html.escape(item, quote=False) for item in citations]
            formatted_message += "\n\n<b>📚 المصادر المستخدمة</b>\n" + "\n".join(safe_citations)
        return plain_message, formatted_message

    async def _send_formatted_answer(self, chat_id: str, formatted: str, plain: str) -> None:
        if len(formatted) > TELEGRAM_MESSAGE_LIMIT:
            await self._send_text(chat_id, plain)
            return
        try:
            await self._api(
                "sendMessage",
                {"chat_id": chat_id, "text": formatted, "parse_mode": "HTML"},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 400:
                raise
            logger.warning("Telegram rejected formatted HTML; retrying this answer as plain text")
            await self._send_text(chat_id, plain)

    async def _send_text(self, chat_id: str, text: str) -> None:
        for part in self._split_message(text):
            await self._api("sendMessage", {"chat_id": chat_id, "text": part})

    @staticmethod
    def _split_message(text: str) -> list[str]:
        remaining = text.strip()
        parts = []
        while len(remaining) > TELEGRAM_MESSAGE_LIMIT:
            split_at = remaining.rfind("\n", 0, TELEGRAM_MESSAGE_LIMIT)
            if split_at < TELEGRAM_MESSAGE_LIMIT // 2:
                split_at = remaining.rfind(" ", 0, TELEGRAM_MESSAGE_LIMIT)
            if split_at < TELEGRAM_MESSAGE_LIMIT // 2:
                split_at = TELEGRAM_MESSAGE_LIMIT
            parts.append(remaining[:split_at].strip())
            remaining = remaining[split_at:].strip()
        if remaining:
            parts.append(remaining)
        return parts or [""]
