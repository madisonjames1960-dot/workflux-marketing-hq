"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField, TextField } from "@/components/ui/Field";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";

type Member = { id: string; user_id: string; full_name: string; email: string; role: string; status: string };
type Invitation = { id: string; email: string; role: string; expires_at: string; expired: boolean };

const ROLE_OPTIONS = [
  { value: "viewer", label: "Viewer — can look, cannot change" },
  { value: "member", label: "Member — creates content, runs AI tasks" },
  { value: "admin", label: "Admin — manages team and settings" },
  { value: "owner", label: "Owner — full control incl. billing" },
];

export default function TeamPage() {
  const { session, refresh } = useSession();
  const router = useRouter();
  const me = session!.organizations.find((o) => o.id === session!.current_organization_id)!;
  const canManage = me.role === "owner" || me.role === "admin";
  const verified = session!.user.email_verified;
  const roleOptions = me.role === "owner" ? ROLE_OPTIONS : ROLE_OPTIONS.filter((r) => r.value !== "owner");

  const [members, setMembers] = useState<Member[] | null>(null);
  const [invites, setInvites] = useState<Invitation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("member");
  const [inviteLink, setInviteLink] = useState<string | null>(null);
  const [invitedEmail, setInvitedEmail] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setMembers(await api<Member[]>("/api/members"));
      if (canManage) setInvites(await api<Invitation[]>("/api/invitations"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load the team");
    }
  }, [canManage]);

  useEffect(() => {
    load();
  }, [load]);

  async function act(fn: () => Promise<unknown>, success: string) {
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(success);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work");
    }
  }

  async function invite(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setInviteLink(null);
    setError(null);
    setNotice(null);
    try {
      const r = await api<{ invite_token: string; email: string }>("/api/invitations", {
        method: "POST",
        body: { email: inviteEmail, role: inviteRole },
      });
      setInviteLink(`${window.location.origin}/invite?token=${encodeURIComponent(r.invite_token)}`);
      setInvitedEmail(r.email);
      setInviteEmail("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the invitation");
    } finally {
      setBusy(false);
    }
  }

  if (!members) return error ? <Alert tone="error">{error}</Alert> : <PageSpinner label="Loading team" />;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">Team</h1>
        <p className="mt-1 text-sm text-muted">People who can work in {me.name}.</p>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}

      {canManage && (
        <Card title="Invite someone" description="They get a link that only works for this email, for 7 days.">
          {!verified && (
            <div className="mb-4">
              <Alert tone="warning">Confirm your own email address first (see the link we sent you), then you can invite people.</Alert>
            </div>
          )}
          <form onSubmit={invite} className="grid gap-4 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
            <TextField label="Email" type="email" required value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} />
            <SelectField label="Role" options={roleOptions} value={inviteRole} onChange={(e) => setInviteRole(e.target.value)} />
            <Button type="submit" loading={busy} disabled={!verified}>
              Create invite
            </Button>
          </form>
          {inviteLink && (
            <div className="mt-4 flex flex-col gap-2">
              <Alert tone="success">
                Invitation emailed to {invitedEmail}. You can also copy the link below and send it another way
                (for example WhatsApp). It is shown only once.
              </Alert>
              <div className="flex flex-col gap-2 sm:flex-row">
                <input readOnly value={inviteLink} aria-label="Invitation link" className="min-h-11 flex-1 rounded-lg border border-slate-300 bg-slate-50 px-3 text-sm" />
                <Button variant="secondary" type="button" onClick={() => navigator.clipboard.writeText(inviteLink).then(() => setNotice("Link copied"))}>
                  Copy link
                </Button>
              </div>
            </div>
          )}
        </Card>
      )}

      <Card title={`Members (${members.length})`}>
        <ul className="divide-y divide-slate-100">
          {members.map((m) => {
            const isMe = m.user_id === session!.user.id;
            const canEdit = canManage && !isMe && (m.role !== "owner" || me.role === "owner");
            return (
              <li key={m.id} className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">
                    {m.full_name} {isMe && <span className="text-muted">(you)</span>}
                  </p>
                  <p className="truncate text-xs text-muted">{m.email}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {m.status !== "active" && <Badge tone="amber">{m.status}</Badge>}
                  {canEdit ? (
                    <select
                      aria-label={`Role for ${m.full_name}`}
                      value={m.role}
                      onChange={(e) =>
                        act(() => api(`/api/members/${m.id}`, { method: "PATCH", body: { role: e.target.value } }), "Role updated")
                      }
                      className="min-h-10 rounded-lg border border-slate-300 bg-surface px-2 text-sm capitalize"
                    >
                      {roleOptions.map((r) => (
                        <option key={r.value} value={r.value}>
                          {r.value}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <Badge tone="brand">{m.role}</Badge>
                  )}
                  {canEdit && (
                    <Button
                      variant="secondary"
                      onClick={() =>
                        act(
                          () =>
                            api(`/api/members/${m.id}`, {
                              method: "PATCH",
                              body: { status: m.status === "active" ? "disabled" : "active" },
                            }),
                          m.status === "active" ? "Access turned off" : "Access turned on",
                        )
                      }
                    >
                      {m.status === "active" ? "Turn off" : "Turn on"}
                    </Button>
                  )}
                  {canEdit && (
                    <Button
                      variant="ghost"
                      className="text-red-700 hover:bg-red-50"
                      onClick={() => {
                        if (confirm(`Remove ${m.full_name} from ${me.name}?`))
                          act(() => api(`/api/members/${m.id}`, { method: "DELETE" }), "Member removed");
                      }}
                    >
                      Remove
                    </Button>
                  )}
                  {isMe && (
                    <Button
                      variant="ghost"
                      onClick={async () => {
                        if (!confirm(`Leave ${me.name}? You will lose access to it.`)) return;
                        try {
                          await api(`/api/members/${m.id}`, { method: "DELETE" });
                          const s = await refresh();
                          router.replace(s ? "/select-organization" : "/login");
                        } catch (e) {
                          setError(e instanceof ApiError ? e.message : "Could not leave");
                        }
                      }}
                    >
                      Leave
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </Card>

      {canManage && invites.length > 0 && (
        <Card title="Open invitations">
          <ul className="divide-y divide-slate-100">
            {invites.map((i) => (
              <li key={i.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-sm font-medium">{i.email}</p>
                  <p className="text-xs text-muted">
                    {i.role} · {i.expired ? "expired" : `expires ${new Date(i.expires_at).toLocaleDateString()}`}
                  </p>
                </div>
                <Button
                  variant="secondary"
                  onClick={() => act(() => api(`/api/invitations/${i.id}`, { method: "DELETE" }), "Invitation cancelled")}
                >
                  Cancel
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
