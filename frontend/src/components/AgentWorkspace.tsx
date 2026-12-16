"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AgentDevice,
  AgentDeviceRegistered,
  AgentJob,
  apiRequest,
  Company,
  GeneratedDocument,
  Tender,
  VaultFact,
} from "@/lib/api";

type VisibleAgentField = {
  type: string;
  label: string;
  options?: string[];
};

function visibleFieldsFrom(job: AgentJob | undefined): VisibleAgentField[] {
  const raw = job?.result?.visible_field_metadata;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (field): field is VisibleAgentField =>
      typeof field === "object" &&
      field !== null &&
      typeof (field as Record<string, unknown>).label === "string" &&
      typeof (field as Record<string, unknown>).type === "string",
  );
}

function scalarFactValues(fact: VaultFact | undefined): [string, string][] {
  if (!fact) return [];
  const sources = [fact.fact_value, fact.normalized_value].filter(
    (source): source is Record<string, unknown> => source !== null,
  );
  const values = new Map<string, string>();
  for (const source of sources) {
    for (const [key, value] of Object.entries(source)) {
      if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
        values.set(key, String(value));
      }
    }
  }
  return [...values.entries()];
}

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export default function AgentWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [selectedTenderId, setSelectedTenderId] = useState("");
  const [devices, setDevices] = useState<AgentDevice[]>([]);
  const [jobs, setJobs] = useState<AgentJob[]>([]);
  const [facts, setFacts] = useState<VaultFact[]>([]);
  const [generatedDocuments, setGeneratedDocuments] = useState<GeneratedDocument[]>([]);
  const [deviceName, setDeviceName] = useState("");
  const [registeredToken, setRegisteredToken] = useState("");
  const [mappingLabel, setMappingLabel] = useState("");
  const [mappingFactId, setMappingFactId] = useState("");
  const [mappingValueKey, setMappingValueKey] = useState("");
  const [mappingApproved, setMappingApproved] = useState(false);
  const [uploadLabel, setUploadLabel] = useState("");
  const [uploadDocumentId, setUploadDocumentId] = useState("");
  const [uploadApproved, setUploadApproved] = useState(false);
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
      const [nextDevices, nextTenders, nextJobs, nextFacts, nextDocuments] = await Promise.all([
        apiRequest<AgentDevice[]>("/agent/devices"),
        companyId
          ? apiRequest<Tender[]>(`/companies/${companyId}/tenders`)
          : Promise.resolve([]),
        companyId
          ? apiRequest<AgentJob[]>(`/companies/${companyId}/agent/jobs`)
          : Promise.resolve([]),
        companyId
          ? apiRequest<VaultFact[]>(`/companies/${companyId}/facts?verification_status=HUMAN_VERIFIED`)
          : Promise.resolve([]),
        companyId
          ? apiRequest<GeneratedDocument[]>(`/companies/${companyId}/generated-documents`)
          : Promise.resolve([]),
      ]);
      setDevices(nextDevices);
      setTenders(nextTenders);
      setJobs(nextJobs);
      setFacts(nextFacts);
      setGeneratedDocuments(nextDocuments);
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

  const selectedTender = tenders.find((item) => item.id === selectedTenderId);
  const latestInspection = jobs.find(
    (job) => job.status === "completed" && Array.isArray(job.result?.visible_field_metadata),
  );
  const observedFields = visibleFieldsFrom(latestInspection);
  const fillableFields = observedFields.filter((field) =>
    ["text", "textarea", "number", "date", "select", "checkbox", "radio"].includes(field.type),
  );
  const uploadFields = observedFields.filter((field) => field.type === "file");
  const selectedFact = facts.find((fact) => fact.id === mappingFactId);
  const factValues = scalarFactValues(selectedFact);
  const selectedDocument = generatedDocuments.find(
    (document) =>
      document.id === uploadDocumentId &&
      document.status === "approved" &&
      document.tender_id === selectedTenderId,
  );

  async function queueInspectPage() {
    if (!companyId || !selectedTender) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/tenders/${selectedTender.id}/agent/inspect-page`,
        {
          method: "POST",
          body: JSON.stringify({ tender_id: selectedTender.id }),
        },
      );
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function queueFillField() {
    const field = fillableFields.find((item) => item.label === mappingLabel);
    const value = factValues.find(([key]) => key === mappingValueKey)?.[1];
    if (!companyId || !selectedTender || !field || !selectedFact || !value || !mappingApproved) return;
    if (!window.confirm(`Approve filling “${mappingLabel}” from verified fact “${selectedFact.fact_key}” with value “${value}”? The local agent will ask for confirmation again.`)) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/tenders/${selectedTender.id}/agent/fill-fields`,
        {
          method: "POST",
          body: JSON.stringify({
            tender_id: selectedTender.id,
            fields: [{
              label: mappingLabel,
              field_type: field.type,
              source_fact_id: selectedFact.id,
              source_value_key: mappingValueKey,
              human_approved: true,
            }],
          }),
        },
      );
      setMappingApproved(false);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function queueApprovedUpload() {
    if (!companyId || !selectedTender || !selectedDocument || !uploadLabel || !uploadApproved) return;
    if (!window.confirm(`Approve uploading “${selectedDocument.title}” to the visible GeM field “${uploadLabel}”? The local agent will ask for confirmation again.`)) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/tenders/${selectedTender.id}/agent/upload-document`,
        {
          method: "POST",
          body: JSON.stringify({
            tender_id: selectedTender.id,
            document_id: selectedDocument.id,
            target_label: uploadLabel,
            human_approved: true,
          }),
        },
      );
      setUploadApproved(false);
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
            The agent maintains one local browser profile, captures visible page structure, and can fill
            only exact approved fields backed by current verified Vault facts. Approved generated documents
            can be uploaded to exact visible file inputs after confirmation. Credentials, legal declarations,
            signatures, and final bid submission remain human-only.
          </p>
        </div>
        <select className={`${inputClass} md:w-64`} value={companyId} onChange={(event) => {
          setCompanyId(event.target.value);
          setMappingApproved(false);
          setUploadApproved(false);
        }} aria-label="Select company">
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
          <h2 className="text-sm font-semibold text-ink">Guided GeM actions</h2>
          <p className="mt-1 text-[10px] leading-5 text-[#87938c]">
            Each browser operation requires an explicit approval here and a second typed confirmation at the local agent.
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <select className={inputClass} value={selectedTenderId} onChange={(event) => {
              setSelectedTenderId(event.target.value);
              setMappingApproved(false);
              setUploadApproved(false);
            }}>
              <option value="">Select a tender</option>
              {tenders.map((tender) => <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>)}
            </select>
            <button className="rounded-lg border border-[#dfe8e1] px-4 py-2 text-xs font-semibold text-forest disabled:opacity-50" onClick={() => void queueOpenSource()} disabled={busy || !selectedTenderId}>
              Queue source open
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-3">
            <button className="text-[10px] font-semibold text-forest hover:underline" onClick={() => void queueInspectPage()} disabled={busy || !selectedTenderId}>Inspect current page</button>
            <button className="text-[10px] font-semibold text-forest hover:underline" onClick={() => void loadWorkspace()} disabled={loading}>Refresh task status</button>
          </div>
          {!!fillableFields.length && (
            <div className="mt-4 rounded-lg border border-[#edf1ee] p-3">
              <p className="text-[10px] font-semibold text-ink">Map a field from verified company evidence</p>
              <div className="mt-2 grid gap-2">
                <select className={inputClass} aria-label="Visible GeM field" value={mappingLabel} onChange={(event) => {
                  setMappingLabel(event.target.value);
                  setMappingApproved(false);
                }}>
                  <option value="">Select an exact visible field label</option>
                  {fillableFields.map((field) => <option key={`${field.type}:${field.label}`} value={field.label}>{field.label} · {field.type}</option>)}
                </select>
                <select className={inputClass} aria-label="Verified company fact" value={mappingFactId} onChange={(event) => {
                  const fact = facts.find((item) => item.id === event.target.value);
                  setMappingFactId(event.target.value);
                  setMappingValueKey(scalarFactValues(fact)[0]?.[0] ?? "");
                  setMappingApproved(false);
                }}>
                  <option value="">Select a human-verified Vault fact</option>
                  {facts.map((fact) => <option key={fact.id} value={fact.id}>{fact.fact_key} · {fact.supporting_text?.slice(0, 100) ?? fact.id}</option>)}
                </select>
                <select className={inputClass} aria-label="Verified fact value" value={mappingValueKey} onChange={(event) => {
                  setMappingValueKey(event.target.value);
                  setMappingApproved(false);
                }}>
                  <option value="">Select an exact source value</option>
                  {factValues.map(([key, value]) => <option key={key} value={key}>{key}: {value.slice(0, 120)}</option>)}
                </select>
                <label className="flex items-start gap-2 text-[10px] leading-4 text-[#68766e]">
                  <input type="checkbox" checked={mappingApproved} onChange={(event) => setMappingApproved(event.target.checked)} />
                  I approve this exact field mapping and verified source value.
                </label>
                <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-xs font-semibold text-forest disabled:opacity-50" onClick={() => void queueFillField()} disabled={busy || !mappingApproved || !mappingLabel || !mappingFactId || !mappingValueKey}>
                  Queue approved field fill
                </button>
              </div>
            </div>
          )}
          {!!uploadFields.length && (
            <div className="mt-3 rounded-lg border border-[#edf1ee] p-3">
              <p className="text-[10px] font-semibold text-ink">Upload an approved tender document</p>
              <div className="mt-2 grid gap-2">
                <select className={inputClass} aria-label="Visible document upload field" value={uploadLabel} onChange={(event) => {
                  setUploadLabel(event.target.value);
                  setUploadApproved(false);
                }}>
                  <option value="">Select exact visible file input label</option>
                  {uploadFields.map((field) => <option key={field.label} value={field.label}>{field.label}</option>)}
                </select>
                <select className={inputClass} aria-label="Approved generated tender document" value={uploadDocumentId} onChange={(event) => {
                  setUploadDocumentId(event.target.value);
                  setUploadApproved(false);
                }}>
                  <option value="">Select approved document for this tender</option>
                  {generatedDocuments.filter((document) => document.status === "approved" && document.tender_id === selectedTenderId).map((document) => <option key={document.id} value={document.id}>{document.title}</option>)}
                </select>
                <label className="flex items-start gap-2 text-[10px] leading-4 text-[#68766e]">
                  <input type="checkbox" checked={uploadApproved} onChange={(event) => setUploadApproved(event.target.checked)} />
                  I approve uploading this document to this exact GeM field.
                </label>
                <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-xs font-semibold text-forest disabled:opacity-50" onClick={() => void queueApprovedUpload()} disabled={busy || !uploadApproved || !uploadLabel || !selectedDocument}>
                  Queue approved document upload
                </button>
              </div>
            </div>
          )}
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
                      {Array.isArray(job.result.field_results) && (
                        <div className="space-y-1 text-[9px] text-[#65736c]">
                          {(job.result.field_results as Record<string, unknown>[]).map((field, index) => (
                            <p key={`${String(field.label)}-${index}`}>
                              {String(field.label)} · {String(field.status)} · {String(field.message)}
                            </p>
                          ))}
                        </div>
                      )}
                      {typeof job.result.upload === "object" && job.result.upload !== null && (
                        <p className="text-[9px] text-[#65736c]">
                          Upload result: {String((job.result.upload as Record<string, unknown>).status)} · {String((job.result.upload as Record<string, unknown>).message)}
                        </p>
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
            Only official HTTPS GeM pages are allowed. CAPTCHA, OTP, MFA, login challenges, signing, declarations, attestations, and final submission are never automated. “Upload accepted by page” means the filename is visible; “portal upload verified” means a page success notice was seen, not that server-side storage was independently verified.
          </p>
        </section>
      </div>
    </div>
  );
}
