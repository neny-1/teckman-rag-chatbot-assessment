import { useEffect, useMemo, useRef, useState } from "react";
import benchmarkCases from "./data/benchmarkCases.json";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api";
const PROJECT_ID = "teckman-interview-demo";
const RESULTS_KEY = "teckman-rag-benchmark-v1";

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

function readSavedResults() {
  try {
    return JSON.parse(localStorage.getItem(RESULTS_KEY) || "{}");
  } catch {
    return {};
  }
}

function SourceList({ sources = [] }) {
  if (!sources.length) return null;
  return (
    <div className="source-list" aria-label="مصادر الإجابة">
      <span className="source-heading">المصادر المستخدمة</span>
      {sources.map((source, index) => (
        <span className="source-chip" key={source.source + "-" + source.page + "-" + index}>
          <b>{source.label || "م" + (index + 1)}</b>
          <span>{source.source || "مستند مرجعي"}</span>
          {source.page ? <span className="source-page">صفحة {source.page}</span> : null}
        </span>
      ))}
    </div>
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

function ChatView({ ready, messages, sending, draft, setDraft, onSend, onClear, chatEnd, onSuggestion }) {
  const suggestions = ["إيه خدمات ما بعد البيع؟", "إيه أنواع معدات JCB؟", "هل سعر JCB 3CX منشور؟"];
  return (
    <section className="work-card chat-card" aria-label="محادثة المساعد">
      <div className="card-topline">
        <div className="assistant-identity">
          <div className="assistant-icon"><span>ت</span><i /></div>
          <div>
            <h2>مساعد تيكمان الذكي</h2>
            <p>إجابات من مستنداتك مع إظهار المصدر</p>
          </div>
        </div>
        <div className="chat-actions"><StatusBadge ready={ready} /><button className="icon-button" type="button" onClick={onClear} title="محادثة جديدة" aria-label="محادثة جديدة">↺</button></div>
      </div>

      <div className="conversation" aria-live="polite">
        {messages.length === 0 ? (
          <div className="empty-state">
            <div className="empty-symbol">✳</div>
            <h3>{ready ? "ابدأ بسؤال عن تيكمان" : "ارفع ملف المعرفة للبدء"}</h3>
            <p>{ready ? "سيبحث المساعد في المستندات المفهرسة ويعرض الأدلة المستخدمة." : "بعد رفع ملف PDF أو TXT ومعالجته، يمكنك طرح الأسئلة ومراجعة الاستشهادات."}</p>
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
              <div className="message-label">{message.role === "user" ? "أنت" : "مساعد تيكمان"}<span>•</span>{message.role === "user" ? "سؤال" : "إجابة موثقة"}</div>
              <div className="message-bubble">{message.content}</div>
              {message.role === "assistant" && <SourceList sources={message.sources} />}
            </div>
          </article>
        ))}
        {sending && <div className="message assistant-message"><div className="message-mark">ت</div><div className="message-body"><div className="message-label">مساعد تيكمان<span>•</span>يبحث في المصادر</div><div className="message-bubble typing"><i /><i /><i /></div></div></div>}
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
        <div className="composer-footer"><span>المساعد يجيب من المحتوى المفهرس فقط.</span><span>Enter للإرسال <kbd>↵</kbd></span></div>
      </form>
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
              <div className="review-answer">{result.answer}</div>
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
  const [file, setFile] = useState(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState("idle");
  const [error, setError] = useState("");
  const [tab, setTab] = useState("chat");
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState([]);
  const [sending, setSending] = useState(false);
  const [benchmarkResults, setBenchmarkResults] = useState(readSavedResults);
  const [selectedCaseId, setSelectedCaseId] = useState(benchmarkCases[0].id);
  const [runningCaseId, setRunningCaseId] = useState("");
  const fileInput = useRef(null);
  const chatEnd = useRef(null);

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, sending]);

  useEffect(() => {
    try {
      localStorage.setItem(RESULTS_KEY, JSON.stringify(benchmarkResults));
    } catch {
      // Keep the current session usable if browser storage is unavailable.
    }
  }, [benchmarkResults]);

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
        body: JSON.stringify({ chunk_size: 1000, overlap_size: 150, do_reset: true }),
      });

      setStage("index");
      await request("/store/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ do_reset: 1 }),
      });

      setReady(true);
      setStage("ready");
      setBenchmarkResults({});
      setMessages([{ role: "assistant", content: "تم تجهيز «" + file.name + "». اسأل عن الشركة أو المنتجات، وسأعرض المصدر والصفحة عند توفرهما.", sources: [] }]);
    } catch (requestError) {
      setError(requestError.message);
      setStage("error");
    } finally {
      setBusy(false);
    }
  }

  function handleFileChange(event) {
    const selected = event.target.files?.[0] || null;
    if (!selected) return;
    const extensionAllowed = /\.(pdf|txt)$/i.test(selected.name);
    if (!extensionAllowed || !["application/pdf", "text/plain"].includes(selected.type)) {
      setError("نوع الملف غير مدعوم. اختر ملف PDF أو TXT.");
      setFile(null);
      setReady(false);
      setStage("idle");
      event.target.value = "";
      return;
    }
    if (selected.size === 0 || selected.size > 20 * 1024 * 1024) {
      setError("حجم الملف يجب أن يكون أكبر من صفر وألا يتجاوز 20 ميجابايت.");
      setFile(null);
      setReady(false);
      setStage("idle");
      event.target.value = "";
      return;
    }
    setFile(selected);
    setReady(false);
    setStage("idle");
    setError("");
  }

  async function sendQuestion(event) {
    event.preventDefault();
    const query = draft.trim();
    if (!query || !ready || sending) return;
    const history = messages.filter((message) => ["user", "assistant"].includes(message.role)).slice(-12).map(({ role, content }) => ({ role, content }));
    setMessages((current) => [...current, { role: "user", content: query, sources: [] }]);
    setDraft("");
    setError("");
    setSending(true);
    try {
      const response = await request("/answer/" + PROJECT_ID, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, limit: 5, conversation_history: history }),
      });
      setMessages((current) => [...current, { role: "assistant", content: response.answer, sources: response.sources || [] }]);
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
    if (!window.confirm("تمسح كل نتائج التقييم المحفوظة على هذا المتصفح؟")) return;
    setBenchmarkResults({});
  }

  function clearChat() {
    setMessages([]);
    setError("");
  }

  function chooseSuggestion(value) {
    setDraft(value);
    setTimeout(() => document.querySelector(".composer textarea")?.focus(), 0);
  }

  const activeStep = stage === "upload" ? 1 : stage === "process" ? 2 : stage === "index" ? 3 : 0;
  const completed = stage === "ready";
  const steps = useMemo(() => [
    { number: 1, title: "رفع المستند", detail: "حفظ الملف في مساحة المشروع" },
    { number: 2, title: "استخراج النص", detail: "تنظيف المحتوى وتقسيمه إلى مقاطع" },
    { number: 3, title: "الفهرسة الدلالية", detail: "إنشاء embeddings وتخزينها في Qdrant" },
  ], []);

  return (
    <div className="app-shell" dir="rtl">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="تيكمان">
          <img src="/teckman-logo.png" alt="TECKMAN" />
          <span>مساعد المعرفة الذكي</span>
        </a>
        <nav className="main-nav" aria-label="التنقل الرئيسي">
          <button className={tab === "chat" ? "active" : ""} type="button" onClick={() => setTab("chat")}>المحادثة</button>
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
              <p className="side-description">ارفع ملفًا موثقًا عن الشركة ليستخدمه المساعد في المحادثة واختبارات الجودة.</p>
              <form onSubmit={prepareDocument}>
                <label className={["dropzone", file && "has-file"].filter(Boolean).join(" ")} htmlFor="knowledge-file">
                  <input ref={fileInput} id="knowledge-file" type="file" accept=".pdf,.txt,application/pdf,text/plain" onChange={handleFileChange} />
                  <span className="upload-symbol">↑</span>
                  {file ? <><strong className="file-title">{file.name}</strong><small>{(file.size / 1024 / 1024).toFixed(2)} MB · جاهز للمعالجة</small></> : <><strong>اختر ملف المعرفة</strong><small>PDF أو TXT · الحد الأقصى 20 MB</small></>}
                </label>
                <button className="primary-button process-button" type="submit" disabled={!file || busy}>
                  {busy ? <><span className="spinner" /> جارٍ تجهيز المحتوى...</> : completed ? "استبدال ملف المعرفة" : "رفع ومعالجة الملف"}
                  {!busy && <span>←</span>}
                </button>
              </form>
              <div className="workflow-heading"><span>مراحل إعداد المستند</span><small>3 خطوات</small></div>
              <div className="workflow-list">
                {steps.map((step) => <WorkflowStep key={step.number} {...step} active={activeStep === step.number} complete={completed || activeStep > step.number} />)}
              </div>
              <div className={["knowledge-status", ready && "ready", busy && "busy"].filter(Boolean).join(" ")}><i /><div><strong>{ready ? "قاعدة المعرفة جاهزة" : busy ? "نعالج المستند الآن" : "لا يوجد مستند مفهرس"}</strong><span>{ready ? "المحادثة والاختبار متاحان" : busy ? "استخراج النص ثم الفهرسة" : "ارفع PDF أو TXT لبدء الاستخدام"}</span></div></div>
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
            <div className="content-toolbar"><div><span className="toolbar-kicker">مركز المعرفة</span><strong>{tab === "chat" ? "محادثة المستندات" : "تقييم جودة الإجابات"}</strong></div><div className="toolbar-tags"><span>FastAPI</span><span>RAG</span><span>Qdrant</span></div></div>
            {tab === "chat" ? (
              <ChatView ready={ready} messages={messages} sending={sending} draft={draft} setDraft={setDraft} onSend={sendQuestion} onClear={clearChat} chatEnd={chatEnd} onSuggestion={chooseSuggestion} />
            ) : (
              <EvaluationView ready={ready} results={benchmarkResults} selectedId={selectedCaseId} setSelectedId={setSelectedCaseId} onRun={runBenchmarkCase} onGrade={gradeCase} runningId={runningCaseId} onReset={resetBenchmark} />
            )}
          </div>
        </div>
      </main>

      <footer className="app-footer"><div><img src="/teckman-logo.png" alt="" /><span>مساعد معرفة تجريبي مبني على الاسترجاع المعزز بالتوليد</span></div><span>المحتوى والأسعار والتوافر تخضع للتحقق من مصادر الشركة</span></footer>
    </div>
  );
}
