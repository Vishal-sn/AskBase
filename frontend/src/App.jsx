import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  AlertCircle,
  ArrowUp,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  Database,
  FileText,
  Lightbulb,
  Menu,
  PanelLeftClose,
  Plus,
  RefreshCw,
  SquarePen,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";

const API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
const apiUrl = (path) => `${API_BASE}${path}`;

const STARTER_CARDS = [
  {
    prompt: "What is this document about?",
    icon: BookOpen,
  },
  {
    prompt: "Summarize the key policies and takeaways.",
    icon: Lightbulb,
  },
  {
    prompt: "What important dates, numbers, or deadlines are mentioned?",
    icon: FileText,
  },
];

function GeminiSparkle({ size = 22, className = "" }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="askbase-sparkle" x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#4285f4" />
          <stop offset="50%" stopColor="#9b72cb" />
          <stop offset="100%" stopColor="#d96570" />
        </linearGradient>
      </defs>
      <path
        d="M12 2C12.7 7.1 16.9 11.3 22 12C16.9 12.7 12.7 16.9 12 22C11.3 16.9 7.1 12.7 2 12C7.1 11.3 11.3 7.1 12 2Z"
        fill="url(#askbase-sparkle)"
      />
    </svg>
  );
}

export default function App() {
  const fileInputRef = useRef(null);
  const textareaRef = useRef(null);
  const chatEndRef = useRef(null);

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [queuedFiles, setQueuedFiles] = useState([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState("");
  const [uploadBanner, setUploadBanner] = useState(null);

  const [documents, setDocuments] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const [deletingName, setDeletingName] = useState(null);

  const [topK, setTopK] = useState(5);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [messages, setMessages] = useState([]);
  const [copiedIndex, setCopiedIndex] = useState(null);
  const [expandedSource, setExpandedSource] = useState({});
  const [backendOnline, setBackendOnline] = useState(null);

  const fetchDocuments = useCallback(async () => {
    setLoadingDocs(true);
    try {
      const res = await fetch(apiUrl("/api/documents"));
      if (!res.ok) throw new Error("Could not fetch documents");
      const data = await res.json();
      setDocuments(data.documents || []);
    } catch {
      // Keep existing list if backend is temporarily unreachable
    } finally {
      setLoadingDocs(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetch(apiUrl("/api/health"))
      .then((res) => res.ok)
      .then((ok) => {
        if (!active) return;
        setBackendOnline(ok);
        if (ok) fetchDocuments();
      })
      .catch(() => {
        if (active) setBackendOnline(false);
      });
    return () => {
      active = false;
    };
  }, [fetchDocuments]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, asking]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 150)}px`;
  }, [question]);

  function handleSelectFiles(fileList) {
    if (!fileList?.length) return;
    const incoming = Array.from(fileList);
    const valid = incoming.filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    const invalidCount = incoming.length - valid.length;

    if (invalidCount > 0) {
      setUploadBanner({ type: "error", text: "Only .pdf files are supported." });
    } else {
      setUploadBanner(null);
    }

    if (valid.length > 0) {
      setQueuedFiles((prev) => {
        const existingNames = new Set(prev.map((f) => `${f.name}-${f.size}`));
        const unique = valid.filter((f) => !existingNames.has(`${f.name}-${f.size}`));
        return [...prev, ...unique];
      });
    }
  }

  function removeQueuedFile(idx) {
    setQueuedFiles((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleUploadAll() {
    if (queuedFiles.length === 0 || uploading) return;
    setUploading(true);
    setUploadBanner(null);

    const results = [];
    try {
      for (let i = 0; i < queuedFiles.length; i += 1) {
        const file = queuedFiles[i];
        setUploadStatus(`Uploading ${i + 1}/${queuedFiles.length}...`);

        const formData = new FormData();
        formData.append("file", file);

        const res = await fetch(apiUrl("/api/upload"), {
          method: "POST",
          body: formData,
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || `Failed to upload ${file.name}`);
        }
        results.push(data);
      }

      const totalChunks = results.reduce((sum, item) => sum + (item.chunks || 0), 0);
      setUploadBanner({
        type: "success",
        text: `Indexed ${results.length} PDF${results.length > 1 ? "s" : ""} (${totalChunks} chunks) into Supabase.`,
      });
      setQueuedFiles([]);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await fetchDocuments();
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      setUploading(false);
      setUploadStatus("");
    }
  }

  async function handleDeleteDocument(documentName) {
    setDeletingName(documentName);
    try {
      const encoded = encodeURIComponent(documentName);
      const res = await fetch(apiUrl(`/api/documents/${encoded}`), { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Delete failed.");
      setDocuments((prev) => prev.filter((d) => d.document_name !== documentName));
      setConfirmDelete(null);
      setUploadBanner({
        type: "success",
        text: `Removed "${documentName}" (${data.deleted_chunks} chunks).`,
      });
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      setDeletingName(null);
    }
  }

  async function submitQuestion(text) {
    const cleaned = text.trim();
    if (!cleaned || asking) return;

    setMessages((prev) => [...prev, { role: "user", content: cleaned }]);
    setQuestion("");
    setAsking(true);

    try {
      const res = await fetch(apiUrl("/api/ask"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: cleaned, top_k: topK }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Failed to get answer.");
      }

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: data.answer,
          sources: data.sources || [],
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `**Error:** ${err.message}`,
          sources: [],
        },
      ]);
    } finally {
      setAsking(false);
    }
  }

  function handleKeyDown(e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitQuestion(question);
    }
  }

  async function copyAnswer(text, idx) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIndex(idx);
      setTimeout(() => setCopiedIndex((cur) => (cur === idx ? null : cur)), 1800);
    } catch {
      // Clipboard may be unavailable in non-HTTPS contexts
    }
  }

  const totalChunks = documents.reduce((sum, doc) => sum + (doc.chunks || 0), 0);

  return (
    <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "" : "collapsed"}`}>
        <div className="sidebar-top">
          <button
            type="button"
            className="icon-btn"
            onClick={() => setSidebarOpen(false)}
            title="Collapse sidebar"
            aria-label="Collapse sidebar"
          >
            <PanelLeftClose size={18} />
          </button>
          <span className="model-badge">Gemini 3.5 Flash</span>
        </div>

        <button
          type="button"
          className="new-chat-btn"
          disabled={messages.length === 0}
          onClick={() => {
            setMessages([]);
            setExpandedSource({});
          }}
        >
          <SquarePen size={16} />
          New chat
        </button>

        <section className="side-section">
          <div className="side-section-head">
            <span className="side-label">Upload PDFs</span>
          </div>

          <label
            className={`dropzone ${dragging ? "dragging" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              handleSelectFiles(e.dataTransfer.files);
            }}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,application/pdf"
              multiple
              onChange={(e) => handleSelectFiles(e.target.files)}
            />
            <UploadCloud size={20} className="dropzone-icon" />
            <div className="dropzone-title">Drop PDFs or click</div>
            <div className="dropzone-sub">Indexed directly into Supabase</div>
          </label>

          {queuedFiles.length > 0 && (
            <div className="queue-list">
              {queuedFiles.map((file, idx) => (
                <div key={`${file.name}-${idx}`} className="queue-item">
                  <div className="queue-info">
                    <FileText size={13} />
                    <span className="queue-name" title={file.name}>
                      {file.name}
                    </span>
                  </div>
                  <div className="queue-info">
                    <span className="queue-size">{(file.size / 1024).toFixed(0)} KB</span>
                    <button
                      type="button"
                      className="icon-btn"
                      style={{ width: 24, height: 24 }}
                      onClick={() => removeQueuedFile(idx)}
                      disabled={uploading}
                      aria-label={`Remove ${file.name}`}
                    >
                      <X size={13} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          <button
            type="button"
            className="pill-primary"
            disabled={queuedFiles.length === 0 || uploading}
            onClick={handleUploadAll}
          >
            {uploading ? (
              <>
                <RefreshCw size={14} className="spin" />
                {uploadStatus || "Uploading..."}
              </>
            ) : (
              <>
                <UploadCloud size={14} />
                Upload to Supabase
              </>
            )}
          </button>

          {uploadBanner && (
            <div className={`banner ${uploadBanner.type}`}>
              {uploadBanner.type === "success" ? (
                <CheckCircle2 size={14} />
              ) : (
                <AlertCircle size={14} />
              )}
              <span>{uploadBanner.text}</span>
            </div>
          )}
        </section>

        <section className="side-section">
          <div className="side-section-head">
            <span className="side-label">Knowledge Base ({documents.length})</span>
            <button
              type="button"
              className="icon-btn"
              style={{ width: 28, height: 28 }}
              onClick={fetchDocuments}
              disabled={loadingDocs}
              title="Refresh from Supabase"
            >
              <RefreshCw size={13} className={loadingDocs ? "spin" : ""} />
            </button>
          </div>

          {documents.length === 0 ? (
            <div className="empty-docs">
              {loadingDocs ? "Loading documents..." : "No PDFs indexed yet."}
            </div>
          ) : (
            <ul className="doc-list">
              {documents.map((doc) => (
                <li key={doc.document_name} className="doc-item">
                  <div className="doc-main">
                    <FileText size={14} />
                    <div className="doc-text">
                      <div className="doc-name" title={doc.document_name}>
                        {doc.document_name}
                      </div>
                      <div className="doc-meta">
                        {doc.pages}p • {doc.chunks} chunks
                      </div>
                    </div>
                  </div>

                  {confirmDelete === doc.document_name ? (
                    <div className="confirm-group">
                      <button
                        type="button"
                        className="mini-btn danger"
                        disabled={deletingName === doc.document_name}
                        onClick={() => handleDeleteDocument(doc.document_name)}
                      >
                        {deletingName === doc.document_name ? "..." : "Delete"}
                      </button>
                      <button
                        type="button"
                        className="mini-btn"
                        onClick={() => setConfirmDelete(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="icon-btn danger"
                      style={{ width: 28, height: 28 }}
                      title={`Delete ${doc.document_name}`}
                      onClick={() => setConfirmDelete(doc.document_name)}
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="sidebar-footer">
          <div className="slider-row">
            <span>Top matching chunks</span>
            <span className="slider-badge">{topK}</span>
          </div>
          <input
            type="range"
            min={1}
            max={10}
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value))}
          />
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="topbar-left">
            {!sidebarOpen && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => setSidebarOpen(true)}
                title="Open sidebar"
                aria-label="Open sidebar"
              >
                <Menu size={19} />
              </button>
            )}
            <div className="brand-wordmark">
              <GeminiSparkle size={20} />
              <span>AskBase</span>
            </div>
          </div>

          <div className="topbar-right">
            <span className="kb-pill">
              <Database size={13} />
              {documents.length} docs • {totalChunks} chunks
            </span>
            <div className="status-pill">
              <span
                className={`dot ${
                  backendOnline === true ? "online" : backendOnline === false ? "offline" : ""
                }`}
              />
              <span>
                {backendOnline === true
                  ? "Connected"
                  : backendOnline === false
                  ? "Offline"
                  : "Connecting..."}
              </span>
            </div>
          </div>
        </header>

        <div className="chat-scroll">
          {messages.length === 0 ? (
            <div className="welcome-wrap">
              <div className="welcome-hero">
                <h2>Hello, welcome to AskBase</h2>
                <p>What would you like to find in your documents today?</p>
              </div>

              <div className="suggestions-grid">
                {STARTER_CARDS.map((card) => {
                  const Icon = card.icon;
                  return (
                    <button
                      key={card.prompt}
                      type="button"
                      className="suggestion-card"
                      onClick={() => submitQuestion(card.prompt)}
                    >
                      <span>{card.prompt}</span>
                      <span className="suggestion-icon">
                        <Icon size={16} />
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            messages.map((msg, idx) => {
              const selectedSourceIdx = expandedSource[idx];
              if (msg.role === "user") {
                return (
                  <div key={idx} className="msg-row user">
                    <div className="user-bubble">{msg.content}</div>
                  </div>
                );
              }

              return (
                <div key={idx} className="msg-row">
                  <div className="assistant-block">
                    <div className="gemini-avatar">
                      <GeminiSparkle size={22} />
                    </div>
                    <div className="assistant-content">
                      <div className="markdown-body">
                        <ReactMarkdown>{msg.content}</ReactMarkdown>
                      </div>

                      <div className="assistant-actions">
                        <button
                          type="button"
                          className="action-chip"
                          onClick={() => copyAnswer(msg.content, idx)}
                        >
                          {copiedIndex === idx ? <Check size={13} /> : <Copy size={13} />}
                          {copiedIndex === idx ? "Copied" : "Copy"}
                        </button>

                        {msg.sources?.map((src, sIdx) => {
                          const isActive = selectedSourceIdx === sIdx;
                          return (
                            <button
                              key={sIdx}
                              type="button"
                              className={`source-pill ${isActive ? "active" : ""}`}
                              onClick={() =>
                                setExpandedSource((prev) => ({
                                  ...prev,
                                  [idx]: isActive ? undefined : sIdx,
                                }))
                              }
                            >
                              <FileText size={11} />
                              <span>
                                [{sIdx + 1}] {src.document_name || "unknown"} • p.{" "}
                                {src.page_number ?? "?"}
                              </span>
                            </button>
                          );
                        })}
                      </div>

                      {msg.sources?.length > 0 && (
                        <details
                          className="sources-details"
                          open={selectedSourceIdx !== undefined}
                        >
                          <summary>Show retrieved excerpts ({msg.sources.length})</summary>
                          <div className="sources-list">
                            {msg.sources.map((src, sIdx) => (
                              <div
                                key={sIdx}
                                className={`source-card ${
                                  selectedSourceIdx === sIdx ? "highlighted" : ""
                                }`}
                              >
                                <div className="source-head">
                                  <span>
                                    [{sIdx + 1}] {src.document_name || "unknown"} — Page{" "}
                                    {src.page_number ?? "?"}
                                  </span>
                                  {typeof src.similarity === "number" && (
                                    <span className="sim-tag">
                                      {(src.similarity * 100).toFixed(1)}% match
                                    </span>
                                  )}
                                </div>
                                {src.content && (
                                  <div className="source-snippet">{src.content}</div>
                                )}
                              </div>
                            ))}
                          </div>
                        </details>
                      )}
                    </div>
                  </div>
                </div>
              );
            })
          )}

          {asking && (
            <div className="msg-row">
              <div className="assistant-block">
                <div className="gemini-avatar">
                  <GeminiSparkle size={22} className="sparkle-spin" />
                </div>
                <div className="thinking-text">Searching Supabase & generating answer...</div>
              </div>
            </div>
          )}
          <div ref={chatEndRef} />
        </div>

        <div className="composer-area">
          <div className="composer-inner">
            {queuedFiles.length > 0 && (
              <div className="composer-queue">
                {queuedFiles.map((file, idx) => (
                  <span key={`${file.name}-${idx}`} className="composer-file-chip">
                    <FileText size={12} />
                    <span>{file.name}</span>
                    <button
                      type="button"
                      onClick={() => removeQueuedFile(idx)}
                      disabled={uploading}
                      aria-label={`Remove ${file.name}`}
                    >
                      <X size={12} />
                    </button>
                  </span>
                ))}
                <button
                  type="button"
                  className="pill-primary"
                  style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                  disabled={uploading}
                  onClick={handleUploadAll}
                >
                  {uploading ? uploadStatus || "Indexing..." : "Index to Supabase"}
                </button>
              </div>
            )}

            <form
              className="composer-pill"
              onSubmit={(e) => {
                e.preventDefault();
                submitQuestion(question);
              }}
            >
              <button
                type="button"
                className="icon-btn"
                onClick={() => fileInputRef.current?.click()}
                title="Attach PDF"
                aria-label="Attach PDF"
              >
                <Plus size={19} />
              </button>

              <textarea
                ref={textareaRef}
                rows={1}
                className="composer-input"
                placeholder="Ask AskBase about your uploaded PDFs..."
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={asking}
              />

              <button
                type="submit"
                className="send-circle"
                disabled={!question.trim() || asking}
                aria-label="Send question"
              >
                <ArrowUp size={18} />
              </button>
            </form>

            <div className="composer-disclaimer">
              AskBase retrieves context from Supabase and answers using Gemini. Double-check cited
              pages.
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
