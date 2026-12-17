"use client";

import { DragEvent, FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AgentExecution,
  AgentExecutionStart,
  AgentActivity,
  apiDownload,
  apiRequest,
  Company,
  CompanyDocument,
  DocumentCategory,
  documentCategories,
  Conversation,
  ConversationAttachment,
  ConversationMessage,
  SharedBrowserState,
  Tender,
} from "@/lib/api";

type Props = { companies: Company[] };

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export default function ChatWorkspace({ companies }: Props) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [execution, setExecution] = useState<AgentExecution | null>(null);
  const [userResponse, setUserResponse] = useState("");
  const [documents, setDocuments] = useState<CompanyDocument[]>([]);
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [browserState, setBrowserState] = useState<SharedBrowserState | null>(null);
  const [browserTenderId, setBrowserTenderId] = useState("");
  const [browserScreenshotUrl, setBrowserScreenshotUrl] = useState<string | null>(null);
  const [browserBusy, setBrowserBusy] = useState(false);
  const [browserContextConsent, setBrowserContextConsent] = useState(false);
  const [attachments, setAttachments] = useState<ConversationAttachment[]>([]);
  const [uploadCategory, setUploadCategory] = useState<DocumentCategory>("other");
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [consent, setConsent] = useState(false);
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const conversationLoadGeneration = useRef(0);

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
      setConversations([]);
      setDocuments([]);
      setTenders([]);
      setBrowserState(null);
      setBrowserTenderId("");
      setConversationId(null);
      setMessages([]);
      setAttachments([]);
    }
  }, [companies, companyId]);

  const loadConversations = useCallback(async () => {
    if (!companyId) return;
    const generation = ++conversationLoadGeneration.current;
    setLoading(true);
    setError("");
    try {
      const rows = await apiRequest<Conversation[]>(
        `/companies/${companyId}/conversations?include_archived=${showArchived}`,
      );
      if (generation === conversationLoadGeneration.current) {
        setConversations(rows);
        setConversationId((current) =>
          current && rows.some((conversation) => conversation.id === current)
            ? current
            : rows[0]?.id ?? null,
        );
      }
    } catch (cause) {
      if (generation === conversationLoadGeneration.current) setError(errorMessage(cause));
    } finally {
      if (generation === conversationLoadGeneration.current) setLoading(false);
    }
  }, [companyId, showArchived]);

  useEffect(() => {
    let current = true;
    setConversationId(null);
    setMessages([]);
    setAttachments([]);
    if (!companyId) {
      setConversations([]);
      setDocuments([]);
      setTenders([]);
      return () => {
        current = false;
      };
    }
    void loadConversations();
    void apiRequest<CompanyDocument[]>(`/companies/${companyId}/documents`)
      .then((rows) => {
        if (current) setDocuments(rows);
      })
      .catch((cause: unknown) => {
        if (current) setError(errorMessage(cause));
      });
    void apiRequest<Tender[]>(`/companies/${companyId}/tenders`)
      .then((rows) => {
        if (!current) return;
        setTenders(rows);
        setBrowserTenderId((selected) =>
          selected && rows.some((tender) => tender.id === selected)
            ? selected
            : rows[0]?.id ?? "",
        );
      })
      .catch((cause: unknown) => {
        if (current) setError(errorMessage(cause));
      });
    return () => {
      current = false;
    };
  }, [companyId, loadConversations]);

  useEffect(() => {
    if (!companyId) {
      setBrowserState(null);
      return;
    }
    let current = true;
    let polling = false;
    const poll = async () => {
      if (polling) return;
      polling = true;
      try {
        const state = await apiRequest<SharedBrowserState>(
          `/companies/${companyId}/agent/browser`,
        );
        if (current) setBrowserState(state);
      } catch {
        if (current) setBrowserState(null);
      } finally {
        polling = false;
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 2_500);
    return () => {
      current = false;
      window.clearInterval(timer);
    };
  }, [companyId]);

  useEffect(() => {
    let current = true;
    let objectUrl: string | null = null;
    setBrowserScreenshotUrl(null);
    const jobId = browserState?.screenshot_job_id;
    if (!companyId || !jobId) {
      return () => {
        current = false;
      };
    }
    void apiDownload(`/companies/${companyId}/agent/jobs/${jobId}/screenshot`)
      .then((blob) => {
        if (!current) return;
        objectUrl = URL.createObjectURL(blob);
        setBrowserScreenshotUrl(objectUrl);
      })
      .catch(() => {
        if (current) setBrowserScreenshotUrl(null);
      });
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [companyId, browserState?.screenshot_job_id]);

  useEffect(() => {
    if (!companyId || !conversationId) {
      setMessages([]);
      setExecution(null);
      return;
    }
    let current = true;
    setExecution(null);
    void Promise.all([
      apiRequest<ConversationMessage[]>(`/companies/${companyId}/conversations/${conversationId}/messages`),
      apiRequest<AgentExecution[]>(`/companies/${companyId}/conversations/${conversationId}/executions`),
    ])
      .then(([rows, executions]) => {
        if (current) {
          setMessages(rows);
          setExecution(executions[0] ?? null);
        }
      })
      .catch((cause: unknown) => {
        if (current) setError(errorMessage(cause));
      });
    setAttachments([]);
    setConsent(false);
    setBrowserContextConsent(false);
    return () => {
      current = false;
    };
  }, [companyId, conversationId]);

  useEffect(() => {
    if (!companyId || !conversationId || !execution || !["queued", "running"].includes(execution.status)) return;
    let current = true;
    let polling = false;
    const poll = async () => {
      if (polling) return;
      polling = true;
      try {
        const next = await apiRequest<AgentExecution>(
          `/companies/${companyId}/conversations/${conversationId}/executions/${execution.id}`,
        );
        if (!current) return;
        setExecution(next);
        if (!["queued", "running"].includes(next.status)) {
          setSending(false);
          const rows = await apiRequest<ConversationMessage[]>(`/companies/${companyId}/conversations/${conversationId}/messages`);
          if (current) setMessages(rows);
          if (next.status === "completed" || next.status === "failed") void loadConversations();
        }
      } catch (cause) {
        if (current) setError(errorMessage(cause));
      } finally {
        polling = false;
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 1200);
    return () => {
      current = false;
      window.clearInterval(timer);
    };
  }, [companyId, conversationId, execution?.id, execution?.status, loadConversations]);

  const working = Boolean(sending || execution?.status === "queued" || execution?.status === "running");
  const taskOpen = Boolean(
    execution && ["queued", "running", "paused", "awaiting_user"].includes(execution.status),
  );

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, sending]);

  const filteredConversations = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) return conversations;
    return conversations.filter(
      (conversation) =>
        conversation.title.toLocaleLowerCase().includes(query) ||
        (conversation.preview ?? "").toLocaleLowerCase().includes(query),
    );
  }, [conversations, search]);

  const latestActivity = useMemo<AgentActivity[]>(() => {
    if (execution?.events.length) {
      return execution.events
        .filter((event) => event.kind === "tool.completed" || event.kind === "tool.failed")
        .map((event) => ({
          tool: String(event.detail.tool ?? "tool"),
          status: String(event.detail.status ?? event.status),
          summary: String(event.detail.summary ?? "Tool call recorded"),
        }));
    }
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index];
      if (message.role === "assistant" && message.details.activity?.length) {
        return message.details.activity;
      }
    }
    return [];
  }, [execution, messages]);

  async function createConversation() {
    if (!companyId) return;
    setError("");
    try {
      const created = await apiRequest<Conversation>(`/companies/${companyId}/conversations`, {
        method: "POST",
        body: JSON.stringify({ title: "New conversation" }),
      });
      setConversations((current) => [created, ...current]);
      setShowArchived(false);
      setConversationId(created.id);
      setMessages([]);
      setAttachments([]);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function renameConversation(conversation: Conversation) {
    const title = window.prompt("Rename conversation", conversation.title)?.trim();
    if (!title || title === conversation.title) return;
    try {
      const updated = await apiRequest<Conversation>(
        `/companies/${companyId}/conversations/${conversation.id}`,
        { method: "PATCH", body: JSON.stringify({ title }) },
      );
      setConversations((current) => current.map((item) => (item.id === updated.id ? updated : item)));
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function archiveConversation(conversation: Conversation) {
    try {
      const updated = await apiRequest<Conversation>(
        `/companies/${companyId}/conversations/${conversation.id}`,
        { method: "PATCH", body: JSON.stringify({ archived: !conversation.archived_at }) },
      );
      setConversations((current) =>
        (showArchived && updated.archived_at) || (!showArchived && !updated.archived_at)
          ? current.map((item) => (item.id === updated.id ? updated : item))
          : current.filter((item) => item.id !== conversation.id),
      );
      if (conversationId === conversation.id && !conversation.archived_at) setConversationId(null);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function deleteConversation(conversation: Conversation) {
    if (!window.confirm(`Delete “${conversation.title}” and its messages?`)) return;
    try {
      await apiRequest<void>(
        `/companies/${companyId}/conversations/${conversation.id}`,
        { method: "DELETE" },
      );
      setConversations((current) => current.filter((item) => item.id !== conversation.id));
      if (conversationId === conversation.id) setConversationId(null);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function uploadFiles(files: File[]) {
    if (!companyId || !files.length) return;
    setUploading(true);
    setError("");
    try {
      const uploaded: ConversationAttachment[] = [];
      for (const file of files) {
        const form = new FormData();
        form.append("file", file);
        form.append("category", uploadCategory);
        const document = await apiRequest<CompanyDocument>(
          `/companies/${companyId}/documents`,
          { method: "POST", body: form },
        );
        uploaded.push({
          id: document.id,
          filename: document.filename,
          sha256: document.sha256,
          category: document.category,
        });
      }
      setAttachments((current) => {
        const ids = new Set(current.map((item) => item.id));
        return [...current, ...uploaded.filter((item) => !ids.has(item.id))];
      });
      const vaultDocuments = await apiRequest<CompanyDocument[]>(`/companies/${companyId}/documents`);
      setDocuments(vaultDocuments);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    void uploadFiles(Array.from(event.dataTransfer.files));
  }

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (
      !companyId ||
      !conversationId ||
      activeConversation?.archived_at ||
      !content ||
      !consent ||
      taskOpen ||
      sending
    ) return;
    setSending(true);
    setError("");
    setDraft("");
    try {
      const started = await apiRequest<AgentExecutionStart>(
        `/companies/${companyId}/conversations/${conversationId}/messages`,
        {
          method: "POST",
          body: JSON.stringify({
            content,
            attachment_ids: attachments.map((item) => item.id),
            external_ai_consent: true,
            browser_context_consent: browserContextConsent,
          }),
        },
      );
      setExecution(started.execution);
      setMessages((current) => [...current, started.message]);
      setAttachments([]);
      setConsent(false);
      setBrowserContextConsent(false);
      void loadConversations();
    } catch (cause) {
      setDraft(content);
      setError(errorMessage(cause));
    } finally {
      setSending(false);
    }
  }

  async function controlExecution(action: "pause" | "resume" | "cancel" | "retry", response?: string) {
    if (!companyId || !conversationId || !execution) return;
    try {
      const next = await apiRequest<AgentExecution>(
        `/companies/${companyId}/conversations/${conversationId}/executions/${execution.id}/${action}`,
        { method: "POST", body: JSON.stringify(response ? { response } : {}) },
      );
      setExecution(next);
      setUserResponse("");
      if (action === "resume" || action === "retry") setSending(true);
    } catch (cause) {
      setSending(false);
      setError(errorMessage(cause));
    }
  }

  function toggleDocument(document: CompanyDocument) {
    setAttachments((current) => {
      if (current.some((item) => item.id === document.id)) {
        return current.filter((item) => item.id !== document.id);
      }
      return [
        ...current,
        {
          id: document.id,
          filename: document.filename,
          sha256: document.sha256,
          category: document.category,
        },
      ];
    });
  }

  async function downloadDocument(document: ConversationAttachment) {
    try {
      const blob = await apiDownload(`/companies/${companyId}/documents/${document.id}/download`);
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = document.filename;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function queueBrowserAction(action: "open-source" | "inspect-page") {
    if (!companyId || !browserTenderId || browserBusy) return;
    setBrowserBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/tenders/${browserTenderId}/agent/${action}`,
        { method: "POST", body: JSON.stringify({ tender_id: browserTenderId }) },
      );
      const state = await apiRequest<SharedBrowserState>(
        `/companies/${companyId}/agent/browser`,
      );
      setBrowserState(state);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBrowserBusy(false);
    }
  }

  const activeConversation = conversations.find((item) => item.id === conversationId);
  const selectedBrowserTender = tenders.find((tender) => tender.id === browserTenderId);
  const browserObservation = browserState?.latest_observation ?? null;

  return (
    <div className="grid h-[calc(100vh-72px)] min-h-[560px] grid-cols-1 overflow-hidden bg-[#f7f8f6] xl:grid-cols-[250px_minmax(360px,1fr)_300px]">
      <aside className="flex min-h-0 flex-col border-r border-[#e6ebe7] bg-white">
        <div className="border-b border-[#edf0ed] p-4">
          <label htmlFor="chat-company" className="mb-2 block text-[10px] font-bold uppercase tracking-[0.16em] text-[#87928b]">
            Company workspace
          </label>
          <select
            id="chat-company"
            value={companyId}
            onChange={(event) => {
              setCompanyId(event.target.value);
              setConversations([]);
              setDocuments([]);
              setMessages([]);
              setAttachments([]);
              setConversationId(null);
              setError("");
            }}
            className="w-full rounded-lg border border-[#e1e7e2] bg-white px-3 py-2 text-sm text-[#26352d] outline-none focus:border-[#5b8c70]"
          >
            {companies.map((company) => (
              <option key={company.id} value={company.id}>{company.name}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void createConversation()}
            disabled={!companyId}
            className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg bg-[#214e39] px-3 py-2.5 text-xs font-semibold text-white transition hover:bg-[#183d2c]"
          >
            <span className="text-base leading-none">+</span> New conversation
          </button>
        </div>
        <div className="px-3 pb-2 pt-4">
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search conversations"
            aria-label="Search conversations"
            className="w-full rounded-lg border border-[#edf0ed] bg-[#f8faf8] px-3 py-2 text-xs outline-none focus:border-[#b5cbbd]"
          />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          <div className="flex items-center justify-between px-2 py-2">
            <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#a0aaa4]">{showArchived ? "Archived" : "Recent"}</p>
            <button type="button" onClick={() => setShowArchived((current) => !current)} className="text-[10px] font-medium text-[#6e7c72] hover:text-[#214e39]">{showArchived ? "Recent" : "Archived"}</button>
          </div>
          {loading && <p className="px-3 py-3 text-xs text-[#87928b]">Loading conversations…</p>}
          {!loading && filteredConversations.length === 0 && (
            <p className="px-3 py-3 text-xs leading-5 text-[#87928b]">Your company conversations will appear here.</p>
          )}
          {filteredConversations.map((conversation) => (
            <div
              key={conversation.id}
              className={`group mb-1 rounded-lg border px-2 py-2 ${conversation.id === conversationId ? "border-[#d8e6dc] bg-[#f0f6f1]" : "border-transparent hover:bg-[#f8faf8]"}`}
            >
              <button type="button" onClick={() => setConversationId(conversation.id)} className="block w-full truncate text-left text-xs font-semibold text-[#36453d]">
                {conversation.title}
              </button>
              <p className="mt-1 truncate text-[10px] text-[#98a29c]">{conversation.preview ?? "No messages yet"}</p>
              <div className="mt-1 flex gap-3 opacity-100 xl:opacity-0 xl:group-hover:opacity-100">
                <button type="button" onClick={() => void renameConversation(conversation)} className="text-[10px] text-[#65756b] hover:text-[#214e39]">Rename</button>
                <button type="button" onClick={() => void archiveConversation(conversation)} className="text-[10px] text-[#65756b] hover:text-[#214e39]">{conversation.archived_at ? "Restore" : "Archive"}</button>
                <button type="button" onClick={() => void deleteConversation(conversation)} className="text-[10px] text-[#a35a52] hover:text-[#7d302a]">Delete</button>
              </div>
            </div>
          ))}
        </div>
        <div className="border-t border-[#edf0ed] p-3 text-[10px] leading-4 text-[#8b968f]">
          Conversations are isolated to the selected company workspace.
        </div>
      </aside>

      <section
        className="flex min-h-0 min-w-0 flex-col"
        onDragOver={(event) => event.preventDefault()}
        onDrop={handleDrop}
      >
        <div className="flex h-[60px] shrink-0 items-center justify-between border-b border-[#e6ebe7] bg-white px-5">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-[#26352d]">{activeConversation?.title ?? "New conversation"}</p>
            <p className="mt-0.5 text-[10px] text-[#929c95]">Gemini can read selected company evidence and saved tenders</p>
          </div>
          <span className="hidden rounded-full border border-[#e4ebe5] px-2.5 py-1 text-[10px] font-semibold text-[#748078] sm:block">{companies.find((item) => item.id === companyId)?.name ?? "No company"}</span>
        </div>

        <details className="shrink-0 border-b border-[#e6ebe7] bg-white px-4 py-2 xl:hidden">
          <summary className="cursor-pointer list-none text-[11px] font-semibold text-[#405147]">
            Shared browser · {browserState?.connected ? "Connected" : "Local Agent offline"}
          </summary>
          <div className="mt-3 space-y-2.5 pb-2">
            <select
              value={browserTenderId}
              onChange={(event) => setBrowserTenderId(event.target.value)}
              aria-label="Saved tender for shared browser"
              className="w-full rounded-md border border-[#e1e7e2] bg-white px-2.5 py-2 text-[10px] text-[#35453b] outline-none"
            >
              {tenders.length ? tenders.map((tender) => (
                <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>
              )) : <option value="">No saved tenders</option>}
            </select>
            <div className="grid grid-cols-2 gap-2">
              <button type="button" onClick={() => void queueBrowserAction("open-source")} disabled={!browserState?.can_control || !browserState.connected || !selectedBrowserTender?.source_url || browserBusy} className="rounded-md bg-[#214e39] px-2 py-2 text-[10px] font-semibold text-white disabled:bg-[#aebdb2]">Open tender</button>
              <button type="button" onClick={() => void queueBrowserAction("inspect-page")} disabled={!browserState?.can_control || !browserState.connected || !browserTenderId || browserBusy} className="rounded-md border border-[#dce5dd] px-2 py-2 text-[10px] font-semibold text-[#52665a] disabled:opacity-50">Capture page</button>
            </div>
            <p className="text-[10px] leading-4 text-[#87928a]">Sign in or intervene in the visible Chromium window on the Local Agent computer, then capture the page. Gemini only receives safe text after separate consent.</p>
            {browserObservation && (
              <div className="rounded-lg border border-[#e7ece8] bg-[#fafcfa] p-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`text-[10px] font-semibold ${browserObservation.login_required || browserObservation.security_challenge_detected ? "text-[#936c2a]" : "text-[#56765f]"}`}>
                    {browserObservation.login_required ? "Login needed" : browserObservation.security_challenge_detected ? "Security challenge" : "Page captured"}
                  </span>
                  {browserObservation.page_title && <span className="truncate text-[10px] text-[#617168]">{browserObservation.page_title}</span>}
                </div>
                {browserScreenshotUrl && <img src={browserScreenshotUrl} alt="Private shared browser preview" className="mt-2 max-h-40 w-full rounded border border-[#e5ebe6] object-contain" />}
              </div>
            )}
          </div>
        </details>

        {error && (
          <div role="alert" className="m-4 rounded-lg border border-[#efd4d1] bg-[#fff7f6] px-4 py-3 text-xs text-[#8d3b34]">
            {error}
          </div>
        )}

        <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-6 md:px-8">
          {!conversationId ? (
            <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center text-center">
              <div className="mb-5 grid h-14 w-14 place-items-center rounded-2xl bg-[#e8f0e9] text-xl font-bold text-[#28583e]">B</div>
              <h1 className="text-2xl font-semibold tracking-tight text-[#24352b]">What would you like to work on?</h1>
              <p className="mt-3 max-w-lg text-sm leading-6 text-[#78847c]">Ask about company evidence or a saved tender. Start a conversation and attach source files from the company vault when you need them in context.</p>
              <button type="button" onClick={() => void createConversation()} className="mt-6 rounded-lg bg-[#214e39] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#183d2c]">Start a conversation</button>
            </div>
          ) : messages.length === 0 ? (
            <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center text-center">
              <h2 className="text-xl font-semibold text-[#24352b]">How can I help with this company?</h2>
              <p className="mt-2 text-sm text-[#78847c]">I can look up saved tender records and read documents in the selected company vault.</p>
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-7">
              {messages.map((message) => (
                <article key={message.id} className={message.role === "user" ? "ml-auto max-w-[88%]" : "mr-auto max-w-[96%]"}>
                  <div className="mb-1.5 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#8d9991]">
                    <span>{message.role === "user" ? "You" : "BidPilot · Gemini"}</span>
                    {message.details.status === "failed" && <span className="rounded bg-[#fff0ee] px-1.5 py-0.5 text-[#a4433b]">Unavailable</span>}
                  </div>
                  <div className={`rounded-2xl px-4 py-3.5 text-sm leading-6 ${message.role === "user" ? "rounded-tr-sm bg-[#eaf2eb] text-[#28392f]" : "rounded-tl-sm border border-[#e9eeea] bg-white text-[#36433b] shadow-[0_3px_14px_rgba(30,55,40,0.03)]"}`}>
                    <p className="whitespace-pre-wrap break-words">{message.content}</p>
                    {message.attachments.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-2 border-t border-black/5 pt-3">
                        {message.attachments.map((attachment) => (
                          <button key={attachment.id} type="button" onClick={() => void downloadDocument(attachment)} className="rounded-md border border-[#dce6de] bg-white/70 px-2.5 py-1 text-[10px] font-medium text-[#52675a] hover:bg-white">{attachment.filename} · Open</button>
                        ))}
                      </div>
                    )}
                  </div>
                  {message.role === "assistant" && message.details.activity?.length ? (
                    <div className="mt-3 space-y-1.5 border-l-2 border-[#d9e7dc] pl-3">
                      {message.details.activity.map((activity, index) => (
                        <p key={`${activity.tool}-${index}`} className="text-[11px] leading-4 text-[#748078]">
                          <span className="font-semibold text-[#61736a]">{activity.tool.replaceAll("_", " ")}</span> · {activity.summary}
                        </p>
                      ))}
                    </div>
                  ) : null}
                </article>
              ))}
              {working && (
                <div className="mr-auto rounded-xl border border-[#e7ece8] bg-white px-4 py-3 text-xs text-[#718077]">
                  Gemini is processing this request…
                </div>
              )}
            </div>
          )}
        </div>

        {execution && execution.status !== "completed" && (
          <div className="mx-auto mb-2 w-full max-w-3xl rounded-xl border border-[#e3eae4] bg-[#fbfdfb] px-3.5 py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-[11px] font-semibold capitalize text-[#425348]">Task {execution.status.replaceAll("_", " ")}</p>
                {execution.error_message && <p className="mt-1 text-[10px] text-[#9b4a42]">{execution.error_message}</p>}
                {execution.status === "running" && execution.pause_requested && <p className="mt-1 text-[10px] text-[#8a7036]">Pause requested; waiting for a safe checkpoint.</p>}
                {execution.status === "running" && execution.cancel_requested && <p className="mt-1 text-[10px] text-[#8a7036]">Cancel requested; waiting for a safe checkpoint.</p>}
              </div>
              <div className="flex gap-2">
                {(execution.status === "queued" || execution.status === "running") && <>
                  <button type="button" onClick={() => void controlExecution("pause")} disabled={execution.pause_requested} className="rounded-md border border-[#dce5dd] px-2.5 py-1.5 text-[10px] font-semibold text-[#52665a] disabled:opacity-50">Pause</button>
                  <button type="button" onClick={() => void controlExecution("cancel")} disabled={execution.cancel_requested} className="rounded-md border border-[#ead8d6] px-2.5 py-1.5 text-[10px] font-semibold text-[#9a4b43] disabled:opacity-50">Cancel</button>
                </>}
                {(execution.status === "paused" || execution.status === "interrupted") && <button type="button" onClick={() => void controlExecution("resume")} className="rounded-md bg-[#214e39] px-3 py-1.5 text-[10px] font-semibold text-white">Resume</button>}
                {execution.status === "failed" && <button type="button" onClick={() => void controlExecution("retry")} className="rounded-md bg-[#214e39] px-3 py-1.5 text-[10px] font-semibold text-white">Retry from checkpoint</button>}
                {(execution.status === "paused" || execution.status === "awaiting_user" || execution.status === "interrupted") && <button type="button" onClick={() => void controlExecution("cancel")} className="rounded-md border border-[#ead8d6] px-2.5 py-1.5 text-[10px] font-semibold text-[#9a4b43]">Cancel task</button>}
              </div>
            </div>
            {execution.status === "awaiting_user" && execution.pending_question && (
              <form onSubmit={(event) => { event.preventDefault(); if (userResponse.trim()) void controlExecution("resume", userResponse.trim()); }} className="mt-3 border-t border-[#e8eee9] pt-3">
                <p className="text-xs font-medium leading-5 text-[#46564c]">{execution.pending_question.question}</p>
                <p className="mt-1 text-[10px] text-[#8b958e]">Your answer will be sent to Google Gemini to continue this task.</p>
                {!!execution.pending_question.options.length && <div className="mt-2 flex flex-wrap gap-1.5">{execution.pending_question.options.map((option) => <button key={option} type="button" onClick={() => setUserResponse(option)} className="rounded-full border border-[#dce6de] bg-white px-2.5 py-1 text-[10px] text-[#5d6e62]">{option}</button>)}</div>}
                <div className="mt-2 flex gap-2"><input value={userResponse} onChange={(event) => setUserResponse(event.target.value)} maxLength={20_000} className="min-w-0 flex-1 rounded-md border border-[#dfe6e0] bg-white px-3 py-2 text-xs outline-none focus:border-[#aac3b1]" placeholder="Your answer"/><button type="submit" disabled={!userResponse.trim()} className="rounded-md bg-[#214e39] px-3 py-2 text-[10px] font-semibold text-white disabled:bg-[#aebdb2]">Continue</button></div>
              </form>
            )}
          </div>
        )}

        <div className="shrink-0 border-t border-[#e6ebe7] bg-white px-4 pb-4 pt-3 md:px-7">
          {attachments.length > 0 && (
            <div className="mx-auto mb-2 flex max-w-3xl flex-wrap gap-2">
              {attachments.map((attachment) => (
                <span key={attachment.id} className="inline-flex items-center gap-2 rounded-md border border-[#dce7de] bg-[#f7faf7] px-2.5 py-1.5 text-[10px] text-[#52645a]">
                  {attachment.filename}
                  <button type="button" onClick={() => setAttachments((current) => current.filter((item) => item.id !== attachment.id))} aria-label={`Remove ${attachment.filename}`} className="font-bold text-[#87938b] hover:text-[#9b433d]">×</button>
                </span>
              ))}
            </div>
          )}
          <form onSubmit={(event) => void sendMessage(event)} className="mx-auto max-w-3xl rounded-xl border border-[#dfe6e0] bg-white shadow-[0_5px_20px_rgba(28,50,36,0.05)] focus-within:border-[#aac3b1]">
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              disabled={!conversationId || !!activeConversation?.archived_at || taskOpen || working}
              rows={3}
              maxLength={20_000}
              placeholder={conversationId ? "Message BidPilot…" : "Start a conversation to begin"}
              className="block w-full resize-y bg-transparent px-4 py-3 text-sm leading-6 text-[#293a30] outline-none placeholder:text-[#a2aba5] disabled:cursor-not-allowed"
            />
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#eef1ee] px-3 py-2.5">
              <div className="flex items-center gap-2">
                <input ref={fileInput} type="file" multiple className="hidden" onChange={(event) => void uploadFiles(Array.from(event.target.files ?? []))} accept=".pdf,.docx,.xlsx,.png,.jpg,.jpeg" />
                <label className="sr-only" htmlFor="chat-upload-category">Document category</label>
                <select
                  id="chat-upload-category"
                  value={uploadCategory}
                  onChange={(event) => setUploadCategory(event.target.value as DocumentCategory)}
                  disabled={uploading || taskOpen || working}
                  className="max-w-36 rounded-md border border-[#e5ebe6] bg-white px-2 py-1.5 text-[10px] text-[#607067] outline-none"
                >
                  {documentCategories.map((category) => (
                    <option key={category} value={category}>{category.replaceAll("_", " ")}</option>
                  ))}
                </select>
                <button type="button" onClick={() => fileInput.current?.click()} disabled={!companyId || uploading || taskOpen || working} className="rounded-md border border-[#e5ebe6] px-2.5 py-1.5 text-[10px] font-semibold text-[#607067] hover:bg-[#f7faf7]">{uploading ? "Uploading…" : "Attach files"}</button>
                <span className="hidden text-[10px] text-[#9aa49d] sm:inline">Enter to send · Shift+Enter for a new line</span>
              </div>
              <button type="submit" disabled={!draft.trim() || !conversationId || !!activeConversation?.archived_at || !consent || taskOpen || working || uploading} className="rounded-md bg-[#214e39] px-3.5 py-2 text-[11px] font-semibold text-white hover:bg-[#183d2c] disabled:bg-[#aebdb2]">{working ? "Working…" : "Send"}</button>
              <div className="order-3 flex w-full flex-col gap-1 px-1 pt-1 text-[10px] leading-4 text-[#7e8982] sm:order-none sm:w-auto sm:max-w-[460px] sm:pt-0">
                <label className="flex cursor-pointer items-start gap-2">
                  <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} className="mt-0.5 accent-[#28583e]" />
                  Send this message, selected files, and conversation context to Google Gemini.
                </label>
                <label className="flex cursor-pointer items-start gap-2">
                  <input type="checkbox" checked={browserContextConsent} onChange={(event) => setBrowserContextConsent(event.target.checked)} className="mt-0.5 accent-[#28583e]" />
                  Also allow Gemini to read safe, redacted observations from the shared GeM browser for this task.
                </label>
              </div>
            </div>
          </form>
          <p className="mx-auto mt-2 max-w-3xl text-[10px] leading-4 text-[#98a29b]">Evidence tools read saved company and tender information; plans and checkpoints update only this task. BidPilot does not operate GeM or submit bids from this chat.</p>
        </div>
      </section>

      <aside className="hidden min-h-0 flex-col border-l border-[#e6ebe7] bg-white xl:flex">
        <section className="max-h-[48vh] shrink-0 overflow-y-auto border-b border-[#edf0ed] p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h2 className="text-xs font-semibold text-[#344239]">Shared browser</h2>
            <span className={`rounded-full px-2 py-1 text-[9px] font-semibold ${browserState?.connected ? "bg-[#e8f3e9] text-[#447650]" : "bg-[#f1f3f1] text-[#7d8981]"}`}>
              {browserState?.connected ? "Connected" : "Local Agent offline"}
            </span>
          </div>
          {browserState?.devices.length ? (
            <p className="mb-3 text-[10px] leading-4 text-[#758179]">
              {browserState.devices.map((device) => device.name).join(", ")}
            </p>
          ) : (
            <p className="mb-3 text-[10px] leading-4 text-[#8a958e]">Start Local Agent to connect its visible Chromium session.</p>
          )}
          <label htmlFor="shared-browser-tender" className="mb-1 block text-[9px] font-bold uppercase tracking-[0.12em] text-[#8c978f]">Saved tender</label>
          <select
            id="shared-browser-tender"
            value={browserTenderId}
            onChange={(event) => setBrowserTenderId(event.target.value)}
            className="w-full rounded-md border border-[#e1e7e2] bg-white px-2.5 py-2 text-[10px] text-[#35453b] outline-none focus:border-[#aac3b1]"
          >
            {tenders.length ? tenders.map((tender) => (
              <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>
            )) : <option value="">No saved tenders</option>}
          </select>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => void queueBrowserAction("open-source")}
              disabled={!browserState?.can_control || !browserState.connected || !selectedBrowserTender?.source_url || browserBusy}
              className="rounded-md bg-[#214e39] px-2 py-2 text-[10px] font-semibold text-white hover:bg-[#183d2c] disabled:bg-[#aebdb2]"
            >{browserBusy ? "Working…" : "Open tender"}</button>
            <button
              type="button"
              onClick={() => void queueBrowserAction("inspect-page")}
              disabled={!browserState?.can_control || !browserState.connected || !browserTenderId || browserBusy}
              className="rounded-md border border-[#dce5dd] px-2 py-2 text-[10px] font-semibold text-[#52665a] hover:bg-[#f7faf7] disabled:opacity-50"
            >Capture page</button>
          </div>
          <p className="mt-3 text-[10px] leading-4 text-[#8b968f]">
            Use the visible Chromium window on the computer running Local Agent to sign in or navigate. Playwright shares that persistent session. After intervening, capture the page again.
          </p>
          {browserState?.latest_job && ["queued", "in_progress"].includes(browserState.latest_job.status) && (
            <p className="mt-2 rounded-md bg-[#fff8e9] px-2 py-1.5 text-[10px] text-[#826a31]">
              {browserState.latest_job.status === "queued" ? "Waiting for Local Agent…" : "Browser capture in progress…"}
            </p>
          )}
          {browserObservation && (
            <div className="mt-3 space-y-2 border-t border-[#edf0ed] pt-3">
              <div className="flex flex-wrap gap-1.5">
                {browserObservation.login_required && <span className="rounded bg-[#fff2dc] px-2 py-1 text-[9px] font-semibold text-[#8c6824]">Login needed</span>}
                {browserObservation.security_challenge_detected && <span className="rounded bg-[#fff0ee] px-2 py-1 text-[9px] font-semibold text-[#9b4a42]">Security challenge</span>}
                {!browserObservation.login_required && !browserObservation.security_challenge_detected && <span className="rounded bg-[#edf4ee] px-2 py-1 text-[9px] font-semibold text-[#58765f]">Page captured</span>}
              </div>
              {browserObservation.page_title && <p className="text-[10px] font-semibold leading-4 text-[#4a5b50]">{browserObservation.page_title}</p>}
              {!browserObservation.login_required && !browserObservation.security_challenge_detected && browserObservation.tender_id && (
                <p className={`text-[9px] ${browserObservation.tender_identity_verified ? "text-[#54765d]" : "text-[#9b7040]"}`}>
                  {browserObservation.tender_identity_verified ? "Selected tender confirmed" : "Page does not yet match the selected tender"}
                </p>
              )}
              {browserObservation.current_url && <p className="break-all text-[9px] text-[#9aa39d]">{browserObservation.current_url}</p>}
              {browserScreenshotUrl ? (
                <img src={browserScreenshotUrl} alt="Private preview of the shared GeM browser" className="max-h-44 w-full rounded-md border border-[#e5ebe6] bg-[#f7f9f7] object-contain" />
              ) : <p className="rounded-md border border-dashed border-[#e0e7e1] px-2 py-3 text-center text-[9px] text-[#9aa39d]">No page preview yet</p>}
              {browserObservation.visible_text && !browserObservation.login_required && !browserObservation.security_challenge_detected && (
                <p className="line-clamp-5 text-[10px] leading-4 text-[#6f7d74]">{browserObservation.visible_text}</p>
              )}
              {!!browserObservation.visible_fields.length && (
                <p className="text-[9px] leading-4 text-[#8c978f]">Visible fields: {browserObservation.visible_fields.map((field) => field.label).join(", ")}</p>
              )}
              {(browserObservation.login_required || browserObservation.security_challenge_detected) && (
                <p className="text-[10px] leading-4 text-[#7b6a42]">Complete the login or challenge manually in Chromium, then choose Capture page. Gemini never receives credentials or the screenshot.</p>
              )}
              <p className="text-[9px] text-[#a0aaa3]">Captured {new Date(browserObservation.observed_at).toLocaleString()}</p>
            </div>
          )}
        </section>
        <section className="border-b border-[#edf0ed] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-xs font-semibold text-[#344239]">Agent activity</h2>
            <span className={`h-2 w-2 rounded-full ${working ? "animate-pulse bg-[#cb9a3c]" : "bg-[#9fb5a5]"}`} />
          </div>
          {working ? (
            <p className="text-[11px] leading-5 text-[#758179]">The current Gemini request is running. Completed tool calls will appear here with its response.</p>
          ) : latestActivity.length ? (
            <div className="space-y-3">
              {latestActivity.map((activity, index) => (
                <div key={`${activity.tool}-${index}`} className="flex gap-2.5">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#5c8a6d]" />
                  <div>
                    <p className="text-[11px] font-semibold capitalize text-[#46564c]">{activity.tool.replaceAll("_", " ")}</p>
                    <p className="mt-0.5 text-[10px] leading-4 text-[#8a958e]">{activity.summary}</p>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-[11px] leading-5 text-[#8a958e]">Actual tool calls and results appear here after Gemini responds.</p>
          )}
        </section>
        {execution?.plan.length ? (
          <section className="border-b border-[#edf0ed] p-4">
            <h2 className="mb-2 text-xs font-semibold text-[#344239]">Current plan</h2>
            <ol className="space-y-2">
              {execution.plan.map((step, index) => (
                <li key={`${step.title}-${index}`} className="flex gap-2 text-[10px] leading-4 text-[#65746a]">
                  <span className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full text-[9px] font-bold ${step.status === "completed" ? "bg-[#e2eee4] text-[#43724f]" : step.status === "in_progress" ? "bg-[#fff2d8] text-[#8b6a23]" : step.status === "blocked" ? "bg-[#fbe8e6] text-[#a34d45]" : "bg-[#f0f3f0] text-[#89948c]"}`}>{step.status === "completed" ? "✓" : index + 1}</span>
                  <span><span className="font-semibold text-[#4c5b51]">{step.title}</span>{step.rationale && <span className="block text-[#8b958e]">{step.rationale}</span>}</span>
                </li>
              ))}
            </ol>
          </section>
        ) : null}
        {execution?.events.length ? (
          <section className="max-h-56 overflow-y-auto border-b border-[#edf0ed] p-4">
            <h2 className="mb-2 text-xs font-semibold text-[#344239]">Execution history</h2>
            <ol className="space-y-2">
              {execution.events.slice(-10).reverse().map((event) => (
                <li key={event.id} className="flex gap-2 text-[10px] leading-4 text-[#738078]">
                  <span className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${event.status === "failed" ? "bg-[#bd665d]" : event.status === "running" || event.status === "pending" ? "bg-[#d4a447]" : "bg-[#7ca18a]"}`} />
                  <span><span className="font-semibold text-[#526258]">{event.kind.replaceAll(".", " ").replaceAll("_", " ")}</span>{typeof event.detail.tool === "string" ? ` · ${event.detail.tool.replaceAll("_", " ")}` : ""}{typeof event.detail.note === "string" ? ` · ${event.detail.note}` : ""}</span>
                </li>
              ))}
            </ol>
          </section>
        ) : null}
        <section className="min-h-0 flex-1 overflow-y-auto p-4">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-xs font-semibold text-[#344239]">Company files</h2>
              <p className="mt-1 text-[10px] text-[#939d96]">Select a saved file to attach it</p>
            </div>
            <span className="rounded-full bg-[#f0f4f0] px-2 py-1 text-[9px] font-semibold text-[#718078]">{documents.length}</span>
          </div>
          <div className="space-y-1.5">
            {documents.map((document) => {
              const selected = attachments.some((item) => item.id === document.id);
              return (
                <button key={document.id} type="button" onClick={() => toggleDocument(document)} disabled={!conversationId || taskOpen || working} className={`block w-full rounded-lg border px-2.5 py-2 text-left transition ${selected ? "border-[#bcd1c1] bg-[#f1f7f2]" : "border-[#edf0ed] hover:border-[#dce5dd] hover:bg-[#fafcfa]"}`}>
                  <span className="block truncate text-[10px] font-semibold text-[#4d5b52]">{document.filename}</span>
                  <span className="mt-1 block text-[9px] text-[#929d95]">{document.category.replaceAll("_", " ")} · {document.status.replaceAll("_", " ")}</span>
                </button>
              );
            })}
            {documents.length === 0 && <p className="rounded-lg border border-dashed border-[#e2e8e3] px-3 py-4 text-[10px] leading-4 text-[#8e9992]">No files are saved in this company vault yet. Upload a file from the message composer.</p>}
          </div>
        </section>
        <div className="border-t border-[#edf0ed] p-4 text-[10px] leading-4 text-[#929d95]">
          Source documents remain unverified until reviewed in Company Vault. Chat does not change Vault records.
        </div>
      </aside>
    </div>
  );
}
