"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  apiRequest,
  Company,
  CompanyInvitation,
  CompanyMember,
  CompanyRole,
} from "@/lib/api";

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export default function TeamWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [members, setMembers] = useState<CompanyMember[]>([]);
  const [invitations, setInvitations] = useState<CompanyInvitation[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Exclude<CompanyRole, "owner">>("viewer");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<Exclude<CompanyRole, "owner">>("viewer");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputClass =
    "w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-xs text-ink outline-none focus:border-forest";

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
    }
  }, [companies, companyId]);

  const loadMembers = useCallback(async () => {
    if (!companyId) {
      setMembers([]);
      setInvitations([]);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [nextMembers, nextInvitations] = await Promise.all([
        apiRequest<CompanyMember[]>(`/companies/${companyId}/members`),
        apiRequest<CompanyInvitation[]>(`/companies/${companyId}/invitations`),
      ]);
      setMembers(nextMembers);
      setInvitations(nextInvitations);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    setMembers([]);
    void loadMembers();
  }, [loadMembers]);

  async function addMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<CompanyMember>(`/companies/${companyId}/members`, {
        method: "POST",
        body: JSON.stringify({ email, role }),
      });
      setEmail("");
      await loadMembers();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function removeMember(userId: string) {
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/companies/${companyId}/members/${userId}`, {
        method: "DELETE",
      });
      await loadMembers();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function sendInvitation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<CompanyInvitation>(`/companies/${companyId}/invitations`, {
        method: "POST",
        body: JSON.stringify({ email: inviteEmail, role: inviteRole }),
      });
      setInviteEmail("");
      await loadMembers();
    } catch (cause) {
      setError(messageFrom(cause));
      await loadMembers();
    } finally {
      setBusy(false);
    }
  }

  async function revokeInvitation(invitationId: string) {
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<CompanyInvitation>(
        `/companies/${companyId}/invitations/${invitationId}/revoke`,
        { method: "POST" },
      );
      await loadMembers();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="mb-6 flex flex-col justify-between gap-4 md:flex-row md:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">Company team</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">Manage authorized members.</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
            Add existing BidPilot accounts or email an expiring invitation to a new teammate.
            Membership is company-scoped; only owners can grant or remove admin roles.
          </p>
        </div>
        <select className={`${inputClass} md:w-64`} value={companyId} onChange={(event) => setCompanyId(event.target.value)} aria-label="Select company">
          <option value="">Select a company</option>
          {companies.map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </select>
      </div>

      {error && <div role="alert" className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]">{error}</div>}
      {loading && <p className="mb-4 text-xs text-[#78857e]">Loading company members…</p>}
      {companyId && (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
          <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
            <h2 className="text-sm font-semibold text-ink">Company members</h2>
            <div className="mt-4 divide-y divide-[#edf1ee]">
              {members.map((member) => (
                <div key={member.id} className="flex items-center justify-between gap-3 py-3 first:pt-0">
                  <div>
                    <p className="text-xs font-medium text-ink">{member.full_name}</p>
                    <p className="mt-1 text-[10px] text-[#87938c]">{member.email}</p>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="rounded-full bg-[#f0f3f1] px-2.5 py-1 text-[9px] font-medium text-[#65736c]">{member.role}</span>
                    {member.role !== "owner" && (
                      <button className="text-[9px] font-semibold text-[#9b5b47] hover:underline" onClick={() => void removeMember(member.user_id)} disabled={busy}>Remove</button>
                    )}
                  </div>
                </div>
              ))}
              {!members.length && <p className="text-xs text-[#87938c]">No members could be listed for this workspace.</p>}
            </div>
          </section>

          <section className="space-y-6 rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
            <div>
              <h2 className="text-sm font-semibold text-ink">Add an existing account</h2>
              <p className="mt-1 text-[10px] leading-5 text-[#87938c]">The person must register before you can grant company access this way.</p>
            <form className="mt-4 space-y-3" onSubmit={(event) => void addMember(event)}>
              <input className={inputClass} type="email" required maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="person@example.com" />
              <select className={inputClass} value={role} onChange={(event) => setRole(event.target.value as Exclude<CompanyRole, "owner">)}>
                <option value="viewer">Viewer · read-only</option>
                <option value="editor">Editor · manage company information</option>
                <option value="admin">Admin · manage workspace and members</option>
              </select>
              <button className="w-full rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50" disabled={busy}>
                {busy ? "Updating…" : "Add member"}
              </button>
            </form>
            </div>
            <div className="border-t border-[#edf1ee] pt-5">
              <h2 className="text-sm font-semibold text-ink">Invite a new teammate</h2>
              <p className="mt-1 text-[10px] leading-5 text-[#87938c]">The invitation is emailed as a single-use link and expires automatically.</p>
              <form className="mt-4 space-y-3" onSubmit={(event) => void sendInvitation(event)}>
                <input className={inputClass} type="email" required maxLength={320} value={inviteEmail} onChange={(event) => setInviteEmail(event.target.value)} placeholder="new.person@example.com" />
                <select className={inputClass} value={inviteRole} onChange={(event) => setInviteRole(event.target.value as Exclude<CompanyRole, "owner">)}>
                  <option value="viewer">Viewer · read-only</option>
                  <option value="editor">Editor · manage company information</option>
                  <option value="admin">Admin · manage workspace and members</option>
                </select>
                <button className="w-full rounded-lg border border-[#bfd4c4] px-4 py-2.5 text-xs font-semibold text-forest disabled:opacity-50" disabled={busy}>
                  {busy ? "Sending…" : "Send invitation"}
                </button>
              </form>
            </div>
            <div className="border-t border-[#edf1ee] pt-5">
              <h2 className="text-sm font-semibold text-ink">Invitation history</h2>
              <div className="mt-3 space-y-2">
                {invitations.map((invitation) => (
                  <div key={invitation.id} className="flex items-center justify-between gap-3 rounded-lg bg-[#f7f9f7] p-3">
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-ink">{invitation.email}</p>
                      <p className="mt-1 text-[9px] text-[#87938c]">{invitation.role} · {invitation.status.replace(/_/g, " ")}</p>
                    </div>
                    {invitation.status === "pending" && (
                      <button className="shrink-0 text-[9px] font-semibold text-[#9b5b47] hover:underline" onClick={() => void revokeInvitation(invitation.id)} disabled={busy}>Revoke</button>
                    )}
                  </div>
                ))}
                {!invitations.length && <p className="text-[10px] text-[#87938c]">No invitations yet.</p>}
              </div>
            </div>
            <p className="text-[9px] leading-4 text-[#9aa49e]">Company owners cannot be removed through this screen. Transfer-of-ownership workflows are not enabled.</p>
          </section>
        </div>
      )}
    </div>
  );
}
