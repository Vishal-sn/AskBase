import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  AlertCircle,
  ArrowUp,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  Database,
  Download,
  ExternalLink,
  FileText,
  Info,
  Lightbulb,
  Link2,
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  PanelLeftClose,
  Pencil,
  Plug,
  Plus,
  RefreshCw,
  SquarePen,
  Sun,
  Trash2,
  Unlink,
  UploadCloud,
  X,
} from "lucide-react";
import { apiUrl, getSupabaseClient } from "./supabaseClient";

const APP_VERSION = "v2.2";
const IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp", ".bmp"];
const SUPPORTED_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".txt",
  ".md",
  ".csv",
  ".json",
  ".html",
  ".htm",
  ...IMAGE_EXTENSIONS,
];
const ACCEPT_FILE_TYPES =
  ".pdf,.docx,.txt,.md,.csv,.json,.html,.htm,.png,.jpg,.jpeg,.webp,.bmp,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown,text/csv,application/json,text/html,image/png,image/jpeg,image/webp,image/bmp";

const isImageFile = (filename) =>
  IMAGE_EXTENSIONS.some((ext) => (filename || "").toLowerCase().endsWith(ext));

async function extractImageText(file, onProgress) {
  const { createWorker } = await import("tesseract.js");
  const worker = await createWorker("eng", 1, {
    logger: (msg) => {
      if (msg.status === "recognizing text" && typeof msg.progress === "number" && onProgress) {
        onProgress(Math.round(msg.progress * 100));
      }
    },
  });
  try {
    const result = await worker.recognize(file);
    return (result?.data?.text || "").trim();
  } finally {
    await worker.terminate();
  }
}

async function extractScannedPdfText(fileOrBlob, onProgress) {
  const [pdfjsLib, workerUrlMod, tesseractMod] = await Promise.all([
    import("pdfjs-dist"),
    import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
    import("tesseract.js"),
  ]);
  pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrlMod.default;
  const buffer = await fileOrBlob.arrayBuffer();
  const pdf = await pdfjsLib.getDocument({ data: buffer }).promise;
  const worker = await tesseractMod.createWorker("eng", 1);
  const pageTexts = [];
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");

  try {
    for (let pageNum = 1; pageNum <= pdf.numPages; pageNum += 1) {
      if (onProgress) onProgress(pageNum, pdf.numPages);
      const page = await pdf.getPage(pageNum);
      const viewport = page.getViewport({ scale: 2.0 });
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      await page.render({ canvasContext: ctx, viewport }).promise;
      const result = await worker.recognize(canvas);
      const text = (result?.data?.text || "").trim();
      if (text) pageTexts.push(text);
      canvas.width = 0;
      canvas.height = 0;
    }
  } finally {
    await worker.terminate();
  }
  return pageTexts.join("\n\n").trim();
}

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

function AskBaseLogo({ size = 24, className = "" }) {
  return (
    <img
      src="/logo.png"
      alt="AskBase"
      width={size}
      height={size}
      className={`brand-logo ${className}`.trim()}
    />
  );
}

function SpacieLogo({ size = 32 }) {
  return (
    <img
      src="/spacie.png"
      alt="Spacie"
      width={size}
      height={size}
      className="spacie-logo-img"
    />
  );
}

function GoogleIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.1z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.09A6.97 6.97 0 0 1 5.48 12c0-.72.13-1.43.36-2.09V7.07H2.18A10.97 10.97 0 0 0 1 12c0 1.77.43 3.45 1.18 4.93l3.66-2.84z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84C6.71 7.31 9.14 5.38 12 5.38z"
      />
    </svg>
  );
}

const isMobileViewport = () =>
  typeof window !== "undefined" && window.innerWidth <= 860;

export default function App() {
  const fileInputRef = useRef(null);
  const textareaRef = useRef(null);
  const chatEndRef = useRef(null);
  const deletingChatRef = useRef(new Set());

  const [session, setSession] = useState(null);
  const [authReady, setAuthReady] = useState(false);
  const [authLoading, setAuthLoading] = useState(false);
  const [authError, setAuthError] = useState("");

  const [sidebarOpen, setSidebarOpen] = useState(() => !isMobileViewport());
  const [queuedFiles, setQueuedFiles] = useState([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState("");
  const [uploadBanner, setUploadBanner] = useState(null);
  const [duplicatePrompt, setDuplicatePrompt] = useState(null);

  const [documents, setDocuments] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const [deletingName, setDeletingName] = useState(null);

  const [chats, setChats] = useState([]);
  const [activeChatId, setActiveChatId] = useState(null);
  const [loadingChat, setLoadingChat] = useState(false);
  const [deletingChatIds, setDeletingChatIds] = useState([]);
  const [editingChatId, setEditingChatId] = useState(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [savingTitle, setSavingTitle] = useState(false);

  const [customName, setCustomName] = useState("");
  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState("");
  const [savingName, setSavingName] = useState(false);

  const [spacieStatus, setSpacieStatus] = useState({
    connected: false,
    spacie_base_url: "",
    spacie_email: null,
    last_synced_at: null,
    default_base_url: "",
  });
  const [spacieFormOpen, setSpacieFormOpen] = useState(false);
  const [spacieUrlInput, setSpacieUrlInput] = useState("");
  const [spacieTokenInput, setSpacieTokenInput] = useState("");
  const [spacieBusy, setSpacieBusy] = useState(false);
  const [spacieSyncText, setSpacieSyncText] = useState("");
  const [spacieBanner, setSpacieBanner] = useState(null);
  const [spacieInfoOpen, setSpacieInfoOpen] = useState(false);
  const [pluginsOpen, setPluginsOpen] = useState(false);
  const [kbOpen, setKbOpen] = useState(false);

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [messages, setMessages] = useState([]);
  const [copiedIndex, setCopiedIndex] = useState(null);
  const [expandedSource, setExpandedSource] = useState({});
  const [downloadingFile, setDownloadingFile] = useState(null);
  const [splashPhase, setSplashPhase] = useState("active");
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem("askbase-theme") || "dark";
    } catch {
      return "dark";
    }
  });

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) {
      themeMeta.setAttribute("content", theme === "light" ? "#ffffff" : "#131314");
    }
    try {
      localStorage.setItem("askbase-theme", theme);
    } catch {
      // Ignore storage failures
    }
  }, [theme]);

  useEffect(() => {
    const fadeTimer = setTimeout(() => {
      setSplashPhase((prev) => (prev === "done" ? "done" : "fading"));
    }, 1450);
    const doneTimer = setTimeout(() => {
      setSplashPhase("done");
    }, 1780);
    return () => {
      clearTimeout(fadeTimer);
      clearTimeout(doneTimer);
    };
  }, []);

  const authHeaders = useCallback(
    (extra = {}) => ({
      ...extra,
      ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}),
    }),
    [session?.access_token]
  );

  useEffect(() => {
    let active = true;
    let subscription = null;

    const clearOAuthHash = () => {
      if (window.location.hash) {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      }
    };

    getSupabaseClient()
      .then(async (supabase) => {
        const { data, error } = await supabase.auth.getSession();
        if (!active) return;
        if (error) setAuthError(error.message);
        setSession(data?.session || null);
        setAuthReady(true);
        clearOAuthHash();

        const listener = supabase.auth.onAuthStateChange((event, nextSession) => {
          if (!active) return;
          setSession(nextSession || null);
          if (event === "SIGNED_IN") {
            clearOAuthHash();
          }
        });
        subscription = listener.data.subscription;
      })
      .catch((err) => {
        if (!active) return;
        setAuthError(err.message);
        setAuthReady(true);
      });

    return () => {
      active = false;
      subscription?.unsubscribe();
    };
  }, []);

  const fetchDocuments = useCallback(async () => {
    if (!session?.access_token) return;
    setLoadingDocs(true);
    try {
      const res = await fetch(apiUrl("/api/documents"), {
        headers: authHeaders(),
      });
      if (!res.ok) throw new Error("Could not fetch documents");
      const data = await res.json();
      setDocuments(data.documents || []);
    } catch {
      // Keep existing list if backend is temporarily unreachable
    } finally {
      setLoadingDocs(false);
    }
  }, [session?.access_token, authHeaders]);

  const fetchChats = useCallback(async () => {
    if (!session?.access_token) return;
    try {
      const res = await fetch(apiUrl("/api/chats"), {
        headers: authHeaders(),
      });
      if (!res.ok) throw new Error("Could not fetch chats");
      const data = await res.json();
      setChats(data.chats || []);
    } catch {
      // Keep existing list if backend is temporarily unreachable
    }
  }, [session?.access_token, authHeaders]);

  const fetchSpacieStatus = useCallback(async () => {
    if (!session?.access_token) return;
    try {
      const res = await fetch(apiUrl("/api/integrations/spacie"), {
        headers: authHeaders(),
      });
      if (!res.ok) return;
      const data = await res.json();
      setSpacieStatus(data);
      if (data.default_base_url) {
        setSpacieUrlInput((prev) => prev || data.default_base_url);
      }
    } catch {
      // Ignore transient status fetch failures
    }
  }, [session?.access_token, authHeaders]);

  useEffect(() => {
    if (session?.access_token) {
      const uid = session.user?.id;
      const metaName = session.user?.user_metadata?.display_name || "";
      let stored = "";
      try {
        stored = uid ? localStorage.getItem(`askbase-display-name:${uid}`) || "" : "";
      } catch {
        stored = "";
      }
      setCustomName(metaName || stored);
      fetchDocuments();
      fetchChats();
      fetchSpacieStatus();
    } else {
      setCustomName("");
      setEditingName(false);
      setSpacieStatus({
        connected: false,
        spacie_base_url: "",
        spacie_email: null,
        last_synced_at: null,
        default_base_url: "",
      });
      setSpacieFormOpen(false);
      setSpacieBanner(null);
      setDocuments([]);
      setChats([]);
      setActiveChatId(null);
      setMessages([]);
      setQueuedFiles([]);
      setUploadBanner(null);
      setExpandedSource({});
    }
  }, [
    session?.access_token,
    session?.user?.id,
    session?.user?.user_metadata?.display_name,
    fetchDocuments,
    fetchChats,
    fetchSpacieStatus,
  ]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, asking]);

  useEffect(() => {
    if (!pluginsOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") setPluginsOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pluginsOpen]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const nextHeight = Math.min(el.scrollHeight, 150);
    el.style.height = `${nextHeight}px`;
    el.style.overflowY = el.scrollHeight > 150 ? "auto" : "hidden";
  }, [question]);

  async function handleGoogleLogin() {
    setAuthLoading(true);
    setAuthError("");
    try {
      const supabase = await getSupabaseClient();
      const { error } = await supabase.auth.signInWithOAuth({
        provider: "google",
        options: {
          redirectTo: window.location.origin,
          queryParams: {
            prompt: "select_account",
          },
        },
      });
      if (error) throw error;
    } catch (err) {
      setAuthError(err.message);
      setAuthLoading(false);
    }
  }

  async function handleConnectSpacie(e) {
    e.preventDefault();
    if (spacieBusy) return;
    setSpacieBusy(true);
    setSpacieBanner(null);
    try {
      const res = await fetch(apiUrl("/api/integrations/spacie/connect"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          spacie_base_url: spacieUrlInput.trim(),
          token: spacieTokenInput.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to connect Spacie.");

      setSpacieStatus((prev) => ({ ...prev, ...data }));
      setSpacieTokenInput("");
      setSpacieFormOpen(false);
      const pendingImages = data.sync?.pendingImages || [];
      const { importedImages, skippedEmpty } = await syncPendingSpacieImages(pendingImages);
      const imported = (data.sync?.importedCount ?? 0) + importedImages;
      const total = data.sync?.totalRemote ?? 0;
      const skippedNote =
        skippedEmpty > 0 ? ` (${skippedEmpty} image${skippedEmpty > 1 ? "s" : ""} had no readable text)` : "";
      setSpacieBanner({
        type: "success",
        text: `Connected! Synced ${imported} new of ${total} Spacie file${total === 1 ? "" : "s"}${skippedNote}.`,
      });
      await fetchDocuments();
    } catch (err) {
      setSpacieBanner({ type: "error", text: err.message });
    } finally {
      setSpacieSyncText("");
      setSpacieBusy(false);
    }
  }

  async function syncPendingSpacieImages(pendingImages = []) {
    let importedImages = 0;
    let skippedEmpty = 0;
    for (let i = 0; i < pendingImages.length; i += 1) {
      const img = pendingImages[i];
      const isPdf = Boolean(img.is_pdf || img.mime_type === "application/pdf" || (img.title || "").toLowerCase().endsWith(".pdf"));
      setSpacieSyncText(`Fetching ${i + 1}/${pendingImages.length}...`);
      const fileRes = await fetch(
        apiUrl(`/api/integrations/spacie/files/${encodeURIComponent(img.id)}`),
        { headers: authHeaders() }
      );
      if (!fileRes.ok) {
        skippedEmpty += 1;
        continue;
      }
      const fileBlob = await fileRes.blob();
      const ocrText = isPdf
        ? await extractScannedPdfText(fileBlob, (pageNum, totalPages) => {
            setSpacieSyncText(`OCR PDF ${i + 1}/${pendingImages.length} (p.${pageNum}/${totalPages})...`);
          })
        : await extractImageText(fileBlob, (pct) => {
            setSpacieSyncText(`OCR image ${i + 1}/${pendingImages.length} (${pct}%)...`);
          });
      if (!ocrText) {
        skippedEmpty += 1;
        continue;
      }
      setSpacieSyncText(`Indexing ${i + 1}/${pendingImages.length}...`);
      const formData = new FormData();
      formData.append("file", new Blob([ocrText], { type: "text/plain" }), img.title);
      formData.append("ocr_text", "1");
      formData.append("source", "spacie");
      formData.append("external_id", img.id);
      if (img.tab_name) formData.append("source_tab_name", img.tab_name);

      const uploadRes = await fetch(apiUrl("/api/upload?on_duplicate=replace"), {
        method: "POST",
        headers: authHeaders(),
        body: formData,
      });
      if (uploadRes.ok) {
        importedImages += 1;
      } else {
        skippedEmpty += 1;
      }
    }
    setSpacieSyncText("");
    return { importedImages, skippedEmpty };
  }

  async function handleSyncSpacie() {
    if (spacieBusy) return;
    setSpacieBusy(true);
    setSpacieBanner(null);
    try {
      const res = await fetch(apiUrl("/api/integrations/spacie/sync"), {
        method: "POST",
        headers: authHeaders(),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Spacie sync failed.");

      setSpacieStatus((prev) => ({ ...prev, ...data }));
      const pendingImages = data.sync?.pendingImages || [];
      const { importedImages, skippedEmpty } = await syncPendingSpacieImages(pendingImages);
      const imported = (data.sync?.importedCount ?? 0) + importedImages;
      const removed = data.sync?.removedCount ?? 0;
      const skippedNote =
        skippedEmpty > 0 ? ` (${skippedEmpty} image${skippedEmpty > 1 ? "s" : ""} skipped)` : "";
      setSpacieBanner({
        type: "success",
        text: `Synced Spacie: ${imported} added, ${removed} removed${skippedNote}.`,
      });
      await fetchDocuments();
    } catch (err) {
      setSpacieBanner({ type: "error", text: err.message });
    } finally {
      setSpacieSyncText("");
      setSpacieBusy(false);
    }
  }

  async function handleDisconnectSpacie() {
    if (spacieBusy) return;
    setSpacieBusy(true);
    setSpacieBanner(null);
    try {
      const res = await fetch(apiUrl("/api/integrations/spacie"), {
        method: "DELETE",
        headers: authHeaders(),
      });
      if (!res.ok) throw new Error("Failed to disconnect Spacie.");
      setSpacieStatus((prev) => ({
        ...prev,
        connected: false,
        spacie_email: null,
        last_synced_at: null,
      }));
      setSpacieBanner({ type: "success", text: "Disconnected from Spacie." });
    } catch (err) {
      setSpacieBanner({ type: "error", text: err.message });
    } finally {
      setSpacieBusy(false);
    }
  }

  async function handleSignOut() {
    try {
      const supabase = await getSupabaseClient();
      await supabase.auth.signOut();
    } catch (err) {
      setAuthError(err.message);
    }
  }

  function startEditName() {
    setNameDraft(displayName);
    setEditingName(true);
  }

  async function saveDisplayName() {
    const trimmed = nameDraft.trim().slice(0, 50);
    if (!trimmed || savingName) return;
    setSavingName(true);
    try {
      if (user?.id) {
        try {
          localStorage.setItem(`askbase-display-name:${user.id}`, trimmed);
        } catch {
          // Ignore storage errors
        }
      }
      setCustomName(trimmed);
      setEditingName(false);
      const supabase = await getSupabaseClient();
      await supabase.auth.updateUser({ data: { display_name: trimmed } });
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      setSavingName(false);
    }
  }

  async function openChat(chatId) {
    if (!session?.access_token || chatId === activeChatId) return;
    setLoadingChat(true);
    try {
      const res = await fetch(apiUrl(`/api/chats/${chatId}`), {
        headers: authHeaders(),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to load chat.");
      setActiveChatId(chatId);
      setMessages(data.messages || []);
      setExpandedSource({});
      if (isMobileViewport()) setSidebarOpen(false);
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      setLoadingChat(false);
    }
  }

  async function handleDeleteChat(chatId, e) {
    e.stopPropagation();
    if (deletingChatRef.current.has(chatId)) return;
    deletingChatRef.current.add(chatId);
    setDeletingChatIds((prev) => (prev.includes(chatId) ? prev : [...prev, chatId]));
    try {
      const res = await fetch(apiUrl(`/api/chats/${chatId}`), {
        method: "DELETE",
        headers: authHeaders(),
      });
      if (!res.ok && res.status !== 404) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || "Failed to delete chat.");
      }
      setChats((prev) => prev.filter((c) => c.id !== chatId));
      if (activeChatId === chatId) {
        setActiveChatId(null);
        setMessages([]);
        setExpandedSource({});
      }
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      deletingChatRef.current.delete(chatId);
      setDeletingChatIds((prev) => prev.filter((id) => id !== chatId));
    }
  }

  function startRenameChat(chat, e) {
    e.stopPropagation();
    setEditingChatId(chat.id);
    setEditingTitle(chat.title);
  }

  async function saveRenameChat(chatId) {
    const trimmed = editingTitle.trim();
    if (!trimmed || savingTitle) return;
    setSavingTitle(true);
    try {
      const res = await fetch(apiUrl(`/api/chats/${chatId}`), {
        method: "PATCH",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ title: trimmed }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to rename chat.");
      setChats((prev) =>
        prev.map((c) => (c.id === chatId ? { ...c, title: data.chat.title } : c))
      );
      setEditingChatId(null);
      setEditingTitle("");
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      setSavingTitle(false);
    }
  }

  function handleNewChat() {
    setActiveChatId(null);
    setMessages([]);
    setExpandedSource({});
    if (isMobileViewport()) setSidebarOpen(false);
  }

  function handleSelectFiles(fileList) {
    if (!fileList?.length) return;
    const incoming = Array.from(fileList);
    const valid = incoming.filter((f) => {
      const lower = f.name.toLowerCase();
      return SUPPORTED_EXTENSIONS.some((ext) => lower.endsWith(ext));
    });
    const invalidCount = incoming.length - valid.length;

    if (invalidCount > 0) {
      setUploadBanner({
        type: "error",
        text: "Unsupported file type. Use PDF, DOCX, TXT, MD, CSV, JSON, HTML, or PNG/JPG/WEBP/BMP.",
      });
    } else {
      setUploadBanner(null);
    }

    if (valid.length > 0) {
      setDuplicatePrompt(null);
      setQueuedFiles((prev) => {
        const existingNames = new Set(prev.map((f) => `${f.name}-${f.size}`));
        const unique = valid.filter((f) => !existingNames.has(`${f.name}-${f.size}`));
        return [...prev, ...unique];
      });
    }
  }

  function removeQueuedFile(idx) {
    setQueuedFiles((prev) => prev.filter((_, i) => i !== idx));
    setDuplicatePrompt(null);
  }

  async function processUploadQueue(
    files,
    startIndex = 0,
    firstResolution = null,
    stats = { uploaded: 0, skipped: 0, chunks: 0 }
  ) {
    if (files.length === 0) return;
    setUploading(true);
    setUploadBanner(null);
    setDuplicatePrompt(null);

    const existingNames = new Set(documents.map((d) => d.document_name));
    const currentStats = { ...stats };

    try {
      for (let i = startIndex; i < files.length; i += 1) {
        const file = files[i];
        const resolution = i === startIndex ? firstResolution : null;

        if (!resolution && existingNames.has(file.name)) {
          setSidebarOpen(true);
          setDuplicatePrompt({
            file,
            files,
            index: i,
            stats: currentStats,
          });
          setUploading(false);
          setUploadStatus("");
          return;
        }

        if (resolution === "skip") {
          currentStats.skipped += 1;
          continue;
        }

        const formData = new FormData();
        if (isImageFile(file.name)) {
          setUploadStatus(`OCR ${i + 1}/${files.length}...`);
          const ocrText = await extractImageText(file, (pct) => {
            setUploadStatus(`OCR ${i + 1}/${files.length} (${pct}%)...`);
          });
          if (!ocrText) {
            throw new Error(`No readable text found in ${file.name}.`);
          }
          formData.append("file", new Blob([ocrText], { type: "text/plain" }), file.name);
          formData.append("ocr_text", "1");
        } else {
          formData.append("file", file);
        }

        setUploadStatus(`Uploading ${i + 1}/${files.length}...`);

        const query = resolution ? `?on_duplicate=${resolution}` : "";
        let res = await fetch(apiUrl(`/api/upload${query}`), {
          method: "POST",
          headers: authHeaders(),
          body: formData,
        });
        let data = await res.json();

        // Fallback to browser-side OCR if an uploaded PDF has no extractable text layer
        if (res.status === 422 && !isImageFile(file.name) && file.name.toLowerCase().endsWith(".pdf")) {
          setUploadStatus(`OCR PDF ${i + 1}/${files.length}...`);
          const ocrText = await extractScannedPdfText(file, (pageNum, totalPages) => {
            setUploadStatus(`OCR PDF ${i + 1}/${files.length} (p.${pageNum}/${totalPages})...`);
          });
          if (!ocrText) {
            throw new Error(`No readable text found in ${file.name}.`);
          }
          const ocrFormData = new FormData();
          ocrFormData.append("file", new Blob([ocrText], { type: "text/plain" }), file.name);
          ocrFormData.append("ocr_text", "1");
          setUploadStatus(`Uploading ${i + 1}/${files.length}...`);
          res = await fetch(apiUrl(`/api/upload${query}`), {
            method: "POST",
            headers: authHeaders(),
            body: ocrFormData,
          });
          data = await res.json();
        }

        if (res.status === 409 && data.code === "DUPLICATE_DOCUMENT") {
          setSidebarOpen(true);
          setDuplicatePrompt({
            file,
            files,
            index: i,
            stats: currentStats,
          });
          setUploading(false);
          setUploadStatus("");
          return;
        }

        if (!res.ok) {
          throw new Error(data.error || `Failed to upload ${file.name}`);
        }

        if (data.skipped) {
          currentStats.skipped += 1;
        } else {
          currentStats.uploaded += 1;
          currentStats.chunks += data.chunks || 0;
          existingNames.add(file.name);
        }
      }

      const parts = [];
      if (currentStats.uploaded > 0) {
        parts.push(
          `Uploaded ${currentStats.uploaded} file${currentStats.uploaded > 1 ? "s" : ""} (${currentStats.chunks} chunks)`
        );
      }
      if (currentStats.skipped > 0) {
        parts.push(`skipped ${currentStats.skipped} duplicate${currentStats.skipped > 1 ? "s" : ""}`);
      }
      setUploadBanner({
        type: "success",
        text: `${parts.join(", ") || "Done"}.`,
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

  function handleUploadAll() {
    if (queuedFiles.length === 0 || uploading) return;
    processUploadQueue(queuedFiles);
  }

  function resolveDuplicate(choice) {
    if (!duplicatePrompt) return;
    if (choice === "cancel") {
      setDuplicatePrompt(null);
      return;
    }
    const { files, index, stats } = duplicatePrompt;
    processUploadQueue(files, index, choice, stats);
  }

  async function handleDeleteDocument(documentName) {
    setDeletingName(documentName);
    try {
      const encoded = encodeURIComponent(documentName);
      const res = await fetch(apiUrl(`/api/documents/${encoded}`), {
        method: "DELETE",
        headers: authHeaders(),
      });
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

  async function handleDownloadKnowledgeFile(documentName, mode = "download") {
    const busyKey = `${documentName}:${mode}`;
    if (downloadingFile === busyKey) return;
    setDownloadingFile(busyKey);
    try {
      const encoded = encodeURIComponent(documentName);
      const query = mode === "open" ? "?inline=1" : "";
      const res = await fetch(apiUrl(`/api/documents/download/${encoded}${query}`), {
        headers: authHeaders(),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || `Failed to fetch ${documentName}`);
      }
      const blob = await res.blob();
      const disp = res.headers.get("content-disposition") || "";
      const match = disp.match(/filename="?([^";]+)"?/i);
      const filename = match ? match[1] : documentName;
      const blobUrl = URL.createObjectURL(blob);
      if (mode === "open") {
        const win = window.open(blobUrl, "_blank", "noopener,noreferrer");
        if (!win) {
          const a = document.createElement("a");
          a.href = blobUrl;
          a.download = filename;
          document.body.appendChild(a);
          a.click();
          a.remove();
        }
      } else {
        const a = document.createElement("a");
        a.href = blobUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
      setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
    } catch (err) {
      setUploadBanner({ type: "error", text: err.message });
    } finally {
      setDownloadingFile(null);
    }
  }

  async function submitQuestion(text) {
    const cleaned = text.trim();
    if (!cleaned || asking) return;

    setMessages((prev) => [...prev, { role: "user", content: cleaned }]);
    setQuestion("");
    setAsking(true);
    if (isMobileViewport()) setSidebarOpen(false);

    try {
      const res = await fetch(apiUrl("/api/ask"), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          question: cleaned,
          top_k: 5,
          chat_id: activeChatId,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Failed to get answer.");
      }

      if (data.chat_id && data.chat_id !== activeChatId) {
        setActiveChatId(data.chat_id);
      }

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: data.answer,
          sources: data.sources || [],
          files: data.files || [],
        },
      ]);
      await fetchChats();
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

  const toggleTheme = () => setTheme((prev) => (prev === "dark" ? "light" : "dark"));

  const themeToggleBtn = (
    <button
      type="button"
      className="icon-btn"
      onClick={toggleTheme}
      title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
      aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
    >
      {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );

  const showSplash = splashPhase !== "done" || !authReady;

  const renderSplash = () =>
    showSplash ? (
      <div
        key="askbase-launch-splash"
        className={`splash-overlay ${splashPhase === "fading" && authReady ? "fading" : ""}`}
        onClick={() => {
          if (authReady) setSplashPhase("done");
        }}
        aria-label="AskBase loading"
      >
        <div className="splash-lockup">
          <div className="splash-logo-stage">
            <AskBaseLogo size={88} className="splash-logo-img" />
          </div>
          <div className="splash-wordmark-wrap">
            <span className="splash-wordmark">AskBase</span>
          </div>
        </div>
      </div>
    ) : null;

  let mainView;
  if (!authReady) {
    mainView = (
      <div className="auth-screen">
        <div className="version-badge">{APP_VERSION}</div>
      </div>
    );
  } else if (!session) {
    mainView = (
      <div className="auth-screen">
        <div className="auth-theme-toggle">{themeToggleBtn}</div>
        <div className="auth-card">
          <AskBaseLogo size={60} />
          <h1>AskBase</h1>
          <p>
            Sign in with Google to keep your own private PDFs, vector index, and chat history.
          </p>
          <button
            type="button"
            className="google-btn"
            disabled={authLoading}
            onClick={handleGoogleLogin}
          >
            <GoogleIcon />
            {authLoading ? "Redirecting to Google..." : "Continue with Google"}
          </button>
          {authError && (
            <div className="banner error" style={{ width: "100%", textAlign: "left" }}>
              <AlertCircle size={15} />
              <span>{authError}</span>
            </div>
          )}
        </div>
        <div className="version-badge">{APP_VERSION}</div>
      </div>
    );
  } else {
    const user = session.user;
    const meta = user?.user_metadata || {};
    const displayName =
      customName || meta.display_name || meta.full_name || meta.name || user?.email || "User";
    const firstName = displayName.split(" ")[0];
    const avatarUrl = meta.avatar_url || meta.picture;
    const totalChunks = documents.reduce((sum, doc) => sum + (doc.chunks || 0), 0);

    mainView = (
      <div className="app-shell">
        {sidebarOpen && (
        <div
          className="sidebar-backdrop"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}
      <aside className={`sidebar ${sidebarOpen ? "" : "collapsed"}`}>
        <div className="sidebar-top">
          <div className="brand-wordmark">
            <AskBaseLogo size={26} />
            <span>AskBase</span>
            <span className="sidebar-version-tag">{APP_VERSION}</span>
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={() => setSidebarOpen(false)}
            title="Collapse sidebar"
            aria-label="Collapse sidebar"
          >
            <PanelLeftClose size={18} />
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Workspace actions">
          <button
            type="button"
            className="nav-row"
            disabled={messages.length === 0 && activeChatId === null}
            onClick={handleNewChat}
          >
            <span className="nav-row-main">
              <SquarePen size={16} />
              <span>New chat</span>
            </span>
          </button>

          <button
            type="button"
            className="nav-row"
            onClick={() => {
              setPluginsOpen(true);
              if (isMobileViewport()) setSidebarOpen(false);
            }}
          >
            <span className="nav-row-main">
              <Plug size={16} />
              <span>Plugins</span>
            </span>
            {spacieStatus.connected && <span className="spacie-dot" title="Spacie connected" />}
          </button>
        </nav>

        {chats.length > 0 && (
          <section className="side-section">
            <div className="side-section-head">
              <span className="side-label">Recent Chats</span>
            </div>
            <ul className="chat-history-list">
              {chats.map((chat) => {
                const isDeletingChat = deletingChatIds.includes(chat.id);
                return (
                <li
                  key={chat.id}
                  className={`chat-history-item ${activeChatId === chat.id ? "active" : ""} ${isDeletingChat ? "deleting" : ""}`}
                >
                  {editingChatId === chat.id ? (
                    <>
                      <input
                        type="text"
                        className="chat-rename-input"
                        value={editingTitle}
                        autoFocus
                        onChange={(e) => setEditingTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") saveRenameChat(chat.id);
                          if (e.key === "Escape") {
                            setEditingChatId(null);
                            setEditingTitle("");
                          }
                        }}
                      />
                      <div className="chat-item-actions">
                        <button
                          type="button"
                          className="icon-btn"
                          style={{ width: 24, height: 24 }}
                          disabled={savingTitle || !editingTitle.trim()}
                          onClick={() => saveRenameChat(chat.id)}
                          title="Save title"
                        >
                          <Check size={12} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn"
                          style={{ width: 24, height: 24 }}
                          onClick={() => {
                            setEditingChatId(null);
                            setEditingTitle("");
                          }}
                          title="Cancel rename"
                        >
                          <X size={12} />
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="chat-history-btn"
                        disabled={isDeletingChat}
                        onClick={() => openChat(chat.id)}
                        title={isDeletingChat ? `Deleting ${chat.title}...` : chat.title}
                      >
                        <MessageSquare size={13} style={{ flexShrink: 0 }} />
                        <span className="chat-history-title">
                          {isDeletingChat ? `Deleting "${chat.title}"...` : chat.title}
                        </span>
                      </button>
                      <div className="chat-item-actions">
                        {!isDeletingChat && (
                          <button
                            type="button"
                            className="icon-btn"
                            style={{ width: 24, height: 24 }}
                            onClick={(e) => startRenameChat(chat, e)}
                            title="Rename chat"
                            aria-label={`Rename ${chat.title}`}
                          >
                            <Pencil size={12} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="icon-btn danger"
                          style={{ width: 24, height: 24 }}
                          disabled={isDeletingChat}
                          onClick={(e) => handleDeleteChat(chat.id, e)}
                          title={isDeletingChat ? "Deleting..." : "Delete chat"}
                          aria-label={isDeletingChat ? `Deleting ${chat.title}` : `Delete ${chat.title}`}
                        >
                          {isDeletingChat ? (
                            <RefreshCw size={12} className="spin" />
                          ) : (
                            <Trash2 size={12} />
                          )}
                        </button>
                      </div>
                    </>
                  )}
                </li>
                );
              })}
            </ul>
          </section>
        )}

        <section className="side-section">
          <div className="side-section-head">
            <span className="side-label">Upload Documents</span>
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
              accept={ACCEPT_FILE_TYPES}
              multiple
              onChange={(e) => handleSelectFiles(e.target.files)}
            />
            <UploadCloud size={20} className="dropzone-icon" />
            <div className="dropzone-title">Drop files or click</div>
            <div className="dropzone-sub">PDF, DOCX, TXT, CSV, JSON, HTML &amp; Images (OCR)</div>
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
                Upload
              </>
            )}
          </button>

          {duplicatePrompt && (
            <div className="duplicate-card">
              <div>
                <strong>{duplicatePrompt.file.name}</strong> is already uploaded.
              </div>
              <div className="duplicate-actions">
                <button
                  type="button"
                  className="mini-btn primary"
                  onClick={() => resolveDuplicate("replace")}
                >
                  Replace
                </button>
                <button
                  type="button"
                  className="mini-btn"
                  onClick={() => resolveDuplicate("skip")}
                >
                  Skip
                </button>
                <button
                  type="button"
                  className="mini-btn"
                  onClick={() => resolveDuplicate("cancel")}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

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
            <button
              type="button"
              className="kb-toggle"
              onClick={() => setKbOpen((prev) => !prev)}
              aria-expanded={kbOpen}
            >
              <span className="side-label">Knowledge Base ({documents.length})</span>
              <ChevronDown
                size={14}
                className={`kb-chevron ${kbOpen ? "open" : ""}`}
              />
            </button>
            <button
              type="button"
              className="icon-btn"
              style={{ width: 28, height: 28 }}
              onClick={fetchDocuments}
              disabled={loadingDocs}
              title="Refresh documents"
            >
              <RefreshCw size={13} className={loadingDocs ? "spin" : ""} />
            </button>
          </div>

          {kbOpen && (
            documents.length === 0 ? (
              <div className="empty-docs">
                {loadingDocs ? "Loading documents..." : "No documents uploaded yet."}
              </div>
            ) : (
              <ul className="doc-list">
                {documents.map((doc) => (
                  <li
                    key={doc.document_name}
                    className={`doc-item ${deletingName === doc.document_name ? "deleting" : ""}`}
                  >
                    <div className="doc-main">
                      <FileText size={14} />
                      <div className="doc-text">
                        <div className="doc-name" title={doc.document_name}>
                          {doc.document_name}
                        </div>
                        <div className="doc-meta">
                          {doc.pages}p • {doc.chunks} chunks
                          {doc.source === "spacie" && (
                            <span className="spacie-tag">
                              Spacie{doc.source_tab_name ? ` • ${doc.source_tab_name}` : ""}
                            </span>
                          )}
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
                          {deletingName === doc.document_name ? (
                            <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                              <RefreshCw size={10} className="spin" />
                              Deleting
                            </span>
                          ) : (
                            "Delete"
                          )}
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
                      <div className="doc-actions">
                        <button
                          type="button"
                          className="icon-btn"
                          style={{ width: 28, height: 28 }}
                          title={`Download ${doc.document_name}`}
                          aria-label={`Download ${doc.document_name}`}
                          disabled={downloadingFile === `${doc.document_name}:download`}
                          onClick={() => handleDownloadKnowledgeFile(doc.document_name, "download")}
                        >
                          <Download size={13} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn danger"
                          style={{ width: 28, height: 28 }}
                          title={`Delete ${doc.document_name}`}
                          onClick={() => setConfirmDelete(doc.document_name)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )
          )}
        </section>

        <div className="sidebar-footer">
          <div className="profile-chip">
            {avatarUrl ? (
              <img src={avatarUrl} alt={displayName} className="profile-avatar" />
            ) : (
              <div className="profile-avatar">{firstName[0]?.toUpperCase() || "U"}</div>
            )}
            <div className="profile-meta">
              {editingName ? (
                <div className="profile-edit-row">
                  <input
                    type="text"
                    className="chat-rename-input"
                    value={nameDraft}
                    autoFocus
                    maxLength={50}
                    onChange={(e) => setNameDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") saveDisplayName();
                      if (e.key === "Escape") setEditingName(false);
                    }}
                  />
                  <button
                    type="button"
                    className="icon-btn"
                    style={{ width: 22, height: 22 }}
                    disabled={savingName || !nameDraft.trim()}
                    onClick={saveDisplayName}
                    title="Save name"
                  >
                    <Check size={12} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    style={{ width: 22, height: 22 }}
                    onClick={() => setEditingName(false)}
                    title="Cancel"
                  >
                    <X size={12} />
                  </button>
                </div>
              ) : (
                <div className="profile-name-row">
                  <div
                    className="profile-name"
                    title={`${displayName} (click to edit)`}
                    onClick={startEditName}
                    style={{ cursor: "pointer" }}
                  >
                    {displayName}
                  </div>
                  <button
                    type="button"
                    className="icon-btn"
                    style={{ width: 22, height: 22 }}
                    onClick={startEditName}
                    title="Edit your name"
                    aria-label="Edit your name"
                  >
                    <Pencil size={11} />
                  </button>
                </div>
              )}
              {user?.email && (
                <div className="profile-email" title={user.email}>
                  {user.email}
                </div>
              )}
            </div>
          </div>

          <button
            type="button"
            className="icon-btn"
            onClick={handleSignOut}
            title="Sign out"
            aria-label="Sign out"
          >
            <LogOut size={16} />
          </button>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="topbar-left">
            {!sidebarOpen && (
              <>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setSidebarOpen(true)}
                  title="Open sidebar"
                  aria-label="Open sidebar"
                >
                  <Menu size={19} />
                </button>
                <div className="brand-wordmark">
                  <AskBaseLogo size={26} />
                  <span>AskBase</span>
                </div>
              </>
            )}
          </div>

          <div className="topbar-right">
            <span className="kb-pill">
              <Database size={13} />
              {documents.length} docs • {totalChunks} chunks
            </span>
            {themeToggleBtn}
          </div>
        </header>

        <div className="chat-scroll">
          {loadingChat ? (
            <div className="welcome-wrap">
              <div className="thinking-text">
                <AskBaseLogo size={24} className="fan-spin" />
                Loading chat history...
              </div>
            </div>
          ) : messages.length === 0 ? (
            <div className="welcome-wrap">
              <div className="welcome-hero">
                <h2>Hello, {firstName}</h2>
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

              const rawSources = msg.sources || [];
              const fileAttachments = msg.files?.length
                ? msg.files
                : rawSources.filter((s) => s.kind === "file");
              const textSources = rawSources.filter((s) => s.kind !== "file");

              return (
                <div key={idx} className="msg-row">
                  <div className="assistant-block">
                    <div className="gemini-avatar">
                      <AskBaseLogo size={26} />
                    </div>
                    <div className="assistant-content">
                      <div className="markdown-body">
                        <ReactMarkdown>{msg.content}</ReactMarkdown>
                      </div>

                      {fileAttachments.length > 0 && (
                        <div className="chat-files-list">
                          {fileAttachments.map((fileItem, fIdx) => {
                            const docName = fileItem.document_name;
                            const isOpenBusy = downloadingFile === `${docName}:open`;
                            const isDlBusy = downloadingFile === `${docName}:download`;
                            return (
                              <div key={`${docName}-${fIdx}`} className="chat-file-card">
                                <div className="chat-file-info">
                                  <FileText size={16} className="chat-file-icon" />
                                  <div className="chat-file-meta">
                                    <div className="chat-file-name" title={docName}>
                                      {docName}
                                    </div>
                                    <div className="doc-meta">
                                      {fileItem.pages || 1}p • {fileItem.chunks || 0} chunks
                                      {fileItem.source === "spacie" && (
                                        <span className="spacie-tag">
                                          Spacie
                                          {fileItem.source_tab_name ? ` • ${fileItem.source_tab_name}` : ""}
                                        </span>
                                      )}
                                    </div>
                                  </div>
                                </div>
                                <div className="chat-file-actions">
                                  <button
                                    type="button"
                                    className="mini-btn"
                                    disabled={isOpenBusy || isDlBusy}
                                    onClick={() => handleDownloadKnowledgeFile(docName, "open")}
                                  >
                                    <ExternalLink size={11} style={{ marginRight: 4, verticalAlign: "-1px" }} />
                                    {isOpenBusy ? "Opening..." : "Open"}
                                  </button>
                                  <button
                                    type="button"
                                    className="mini-btn primary"
                                    disabled={isOpenBusy || isDlBusy}
                                    onClick={() => handleDownloadKnowledgeFile(docName, "download")}
                                  >
                                    <Download size={11} style={{ marginRight: 4, verticalAlign: "-1px" }} />
                                    {isDlBusy ? "Fetching..." : "Download"}
                                  </button>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      <div className="assistant-actions">
                        <button
                          type="button"
                          className="action-chip"
                          onClick={() => copyAnswer(msg.content, idx)}
                        >
                          {copiedIndex === idx ? <Check size={13} /> : <Copy size={13} />}
                          {copiedIndex === idx ? "Copied" : "Copy"}
                        </button>

                        {textSources.length > 0 && (
                          <button
                            type="button"
                            className="action-chip"
                            onClick={() =>
                              setExpandedSource((prev) => ({
                                ...prev,
                                [idx]: prev[idx] ? false : true,
                              }))
                            }
                          >
                            <FileText size={13} />
                            {selectedSourceIdx
                              ? `Hide sources (${textSources.length})`
                              : `Sources (${textSources.length})`}
                          </button>
                        )}
                      </div>

                      {textSources.length > 0 && selectedSourceIdx && (
                        <div className="sources-list">
                          {textSources.map((src, sIdx) => (
                            <div key={sIdx} className="source-card">
                              <div className="source-head">
                                <span>
                                  [{sIdx + 1}] {src.document_name || "unknown"}
                                  {src.source_tab_name ? ` — ${src.source_tab_name}` : ""} — Page{" "}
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
                  <AskBaseLogo size={26} className="fan-spin" />
                </div>
                <div className="thinking-text">
                  Working
                  <span className="thinking-dots" aria-hidden="true">
                    <span>.</span>
                    <span>.</span>
                    <span>.</span>
                  </span>
                </div>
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
                    <FileText size={12} style={{ flexShrink: 0 }} />
                    <span className="composer-file-name" title={file.name}>{file.name}</span>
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
                  {uploading ? uploadStatus || "Uploading..." : "Upload"}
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
                title="Attach file (PDF, DOCX, TXT, CSV, JSON, HTML, Images OCR)"
                aria-label="Attach document"
              >
                <Plus size={19} />
              </button>

              <textarea
                ref={textareaRef}
                rows={1}
                className="composer-input"
                placeholder="Ask about your documents..."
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
              AskBase answers from your private documents using Gemini. Double-check cited pages.
            </div>
          </div>
        </div>
      </main>
      <div className="version-badge app-version-badge">{APP_VERSION}</div>

      {pluginsOpen && (
        <div
          className="modal-backdrop"
          onClick={() => setPluginsOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Plugins"
        >
          <div className="plugins-modal" onClick={(e) => e.stopPropagation()}>
            <div className="plugins-modal-header">
              <h2 className="plugins-modal-title">
                <Plug size={17} />
                <span>Plugins</span>
              </h2>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setPluginsOpen(false)}
                aria-label="Close plugins"
              >
                <X size={17} />
              </button>
            </div>

            <div className="spacie-card">
              <div className="plugin-item-head">
                <a
                  href={
                    spacieStatus.spacie_base_url ||
                    spacieStatus.default_base_url ||
                    "https://spacie.vercel.app"
                  }
                  target="_blank"
                  rel="noopener noreferrer"
                  className="plugin-brand-link"
                  title="Open Spacie"
                >
                  <SpacieLogo size={32} />
                  <div>
                    <div className="plugin-item-title">
                      <span>Spacie</span>
                      <ExternalLink size={12} />
                    </div>
                    <div className="plugin-item-desc">
                      Sync encrypted PDFs, docs, and images from your Spacie canvas.
                    </div>
                  </div>
                </a>

                <div className="plugin-head-actions">
                  {spacieStatus.connected && <span className="spacie-dot" title="Connected" />}
                  <button
                    type="button"
                    className="icon-btn"
                    style={{ width: 28, height: 28 }}
                    onClick={() => setSpacieInfoOpen((prev) => !prev)}
                    title="What is Spacie?"
                    aria-label="What is Spacie?"
                    aria-expanded={spacieInfoOpen}
                  >
                    <Info size={15} />
                  </button>
                </div>
              </div>

              {spacieInfoOpen && (
                <div className="plugin-info-box">
                  <div>
                    <strong>Spacie</strong> is a visual workspace &amp; encrypted file organizer.
                    Connect it once to automatically sync your saved Spacie PDFs, docs, and images
                    (via OCR) into AskBase for AI Q&amp;A.
                  </div>
                  <a
                    href={
                      spacieStatus.spacie_base_url ||
                      spacieStatus.default_base_url ||
                      "https://spacie.vercel.app"
                    }
                    target="_blank"
                    rel="noopener noreferrer"
                    className="plugin-redirect-link"
                  >
                    <span>Open Spacie</span>
                    <ExternalLink size={12} />
                  </a>
                </div>
              )}

              {spacieStatus.connected ? (
                <>
                  <div className="spacie-status-row">
                    <span className="spacie-email" title={spacieStatus.spacie_email || "Connected"}>
                      Connected{spacieStatus.spacie_email ? ` (${spacieStatus.spacie_email})` : ""}
                    </span>
                  </div>
                  {spacieStatus.last_synced_at && (
                    <div className="doc-meta">
                      Synced {new Date(spacieStatus.last_synced_at).toLocaleString()}
                    </div>
                  )}
                  <div className="duplicate-actions">
                    <button
                      type="button"
                      className="mini-btn primary"
                      disabled={spacieBusy}
                      onClick={handleSyncSpacie}
                    >
                      {spacieBusy ? spacieSyncText || "Syncing..." : "Sync Now"}
                    </button>
                    <button
                      type="button"
                      className="mini-btn"
                      disabled={spacieBusy}
                      onClick={handleDisconnectSpacie}
                    >
                      <Unlink size={11} style={{ marginRight: 4, verticalAlign: "-1px" }} />
                      Disconnect
                    </button>
                  </div>
                </>
              ) : spacieFormOpen ? (
                <form className="spacie-form" onSubmit={handleConnectSpacie}>
                  <input
                    type="url"
                    className="spacie-input"
                    placeholder="https://spacie.vercel.app"
                    value={spacieUrlInput}
                    onChange={(e) => setSpacieUrlInput(e.target.value)}
                    required
                  />
                  <input
                    type="password"
                    className="spacie-input"
                    placeholder="spacie_pat_..."
                    value={spacieTokenInput}
                    onChange={(e) => setSpacieTokenInput(e.target.value)}
                    required
                  />
                  <div className="doc-meta">
                    Spacie → Account → MCP Server → Personal Access Token
                  </div>
                  <div className="duplicate-actions">
                    <button
                      type="submit"
                      className="mini-btn primary"
                      disabled={spacieBusy || !spacieUrlInput.trim() || !spacieTokenInput.trim()}
                    >
                      {spacieBusy ? spacieSyncText || "Connecting..." : "Connect & Sync"}
                    </button>
                    <button
                      type="button"
                      className="mini-btn"
                      disabled={spacieBusy}
                      onClick={() => {
                        setSpacieFormOpen(false);
                        setSpacieBanner(null);
                      }}
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              ) : (
                <button
                  type="button"
                  className="spacie-connect-btn"
                  onClick={() => setSpacieFormOpen(true)}
                >
                  <Link2 size={14} />
                  Connect Spacie
                </button>
              )}

              {spacieBanner && (
                <div className={`banner ${spacieBanner.type}`}>
                  {spacieBanner.type === "success" ? (
                    <CheckCircle2 size={14} />
                  ) : (
                    <AlertCircle size={14} />
                  )}
                  <span>{spacieBanner.text}</span>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
    );
  }

  return (
    <>
      {renderSplash()}
      {mainView}
    </>
  );
}
