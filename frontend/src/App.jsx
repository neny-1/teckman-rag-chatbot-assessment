import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import benchmarkCases from "./data/benchmarkCases.json";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api";
const PROJECT_ID = "teckman-interview-demo";
const RESULTS_KEY = "teckman-rag-benchmark-v1";
const CONVERSATIONS_KEY = "teckman-rag-conversations-v1";
const ACTIVE_CONVERSATION_KEY = "teckman-rag-active-conversation-v1";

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
      : payload.detail || payload.signal || payload.Signal;
    throw new Error(detail || "فشل الطلب (" + response.status + ")");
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

function formatSize(bytes = 0) {
  if (!bytes) return "0 KB";
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  return Math.max(1, Math.round(bytes / 1024)) + " KB";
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
  chatEnd,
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
              <div className="assistant-icon"><span>ت</span><i /></div>
              <div>
                <h2>مساعد تيكمان الذكي</h2>
                <p>إجابات موثقة من مستنداتك · أسئلتك يمينًا والردود يسارًا</p>
              </div>
            </div>
            <div className="chat-actions">
              <StatusBadge ready={ready} busy={busy} />
              <button className="new-chat-inline" type="button" onClick={onNewChat} title="بدء محادثة جديدة مع حفظ السابقة">
                <span>+</span> محادثة جديدة
              </button>
            </div>
          </div>

          <div className="conversation" aria-live="polite">
            {messages.length === 0 ? (
              <div className="empty-state">
                <div className="empty-symbol">✳</div>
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
                {message.role === "assistant" && <div className="message-mark">ت</div>}
                <div className="message-body">
                  <div className="message-label">{message.role === "user" ? "أنت" : "مساعد تيكمان الذكي"}<span>•</span>{message.role === "user" ? "سؤال" : "إجابة موثقة"}</div>
                  {message.role === "assistant" ? (
                    <AssistantAnswerBlock content={message.content} sources={message.sources} />
                  ) : (
                    <div className="message-bubble">{message.content}</div>
                  )}
                </div>
              </article>
            ))}
            {sending && <div className="message assistant-message"><div className="message-mark">ت</div><div className="message-body"><div className="message-label">مساعد تيكمان الذكي<span>•</span>يبحث في المصادر</div><div className="message-bubble typing"><i /><i /><i /></div></div></div>}
            <div ref={chatEnd} />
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
  documents,
  totalChunks,
  indexedVectors,
  ready,
  busy,
  docActionBusy,
  notice,
  onDismissNotice,
  onReindex,
  onClearEmbeddings,
  onClearAllDocuments,
  onDeleteDocument,
  onRefresh,
}) {
  return (
    <section className="documents-view" aria-label="إدارة المستندات والفهرس">
      <NoticeBanner notice={notice} onDismiss={onDismissNotice} />
      <div className="evaluation-intro">
        <div>
          <span className="eyebrow">إدارة قاعدة المعرفة</span>
          <h2>المستندات المفهرسة والـ Embeddings</h2>
          <p>تظهر هنا الملفات المحفوظة مسبقًا في MongoDB و Qdrant دون الحاجة لإعادة رفعها في كل مرة.</p>
        </div>
        <button className="text-button" type="button" onClick={onRefresh} disabled={busy || docActionBusy}>
          تحديث الحالة
        </button>
      </div>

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
            <p>استخدم نموذج الرفع في القائمة الجانبية لإضافة ملف PDF أو TXT.</p>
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
    </section>
  );
}

function EvaluationView({ ready, results, selectedId, setSelectedId, onRun, onGrade, runningId, onReset }) {
  const selected = benchmarkCases.find((item) => item.id === selectedId) || benchmarkCases[0];
  const result = results[selected.id];
  const completed = benchmarkCases.filter((item) => results[item.id]?.grade);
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
              <div className="review-label">إجابة المساعد</div>
              <div className="review-answer">
                <FormattedMessage content={result.answer} />
              </div>
              <SourceList sources={result.sources} />
              <details className="reference-answer">
                <summary>إظهار الإجابة المرجعية ومعيار المقارنة</summary>
                <p>{selected.referenceAnswer}</p>
                <span>دليل المقارنة: {selected.evidence}</span>
                <a href={selected.source} target="_blank" rel="noreferrer">فتح مصدر الشركة ↗</a>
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
  const [tab, setTab] = useState("chat");
  const [draft, setDraft] = useState("");
  const [conversations, setConversations] = useState(initialConversations);
  const [activeChatId, setActiveChatId] = useState(() => readActiveConversationId(initialConversations));
  const [sending, setSending] = useState(false);
  const [benchmarkResults, setBenchmarkResults] = useState(readSavedResults);
  const [selectedCaseId, setSelectedCaseId] = useState(benchmarkCases[0].id);
  const [runningCaseId, setRunningCaseId] = useState("");
  const fileInput = useRef(null);
  const chatEnd = useRef(null);

  const activeChat = useMemo(
    () => conversations.find((item) => item.id === activeChatId) || conversations[0],
    [conversations, activeChatId],
  );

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

  useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments]);

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [activeChat?.messages?.length, sending]);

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
    setReady(false);

    try {
      setStage("upload");
      const form = new FormData();
      form.append("file", file);
      await request("/upload/" + PROJECT_ID, { method: "POST", body: form });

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
      .slice(-12)
      .map(({ role, content }) => ({ role, content }));

    appendMessagesToChat(targetChatId, [{ role: "user", content: query, sources: [] }]);
    setDraft("");
    setError("");
    setSending(true);
    try {
      const response = await request("/answer/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, limit: 5, conversation_history: history }),
      });
      appendMessagesToChat(targetChatId, [
        { role: "assistant", content: response.answer, sources: response.sources || [] },
      ]);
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
        body: JSON.stringify({ query: testCase.question, limit: 5, conversation_history: [] }),
      });
      setBenchmarkResults((current) => ({
        ...current,
        [testCase.id]: { ...current[testCase.id], answer: response.answer, sources: response.sources || [], grade: null },
      }));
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
      ? "محادثة المستندات"
      : tab === "documents"
        ? "إدارة المستندات والفهرس"
        : "تقييم جودة الإجابات";

  return (
    <div className="app-shell" dir="rtl">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="تيكمان">
          <img src="/teckman-logo.png" alt="TECKMAN" />
          <span>مساعد المعرفة الذكي</span>
        </a>
        <nav className="main-nav" aria-label="التنقل الرئيسي">
          <button className={tab === "chat" ? "active" : ""} type="button" onClick={() => setTab("chat")}>المحادثة</button>
          <button className={tab === "documents" ? "active" : ""} type="button" onClick={() => setTab("documents")}>المستندات <span>{documents.length}</span></button>
          <button className={tab === "evaluation" ? "active" : ""} type="button" onClick={() => setTab("evaluation")}>تقييم الإجابات <span>{benchmarkCases.length}</span></button>
        </nav>
        <div className="topbar-meta"><span className="online-dot" /> نسخة التقييم الفني <b>AI</b></div>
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
          <aside className="sidebar">
            <section className="work-card knowledge-card">
              <div className="section-heading"><div><span className="section-kicker">مصادر المعرفة</span><h2>قاعدة الشركة</h2></div><span className="heading-icon">▤</span></div>
              <p className="side-description">ارفع ملف PDF أو TXT لإضافته إلى قاعدة المعرفة، أو أدر الملفات المفهرسة من تبويب المستندات.</p>
              <form onSubmit={prepareDocument}>
                <label className={["dropzone", file && "has-file"].filter(Boolean).join(" ")} htmlFor="knowledge-file">
                  <input ref={fileInput} id="knowledge-file" type="file" accept=".pdf,.txt,application/pdf,text/plain" onChange={handleFileChange} />
                  <span className="upload-symbol">↑</span>
                  {file ? <><strong className="file-title">{file.name}</strong><small>{(file.size / 1024 / 1024).toFixed(2)} MB · جاهز للمعالجة</small></> : <><strong>اختر ملف المعرفة</strong><small>PDF أو TXT · الحد الأقصى 20 MB</small></>}
                </label>
                <button className="primary-button process-button" type="submit" disabled={!file || busy}>
                  {busy ? <><span className="spinner" /> جارٍ تجهيز المحتوى...</> : documents.length > 0 ? "إضافة ومعالجة الملف" : "رفع ومعالجة الملف"}
                  {!busy && <span>←</span>}
                </button>
              </form>
              <div className="workflow-heading"><span>مراحل إعداد المستند</span><small>3 خطوات</small></div>
              <div className="workflow-list">
                {steps.map((step) => <WorkflowStep key={step.number} {...step} active={activeStep === step.number} complete={completed || activeStep > step.number} />)}
              </div>
              <div className={["knowledge-status", ready && "ready", busy && "busy"].filter(Boolean).join(" ")}>
                <i />
                <div>
                  <strong>{ready ? "قاعدة المعرفة جاهزة" : busy ? "نعالج المستند الآن" : "لا يوجد مستند مفهرس"}</strong>
                  <span>
                    {ready
                      ? `${documents.length} مستند · ${totalChunks} مقطع · ${indexedVectors} متجه`
                      : busy
                        ? "استخراج النص ثم الفهرسة"
                        : "ارفع PDF أو TXT لبدء الاستخدام"}
                  </span>
                </div>
              </div>
              <button className="manage-docs-link" type="button" onClick={() => setTab("documents")}>
                عرض المستندات ومسح الفهرس ←
              </button>
              {error && <div className="error-box" role="alert"><strong>تعذر إكمال العملية</strong><span>{error}</span></div>}
              {file && <button className="change-file" type="button" onClick={() => { if (fileInput.current) fileInput.current.value = ""; fileInput.current?.click(); }} disabled={busy}>اختيار ملف آخر</button>}
            </section>

            <section className="policy-card">
              <div className="policy-icon">!</div>
              <div><strong>لا نخمن الأسعار أو المخزون</strong><p>لو المعلومة غير موجودة في المستند، المساعد يوضح ذلك ويوجه لطلب تأكيد رسمي.</p></div>
            </section>

            <div className="sidebar-foot"><span>هوية تيكمان</span><b>كحلي · برتقالي</b><small>نسخة محلية للتقييم الفني</small></div>
          </aside>

          <div className="primary-content">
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
                chatEnd={chatEnd}
                onSuggestion={chooseSuggestion}
              />
            ) : tab === "documents" ? (
              <DocumentsView
                documents={documents}
                totalChunks={totalChunks}
                indexedVectors={indexedVectors}
                ready={ready}
                busy={busy}
                docActionBusy={docActionBusy}
                notice={notice}
                onDismissNotice={() => setNotice(null)}
                onReindex={reindexDocuments}
                onClearEmbeddings={clearEmbeddingsOnly}
                onClearAllDocuments={clearAllDocuments}
                onDeleteDocument={deleteSingleDocument}
                onRefresh={fetchDocuments}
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
