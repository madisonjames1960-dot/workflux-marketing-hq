"use client";

import Link from "next/link";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { SaveButtons } from "@/components/ai/JobList";
import { WorkView } from "@/components/ai/WorkView";
import { ShareFromOutput } from "@/components/social/ShareButtons";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { STATUS_LABEL, type AIJob } from "@/lib/aiTypes";
import type { ChatEmployee, ChatMessage, ChatSettings, ChatThread, ThreadView } from "@/lib/chatTypes";

const POLL_MS = 2500;

function initials(name: string | null) {
  return (name ?? "?").split(" ")[0].slice(0, 1).toUpperCase();
}

function isLive(m: ChatMessage) {
  return !!m.job && (m.job.status === "queued" || m.job.status === "running");
}

/** The @word being typed at the cursor, if any. */
function mentionAt(text: string, cursor: number): { start: number; query: string } | null {
  const before = text.slice(0, cursor);
  const m = /(^|\s)@([\w&]*)$/.exec(before);
  if (!m) return null;
  return { start: cursor - m[2].length - 1, query: m[2].toLowerCase() };
}

export default function TeamChatPage() {
  const [settings, setSettings] = useState<ChatSettings | null>(null);
  const [threads, setThreads] = useState<ChatThread[] | null>(null);
  const [everyone, setEveryone] = useState(false);
  const [current, setCurrent] = useState<string | null>(null);
  const [view, setView] = useState<ThreadView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showList, setShowList] = useState(false);
  const [showSettings, setShowSettings] = useState(false);

  const loadThreads = useCallback(async (keep?: string | null) => {
    const list = await api<ChatThread[]>(`/api/chat/threads${everyone ? "?everyone=true" : ""}`);
    setThreads(list);
    setCurrent((c) => keep ?? c ?? list[0]?.id ?? null);
    return list;
  }, [everyone]);

  useEffect(() => {
    (async () => {
      try {
        setSettings(await api<ChatSettings>("/api/chat/settings"));
        await loadThreads();
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "Could not open Team Chat.");
      }
    })();
  }, [loadThreads]);

  async function newChat() {
    try {
      const t = await api<ChatThread>("/api/chat/threads", { method: "POST", body: {} });
      await loadThreads(t.id);
      setCurrent(t.id);
      setShowList(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start a chat.");
    }
  }

  if (error && !settings) return <Alert tone="error">{error}</Alert>;
  if (!settings || !threads) return <PageSpinner />;

  const list = (
    <ThreadList
      threads={threads}
      current={current}
      canManage={settings.can_manage}
      everyone={everyone}
      onEveryone={setEveryone}
      onPick={(id) => {
        setCurrent(id);
        setShowList(false);
      }}
    />
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Team Chat</h1>
          <p className="mt-1 text-sm text-muted">
            Tell your AI team what you need. Type <strong>@</strong> to talk to one person, or just write and Ade, your
            Marketing Director, will share out the work.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" className="lg:hidden" onClick={() => setShowList((v) => !v)} aria-expanded={showList}>
            Chats
          </Button>
          {settings.can_manage && (
            <Button variant="secondary" onClick={() => setShowSettings((v) => !v)} aria-expanded={showSettings}>
              Settings
            </Button>
          )}
          {settings.can_chat && <Button onClick={newChat}>New chat</Button>}
        </div>
      </div>

      {error && <Alert tone="error">{error}</Alert>}
      {showSettings && settings.can_manage && <SettingsPanel settings={settings} onSaved={setSettings} />}
      {!settings.can_chat && (
        <Alert tone="info">You can read Team Chat, but only the owner or an admin can let you send instructions.</Alert>
      )}

      <div className="grid gap-4 lg:grid-cols-[240px_1fr]">
        <aside className={`${showList ? "block" : "hidden"} lg:block`}>{list}</aside>
        <section className="min-w-0">
          {current ? (
            <Conversation
              key={current}
              threadId={current}
              employees={settings.employees}
              view={view}
              setView={setView}
              onChanged={() => loadThreads(current)}
            />
          ) : (
            <EmptyState canChat={settings.can_chat} onStart={newChat} />
          )}
        </section>
      </div>
    </div>
  );
}

function EmptyState({ canChat, onStart }: { canChat: boolean; onStart: () => void }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-slate-300 bg-surface px-6 py-12 text-center">
      <p className="text-base font-semibold">Your AI team is ready</p>
      <p className="max-w-md text-sm text-muted">
        Try: “Plan a Christmas promo and write 3 Instagram posts”, or “@Amaka write a blog post about our new menu”.
      </p>
      {canChat && <Button onClick={onStart}>Start a chat</Button>}
    </div>
  );
}

function ThreadList({ threads, current, canManage, everyone, onEveryone, onPick }: {
  threads: ChatThread[];
  current: string | null;
  canManage: boolean;
  everyone: boolean;
  onEveryone: (v: boolean) => void;
  onPick: (id: string) => void;
}) {
  return (
    <div className="flex flex-col gap-2">
      {canManage && (
        <label className="flex items-center gap-2 px-1 text-xs text-muted">
          <input type="checkbox" checked={everyone} onChange={(e) => onEveryone(e.target.checked)} />
          Show everyone&apos;s chats
        </label>
      )}
      {threads.length === 0 ? (
        <p className="px-1 text-sm text-muted">No chats yet.</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {threads.map((t) => (
            <li key={t.id}>
              <button
                type="button"
                onClick={() => onPick(t.id)}
                aria-current={t.id === current ? "true" : undefined}
                className={`w-full rounded-lg px-3 py-2 text-left text-sm ${t.id === current ? "bg-brand-50 text-brand-300" : "hover:bg-slate-100"}`}
              >
                <span className="block truncate font-medium">{t.title}</span>
                <span className="block text-xs text-muted">
                  {t.mine ? "You" : t.owner_name} · {new Date(t.last_message_at).toLocaleString()}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Conversation({ threadId, employees, view, setView, onChanged }: {
  threadId: string;
  employees: ChatEmployee[];
  view: ThreadView | null;
  setView: (v: ThreadView | null | ((p: ThreadView | null) => ThreadView | null)) => void;
  onChanged: () => void;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [picker, setPicker] = useState<{ start: number; query: string } | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const lastCount = useRef(0);
  const pendingCursor = useRef<number | null>(null);

  // After picking someone from the @ list, put the cursor right after their name.
  useLayoutEffect(() => {
    if (pendingCursor.current === null) return;
    const pos = pendingCursor.current;
    pendingCursor.current = null;
    inputRef.current?.focus();
    inputRef.current?.setSelectionRange(pos, pos);
  }, [text]);

  const load = useCallback(async () => {
    const v = await api<ThreadView>(`/api/chat/threads/${threadId}`);
    setView(v);
    return v;
  }, [threadId, setView]);

  useEffect(() => {
    setView(null);
    load().catch((e) => setErr(e instanceof ApiError ? e.message : "Could not load this chat."));
  }, [load, setView]);

  // Keep checking while a reply or a task is in progress.
  const live = !!view && (view.thinking || view.messages.some(isLive));
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => load().catch(() => undefined), POLL_MS);
    return () => clearInterval(t);
  }, [live, load]);

  useEffect(() => {
    const n = view?.messages.length ?? 0;
    if (n !== lastCount.current) {
      lastCount.current = n;
      endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [view]);

  const allowed = useMemo(() => employees.filter((e) => e.chat_allowed), [employees]);
  const matches = picker
    ? allowed
        .filter((e) =>
          [e.name, e.code, e.title.replace(/ /g, ""), ...e.title.split(" ")].some((s) => s.toLowerCase().startsWith(picker.query)),
        )
        .slice(0, 8)
    : [];

  function onType(value: string, cursor: number) {
    setText(value);
    setPicker(mentionAt(value, cursor));
  }

  function pick(e: ChatEmployee) {
    if (!picker) return;
    const cursor = picker.start + 1 + picker.query.length;
    const next = `${text.slice(0, picker.start)}@${e.name} ${text.slice(cursor)}`;
    pendingCursor.current = picker.start + e.name.length + 2;
    setText(next);
    setPicker(null);
  }

  async function send() {
    const body = text.trim();
    if (!body || busy) return;
    setBusy(true);
    setErr(null);
    try {
      setView(await api<ThreadView>(`/api/chat/threads/${threadId}/messages`, { method: "POST", body: { text: body } }));
      setText("");
      setPicker(null);
      onChanged();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Could not send.");
    } finally {
      setBusy(false);
    }
  }

  async function act(path: string) {
    setErr(null);
    try {
      setView(await api<ThreadView>(path, { method: "POST" }));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "That did not work.");
    }
  }

  if (!view) return err ? <Alert tone="error">{err}</Alert> : <PageSpinner />;
  const lastUser = [...view.messages].reverse().find((m) => m.role === "user");
  const mention = lastUser?.data.mentions?.[0];
  const speaker = employees.find((e) => e.code === (mention ?? "director"));

  return (
    <div className="flex min-h-[60vh] flex-col rounded-xl border border-slate-200 bg-surface shadow-sm">
      <ol className="flex flex-1 flex-col gap-4 overflow-y-auto p-4" aria-live="polite">
        {view.messages.length === 0 && (
          <li className="py-8 text-center text-sm text-muted">Say what you need. Your AI team will reply here.</li>
        )}
        {view.messages.map((m) => (
          <MessageItem key={m.id} m={m} canAct={view.can_write} onAct={act} />
        ))}
        {view.thinking && (
          <li className="flex items-center gap-2 text-sm text-muted">
            <Avatar name={speaker?.name ?? "Ade"} />
            <span className="animate-pulse">{speaker?.name ?? "Ade"} is thinking…</span>
          </li>
        )}
        <div ref={endRef} />
      </ol>

      {err && (
        <div className="px-4 pb-2">
          <Alert tone="error">{err}</Alert>
        </div>
      )}

      {view.can_write ? (
        <div className="relative border-t border-slate-100 p-3">
          {picker && matches.length > 0 && (
            <ul role="listbox" aria-label="AI employees" className="absolute bottom-full left-3 right-3 mb-2 max-h-64 overflow-y-auto rounded-lg border border-slate-200 bg-surface p-1 shadow-lg">
              {matches.map((e) => (
                <li key={e.code}>
                  <button
                    type="button"
                    role="option"
                    aria-selected="false"
                    onMouseDown={(ev) => {
                      ev.preventDefault();
                      pick(e);
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-sm hover:bg-brand-50"
                  >
                    <Avatar name={e.name} />
                    <span>
                      <span className="font-medium">{e.name}</span> <span className="text-muted">· {e.title}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              send();
            }}
          >
            <label htmlFor="chat-input" className="sr-only">
              Message your AI team
            </label>
            <textarea
              id="chat-input"
              ref={inputRef}
              rows={2}
              maxLength={2000}
              value={text}
              placeholder="Message your team… type @ to pick someone"
              onChange={(e) => onType(e.target.value, e.target.selectionStart ?? e.target.value.length)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  if (picker && matches[0]) pick(matches[0]);
                  else send();
                }
                if (e.key === "Escape") setPicker(null);
              }}
              className="min-h-11 flex-1 resize-none rounded-lg border border-slate-300 px-3 py-2 text-base sm:text-sm"
            />
            <Button type="submit" loading={busy} disabled={!text.trim() || view.thinking}>
              Send
            </Button>
          </form>
          <p className="mt-1 text-xs text-muted">Your team only drafts. Nothing is posted or sent without your approval.</p>
        </div>
      ) : (
        <p className="border-t border-slate-100 p-3 text-sm text-muted">You are reading someone else&apos;s chat.</p>
      )}
    </div>
  );
}

function Avatar({ name }: { name: string | null }) {
  return (
    <span aria-hidden className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-brand-500 to-accent-500 text-xs font-bold text-white">
      {initials(name)}
    </span>
  );
}

function MessageItem({ m, canAct, onAct }: { m: ChatMessage; canAct: boolean; onAct: (path: string) => void }) {
  if (m.role === "user") {
    const failed = m.job?.status === "failed";
    return (
      <li className="flex flex-col items-end gap-1">
        <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-brand-500 px-4 py-2 text-sm text-white">{m.body}</p>
        {failed && <span className="text-xs text-red-700">Your team could not answer: {m.job?.error}</span>}
      </li>
    );
  }
  if (m.kind === "note") {
    return (
      <li>
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">{m.body}</p>
      </li>
    );
  }
  const name = m.employee_name?.split(" · ")[0] ?? "Team";
  return (
    <li className="flex gap-2">
      <Avatar name={name} />
      <div className="min-w-0 flex-1">
        <p className="text-xs font-semibold text-muted">{m.employee_name ?? "Team"}</p>
        {m.kind === "text" && <p className="mt-1 whitespace-pre-wrap break-words text-sm">{m.body}</p>}
        {m.kind === "plan" && <PlanCard m={m} canAct={canAct} onAct={onAct} />}
        {m.kind === "task" && <TaskCard m={m} canAct={canAct} onAct={onAct} />}
      </div>
    </li>
  );
}

function PlanCard({ m, canAct, onAct }: { m: ChatMessage; canAct: boolean; onAct: (path: string) => void }) {
  return (
    <div className="mt-1 rounded-lg border border-brand-100 bg-brand-50/50 p-3 text-sm">
      <p>{m.body}</p>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        {(m.data.tasks ?? []).map((t, i) => (
          <li key={i}>
            <strong>{t.label}</strong>
            {typeof t.inputs.topic === "string" && <span className="text-muted"> — {t.inputs.topic}</span>}
          </li>
        ))}
      </ul>
      {m.status === "waiting" && canAct ? (
        <div className="mt-3 flex gap-2">
          <Button onClick={() => onAct(`/api/chat/messages/${m.id}/start`)}>Start</Button>
          <Button variant="secondary" onClick={() => onAct(`/api/chat/messages/${m.id}/cancel`)}>
            Cancel
          </Button>
        </div>
      ) : (
        <p className="mt-2">
          <Badge tone={m.status === "started" ? "green" : "neutral"}>
            {m.status === "started" ? "Started" : m.status === "cancelled" ? "Cancelled" : "Waiting for the owner"}
          </Badge>
        </p>
      )}
    </div>
  );
}

function TaskCard({ m, canAct, onAct }: { m: ChatMessage; canAct: boolean; onAct: (path: string) => void }) {
  const [open, setOpen] = useState(true);
  const job = m.job;
  const label = job ? STATUS_LABEL[job.status] : null;
  return (
    <div className="mt-1 rounded-lg border border-slate-200 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold">{m.body}</p>
        <div className="flex items-center gap-2">
          {label && <Badge tone={label.tone}>{label.text}</Badge>}
          {job && isLive(m) && canAct && (
            <button type="button" className="text-xs font-semibold text-red-700 underline" onClick={() => onAct(`/api/chat/messages/${m.id}/cancel`)}>
              Cancel
            </button>
          )}
          {job?.status === "succeeded" && (
            <button type="button" className="text-xs font-semibold text-brand-400" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
              {open ? "Hide" : "Show"}
            </button>
          )}
        </div>
      </div>
      {job?.status === "failed" && <p className="mt-1 text-sm text-red-700">{job.error}</p>}
      {job?.status === "succeeded" && job.output && open && (
        <div className="mt-3">
          <WorkView output={job.output} />
          <ShareFromOutput output={job.output} />
          <SaveButtons job={{ ...(job as AIJob), attempts: 0, kind: "employee_task", parent_job_id: null, input: null }} />
          <p className="mt-2 text-xs">
            <Link href="/tasks" className="text-brand-400 underline">
              Open in Tasks
            </Link>
          </p>
        </div>
      )}
    </div>
  );
}

function SettingsPanel({ settings, onSaved }: { settings: ChatSettings; onSaved: (s: ChatSettings) => void }) {
  const [members, setMembers] = useState(settings.members_can_chat);
  const [limit, setLimit] = useState(settings.auto_start_limit_usd);
  const [blocked, setBlocked] = useState<string[]>(settings.blocked_employees);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const s = await api<ChatSettings>("/api/chat/settings", {
        method: "PUT",
        body: { members_can_chat: members, auto_start_limit_usd: Number(limit).toFixed(2), blocked_employees: blocked },
      });
      onSaved(s);
      setMsg({ tone: "success", text: "Saved." });
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof ApiError ? e.message : "Could not save." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-surface p-4 shadow-sm">
      <h2 className="text-base font-semibold">Team Chat settings</h2>
      <label className="flex items-start gap-3 text-sm">
        <input type="checkbox" className="mt-1" checked={members} onChange={(e) => setMembers(e.target.checked)} />
        <span>
          <strong>Let team members use the chat.</strong>
          <span className="block text-muted">Owners and admins can always chat. Viewers can never send instructions.</span>
        </span>
      </label>
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-semibold">Start work by itself when it costs less than (USD)</span>
        <input
          type="number"
          min={0}
          max={5}
          step={0.05}
          value={limit}
          onChange={(e) => setLimit(e.target.value)}
          className="min-h-11 w-32 rounded-lg border border-slate-300 px-3"
        />
        <span className="text-muted">Bigger jobs show a plan and wait for you to press Start. Use 0 to always confirm.</span>
      </label>
      <fieldset className="flex flex-col gap-2 text-sm">
        <legend className="mb-1 font-semibold">Who can take orders from the chat</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {settings.employees.map((e) => (
            <label key={e.code} className="flex items-center gap-2">
              <input
                type="checkbox"
                disabled={!e.team_enabled}
                checked={e.team_enabled && !blocked.includes(e.code)}
                onChange={(ev) => setBlocked((b) => (ev.target.checked ? b.filter((c) => c !== e.code) : [...b, e.code]))}
              />
              <span>
                {e.name} · {e.title}
                {!e.team_enabled && <span className="text-muted"> (switched off in AI Employees)</span>}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      <div>
        <Button onClick={save} loading={busy}>
          Save settings
        </Button>
      </div>
    </div>
  );
}
