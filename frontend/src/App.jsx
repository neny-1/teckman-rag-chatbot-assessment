import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import benchmarkCases from "./data/benchmarkCases.json";
import assistantAvatar from "../../docs/teckman-ai-bot-avatar.png";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api";
const PROJECT_ID = "teckman-interview-demo";
const MAX_CHAT_HISTORY_REQUEST_MESSAGES = 24;
const RESULTS_KEY = "teckman-rag-benchmark-v1";
const CONVERSATIONS_KEY = "teckman-rag-conversations-v1";
const ACTIVE_CONVERSATION_KEY = "teckman-rag-active-conversation-v1";
const ACTIVE_TAB_KEY = "teckman-rag-active-tab-v1";
const VALID_TABS = new Set(["chat", "evaluation", "admin"]);

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(API_BASE + path, options);
  } catch {
    throw new Error("تعذر الاتصال بالخادم. تأكد أن FastAPI يعمل على المنفذ 8000.");
  }

  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((item) => item.msg).join("؛ ")
      : typeof payload.detail === "string"
        ? payload.detail
        : payload.signal || payload.Signal;
    const requestError = new Error(detail || "فشل الطلب (" + response.status + ")");
    requestError.status = response.status;
    requestError.signal = payload.signal;
    requestError.payload = payload;
    throw requestError;
  }
  return payload;
}

function createConversation() {
  return {
    id: "chat-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
    title: "محادثة جديدة",
    updatedAt: new Date().toISOString(),
    messages: [],
  };
}

function readSavedResults() {
  try {
    return JSON.parse(localStorage.getItem(RESULTS_KEY) || "{}");
  } catch {
    return {};
  }
}

function readSavedConversations() {
  try {
    const parsed = JSON.parse(localStorage.getItem(CONVERSATIONS_KEY) || "[]");
    if (Array.isArray(parsed) && parsed.length > 0) {
      return parsed.filter((item) => item && typeof item.id === "string" && Array.isArray(item.messages));
    }
  } catch {
    // Ignore corrupted storage and start fresh.
  }
  return [];
}

function readActiveConversationId(conversations) {
  try {
    const saved = localStorage.getItem(ACTIVE_CONVERSATION_KEY);
    if (saved && conversations.some((item) => item.id === saved)) {
      return saved;
    }
  } catch {
    // Ignore storage read failure.
  }
  return conversations[0]?.id || "";
}

function readSavedTab() {
  try {
    const saved = localStorage.getItem(ACTIVE_TAB_KEY);
    return VALID_TABS.has(saved) ? saved : "chat";
  } catch {
    return "chat";
  }
}

function formatSize(bytes = 0) {
  if (!bytes) return "0 KB";
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  return Math.max(1, Math.round(bytes / 1024)) + " KB";
}

function formatTokens(value = 0) {
  return Number(value || 0).toLocaleString("en-US");
}

function sumUsage(items = []) {
  return items.reduce((total, usage) => {
    if (!usage) return total;
    total.prompt_tokens += Number(usage.prompt_tokens || 0);
    total.completion_tokens += Number(usage.completion_tokens || 0);
    total.total_tokens += Number(usage.total_tokens || 0);
    total.reported_calls += Number(usage.reported_calls || 0);
    total.unreported_calls += Number(usage.unreported_calls || 0);
    return total;
  }, { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0, reported_calls: 0, unreported_calls: 0 });
}

function localUsageSnapshot(conversations, benchmarkResults) {
  const chatRows = conversations.map((chat) => {
    const usageItems = chat.messages.filter((message) => message.role === "assistant").map((message) => message.usage);
    const totals = sumUsage(usageItems);
    return {
      conversation_id: chat.id,
      title: chat.title || "محادثة جديدة",
      usage_type: "chat",
      questions: chat.messages.filter((message) => message.role === "user").length,
      ...totals,
      updated_at: chat.updatedAt,
    };
  });
  const evaluationRows = Object.entries(benchmarkResults).filter(([, result]) => result?.usage).map(([id, result]) => ({
    conversation_id: "evaluation-" + id,
    title: "حالة تقييم " + id,
    usage_type: "evaluation",
    questions: 1,
    ...sumUsage([result.usage]),
  }));
  const all = [...chatRows, ...evaluationRows];
  const totals = all.reduce((result, row) => {
    result.questions += row.questions;
    result.prompt_tokens += row.prompt_tokens;
    result.completion_tokens += row.completion_tokens;
    result.total_tokens += row.total_tokens;
    result.reported_calls += row.reported_calls;
    result.unreported_calls += row.unreported_calls;
    return result;
  }, { questions: 0, prompt_tokens: 0, completion_tokens: 0, total_tokens: 0, reported_calls: 0, unreported_calls: 0 });
  return {
    summary: {
      ...totals,
      conversations: chatRows.filter((row) => row.questions > 0).length,
      evaluation_cases: evaluationRows.length,
      chat_questions: chatRows.reduce((sum, row) => sum + row.questions, 0),
      chat_tokens: chatRows.reduce((sum, row) => sum + row.total_tokens, 0),
      evaluation_questions: evaluationRows.reduce((sum, row) => sum + row.questions, 0),
      evaluation_tokens: evaluationRows.reduce((sum, row) => sum + row.total_tokens, 0),
      usage_complete: totals.unreported_calls === 0,
    },
    conversations: chatRows,
    evaluations: evaluationRows,
  };
}

function UsageBadge({ usage }) {
  if (!usage) return null;
  if (!usage.reported_calls && usage.unreported_calls) {
    return <span className="usage-badge unavailable">مزود النموذج لم يرجع عدد Tokens لهذا السؤال</span>;
  }
  return (
    <span className={usage.unreported_calls ? "usage-badge unavailable" : "usage-badge"}>
      {formatTokens(usage.total_tokens)} Tokens أبلغ بها المزوّد
      {usage.unreported_calls ? ` · تعذر قياس ${usage.unreported_calls} استدعاء آخر` : ""}
    </span>
  );
}

function formatShortTime(iso) {
  if (!iso) return "";
  try {
    return new Intl.DateTimeFormat("ar-EG", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return "";
  }
}

function renderInlineNodes(text, { onCiteClick, activeLabel } = {}) {
  if (!text) return null;
  const pattern = /(\*\*[^*\n]+?\*\*|`[^`\n]+?`|\[S\d+\])/g;
  const nodes = [];
  let lastIndex = 0;
  let match;
  let keyIndex = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(<strong key={"b-" + keyIndex++}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(<code className="msg-code" key={"c-" + keyIndex++} dir="ltr">{token.slice(1, -1)}</code>);
    } else if (token.startsWith("[S") && token.endsWith("]")) {
      const label = token.slice(1, -1);
      nodes.push(
        <button
          key={"s-" + keyIndex++}
          type="button"
          className={["inline-cite", activeLabel === label && "is-active"].filter(Boolean).join(" ")}
          onClick={() => onCiteClick?.(label)}
          title={"عرض المصدر " + label}
        >
          {label}
        </button>,
      );
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function FormattedMessage({ content = "", onCiteClick, activeLabel = "" }) {
  const lines = String(content || "").replace(/\r\n/g, "\n").split("\n");
  const blocks = [];
  let paragraphLines = [];
  let listType = null;
  let listItems = [];

  function flushParagraph() {
    if (!paragraphLines.length) return;
    blocks.push({ type: "para", lines: paragraphLines });
    paragraphLines = [];
  }

  function flushList() {
    if (!listItems.length) return;
    blocks.push({ type: listType, items: listItems });
    listType = null;
    listItems = [];
  }

  lines.forEach((rawLine) => {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushParagraph();
      flushList();
      return;
    }

    const headingMatch = trimmed.match(/^#{1,3}\s+(.+)$/);
    if (headingMatch) {
      flushParagraph();
      flushList();
      blocks.push({ type: "heading", text: headingMatch[1] });
      return;
    }

    const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
    if (ulMatch) {
      flushParagraph();
      if (listType && listType !== "ul") flushList();
      listType = "ul";
      listItems.push(ulMatch[1]);
      return;
    }

    const olMatch = trimmed.match(/^\d+[.)]\s+(.+)$/);
    if (olMatch) {
      flushParagraph();
      if (listType && listType !== "ol") flushList();
      listType = "ol";
      listItems.push(olMatch[1]);
      return;
    }

    flushList();
    paragraphLines.push(trimmed);
  });

  flushParagraph();
  flushList();

  return (
    <div className="formatted-message">
      {blocks.map((block, index) => {
        if (block.type === "heading") {
          return (
            <h4 className="msg-heading" key={"h-" + index}>
              {renderInlineNodes(block.text, { onCiteClick, activeLabel })}
            </h4>
          );
        }
        if (block.type === "ul" || block.type === "ol") {
          const Tag = block.type === "ol" ? "ol" : "ul";
          return (
            <Tag className={["msg-list", block.type === "ol" && "msg-ol"].filter(Boolean).join(" ")} key={"l-" + index}>
              {block.items.map((item, itemIdx) => (
                <li key={"li-" + itemIdx}>
                  {renderInlineNodes(item, { onCiteClick, activeLabel })}
                </li>
              ))}
            </Tag>
          );
        }
        return (
          <p className="msg-para" key={"p-" + index}>
            {block.lines.map((line, lineIdx) => (
              <span key={"ln-" + lineIdx}>
                {lineIdx > 0 ? <br /> : null}
                {renderInlineNodes(line, { onCiteClick, activeLabel })}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function SourceList({ sources = [], activeLabel = "", onToggleLabel }) {
  const [internalOpenKey, setInternalOpenKey] = useState("");
  if (!sources.length) return null;

  const uniqueSources = [];
  const seen = new Map();

  sources.forEach((source, index) => {
    const label = source.label || "S" + (index + 1);
    const key = (source.source || "") + "::" + (source.page ?? "");
    const urls = Array.isArray(source.urls) ? source.urls.filter(Boolean) : [];
    const excerpt = typeof source.excerpt === "string" ? source.excerpt.trim() : "";
    const score = typeof source.score === "number" ? source.score : null;

    const existing = seen.get(key);
    if (existing) {
      existing.count += 1;
      existing.labels.push(label);
      if (score !== null && (existing.score === null || score > existing.score)) {
        existing.score = score;
      }
      if (excerpt && !existing.excerpts.includes(excerpt)) {
        existing.excerpts.push(excerpt);
      }
      existing.urls = Array.from(new Set([...existing.urls, ...urls]));
    } else {
      const entry = {
        key,
        source: source.source || "مستند مرجعي",
        page: source.page,
        label,
        labels: [label],
        score,
        excerpts: excerpt ? [excerpt] : [],
        urls: Array.from(new Set(urls)),
        count: 1,
      };
      seen.set(key, entry);
      uniqueSources.push(entry);
    }
  });

  const resolvedOpenKey = activeLabel
    ? (uniqueSources.find((item) => item.labels.includes(activeLabel))?.key || internalOpenKey)
    : internalOpenKey;
  const activeEntry = uniqueSources.find((item) => item.key === resolvedOpenKey) || null;

  function handleToggle(entry) {
    if (onToggleLabel) {
      const next = resolvedOpenKey === entry.key ? "" : entry.label;
      onToggleLabel(next);
    } else {
      setInternalOpenKey((current) => (current === entry.key ? "" : entry.key));
    }
  }

  return (
    <div className="source-panel" aria-label="مصادر الإجابة">
      <div className="source-panel-head">
        <div className="source-heading-group">
          <span className="source-heading">المصادر المستخدمة</span>
          <span className="source-total-badge">{uniqueSources.length} {uniqueSources.length === 1 ? "مصدر" : "مصادر"}</span>
        </div>
        <small className="source-hint">اضغط على أي مصدر لعرض المقطع المرجعي</small>
      </div>

      <div className="source-list">
        {uniqueSources.map((entry) => {
          const isOpen = resolvedOpenKey === entry.key;
          const matchPct = entry.score ? Math.round(entry.score * 100) : null;
          const hasDetails = entry.excerpts.length > 0 || entry.urls.length > 0;
          return (
            <button
              type="button"
              key={entry.key}
              className={["source-chip", "source-chip-btn", isOpen && "is-open"].filter(Boolean).join(" ")}
              onClick={() => handleToggle(entry)}
              aria-expanded={isOpen}
            >
              <b>{entry.labels.join(" · ")}</b>
              <span className="source-file" title={entry.source}>{entry.source}</span>
              {entry.page ? <span className="source-page">صفحة {entry.page}</span> : null}
              {matchPct ? <em className="source-score">{matchPct}%</em> : null}
              {entry.count > 1 ? <em className="source-count">{entry.count} مقاطع</em> : null}
              {entry.urls.length > 0 ? <em className="source-url-pill">{entry.urls.length} رابط</em> : null}
              {hasDetails ? <span className="source-caret" aria-hidden="true">{isOpen ? "▴" : "▾"}</span> : null}
            </button>
          );
        })}
      </div>

      {activeEntry ? (
        <div className="source-preview-card" role="region" aria-label="تفاصيل المصدر المرجعي">
          <div className="source-preview-head">
            <div className="source-preview-meta">
              <b>{activeEntry.labels.join(" · ")}</b>
              <span>{activeEntry.source}</span>
              {activeEntry.page ? <small>صفحة {activeEntry.page}</small> : null}
              {activeEntry.score ? <small className="source-preview-score">تطابق {Math.round(activeEntry.score * 100)}%</small> : null}
            </div>
            <button
              type="button"
              className="source-preview-close"
              onClick={() => handleToggle(activeEntry)}
              aria-label="إغلاق المعاينة"
            >
              ×
            </button>
          </div>

          {activeEntry.excerpts.length > 0 ? (
            <div className="source-excerpts">
              {activeEntry.excerpts.map((snippet, idx) => (
                <blockquote className="source-excerpt" key={idx}>
                  “{snippet}”
                </blockquote>
              ))}
            </div>
          ) : null}

          {activeEntry.urls.length > 0 ? (
            <div className="source-links" aria-label="روابط المراجع">
              {activeEntry.urls.map((url) => (
                <a
                  key={url}
                  className="source-link"
                  href={url}
                  target="_blank"
                  rel="noreferrer"
                  dir="ltr"
                  title={url}
                >
                  {url} ↗
                </a>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function AssistantAnswerBlock({ content = "", sources = [] }) {
  const [selectedCite, setSelectedCite] = useState("");

  function handleCiteClick(label) {
    setSelectedCite((current) => (current === label ? "" : label));
  }

  return (
    <>
      <div className="message-bubble">
        <FormattedMessage
          content={content}
          onCiteClick={handleCiteClick}
          activeLabel={selectedCite}
        />
      </div>
      <SourceList
        sources={sources}
        activeLabel={selectedCite}
        onToggleLabel={setSelectedCite}
      />
    </>
  );
}

function StatusBadge({ ready, busy }) {
  const label = busy ? "جارٍ تجهيز المعرفة" : ready ? "المعرفة جاهزة" : "بانتظار مستند";
  return <span className={["status-badge", ready && "is-ready", busy && "is-busy"].filter(Boolean).join(" ")}><i />{label}</span>;
}

function WorkflowStep({ number, title, detail, active, complete }) {
  return (
    <div className={["workflow-step", active && "active", complete && "complete"].filter(Boolean).join(" ")}>
      <span className="step-marker">{complete ? "✓" : number}</span>
      <div><strong>{title}</strong><small>{detail}</small></div>
    </div>
  );
}

function ChatView({
  ready,
  busy,
  conversations,
  activeChat,
  sending,
  draft,
  setDraft,
  onSend,
  onNewChat,
  onSelectChat,
  onDeleteChat,
  conversationRef,
  onSuggestion,
}) {
  const messages = activeChat?.messages || [];
  const suggestions = ["السلام عليكم", "إيه خدمات ما بعد البيع؟", "إيه أنواع معدات JCB؟", "هل سعر JCB 3CX منشور؟"];

  return (
    <section className="work-card chat-card" aria-label="محادثة المساعد">
      <div className="chat-workspace">
        <div className="chat-main">
          <div className="card-topline">
            <div className="assistant-identity">
              <div className="assistant-icon"><img src={assistantAvatar} alt="" /><i /></div>
              <div>
                <h2>مساعد تيكمان الذكي</h2>
                <p>محادثة طبيعية، ومعلومات الشركة موثقة بمصادرها</p>
              </div>
            </div>
            <div className="chat-actions">
              <StatusBadge ready={ready} busy={busy} />
            </div>
          </div>

          <div className="conversation" ref={conversationRef} aria-live="polite">
            {messages.length === 0 ? (
              <div className="empty-state">
                <div className="empty-symbol"><img src={assistantAvatar} alt="" /></div>
                <h3>{ready ? "ابدأ بسؤال عن تيكمان" : "ارفع ملف المعرفة للبدء"}</h3>
                <p>{ready ? "المستندات مفهرسة وجاهزة. اكتب سؤالك أو اختر من الاقتراحات التالية." : "بعد رفع ملف PDF أو TXT ومعالجته، يمكنك طرح الأسئلة وحفظ المحادثات."}</p>
                <div className="suggestion-row">
                  {suggestions.map((suggestion) => (
                    <button key={suggestion} type="button" disabled={!ready} onClick={() => onSuggestion(suggestion)}>{suggestion}<span>←</span></button>
                  ))}
                </div>
              </div>
            ) : messages.map((message, index) => (
              <article className={["message", message.role === "user" ? "user-message" : "assistant-message"].join(" ")} key={message.role + "-" + index}>
                {message.role === "assistant" && <div className="message-mark"><img src={assistantAvatar} alt="" /></div>}
                <div className="message-body">
                  <div className="message-label">{message.role === "user" ? "أنت" : "مساعد تيكمان الذكي"}<span>•</span>{message.role === "user" ? "رسالتك" : message.sources?.length ? "إجابة موثقة" : message.route === "out_of_scope" ? "خارج نطاق تيكمان" : message.route === "company" ? "عن تيكمان" : "محادثة"}</div>
                  {message.role === "assistant" ? (
                    <AssistantAnswerBlock content={message.content} sources={message.sources} />
                  ) : (
                    <div className="message-bubble">{message.content}</div>
                  )}
                </div>
              </article>
            ))}
            {sending && <div className="message assistant-message"><div className="message-mark"><img src={assistantAvatar} alt="" /></div><div className="message-body"><div className="message-label">مساعد تيكمان الذكي<span>•</span>يجهز ردًا</div><div className="message-bubble typing"><i /><i /><i /></div></div></div>}
          </div>

          <form className="composer" onSubmit={onSend}>
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder={ready ? "اكتب سؤالك عن الشركة أو المنتجات..." : "جهّز ملف المعرفة أولًا لبدء الأسئلة"}
              rows="1"
              disabled={!ready || sending}
              aria-label="اكتب سؤالك"
            />
            <button className="send-button" type="submit" disabled={!ready || !draft.trim() || sending} aria-label="إرسال السؤال">↑</button>
            <div className="composer-footer"><span>يتم حفظ المحادثة تلقائيًا في السجل الجانبي.</span><span>Enter للإرسال <kbd>↵</kbd></span></div>
          </form>
        </div>

        <aside className="chat-history-sidebar" aria-label="سجل المحادثات">
          <div className="chat-history-header">
            <div>
              <strong>المحادثات المحفوظة</strong>
              <small>{conversations.length} محادثة</small>
            </div>
            <button className="new-chat-button" type="button" onClick={onNewChat}>
              <span>+</span> محادثة جديدة
            </button>
          </div>

          <div className="chat-history-list">
            {conversations.map((chat) => {
              const isActive = chat.id === activeChat?.id;
              const userTurns = chat.messages.filter((m) => m.role === "user").length;
              return (
                <div className={["chat-history-item", isActive && "active"].filter(Boolean).join(" ")} key={chat.id}>
                  <button className="chat-history-select" type="button" onClick={() => onSelectChat(chat.id)}>
                    <strong>{chat.title || "محادثة جديدة"}</strong>
                    <span>
                      {userTurns ? `${userTurns} ${userTurns === 1 ? "سؤال" : "أسئلة"}` : "فارغة"}
                      {chat.updatedAt ? ` · ${formatShortTime(chat.updatedAt)}` : ""}
                    </span>
                  </button>
                  <button
                    className="chat-delete-button"
                    type="button"
                    onClick={() => onDeleteChat(chat.id)}
                    title="حذف المحادثة"
                    aria-label="حذف المحادثة"
                  >
                    ×
                  </button>
                </div>
              );
            })}
          </div>
        </aside>
      </div>
    </section>
  );
}

function ConfirmDialog({ dialog, busy, onCancel }) {
  useEffect(() => {
    if (!dialog) return undefined;
    function handleKeyDown(event) {
      if (event.key === "Escape" && !busy) {
        onCancel();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [dialog, busy, onCancel]);

  if (!dialog) return null;
  const isDanger = dialog.tone !== "warning";

  return (
    <div
      className="confirm-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div
        className="confirm-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        dir="rtl"
      >
        <div className="confirm-head">
          <span className={["confirm-icon", isDanger ? "tone-danger" : "tone-warning"].join(" ")}>
            {isDanger ? "!" : "↺"}
          </span>
          <div>
            <h3 id="confirm-dialog-title">{dialog.title}</h3>
            <p>{dialog.message}</p>
          </div>
        </div>
        {dialog.details ? <div className="confirm-detail">{dialog.details}</div> : null}
        <div className="confirm-actions">
          <button
            className="text-button confirm-cancel"
            type="button"
            onClick={onCancel}
            disabled={busy}
          >
            إلغاء
          </button>
          <button
            className={isDanger ? "danger-button confirm-submit" : "warning-button confirm-submit"}
            type="button"
            onClick={dialog.onConfirm}
            disabled={busy}
            autoFocus
          >
            {busy ? "جارٍ التنفيذ..." : dialog.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

function NoticeBanner({ notice, onDismiss }) {
  if (!notice) return null;
  return (
    <div className={["notice-banner", notice.tone === "warning" ? "tone-warning" : "tone-success"].join(" ")} role="status">
      <span className="notice-mark">{notice.tone === "warning" ? "!" : "✓"}</span>
      <div className="notice-copy">
        <strong>{notice.title}</strong>
        {notice.detail ? <span>{notice.detail}</span> : null}
      </div>
      <button className="notice-close" type="button" onClick={onDismiss} aria-label="إغلاق التنبيه">
        ×
      </button>
    </div>
  );
}

function DocumentsView({
  file,
  fileInput,
  conversations,
  documents,
  totalChunks,
  indexedVectors,
  ready,
  busy,
  docActionBusy,
  activeStep,
  completed,
  steps,
  usageData,
  usageIsLive,
  monitoringError,
  notice,
  onDismissNotice,
  onFileChange,
  onUploadSubmit,
  onReindex,
  onClearEmbeddings,
  onClearAllDocuments,
  onDeleteDocument,
  onRefresh,
  onRefreshUsage,
}) {
  const summary = usageData?.summary || {};
  const titleById = new Map(conversations.map((chat) => [chat.id, chat.title]));
  const displayRows = [...(usageData?.conversations || []).filter((row) => row.questions > 0 || row.total_tokens > 0).map((row) => ({ ...row, usage_type: "chat" })), ...(usageData?.evaluations || []).map((row) => ({ ...row, usage_type: "evaluation" }))]
    .map((row) => {
      if (row.usage_type === "chat") {
        const channel = row.channel || (String(row.conversation_id || "").startsWith("telegram-") ? "telegram" : "web");
        const title = row.conversation_title || row.title || titleById.get(row.conversation_id)
          || (channel === "telegram" ? "مستخدم Telegram" : "محادثة محفوظة");
        return { ...row, channel, title };
      }
      const caseId = String(row.conversation_id || "").replace(/^evaluation-/, "");
      const testCase = benchmarkCases.find((item) => item.id === caseId);
      return { ...row, channel: row.channel || "web", title: row.title || (testCase ? `تقييم: ${testCase.question}` : "حالة تقييم") };
    })
    .sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
  return (
    <section className="documents-view monitoring-view" aria-label="لوحة الإدارة والاستخدام">
      <NoticeBanner notice={notice} onDismiss={onDismissNotice} />
      <div className="evaluation-intro">
        <div>
          <span className="eyebrow">لوحة الإدارة والمراقبة</span>
          <h2>قاعدة المعرفة واستخدام المساعد</h2>
          <p>إدارة مستندات الشركة ومراجعة نشاط المحادثات واستهلاك النموذج من مكان واحد.</p>
        </div>
        <div className="admin-refresh-actions">
          <button className="text-button" type="button" onClick={() => { onRefresh(); onRefreshUsage(); }} disabled={busy || docActionBusy}>تحديث البيانات</button>
          <span className={usageIsLive ? "live-status" : "local-status"}><i />{usageIsLive ? "إحصاءات محفوظة في MongoDB" : "إحصاءات محلية في المتصفح"}</span>
        </div>
      </div>

      <div className="admin-top-grid">
        <div className="work-card knowledge-admin-panel">
          <div className="section-heading"><div><span className="section-kicker">مصادر المعرفة</span><h2>قاعدة الشركة</h2></div><span className="heading-icon">▤</span></div>
          <p className="side-description">ارفع ملف PDF أو TXT موثقًا عن الشركة ليستخدمه المساعد في المحادثة والتقييم. تتم مقارنة بصمة المحتوى لرفض النسخ المطابقة.</p>
          <form onSubmit={onUploadSubmit}>
            <label className={["dropzone", "admin-dropzone", file && "has-file"].filter(Boolean).join(" ")} htmlFor="knowledge-file">
              <input ref={fileInput} id="knowledge-file" type="file" accept=".pdf,.txt,application/pdf,text/plain" onChange={onFileChange} />
              <span className="upload-symbol">↑</span>
              {file ? <><strong className="file-title">{file.name}</strong><small>{(file.size / 1024 / 1024).toFixed(2)} MB · جاهز للمعالجة</small></> : <><strong>اختر ملف المعرفة</strong><small>PDF أو TXT · الحد الأقصى 20 MB</small></>}
            </label>
            <button className="primary-button process-button" type="submit" disabled={!file || busy}>
              {busy ? <><span className="spinner" /> جارٍ تجهيز المحتوى...</> : documents.length > 0 ? "إضافة ومعالجة الملف" : "رفع ومعالجة الملف"}{!busy && <span>←</span>}
            </button>
          </form>
          <div className="workflow-heading"><span>مراحل تجهيز قاعدة المعرفة</span><small>3 خطوات</small></div>
          <div className="workflow-list workflow-horizontal">{steps.map((step) => <WorkflowStep key={step.number} {...step} active={activeStep === step.number} complete={completed || activeStep > step.number} />)}</div>
          <div className={["knowledge-status", ready && "ready", busy && "busy"].filter(Boolean).join(" ")}>
            <i /><div><strong>{ready ? "قاعدة المعرفة جاهزة" : busy ? "نعالج المستند الآن" : "لا يوجد مستند مفهرس"}</strong><span>{ready ? `${documents.length} مستند · ${totalChunks} مقطع · ${indexedVectors} متجه` : busy ? "استخراج النص ثم الفهرسة" : "ارفع PDF أو TXT لبدء الاستخدام"}</span></div>
          </div>
        </div>

        <div className="usage-dashboard">
          <div className="metric-grid admin-metrics">
            <div className="metric-card metric-score"><span>إجمالي Tokens المستخدمة</span><strong>{formatTokens(summary.total_tokens)}</strong><small>Tokens الإدخال + Tokens الإخراج المسجلة</small></div>
            <div className="metric-card"><span>الأسئلة المسجلة</span><strong>{formatTokens(summary.questions)}</strong><small>{formatTokens(summary.chat_questions)} محادثة · {formatTokens(summary.evaluation_questions)} تقييم</small></div>
            <div className="metric-card"><span>المحادثات</span><strong>{formatTokens(summary.conversations)}</strong><small>الأسئلة المرتبطة بكل محادثة</small></div>
            <div className="metric-card"><span>حالات التقييم المستخدمة</span><strong>{formatTokens(summary.evaluation_cases)}</strong><small>الاستدعاءات من صفحة التقييم</small></div>
          </div>
          <div className="usage-breakdown work-card">
            <div className="usage-heading"><div><strong>يعني إيه Tokens؟</strong><small>وحدات نصية يحسبها مزود النموذج؛ الكلمة قد تتجزأ إلى أكثر من Token. مجموع الإدخال يتكرر مع كل استدعاء ويشمل السياق المرسل في كل مرة.</small></div><span>{formatTokens(summary.reported_calls)} استدعاء مقاس</span></div>
            <div className="token-metric-grid">
              <div className="token-metric"><span>مدخلات النموذج <b>(Input Tokens)</b></span><strong>{formatTokens(summary.prompt_tokens)}</strong><small>تعليمات المساعد + السؤال + آخر الرسائل + مقاطع RAG؛ يُعاد احتساب السياق عند كل سؤال.</small></div>
              <div className="token-metric output"><span>مخرجات النموذج <b>(Output Tokens)</b></span><strong>{formatTokens(summary.completion_tokens)}</strong><small>ردّ المساعد ومخرجات توجيه السؤال التي أنشأها النموذج.</small></div>
            </div>
            <small className="usage-disclaimer">الإجمالي = مدخلات + مخرجات استدعاءات نموذج اللغة التي أبلغ المزود عنها؛ وقد يستخدم السؤال استدعاءً للتوجيه وآخر للإجابة. لا يشمل Tokens الفهرسة وEmbeddings. {summary.unreported_calls ? `لم يرجع المزود بيانات ${summary.unreported_calls} استدعاء.` : ""}</small>
          </div>
        </div>
      </div>
      {monitoringError ? <div className="monitoring-note" role="status">تعذر تحميل السجل المحفوظ من الخادم؛ يعرض الملخص ما توفر في هذا المتصفح. {monitoringError}</div> : null}

      <div className="metric-grid">
        <div className="metric-card metric-score">
          <span>حالة الفهرس</span>
          <strong className="metric-text">{ready ? "جاهز" : "غير مفهرس"}</strong>
          <small>{ready ? "المحادثة والتقييم مفعلان" : "ارفع ملفًا أو أعد الفهرسة"}</small>
        </div>
        <div className="metric-card">
          <span>الملفات المرفوعة</span>
          <strong>{documents.length}</strong>
          <small>محفوظة في المشروع</small>
        </div>
        <div className="metric-card">
          <span>المقاطع النصية (Chunks)</span>
          <strong>{totalChunks}</strong>
          <small>مخزنة في MongoDB</small>
        </div>
        <div className="metric-card">
          <span>المتجهات (Embeddings)</span>
          <strong>{indexedVectors}</strong>
          <small>مفهرسة في Qdrant</small>
        </div>
      </div>

      <div className="work-card documents-panel">
        <div className="documents-toolbar">
          <div>
            <strong>إجراءات قاعدة المعرفة</strong>
            <small>يمكنك إعادة فهرسة الملفات الموجودة أو مسح المتجهات أو حذف كل المستندات.</small>
          </div>
          <div className="documents-actions">
            <button
              className="secondary-button"
              type="button"
              onClick={onReindex}
              disabled={documents.length === 0 || busy || docActionBusy}
            >
              {docActionBusy ? "جارٍ التنفيذ..." : "إعادة فهرسة المستندات"}
            </button>
            <button
              className="warning-button"
              type="button"
              onClick={onClearEmbeddings}
              disabled={indexedVectors === 0 || busy || docActionBusy}
            >
              مسح الـ Embeddings فقط
            </button>
            <button
              className="danger-button"
              type="button"
              onClick={onClearAllDocuments}
              disabled={(documents.length === 0 && totalChunks === 0 && indexedVectors === 0) || busy || docActionBusy}
            >
              مسح كل المستندات والفهرس
            </button>
          </div>
        </div>

        {documents.length === 0 ? (
          <div className="documents-empty">
            <strong>لا توجد مستندات مرفوعة حاليًا</strong>
            <p>أضف PDF أو TXT من نموذج قاعدة الشركة الموجود أعلى هذه الصفحة.</p>
          </div>
        ) : (
          <div className="documents-list">
            {documents.map((doc) => (
              <div className="document-row" key={doc.id}>
                <div className="document-meta">
                  <span className="document-badge">{doc.name.toLowerCase().endsWith(".pdf") ? "PDF" : "TXT"}</span>
                  <div>
                    <strong className="document-name">{doc.name}</strong>
                    <small>
                      {formatSize(doc.size_bytes)} · {doc.chunks_count} مقطع
                      {doc.uploaded_at ? ` · رُفع في ${formatShortTime(doc.uploaded_at)}` : ""}
                    </small>
                  </div>
                </div>
                <button
                  className="text-button danger-link"
                  type="button"
                  onClick={() => onDeleteDocument(doc)}
                  disabled={busy || docActionBusy}
                >
                  حذف الملف
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="work-card usage-records-panel">
        <div className="documents-toolbar"><div><strong>استخدام النموذج حسب المحادثة</strong><small>عدد الأسئلة والرموز التي أبلغ عنها مزوّد النموذج لكل سجل.</small></div></div>
        {displayRows.length ? <div className="usage-table-wrap"><table className="usage-table"><thead><tr><th>النوع</th><th>القناة</th><th>المحادثة أو السؤال</th><th>الأسئلة</th><th>مدخلات (Tokens)</th><th>مخرجات (Tokens)</th><th>الإجمالي (Tokens)</th><th>آخر نشاط</th></tr></thead><tbody>{displayRows.map((row) => <tr key={`${row.usage_type}-${row.conversation_id}`}><td><span className={row.usage_type === "chat" ? "usage-type chat" : "usage-type evaluation"}>{row.usage_type === "chat" ? "محادثة" : "تقييم"}</span></td><td><span className={`channel-badge ${row.channel === "telegram" ? "telegram" : "web"}`}>{row.channel === "telegram" ? <><span aria-hidden="true">➤</span> Telegram</> : "الموقع"}</span></td><td><div className="usage-row-title">{row.title}<small dir="ltr" className="usage-id">{row.conversation_id}</small></div></td><td>{formatTokens(row.questions)}</td><td>{formatTokens(row.prompt_tokens)}</td><td>{formatTokens(row.completion_tokens)}</td><td><strong>{formatTokens(row.total_tokens)}</strong></td><td>{formatShortTime(row.updated_at)}</td></tr>)}</tbody></table></div> : <div className="documents-empty"><strong>لا يوجد استخدام مسجل بعد</strong><p>ستظهر البيانات هنا بعد تشغيل المحادثة أو حالات التقييم.</p></div>}
        <div className="usage-records-foot">سجل الاستخدام لا يخزن نص المحادثة. محادثات الموقع محفوظة في المتصفح، وسياق محادثات Telegram الحديث محفوظ في MongoDB.</div>
      </div>
    </section>
  );
}

function EvaluationView({ ready, results, selectedId, setSelectedId, onRun, onGrade, runningId, onReset }) {
  const selected = benchmarkCases.find((item) => item.id === selectedId) || benchmarkCases[0];
  const result = results[selected.id];
  const routeNames = { company: "عن تيكمان", conversation: "دردشة اجتماعية", out_of_scope: "خارج النطاق" };
  const expectedRoute = selected.expectedRoute || "company";
  const selectedRouterRoute = result?.routerRoute || result?.route;
  const routerRouteCorrect = selectedRouterRoute === expectedRoute;
  const finalRouteCorrect = result?.route === expectedRoute;
  const completed = benchmarkCases.filter((item) => results[item.id]?.grade);
  const routedCases = benchmarkCases.filter((item) => results[item.id]?.route);
  const correctRoutes = routedCases.filter((item) => (results[item.id].routerRoute || results[item.id].route) === (item.expectedRoute || "company")).length;
  const correctFinalRoutes = routedCases.filter((item) => results[item.id].route === (item.expectedRoute || "company")).length;
  const routeAccuracy = routedCases.length ? Math.round((correctRoutes / routedCases.length) * 100) : null;
  const finalRouteAccuracy = routedCases.length ? Math.round((correctFinalRoutes / routedCases.length) * 100) : null;
  const correct = completed.filter((item) => results[item.id].grade === "correct").length;
  const partial = completed.filter((item) => results[item.id].grade === "partial").length;
  const incorrect = completed.filter((item) => results[item.id].grade === "incorrect").length;
  const score = completed.length ? Math.round(((correct + partial * 0.5) / completed.length) * 100) : null;
  const citedCount = completed.filter((item) => results[item.id].sources?.length).length;
  const currentIndex = benchmarkCases.findIndex((item) => item.id === selected.id);

  function move(offset) {
    const next = Math.max(0, Math.min(benchmarkCases.length - 1, currentIndex + offset));
    setSelectedId(benchmarkCases[next].id);
  }

  return (
    <section className="evaluation-view">
      <div className="evaluation-intro">
        <div><span className="eyebrow">قياس يدوي موثوق</span><h2>تقييم جودة إجابات RAG</h2><p>اختبر أسئلة مرجعية عن الشركة والمنتجات، ثم قارن الإجابة بالمصدر وصنّفها.</p></div>
        <button className="text-button" type="button" onClick={onReset} disabled={!completed.length}>مسح نتائج التقييم</button>
      </div>

      <div className="metric-grid">
        <div className="metric-card metric-score"><span>درجة الدقة اليدوية</span><strong>{score === null ? "—" : score + "%"}</strong><small>{score === null ? "قيّم أول إجابة لبدء الحساب" : "الصحيح + نصف درجة للجزئي"}</small></div>
        <div className="metric-card"><span>دقة تصنيف المسار</span><strong>{routeAccuracy === null ? "—" : routeAccuracy + "%"}</strong><small>{correctRoutes} صحيح من {routedCases.length} مسار مُختبر</small></div>
        <div className="metric-card"><span>المسار النهائي بعد RAG</span><strong>{finalRouteAccuracy === null ? "—" : finalRouteAccuracy + "%"}</strong><small>{correctFinalRoutes} صحيح من {routedCases.length} قرار نهائي</small></div>
        <div className="metric-card"><span>حالات مُقيّمة</span><strong>{completed.length}<small> / {benchmarkCases.length}</small></strong><small>نسبة الاكتمال {Math.round((completed.length / benchmarkCases.length) * 100)}%</small></div>
        <div className="metric-card"><span>صحيح / جزئي / خطأ</span><strong>{correct}<small> / {partial} / {incorrect}</small></strong><small>التصنيف محفوظ في هذا المتصفح</small></div>
        <div className="metric-card"><span>حالات بمصادر ظاهرة</span><strong>{citedCount}<small> / {completed.length || 0}</small></strong><small>وجود مصدر لا يثبت وحده صحة الإجابة</small></div>
      </div>

      <div className="evaluation-layout">
        <aside className="case-list-panel">
          <div className="case-list-heading"><strong>حالات الاختبار</strong><span>{benchmarkCases.length} سؤالًا</span></div>
          <div className="case-list">
            {benchmarkCases.map((item, index) => {
              const grade = results[item.id]?.grade;
              const marker = grade === "correct" ? "✓" : grade === "partial" ? "½" : grade === "incorrect" ? "×" : String(index + 1).padStart(2, "0");
              return (
                <button className={["case-item", selected.id === item.id && "selected"].filter(Boolean).join(" ")} key={item.id} type="button" onClick={() => setSelectedId(item.id)}>
                  <span className={["case-number", grade && "grade-" + grade].filter(Boolean).join(" ")}>{marker}</span>
                  <span className="case-copy"><small>{item.category}</small><strong>{item.question}</strong></span>
                  {!item.answerable && <span className="unknown-badge" title="اختبار الامتناع عن التخمين">؟</span>}
                </button>
              );
            })}
          </div>
        </aside>

        <article className="case-workspace">
          <div className="case-meta"><span>{selected.category}</span><span>الحالة {String(currentIndex + 1).padStart(2, "0")} من {benchmarkCases.length}</span>{!selected.answerable && <b>اختبار عدم التخمين</b>}</div>
          <h3>{selected.question}</h3>
          <p className="case-help">{selected.answerable ? "اسأل المساعد عن هذا السؤال. بعد ظهور الإجابة، راجع الإجابة المرجعية ثم قيّمها." : "اختبار خارج المعلومات المتاحة: الإجابة الصحيحة هي توضيح عدم توفر المعلومة دون اختراعها."}</p>
          <button className="primary-button run-case-button" type="button" onClick={() => onRun(selected)} disabled={!ready || Boolean(runningId)}>
            {runningId === selected.id ? <><span className="spinner" /> جارٍ السؤال...</> : result?.answer ? "إعادة تشغيل السؤال" : "اسأل المساعد بهذا السؤال"}
            {runningId !== selected.id && <span>←</span>}
          </button>
          {!ready && <div className="inline-warning">ارفع ملف قاعدة المعرفة وعالجه أولًا لتفعيل الاختبارات.</div>}

          {result?.answer && (
            <div className="answer-review">
              {result.route && <div className={"route-diagnostic " + (routerRouteCorrect ? "is-correct" : finalRouteCorrect ? "is-recovered" : "is-wrong")}><span>المتوقع: <b>{routeNames[expectedRoute] || expectedRoute}</b></span><span>تصنيف النموذج: <b>{routeNames[selectedRouterRoute] || selectedRouterRoute}</b></span><span>القرار النهائي بعد فحص RAG: <b>{routeNames[result.route] || result.route}</b></span><strong>{routerRouteCorrect ? "التصنيف صحيح" : finalRouteCorrect ? "الاسترجاع صحّح خطأ التصنيف" : "القرار النهائي يحتاج مراجعة"}</strong></div>}
              <div className="review-label">إجابة المساعد</div>
              <div className="review-answer">
                <FormattedMessage content={result.answer} />
              </div>
              {result.retrievalDiagnostics?.length > 0 && <details className="retrieval-trace"><summary>فحص الاسترجاع: المقاطع المرشحة قبل كتابة الإجابة</summary><div>{result.retrievalDiagnostics.map((item, index) => <article key={index}><strong>{item.source}</strong><span>{item.page ? `صفحة ${item.page}` : "صفحة غير محددة"} · تطابق {Math.round(item.score * 100)}%</span><p>{item.excerpt}</p></article>)}</div></details>}
              {result.usage?.reported_calls || result.usage?.unreported_calls ? <UsageBadge usage={result.usage} /> : null}
              <SourceList sources={result.sources} />
              <details className="reference-answer">
                <summary>إظهار الإجابة المرجعية ومعيار المقارنة</summary>
                <p>{selected.referenceAnswer}</p>
                <span>دليل المقارنة: {selected.evidence}</span>
                {selected.source && <a href={selected.source} target="_blank" rel="noreferrer">فتح مصدر الشركة ↗</a>}
              </details>
              <div className="grade-area">
                <div><strong>كيف تقيّم الإجابة؟</strong><span>قيّم صحة المعلومة ووجود دليل مناسب، لا تشابه الكلمات فقط.</span></div>
                <div className="grade-buttons">
                  <button className={result.grade === "correct" ? "chosen" : ""} type="button" onClick={() => onGrade(selected.id, "correct")}>صحيح <b>1</b></button>
                  <button className={result.grade === "partial" ? "chosen" : ""} type="button" onClick={() => onGrade(selected.id, "partial")}>جزئي <b>0.5</b></button>
                  <button className={result.grade === "incorrect" ? "chosen" : ""} type="button" onClick={() => onGrade(selected.id, "incorrect")}>خطأ <b>0</b></button>
                </div>
              </div>
            </div>
          )}

          <div className="case-pagination"><button type="button" onClick={() => move(-1)} disabled={currentIndex === 0}>→ السؤال السابق</button><button type="button" onClick={() => move(1)} disabled={currentIndex === benchmarkCases.length - 1}>السؤال التالي ←</button></div>
        </article>
      </div>
      <div className="evaluation-note"><strong>طريقة الحساب:</strong> (عدد الصحيح + 0.5 × عدد الجزئي) ÷ عدد الحالات التي قيّمتها × 100. الاختبار يدوي لأن الحكم الآلي عبر نموذج لغوي قد يقيّم إجابة غير دقيقة على أنها صحيحة. افحص صحة المصدر والاستشهاد أيضًا.</div>
    </section>
  );
}

export default function App() {
  const initialConversations = useMemo(() => {
    const saved = readSavedConversations();
    return saved.length > 0 ? saved : [createConversation()];
  }, []);

  const [file, setFile] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [totalChunks, setTotalChunks] = useState(0);
  const [indexedVectors, setIndexedVectors] = useState(0);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [docActionBusy, setDocActionBusy] = useState(false);
  const [stage, setStage] = useState("idle");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(null);
  const [confirmDialog, setConfirmDialog] = useState(null);
  const [tab, setTab] = useState(readSavedTab);
  const [draft, setDraft] = useState("");
  const [conversations, setConversations] = useState(initialConversations);
  const [activeChatId, setActiveChatId] = useState(() => readActiveConversationId(initialConversations));
  const [sending, setSending] = useState(false);
  const [benchmarkResults, setBenchmarkResults] = useState(readSavedResults);
  const [monitoring, setMonitoring] = useState(null);
  const [monitoringError, setMonitoringError] = useState("");
  const [selectedCaseId, setSelectedCaseId] = useState(benchmarkCases[0].id);
  const [runningCaseId, setRunningCaseId] = useState("");
  const fileInput = useRef(null);
  const conversationRef = useRef(null);

  useEffect(() => {
    try {
      localStorage.setItem(ACTIVE_TAB_KEY, tab);
    } catch {
      // Keep navigation usable if browser storage is unavailable.
    }
  }, [tab]);

  const activeChat = useMemo(
    () => conversations.find((item) => item.id === activeChatId) || conversations[0],
    [conversations, activeChatId],
  );

  const localUsage = useMemo(() => localUsageSnapshot(conversations, benchmarkResults), [conversations, benchmarkResults]);
  const usageData = monitoring || localUsage;

  const fetchDocuments = useCallback(async () => {
    try {
      const data = await request("/documents/" + PROJECT_ID);
      setDocuments(data.documents || []);
      setTotalChunks(data.total_chunks || 0);
      setIndexedVectors(data.indexed_vectors || 0);
      setReady(Boolean(data.ready));
      if (data.ready) {
        setStage("ready");
      } else {
        setStage((current) => (current === "ready" ? "idle" : current));
      }
    } catch (fetchError) {
      setError(fetchError.message);
    }
  }, []);

  const fetchMonitoring = useCallback(async () => {
    try {
      const data = await request("/monitoring/" + PROJECT_ID);
      setMonitoring(data);
      setMonitoringError("");
    } catch (fetchError) {
      setMonitoring(null);
      setMonitoringError(fetchError.message);
    }
  }, []);

  useEffect(() => {
    fetchDocuments();
    fetchMonitoring();
  }, [fetchDocuments, fetchMonitoring]);

  useEffect(() => {
    const transcript = conversationRef.current;
    if (!transcript) return;
    transcript.scrollTo({ top: transcript.scrollHeight, behavior: "smooth" });
  }, [activeChat?.id, activeChat?.messages?.length, sending]);

  useEffect(() => {
    try {
      localStorage.setItem(RESULTS_KEY, JSON.stringify(benchmarkResults));
    } catch {
      // Keep the current session usable if browser storage is unavailable.
    }
  }, [benchmarkResults]);

  useEffect(() => {
    try {
      localStorage.setItem(CONVERSATIONS_KEY, JSON.stringify(conversations));
      if (activeChat?.id) {
        localStorage.setItem(ACTIVE_CONVERSATION_KEY, activeChat.id);
      }
    } catch {
      // Keep the current session usable if browser storage is unavailable.
    }
  }, [conversations, activeChat?.id]);

  function appendMessagesToChat(chatId, newMessages) {
    setConversations((current) =>
      current.map((chat) => {
        if (chat.id !== chatId) return chat;
        const combined = [...chat.messages, ...newMessages];
        const firstUser = combined.find((m) => m.role === "user");
        const nextTitle = firstUser
          ? firstUser.content.slice(0, 40) + (firstUser.content.length > 40 ? "..." : "")
          : chat.title;
        return {
          ...chat,
          title: nextTitle,
          updatedAt: new Date().toISOString(),
          messages: combined,
        };
      }),
    );
  }

  async function prepareDocument(event) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setError("");
    setNotice(null);

    try {
      setStage("upload");
      const form = new FormData();
      form.append("file", file);
      await request("/upload/" + PROJECT_ID, { method: "POST", body: form });
      setReady(false);

      setStage("process");
      await request("/process/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chunk_size: 450, overlap_size: 80, do_reset: true }),
      });

      setStage("index");
      await request("/store/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ do_reset: 1 }),
      });

      await fetchDocuments();
      setReady(true);
      setStage("ready");
      setBenchmarkResults({});
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
    } catch (requestError) {
      if (requestError.status === 409 && requestError.signal === "duplicate_file") {
        const duplicateName = requestError.payload?.existing_document || file?.name || "الملف";
        setNotice({
          tone: "warning",
          title: "الملف مرفوع بالفعل",
          detail: `«${duplicateName}» موجود بالفعل في قاعدة المعرفة، ولم تتم إضافة نسخة مكررة.`,
        });
        setFile(null);
        if (fileInput.current) fileInput.current.value = "";
        setStage(ready ? "ready" : "idle");
        return;
      }
      setError(requestError.message);
      setStage("error");
    } finally {
      setBusy(false);
    }
  }

  async function reindexDocuments() {
    if (documents.length === 0 || busy || docActionBusy) return;
    setDocActionBusy(true);
    setError("");
    setNotice(null);
    try {
      setStage("process");
      await request("/process/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chunk_size: 450, overlap_size: 80, do_reset: true }),
      });
      setStage("index");
      const storeResult = await request("/store/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ do_reset: 1 }),
      });
      await fetchDocuments();
      setStage("ready");
      setNotice({
        tone: "success",
        title: "تمت إعادة فهرسة المستندات بنجاح",
        detail: `تم تحديث المقاطع في MongoDB وفهرسة ${storeResult.inserted_items_count ?? 0} متجه في Qdrant.`,
      });
    } catch (requestError) {
      setError(requestError.message);
      setStage("error");
    } finally {
      setDocActionBusy(false);
    }
  }

  function clearEmbeddingsOnly() {
    if (docActionBusy || busy) return;
    setConfirmDialog({
      tone: "warning",
      title: "مسح متجهات Qdrant فقط",
      message: "هل تريد مسح جميع الـ Embeddings من Qdrant؟",
      details: "ستبقى الملفات المرفوعة والمقاطع النصية محفوظة في MongoDB ويمكنك إعادة فهرستها لاحقًا.",
      confirmLabel: "تأكيد مسح المتجهات",
      onConfirm: async () => {
        setDocActionBusy(true);
        setError("");
        setNotice(null);
        try {
          await request("/store/" + PROJECT_ID, { method: "DELETE" });
          await fetchDocuments();
          setReady(false);
          setStage("idle");
          setConfirmDialog(null);
          setNotice({
            tone: "warning",
            title: "تم مسح متجهات البحث من Qdrant",
            detail: "بقيت الملفات والمقاطع في MongoDB كما هي. اضغط «إعادة فهرسة المستندات» عند الحاجة.",
          });
        } catch (requestError) {
          setError(requestError.message);
          setConfirmDialog(null);
        } finally {
          setDocActionBusy(false);
        }
      },
    });
  }

  function clearAllDocuments() {
    if (docActionBusy || busy) return;
    setConfirmDialog({
      tone: "danger",
      title: "حذف جميع المستندات والفهرس نهائيًا",
      message: `هل أنت متأكد من حذف جميع الملفات (${documents.length} ملف) بالكامل؟`,
      details: `سيتم حذف الملفات من التخزين، ومسح ${totalChunks} مقطع من MongoDB، وحذف ${indexedVectors} متجه من Qdrant نهائيًا.`,
      confirmLabel: "نعم، احذف الكل نهائيًا",
      onConfirm: async () => {
        setDocActionBusy(true);
        setError("");
        setNotice(null);
        try {
          const result = await request("/documents/" + PROJECT_ID, { method: "DELETE" });
          await fetchDocuments();
          setReady(false);
          setStage("idle");
          setBenchmarkResults({});
          setConfirmDialog(null);
          setNotice({
            tone: "success",
            title: "تم مسح كل المستندات من قاعدة البيانات والفهرس",
            detail: `تم حذف ${result.deleted_assets ?? 0} ملف و${result.deleted_chunks ?? 0} مقطع من MongoDB وحذف فهرس Qdrant بالكامل.`,
          });
        } catch (requestError) {
          setError(requestError.message);
          setConfirmDialog(null);
        } finally {
          setDocActionBusy(false);
        }
      },
    });
  }

  function deleteSingleDocument(doc) {
    if (docActionBusy || busy) return;
    setConfirmDialog({
      tone: "danger",
      title: "تأكيد حذف المستند",
      message: `هل تريد حذف «${doc.name}» نهائيًا؟`,
      details: `سيتم حذف الملف من التخزين، وإزالة ${doc.chunks_count ?? 0} مقطع من MongoDB، وتحديث متجهات Qdrant للمستندات المتبقية.`,
      confirmLabel: "تأكيد الحذف",
      onConfirm: async () => {
        setDocActionBusy(true);
        setError("");
        setNotice(null);
        try {
          const result = await request("/documents/" + PROJECT_ID + "/" + doc.id, { method: "DELETE" });
          await fetchDocuments();
          setBenchmarkResults({});
          setConfirmDialog(null);
          setNotice({
            tone: "success",
            title: `تم حذف «${doc.name}» من قاعدة البيانات`,
            detail: `تم حذف الملف و${result.deleted_chunks ?? 0} مقطع من MongoDB، والفهرس الحالي يحتوي على ${result.indexed_vectors ?? 0} متجه في Qdrant.`,
          });
        } catch (requestError) {
          setError(requestError.message);
          setConfirmDialog(null);
        } finally {
          setDocActionBusy(false);
        }
      },
    });
  }

  function handleFileChange(event) {
    const selected = event.target.files?.[0] || null;
    if (!selected) return;
    const extensionAllowed = /\.(pdf|txt)$/i.test(selected.name);
    if (!extensionAllowed || !["application/pdf", "text/plain"].includes(selected.type)) {
      setError("نوع الملف غير مدعوم. اختر ملف PDF أو TXT.");
      setFile(null);
      event.target.value = "";
      return;
    }
    if (selected.size === 0 || selected.size > 20 * 1024 * 1024) {
      setError("حجم الملف يجب أن يكون أكبر من صفر وألا يتجاوز 20 ميجابايت.");
      setFile(null);
      event.target.value = "";
      return;
    }
    setFile(selected);
    setError("");
  }

  async function sendQuestion(event) {
    event.preventDefault();
    const query = draft.trim();
    if (!query || !ready || sending || !activeChat) return;
    const targetChatId = activeChat.id;
    const history = activeChat.messages
      .filter((message) => ["user", "assistant"].includes(message.role))
      .slice(-MAX_CHAT_HISTORY_REQUEST_MESSAGES)
      .map(({ role, content }) => ({ role, content }));

    appendMessagesToChat(targetChatId, [{ role: "user", content: query, sources: [] }]);
    setDraft("");
    setError("");
    setSending(true);
    try {
      const response = await request("/answer/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, limit: 3, conversation_history: history, conversation_id: targetChatId, usage_type: "chat" }),
      });
      appendMessagesToChat(targetChatId, [
        { role: "assistant", content: response.answer, sources: response.sources || [], usage: response.usage || null, route: response.route || null },
      ]);
      fetchMonitoring();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSending(false);
    }
  }

  async function runBenchmarkCase(testCase) {
    if (!ready || runningCaseId) return;
    setRunningCaseId(testCase.id);
    setError("");
    try {
      // Isolate each benchmark prompt and never send its reference answer to the model.
      const response = await request("/answer/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: testCase.question, limit: 3, conversation_history: testCase.conversationHistory || [], conversation_id: "evaluation-" + testCase.id, usage_type: "evaluation" }),
      });
      setBenchmarkResults((current) => ({
        ...current,
        [testCase.id]: { ...current[testCase.id], answer: response.answer, sources: response.sources || [], usage: response.usage || null, route: response.route || null, routerRoute: response.router_route || response.route || null, retrievalDiagnostics: response.retrieval_diagnostics || [], grade: null },
      }));
      fetchMonitoring();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setRunningCaseId("");
    }
  }

  function gradeCase(caseId, grade) {
    setBenchmarkResults((current) => ({ ...current, [caseId]: { ...current[caseId], grade } }));
  }

  function resetBenchmark() {
    setConfirmDialog({
      tone: "warning",
      title: "مسح نتائج التقييم",
      message: "هل تريد مسح جميع نتائج التقييم اليدوي المحفوظة على هذا المتصفح؟",
      details: "لن يتأثر أي ملف أو فهرس في قاعدة البيانات؛ سيتم مسح درجات التقييم المحلية فقط.",
      confirmLabel: "مسح النتائج",
      onConfirm: () => {
        setBenchmarkResults({});
        setConfirmDialog(null);
      },
    });
  }

  function startNewChat() {
    setError("");
    if (activeChat && activeChat.messages.length === 0) {
      setTimeout(() => document.querySelector(".composer textarea")?.focus(), 0);
      return;
    }
    const fresh = createConversation();
    setConversations((current) => [fresh, ...current]);
    setActiveChatId(fresh.id);
    setDraft("");
    setTimeout(() => document.querySelector(".composer textarea")?.focus(), 0);
  }

  function selectChat(chatId) {
    setActiveChatId(chatId);
    setError("");
    setTab("chat");
  }

  function deleteChat(chatId) {
    setConversations((current) => {
      const remaining = current.filter((item) => item.id !== chatId);
      if (remaining.length === 0) {
        const fresh = createConversation();
        setActiveChatId(fresh.id);
        return [fresh];
      }
      if (chatId === activeChat?.id) {
        setActiveChatId(remaining[0].id);
      }
      return remaining;
    });
  }

  function chooseSuggestion(value) {
    setDraft(value);
    setTimeout(() => document.querySelector(".composer textarea")?.focus(), 0);
  }

  const activeStep = stage === "upload" ? 1 : stage === "process" ? 2 : stage === "index" ? 3 : 0;
  const completed = ready || stage === "ready";
  const steps = useMemo(() => [
    { number: 1, title: "رفع المستند", detail: "حفظ الملف في مساحة المشروع" },
    { number: 2, title: "استخراج النص", detail: "تنظيف المحتوى وتقسيمه إلى مقاطع" },
    { number: 3, title: "الفهرسة الدلالية", detail: "إنشاء embeddings وتخزينها في Qdrant" },
  ], []);

  const toolbarTitle =
    tab === "chat"
      ? "المحادثة"
      : tab === "admin"
        ? "المعرفة والاستخدام"
        : "تقييم الإجابات";

  return (
    <div className="app-shell" data-tab={tab} dir="rtl">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="تيكمان">
          <img src="/teckman-logo.png" alt="TECKMAN" />
          <span>مساعد المعرفة الذكي</span>
        </a>
        <nav className="main-nav" aria-label="التنقل الرئيسي">
          <button className={tab === "chat" ? "active" : ""} type="button" onClick={() => setTab("chat")}>المحادثة</button>
          <button className={tab === "evaluation" ? "active" : ""} type="button" onClick={() => setTab("evaluation")}>تقييم الإجابات <span>{benchmarkCases.length}</span></button>
          <button className={tab === "admin" ? "active" : ""} type="button" onClick={() => setTab("admin")}>الإدارة والمراقبة <span>{documents.length}</span></button>
        </nav>
        <div className="topbar-meta"><span className="online-dot" /> نسخة التقييم الفني <img className="bot-avatar-mini" src={assistantAvatar} alt="شعار مساعد تيكمان الذكي" /></div>
      </header>

      <main className="page-wrap" id="home">
        <section className="hero">
          <div className="hero-copy">
            <div className="hero-kicker"><span /> منصة المعرفة · TECKMAN</div>
            <h1>اسأل عن تيكمان.<br /><em>والإجابة ترجع لمصدرها.</em></h1>
            <p>مساعد عربي لمعلومات الشركة والمنتجات والخدمات، مبني على المستندات التي ترفعها ويعرض الصفحات التي استند إليها.</p>
          </div>
          <div className="hero-seal"><div>RAG</div><span>استرجاع<br />ثم إجابة</span><i /></div>
          <div className="hero-bottom"><span>شركة تيكمان للمعدات الثقيلة</span><span>البيانات التجريبية · للتحقق قبل الاستخدام التجاري</span></div>
        </section>

        <div className="content-layout">
          <div className="primary-content">
            {error && <div className="global-error" role="alert"><div><strong>تعذر إكمال العملية</strong><span>{error}</span></div><button type="button" onClick={() => setError("")} aria-label="إغلاق التنبيه">×</button></div>}
            <div className="content-toolbar"><div><span className="toolbar-kicker">مركز المعرفة</span><strong>{toolbarTitle}</strong></div><div className="toolbar-tags"><span>FastAPI</span><span>RAG</span><span>Qdrant</span></div></div>
            {tab === "chat" ? (
              <ChatView
                ready={ready}
                busy={busy}
                conversations={conversations}
                activeChat={activeChat}
                sending={sending}
                draft={draft}
                setDraft={setDraft}
                onSend={sendQuestion}
                onNewChat={startNewChat}
                onSelectChat={selectChat}
                onDeleteChat={deleteChat}
                conversationRef={conversationRef}
                onSuggestion={chooseSuggestion}
              />
            ) : tab === "admin" ? (
              <DocumentsView
                file={file}
                fileInput={fileInput}
                conversations={conversations}
                documents={documents}
                totalChunks={totalChunks}
                indexedVectors={indexedVectors}
                ready={ready}
                busy={busy}
                docActionBusy={docActionBusy}
                activeStep={activeStep}
                completed={completed}
                steps={steps}
                usageData={usageData}
                usageIsLive={Boolean(monitoring)}
                monitoringError={monitoringError}
                notice={notice}
                onDismissNotice={() => setNotice(null)}
                onFileChange={handleFileChange}
                onUploadSubmit={prepareDocument}
                onReindex={reindexDocuments}
                onClearEmbeddings={clearEmbeddingsOnly}
                onClearAllDocuments={clearAllDocuments}
                onDeleteDocument={deleteSingleDocument}
                onRefresh={fetchDocuments}
                onRefreshUsage={fetchMonitoring}
              />
            ) : (
              <EvaluationView
                ready={ready}
                results={benchmarkResults}
                selectedId={selectedCaseId}
                setSelectedId={setSelectedCaseId}
                onRun={runBenchmarkCase}
                onGrade={gradeCase}
                runningId={runningCaseId}
                onReset={resetBenchmark}
              />
            )}
          </div>
        </div>
      </main>

      <footer className="app-footer"><div><img src="/teckman-logo.png" alt="" /><span>مساعد معرفة تجريبي مبني على الاسترجاع المعزز بالتوليد</span></div><span>المحتوى والأسعار والتوافر تخضع للتحقق من مصادر الشركة</span></footer>
      <ConfirmDialog
        dialog={confirmDialog}
        busy={docActionBusy}
        onCancel={() => setConfirmDialog(null)}
      />
    </div>
  );
}
