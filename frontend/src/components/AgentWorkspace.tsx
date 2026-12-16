"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AgentDevice,
  AgentDeviceRegistered,
  AgentJob,
  apiRequest,
  Company,
  Tender,
} from "@/lib/api";

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export default function AgentWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [selectedTenderId, setSelectedTenderId] = useState("");
  const [devices, setDevices] = useState<AgentDevice[]>([]);
  const [jobs, setJobs] = useState<AgentJob[]>([]);
  const [deviceName, setDeviceName] = useState("");
  const [registeredToken, setRegisteredToken] = useState("");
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

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [nextDevices, nextTenders, nextJobs] = await Promise.all([
        apiRequest<AgentDevice[]>("/agent/devices"),
        companyId
          ? apiRequest<Tender[]>(`/companies/${companyId}/tenders`)
          : Promise.resolve([]),
        companyId
          ? apiRequest<AgentJob[]>(`/companies/${companyId}/agent/jobs`)
          : Promise.resolve([]),
      ]);
      setDevices(nextDevices);
      setTenders(nextTenders);
      setJobs(nextJobs);
      setSelectedTenderId((current) =>
        nextTenders.some((tender) => tender.id === current)
          ? current
          : (nextTenders[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    setTenders([]);
    setJobs([]);
    setSelectedTenderId("");
    void loadWorkspace();
  }, [loadWorkspace]);

  async function registerDevice() {
    setBusy(true);
    setError("");
    try {
      const device = await apiRequest<AgentDeviceRegistered>("/agent/devices", {
        method: "POST",
        body: JSON.stringify({ name: deviceName }),
      });
      setRegisteredToken(device.access_token);
      setDeviceName("");
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function revokeDevice(deviceId: string) {
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentDevice>(`/agent/devices/${deviceId}/revoke`, {
        method: "POST",
      });
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function queueOpenSource() {
    const tender = tenders.find((item) => item.id === selectedTenderId);
    if (!companyId || !tender) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/tenders/${tender.id}/agent/open-source`,
        {
          method: "POST",
          body: JSON.stringify({ tender_id: tender.id }),
        },
      );
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function cancelJob(jobId: string) {
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/agent/jobs/${jobId}/cancel`,
        { method: "POST" },
      );
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function copyToken() {
    if (!registeredToken) return;
    try {
      await navigator.clipboard.writeText(registeredToken);
    } catch (cause) {
      setError(`Could not access the clipboard: ${messageFrom(cause)}`);
    }
  }

  return (
    <div>
      <div className="mb-6 flex flex-col justify-between gap-4 md:flex-row md:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">Local agent</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">Connect a user-controlled device.</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
            The agent makes an outbound authenticated connection, asks before opening a GeM source,
            then captures visible page text and safe form metadata for review. It cannot enter credentials,
            fill forms, upload documents, or submit bids.
          </p>
        </div>
        <select className={`${inputClass} md:w-64`} value={companyId} onChange={(event) => setCompanyId(event.target.value)} aria-label="Select company">
          <option value="">Select a company</option>
          {companies.map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </select>
      </div>

      {error && <div role="alert" className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]">{error}</div>}
      {loading && <p className="mb-4 text-xs text-[#78857e]">Refreshing agent status…</p>}
      {registeredToken && (
        <section className="mb-5 rounded-xl border border-[#efdba8] bg-[#fffaf0] p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-xs font-semibold text-[#765b24]">Copy this device token now</h2>
              <p className="mt-1 text-[10px] leading-4 text-[#8a713d]">It is shown once and is not stored in the browser after this view is closed. Treat it as a password.</p>
            </div>
            <button className="text-[10px] font-semibold text-[#765b24] hover:underline" onClick={() => setRegisteredToken("")}>Dismiss</button>
          </div>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <code className="min-w-0 flex-1 break-all rounded-lg bg-white p-3 text-[10px] text-ink">{registeredToken}</code>
            <button className="rounded-lg border border-[#ead9ad] px-3 py-2 text-xs font-semibold text-[#765b24]" onClick={() => void copyToken()}>Copy token</button>
          </div>
        </section>
      )}

      <div className="grid gap-5 xl:grid-cols-2">
        <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
          <h2 className="text-sm font-semibold text-ink">Register a local device</h2>
          <p className="mt-1 text-[10px] leading-5 text-[#87938c]">
            The token is stored server-side only as a hash and can be revoked at any time.
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <input className={inputClass} value={deviceName} onChange={(event) => setDeviceName(event.target.value)} placeholder="Device name" maxLength={160} />
            <button className="rounded-lg bg-forest px-4 py-2 text-xs font-semibold text-white disabled:opacity-50" onClick={() => void registerDevice()} disabled={busy || !deviceName.trim()}>
              Register
            </button>
          </div>
          <div className="mt-4 space-y-2">
            {devices.map((device) => (
              <div key={device.id} className="flex items-center justify-between gap-3 rounded-lg border border-[#edf1ee] p-3">
                <div>
                  <p className="text-xs font-medium text-ink">{device.name}</p>
                  <p className="mt-1 text-[9px] text-[#87938c]">
                    {device.revoked_at ? "Revoked" : device.last_seen_at ? `Last connected ${new Date(device.last_seen_at).toLocaleString()}` : "Not connected yet"}
                  </p>
                </div>
                {!device.revoked_at && (
                  <button className="text-[10px] font-semibold text-[#9b5b47] hover:underline" onClick={() => void revokeDevice(device.id)} disabled={busy}>Revoke</button>
                )}
              </div>
            ))}
            {!devices.length && <p className="text-xs text-[#87938c]">No local devices registered.</p>}
          </div>
          <div className="mt-4 rounded-lg bg-[#f7f9f7] p-3">
            <p className="text-[10px] font-semibold text-[#68766e]">Start the local agent</p>
            <code className="mt-2 block text-[10px] text-ink">python -m app.local_agent</code>
            <p className="mt-1 text-[9px] leading-4 text-[#87938c]">
              Run from the backend environment. Enter the secure WebSocket URL and one-time device token when prompted; neither is persisted by the agent.
            </p>
          </div>
        </section>

        <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
          <h2 className="text-sm font-semibold text-ink">Guided source actions</h2>
          <p className="mt-1 text-[10px] leading-5 text-[#87938c]">
            Queueing is an explicit user action. The local process asks for a second confirmation before opening the official source.
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <select className={inputClass} value={selectedTenderId} onChange={(event) => setSelectedTenderId(event.target.value)}>
              <option value="">Select a tender</option>
              {tenders.map((tender) => <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>)}
            </select>
            <button className="rounded-lg border border-[#dfe8e1] px-4 py-2 text-xs font-semibold text-forest disabled:opacity-50" onClick={() => void queueOpenSource()} disabled={busy || !selectedTenderId}>
              Queue source open
            </button>
          </div>
          <button className="mt-3 text-[10px] font-semibold text-forest hover:underline" onClick={() => void loadWorkspace()} disabled={loading}>Refresh task status</button>
          <div className="mt-3 space-y-2">
            {jobs.map((job) => (
              <div key={job.id} className="flex items-center justify-between gap-3 rounded-lg border border-[#edf1ee] p-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-ink">{String(job.payload.tender_title ?? job.kind)}</p>
                      <p className="mt-1 text-[9px] text-[#87938c]">{job.kind.replace(/_/g, " ")} · {new Date(job.created_at).toLocaleString()}</p>
                    </div>
                    <span className="flex shrink-0 items-center gap-2">
                      <span className="rounded-full bg-[#f0f3f1] px-2 py-1 text-[9px] font-medium text-[#65736c]">{job.status}</span>
                      {job.status === "queued" && <button className="text-[9px] font-semibold text-[#9b5b47] hover:underline" onClick={() => void cancelJob(job.id)} disabled={busy}>Cancel</button>}
                    </span>
                  </div>
                  {job.result && (
                    <div className="mt-3 space-y-2 border-t border-[#edf1ee] pt-3">
                      <p className="text-[9px] font-semibold text-[#68766e]">
                        {job.result.page_content_read === true
                          ? `Visible page text captured · ${typeof job.result.page_content_character_count === "number" ? job.result.page_content_character_count : 0} characters`
                          : "No visible page text was captured"}
                      </p>
                      {job.result.security_challenge_detected === true && (
                        <p className="rounded bg-[#fff4e5] p-2 text-[9px] text-[#8a682e]">
                          A CAPTCHA, OTP, MFA, or signature-related challenge may be present. Continue manually in the browser; the agent will not interact with it.
                        </p>
                      )}
                      {typeof job.result.visible_text === "string" && (
                        <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-[#f8faf8] p-2 text-[9px] leading-4 text-[#526158]">
                          {job.result.visible_text}
                        </pre>
                      )}
                      {Array.isArray(job.result.visible_field_metadata) && (
                        <details className="text-[9px] text-[#65736c]">
                          <summary className="cursor-pointer font-medium">Safe visible form metadata</summary>
                          <pre className="mt-2 max-h-32 overflow-auto whitespace-pre-wrap rounded bg-[#f8faf8] p-2">
                            {JSON.stringify(job.result.visible_field_metadata, null, 2)}
                          </pre>
                        </details>
                      )}
                      {typeof job.result.screenshot_sha256 === "string" && (
                        <p className="break-all text-[8px] text-[#87938c]">
                          Screenshot remains on this device · SHA-256 {job.result.screenshot_sha256}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {!jobs.length && <p className="text-xs text-[#87938c]">No guided agent tasks for this company.</p>}
          </div>
          <p className="mt-4 border-t border-[#edf1ee] pt-3 text-[9px] leading-4 text-[#9aa49e]">
            Only confirmed HTTPS GeM pages can be opened and read. Credentials stay in the local browser profile. CAPTCHA, OTP, MFA, digital signatures, uploads, legal declarations, and final submissions are never automated.
          </p>
        </section>
      </div>
    </div>
  );
}
