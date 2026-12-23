"use client";

import { useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Field";
import { TextArea } from "@/components/ui/Inputs";
import { ApiError, api, upload } from "@/lib/api";
import { fileSize, type KnowledgeDoc, type SearchHit } from "@/lib/types";

const STATUS = {
  pending: { tone: "amber", label: "Waiting for approval" },
  approved: { tone: "green", label: "Approved — AI can use it" },
  rejected: { tone: "red", label: "Rejected — AI will not use it" },
} as const;

/** Show search highlights («word») as bold text without using HTML from the server. */
function Snippet({ text }: { text: string }) {
  const parts = text.split(/(«[^»]*»)/g);
  return (
    <p className="text-sm text-slate-700">
      {parts.map((p, i) => (p.startsWith("«") ? <mark key={i} className="bg-amber-100 font-semibold text-ink">{p.slice(1, -1)}</mark> : <span key={i}>{p}</span>))}
    </p>
  );
}

export function KnowledgeTab({ docs, canEdit, onChanged }: { docs: KnowledgeDoc[]; canEdit: boolean; onChanged: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [mode, setMode] = useState<"file" | "text">("file");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<Record<string, string>>({});
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function run(label: string, fn: () => Promise<unknown>, success?: string) {
    setBusy(label);
    setMessage(null);
    try {
      await fn();
      if (success) setMessage({ tone: "success", text: success });
      onChanged();
      return true;
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
      return false;
    } finally {
      setBusy(null);
    }
  }

  function onPick(file: File | undefined) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    if (title.trim()) form.append("title", title.trim());
    run("upload", () => upload("/api/knowledge/upload", form), `${file.name} added. Approve it so the AI can use it.`).then((ok) => {
      if (input.current) input.current.value = "";
      if (ok) setTitle("");
    });
  }

  async function addText() {
    const ok = await run("text", () => api("/api/knowledge/text", { method: "POST", body: { title: title.trim(), content: text } }), "Text added. Approve it so the AI can use it.");
    if (ok) {
      setTitle("");
      setText("");
    }
  }

  async function togglePreview(id: string) {
    if (preview[id] !== undefined) {
      setPreview(({ [id]: _, ...rest }) => rest);
      return;
    }
    try {
      const d = await api<{ preview: string }>(`/api/knowledge/${id}`);
      setPreview((p) => ({ ...p, [id]: d.preview }));
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Could not load the text." });
    }
  }

  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    try {
      const r = await api<{ results: SearchHit[] }>(`/api/knowledge/search?q=${encodeURIComponent(query.trim())}&include_unapproved=true`);
      setHits(r.results);
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Search failed." });
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <Alert tone="info">
        Add your menu, price list, FAQs, policies or company profile. Your AI marketing team will only read documents you approve.
      </Alert>
      {message && <Alert tone={message.tone}>{message.text}</Alert>}

      {canEdit && (
        <Card title="Add knowledge">
          <div className="mb-4 flex gap-2" role="group" aria-label="How to add">
            {(["file", "text"] as const).map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={mode === m}
                onClick={() => setMode(m)}
                className={`min-h-10 rounded-full px-4 text-sm ${mode === m ? "bg-brand-500 text-white" : "bg-slate-100"}`}
              >
                {m === "file" ? "Upload a file" : "Type or paste text"}
              </button>
            ))}
          </div>
          <div className="flex flex-col gap-3">
            <TextField label={mode === "file" ? "Title (optional)" : "Title"} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
            {mode === "file" ? (
              <>
                <input ref={input} id="knowledge-file" type="file" className="sr-only" accept=".pdf,.docx,.txt,.md,.csv" onChange={(e) => onPick(e.target.files?.[0])} />
                <Button type="button" loading={busy === "upload"} onClick={() => input.current?.click()}>
                  Choose PDF, Word or text file
                </Button>
                <p className="text-xs text-muted">Scanned PDFs (photos of pages) cannot be read yet.</p>
              </>
            ) : (
              <>
                <TextArea label="Text" rows={8} maxLength={200000} value={text} onChange={(e) => setText(e.target.value)} />
                <Button type="button" loading={busy === "text"} disabled={!title.trim() || text.trim().length < 20} onClick={addText}>
                  Add text
                </Button>
              </>
            )}
          </div>
        </Card>
      )}

      {docs.length > 0 && (
        <form onSubmit={search} className="flex gap-2" role="search">
          <label htmlFor="kb-search" className="sr-only">
            Search knowledge
          </label>
          <input
            id="kb-search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search your knowledge…"
            maxLength={200}
            className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-300 px-3 text-base sm:text-sm"
          />
          <Button type="submit" variant="secondary">
            Search
          </Button>
        </form>
      )}
      {hits && (
        <Card title={`${hits.length} result${hits.length === 1 ? "" : "s"}`} actions={<Button variant="ghost" onClick={() => setHits(null)}>Close</Button>}>
          <ul className="flex flex-col gap-3">
            {hits.map((h) => (
              <li key={`${h.document_id}-${h.position}`}>
                <p className="text-sm font-medium">{h.title}</p>
                <Snippet text={h.snippet} />
              </li>
            ))}
            {hits.length === 0 && <li className="text-sm text-muted">Nothing found.</li>}
          </ul>
        </Card>
      )}

      {docs.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-muted">No knowledge added yet.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {docs.map((d) => {
            const st = STATUS[d.approval_status];
            return (
              <li key={d.id} className="rounded-xl border border-slate-200 bg-surface p-4">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <p className="truncate font-medium">{d.title}</p>
                    <p className="text-xs text-muted">
                      {d.source === "text" ? "Typed text" : d.filename} · {fileSize(d.size_bytes)} · {d.char_count.toLocaleString()} characters
                    </p>
                  </div>
                  <Badge tone={st.tone}>{st.label}</Badge>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button variant="ghost" onClick={() => togglePreview(d.id)} aria-expanded={preview[d.id] !== undefined}>
                    {preview[d.id] !== undefined ? "Hide text" : "Read text"}
                  </Button>
                  {d.source === "upload" && (
                    <a href={`/api/knowledge/${d.id}/file`} className="inline-flex min-h-10 items-center rounded-lg px-3 text-sm font-medium text-brand-400 hover:bg-brand-50">
                      Download
                    </a>
                  )}
                  {canEdit && d.approval_status !== "approved" && (
                    <Button variant="secondary" loading={busy === `ok-${d.id}`} onClick={() => run(`ok-${d.id}`, () => api(`/api/knowledge/${d.id}/review`, { method: "POST", body: { decision: "approved" } }), "Approved.")}>
                      Approve
                    </Button>
                  )}
                  {canEdit && d.approval_status !== "rejected" && (
                    <Button variant="ghost" loading={busy === `no-${d.id}`} onClick={() => run(`no-${d.id}`, () => api(`/api/knowledge/${d.id}/review`, { method: "POST", body: { decision: "rejected" } }), "Rejected.")}>
                      Reject
                    </Button>
                  )}
                  {canEdit &&
                    (confirmDelete === d.id ? (
                      <Button variant="danger" loading={busy === `del-${d.id}`} onClick={() => run(`del-${d.id}`, () => api(`/api/knowledge/${d.id}`, { method: "DELETE" }), "Deleted.").then(() => setConfirmDelete(null))}>
                        Confirm delete
                      </Button>
                    ) : (
                      <Button variant="ghost" onClick={() => setConfirmDelete(d.id)}>
                        Delete
                      </Button>
                    ))}
                </div>
                {preview[d.id] !== undefined && (
                  <pre className="mt-3 max-h-80 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-sans text-sm">{preview[d.id] || "(no text)"}</pre>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
