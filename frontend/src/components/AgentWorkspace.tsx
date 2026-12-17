"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AgentDevice,
  AgentDeviceRegistered,
  AgentJob,
  AttachmentVerification,
  BidExecution,
  CommercialBid,
  PortalReconciliation,
  TechnicalBid,
  apiRequest,
  apiDownloadRequestWithHeaders,
  Company,
  CompanyDocument,
  GeneratedDocument,
  Tender,
  VaultFact,
} from "@/lib/api";

type VisibleAgentField = {
  type: string;
  label: string;
  required?: boolean;
  value?: string | boolean;
  review_only?: boolean;
  options?: string[];
};

type BidPackageReadiness = {
  readiness: string;
  blocking_gaps: string[];
  required_company_document_categories: string[];
  requirements: {
    id: string;
    description: string;
    mandatory: boolean;
    source_traceable: boolean;
    source: { filename?: string; quote?: string };
  }[];
};

type BidPackageItem = {
  key: string;
  source_type: "company_document" | "generated_document";
  source_id: string;
  filename: string;
  version: string | number;
  source_sha256: string;
};

function visibleFieldsFrom(job: AgentJob | undefined): VisibleAgentField[] {
  const raw = job?.result?.visible_field_metadata;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (field): field is VisibleAgentField =>
      typeof field === "object" &&
      field !== null &&
      typeof (field as Record<string, unknown>).label === "string" &&
      typeof (field as Record<string, unknown>).type === "string" &&
      !(field as Record<string, unknown>).sensitive,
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
  const [executions, setExecutions] = useState<BidExecution[]>([]);
  const [technicalBid, setTechnicalBid] = useState<TechnicalBid | null>(null);
  const [commercialBid, setCommercialBid] = useState<CommercialBid | null>(null);
  const [attachmentVerifications, setAttachmentVerifications] = useState<AttachmentVerification[]>([]);
  const [portalReconciliations, setPortalReconciliations] = useState<PortalReconciliation[]>([]);
  const [facts, setFacts] = useState<VaultFact[]>([]);
  const [companyDocuments, setCompanyDocuments] = useState<CompanyDocument[]>([]);
  const [generatedDocuments, setGeneratedDocuments] = useState<GeneratedDocument[]>([]);
  const [packageItems, setPackageItems] = useState<BidPackageItem[]>([]);
  const [packageHash, setPackageHash] = useState("");
  const [packageCreatedAt, setPackageCreatedAt] = useState("");
  const [packageBlob, setPackageBlob] = useState<Blob | null>(null);
  const [packageReadiness, setPackageReadiness] = useState<BidPackageReadiness | null>(null);
  const [submitButtonLabel, setSubmitButtonLabel] = useState("");
  const [finalReviewConfirmed, setFinalReviewConfirmed] = useState(false);
  const [deviceName, setDeviceName] = useState("");
  const [registeredToken, setRegisteredToken] = useState("");
  const [mappingLabel, setMappingLabel] = useState("");
  const [mappingFactId, setMappingFactId] = useState("");
  const [mappingValueKey, setMappingValueKey] = useState("");
  const [uploadLabel, setUploadLabel] = useState("");
  const [uploadDocumentId, setUploadDocumentId] = useState("");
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
      const [nextDevices, nextTenders, nextJobs, nextFacts, nextDocuments, nextCompanyDocuments, nextExecutions, nextTechnicalBid, nextCommercialBid, nextAttachmentVerifications, nextPortalReconciliations] = await Promise.all([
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
        companyId
          ? apiRequest<CompanyDocument[]>(`/companies/${companyId}/documents`)
          : Promise.resolve([]),
        companyId && selectedTenderId
          ? apiRequest<BidExecution[]>(
              `/companies/${companyId}/tenders/${selectedTenderId}/executions`,
            )
          : Promise.resolve([]),
        companyId && selectedTenderId
          ? apiRequest<TechnicalBid>(
              `/companies/${companyId}/tenders/${selectedTenderId}/technical-bid`,
            ).catch(() => null)
          : Promise.resolve(null),
        companyId && selectedTenderId
          ? apiRequest<CommercialBid>(
              `/companies/${companyId}/tenders/${selectedTenderId}/commercial-bid`,
            ).catch(() => null)
          : Promise.resolve(null),
        companyId && selectedTenderId
          ? apiRequest<AttachmentVerification[]>(
              `/companies/${companyId}/tenders/${selectedTenderId}/attachment-verifications`,
            )
          : Promise.resolve([]),
        companyId && selectedTenderId
          ? apiRequest<PortalReconciliation[]>(
              `/companies/${companyId}/tenders/${selectedTenderId}/portal-reconciliations`,
            )
          : Promise.resolve([]),
      ]);
      setDevices(nextDevices);
      setTenders(nextTenders);
      setJobs(nextJobs);
      setFacts(nextFacts);
      setGeneratedDocuments(nextDocuments);
      setCompanyDocuments(nextCompanyDocuments);
      setExecutions(nextExecutions);
      setTechnicalBid(nextTechnicalBid);
      setCommercialBid(nextCommercialBid);
      setAttachmentVerifications(nextAttachmentVerifications);
      setPortalReconciliations(nextPortalReconciliations);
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
  }, [companyId, selectedTenderId]);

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

  async function prepareTechnicalBid() {
    const execution = executions[0];
    if (!companyId || !selectedTenderId || !execution) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/tenders/${selectedTenderId}/requirements/reconcile`,
        { method: "POST" },
      );
      await apiRequest(
        `/companies/${companyId}/tenders/${selectedTenderId}/technical-bid?execution_id=${execution.id}`,
        { method: "POST" },
      );
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function runExecutionAction(
    action: "start" | "pause" | "resume" | "cancel" | "retry",
  ) {
    if (!companyId || !selectedTenderId) return;
    setBusy(true);
    setError("");
    try {
      const base = `/companies/${companyId}/tenders/${selectedTenderId}/executions`;
      if (action === "start") {
        await apiRequest<BidExecution>(base, { method: "POST" });
      } else {
        const execution = executions[0];
        if (!execution) return;
        await apiRequest<BidExecution>(
          `${base}/${execution.id}/${action}`,
          {
            method: "POST",
            body: JSON.stringify({ reason: `${action} requested from BidPilot workspace` }),
          },
        );
      }
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  const selectedTender = tenders.find((item) => item.id === selectedTenderId);
  const selectedCompany = companies.find((item) => item.id === companyId);
  const latestInspection = jobs.find(
    (job) =>
      job.kind === "inspect_current_page" &&
      job.status === "completed" &&
      job.payload.tender_id === selectedTenderId &&
      Array.isArray(job.result?.visible_field_metadata),
  );
  const observedFields = visibleFieldsFrom(latestInspection);
  const fillableFields = observedFields.filter((field) =>
    !field.review_only &&
    ["text", "textarea", "number", "date", "select", "checkbox", "radio"].includes(field.type),
  );
  const uploadFields = observedFields.filter((field) => field.type === "file");
  const visibleFinalActions = Array.isArray(latestInspection?.result?.visible_final_action_buttons)
    ? latestInspection.result.visible_final_action_buttons.filter(
        (label): label is string => typeof label === "string",
      )
    : [];
  const reviewRequiredFields = observedFields.filter((field) => field.required);
  const requiredValuesComplete = reviewRequiredFields.every((field) => {
    if (field.type === "radio") {
      return observedFields.some(
        (candidate) =>
          candidate.type === "radio" &&
          candidate.label === field.label &&
          candidate.value === true,
      );
    }
    if (typeof field.value === "boolean") return field.value;
    return typeof field.value === "string" && field.value.trim().length > 0;
  });
  const laterMutatingJob = jobs.some(
    (job) =>
      [
        "open_tender_source",
        "fill_approved_fields",
        "upload_approved_document",
        "save_and_verify_draft",
      ].includes(job.kind) &&
      job.payload.tender_id === selectedTenderId &&
      latestInspection !== undefined &&
      new Date(job.created_at).getTime() > new Date(latestInspection.created_at).getTime() &&
      job.status !== "cancelled",
  );
  const hasCompletedFieldFill = jobs.some(
    (job) =>
      job.kind === "fill_approved_fields" &&
      job.payload.tender_id === selectedTenderId &&
      job.status === "completed",
  );
  const portalReadbackVerified =
    !hasCompletedFieldFill && !portalReconciliations.length
      ? true
      : portalReconciliations[0]?.status === "VERIFIED";
  const finalReviewReady = Boolean(
    packageHash &&
      packageCreatedAt &&
      selectedCompany?.name &&
      latestInspection &&
      new Date(latestInspection.created_at).getTime() >= new Date(packageCreatedAt).getTime() &&
      latestInspection.result?.tender_identity_verified === true &&
      visibleFinalActions.includes(submitButtonLabel) &&
      requiredValuesComplete &&
      portalReadbackVerified &&
      !laterMutatingJob,
  );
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
    setFinalReviewConfirmed(false);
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

  async function queueSaveAndVerifyDraft() {
    if (!companyId || !selectedTender) return;
    setBusy(true);
    setError("");
    setFinalReviewConfirmed(false);
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/tenders/${selectedTender.id}/agent/save-and-verify-draft`,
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
    if (!companyId || !selectedTender || !field || !selectedFact || !value) return;
    setBusy(true);
    setError("");
    setFinalReviewConfirmed(false);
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
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function queueApprovedUpload() {
    if (!companyId || !selectedTender || !selectedDocument || !uploadLabel) return;
    setBusy(true);
    setError("");
    setFinalReviewConfirmed(false);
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

  async function prepareFinalPackage() {
    if (!companyId || !selectedTender) return;
    setBusy(true);
    setError("");
    setFinalReviewConfirmed(false);
    try {
      const readiness = await apiRequest<BidPackageReadiness>(
        `/companies/${companyId}/tenders/${selectedTender.id}/bid-readiness`,
      );
      if (readiness.readiness !== "READY_FOR_HUMAN_REVIEW") {
        throw new Error(
          `Resolve bid readiness gaps before packaging: ${readiness.blocking_gaps.join("; ")}`,
        );
      }
      const today = new Date().toISOString().slice(0, 10);
      const currentCompanyDocuments = companyDocuments.filter(
        (document) =>
          document.status === "verified" &&
          (!document.expires_on || document.expires_on >= today),
      );
      const items: BidPackageItem[] = [];
      for (const category of readiness.required_company_document_categories) {
        const document = currentCompanyDocuments.find((item) => item.category === category);
        if (!document) {
          throw new Error(`Missing current verified company evidence for ${category}.`);
        }
        items.push({
          key: `company-${document.id}`,
          source_type: "company_document",
          source_id: document.id,
          filename: document.filename,
          version: document.updated_at,
          source_sha256: document.sha256,
        });
      }
      const approvedTenderDocuments = generatedDocuments.filter(
        (document) =>
          document.status === "approved" && document.tender_id === selectedTender.id,
      );
      for (const document of approvedTenderDocuments) {
        items.push({
          key: `generated-${document.id}`,
          source_type: "generated_document",
          source_id: document.id,
          filename: `${document.title}.docx`,
          version: document.current_version,
          source_sha256: document.content_hash,
        });
      }
      if (items.length > 50) throw new Error("The package exceeds the 50-document selection limit.");
      const { blob } = await apiDownloadRequestWithHeaders(
        `/companies/${companyId}/tenders/${selectedTender.id}/bid-package`,
        {
          method: "POST",
          body: JSON.stringify({
            items,
            required_item_keys: items.map((item) => item.key),
          }),
        },
      );
      const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
      const hash = Array.from(new Uint8Array(digest), (byte) =>
        byte.toString(16).padStart(2, "0"),
      ).join("");
      const downloadUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = downloadUrl;
      anchor.download = "bid-package.zip";
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1_000);
      setPackageItems(items);
      setPackageHash(hash);
      setPackageCreatedAt(new Date().toISOString());
      setPackageBlob(blob);
      setPackageReadiness(readiness);
    } catch (cause) {
      setPackageHash("");
      setPackageBlob(null);
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  function downloadPackageAgain() {
    if (!packageBlob) return;
    const url = URL.createObjectURL(packageBlob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "bid-package.zip";
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
  }

  async function authorizeFinalSubmission() {
    if (
      !companyId ||
      !selectedTender ||
      !latestInspection ||
      !finalReviewReady ||
      !finalReviewConfirmed
    ) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<AgentJob>(
        `/companies/${companyId}/tenders/${selectedTender.id}/agent/authorize-final-submission`,
        {
          method: "POST",
          body: JSON.stringify({
            tender_id: selectedTender.id,
            package_sha256: packageHash,
            inspection_job_id: latestInspection.id,
            submit_button_label: submitButtonLabel,
            human_authorized: true,
          }),
        },
      );
      setFinalReviewConfirmed(false);
      await loadWorkspace();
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
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">Local agent</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">Connect a user-controlled device.</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
            The agent maintains one local browser profile, captures visible page structure, and can fill
            only exact approved fields backed by current verified Vault facts. Approved generated documents
            can be uploaded to exact visible file inputs. Login challenges and DSC actions stay with the
            user; final bid submission is queued only after one package-bound authorization.
          </p>
        </div>
        <select className={`${inputClass} md:w-64`} value={companyId} onChange={(event) => {
          setCompanyId(event.target.value);
          setPackageHash("");
          setPackageBlob(null);
          setFinalReviewConfirmed(false);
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
            The user queues preparation actions without repeated confirmations. Final submission requires a
            fresh portal inspection and one review bound to the exact package hash.
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <select className={inputClass} value={selectedTenderId} onChange={(event) => {
              setSelectedTenderId(event.target.value);
              setPackageHash("");
              setPackageBlob(null);
              setPackageItems([]);
              setPackageReadiness(null);
              setFinalReviewConfirmed(false);
              setSubmitButtonLabel("");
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
            <button className="text-[10px] font-semibold text-forest hover:underline" onClick={() => void queueSaveAndVerifyDraft()} disabled={busy || !selectedTenderId}>Save draft and reopen for read-back</button>
            <button className="text-[10px] font-semibold text-forest hover:underline" onClick={() => void loadWorkspace()} disabled={loading}>Refresh task status</button>
          </div>
          {selectedTenderId && (
            <div className="mt-4 rounded-lg border border-[#edf1ee] p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-[10px] font-semibold text-ink">Persistent bid execution</p>
                  <p className="mt-1 text-[10px] text-[#87938c]">
                    {executions[0]
                      ? `${executions[0].stage} · ${executions[0].status}`
                      : "No execution started"}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50" onClick={() => void runExecutionAction("start")} disabled={busy}>
                    Start
                  </button>
                  {executions[0]?.status === "active" && (
                    <>
                      <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50" onClick={() => void runExecutionAction("pause")} disabled={busy}>Pause</button>
                      <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50" onClick={() => void runExecutionAction("retry")} disabled={busy}>Retry</button>
                    </>
                  )}
                  {executions[0]?.status === "paused" && (
                    <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50" onClick={() => void runExecutionAction("resume")} disabled={busy}>Resume</button>
                  )}
                  {executions[0] && !["cancelled", "completed"].includes(executions[0].status) && (
                    <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50" onClick={() => void runExecutionAction("cancel")} disabled={busy}>Cancel</button>
                  )}
                </div>
              </div>
              {executions[0]?.error_message && (
                <p className="mt-2 text-[10px] text-[#9b5a3d]">{executions[0].error_code}: {executions[0].error_message}</p>
              )}
              <p className="mt-2 text-[9px] text-[#87938c]">Retry count: {executions[0]?.retry_count ?? 0}</p>
            </div>
          )}
          {selectedTenderId && (
            <div className="mt-4 grid gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-[#edf1ee] p-3">
                <p className="text-[10px] font-semibold text-ink">Technical bid</p>
                <p className="mt-1 text-[10px] text-[#87938c]">
                  {technicalBid
                    ? `${technicalBid.status} · ${Array.isArray(technicalBid.readiness?.unresolved_requirement_ids) ? technicalBid.readiness.unresolved_requirement_ids.length : 0} unresolved`
                    : "Not prepared"}
                </p>
                {!!technicalBid?.fields?.length && (
                  <p className="mt-1 text-[9px] text-[#87938c]">{technicalBid.fields.length} compliance fields</p>
                )}
                <button
                  className="mt-2 text-[10px] font-semibold text-forest hover:underline disabled:opacity-50"
                  onClick={() => void prepareTechnicalBid()}
                  disabled={busy || !executions[0]}
                >
                  Reconcile and prepare
                </button>
              </div>
              <div className="rounded-lg border border-[#edf1ee] p-3">
                <p className="text-[10px] font-semibold text-ink">Commercial bid</p>
                <p className="mt-1 text-[10px] text-[#87938c]">
                  {commercialBid
                    ? `${commercialBid.status} · ${String(commercialBid.totals?.grand_total ?? "0")} ${commercialBid.currency}`
                    : "Not prepared"}
                </p>
                {!!commercialBid?.validation_errors?.length && (
                  <p className="mt-1 text-[9px] text-[#9b5a3d]">{commercialBid.validation_errors.length} blocking commercial value(s)</p>
                )}
              </div>
            </div>
          )}
          {selectedTenderId && (
            <div className="mt-3 rounded-lg border border-[#edf1ee] p-3">
              <p className="text-[10px] font-semibold text-ink">Portal read-back and attachment evidence</p>
              <p className="mt-1 text-[9px] text-[#87938c]">
                Latest field reconciliation: {portalReconciliations[0]?.status ?? "Not yet read back"}
                {portalReconciliations[0]
                  ? ` · ${portalReconciliations[0].blocking_mismatches} mismatches`
                  : ""}
              </p>
              <div className="mt-2 space-y-1">
                {attachmentVerifications.slice(0, 4).map((verification) => (
                  <p key={verification.id} className="text-[9px] text-[#65736a]">
                    {verification.filename} → {verification.expected_slot}: {verification.status}
                    {verification.actual_slot && verification.actual_slot !== verification.expected_slot
                      ? ` (actual: ${verification.actual_slot})`
                      : ""}
                  </p>
                ))}
                {!attachmentVerifications.length && (
                  <p className="text-[9px] text-[#87938c]">No attachment verification records.</p>
                )}
              </div>
            </div>
          )}
          {!!fillableFields.length && (
            <div className="mt-4 rounded-lg border border-[#edf1ee] p-3">
              <p className="text-[10px] font-semibold text-ink">Map a field from verified company evidence</p>
              <div className="mt-2 grid gap-2">
                <select className={inputClass} aria-label="Visible GeM field" value={mappingLabel} onChange={(event) => {
                  setMappingLabel(event.target.value);
                }}>
                  <option value="">Select an exact visible field label</option>
                  {fillableFields.map((field) => <option key={`${field.type}:${field.label}`} value={field.label}>{field.label} · {field.type}</option>)}
                </select>
                <select className={inputClass} aria-label="Verified company fact" value={mappingFactId} onChange={(event) => {
                  const fact = facts.find((item) => item.id === event.target.value);
                  setMappingFactId(event.target.value);
                  setMappingValueKey(scalarFactValues(fact)[0]?.[0] ?? "");
                }}>
                  <option value="">Select a human-verified Vault fact</option>
                  {facts.map((fact) => <option key={fact.id} value={fact.id}>{fact.fact_key} · {fact.supporting_text?.slice(0, 100) ?? fact.id}</option>)}
                </select>
                <select className={inputClass} aria-label="Verified fact value" value={mappingValueKey} onChange={(event) => {
                  setMappingValueKey(event.target.value);
                }}>
                  <option value="">Select an exact source value</option>
                  {factValues.map(([key, value]) => <option key={key} value={key}>{key}: {value.slice(0, 120)}</option>)}
                </select>
                <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-xs font-semibold text-forest disabled:opacity-50" onClick={() => void queueFillField()} disabled={busy || !mappingLabel || !mappingFactId || !mappingValueKey}>
                  Queue field fill from verified fact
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
                }}>
                  <option value="">Select exact visible file input label</option>
                  {uploadFields.map((field) => <option key={field.label} value={field.label}>{field.label}</option>)}
                </select>
                <select className={inputClass} aria-label="Approved generated tender document" value={uploadDocumentId} onChange={(event) => {
                  setUploadDocumentId(event.target.value);
                }}>
                  <option value="">Select approved document for this tender</option>
                  {generatedDocuments.filter((document) => document.status === "approved" && document.tender_id === selectedTenderId).map((document) => <option key={document.id} value={document.id}>{document.title}</option>)}
                </select>
                <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-xs font-semibold text-forest disabled:opacity-50" onClick={() => void queueApprovedUpload()} disabled={busy || !uploadLabel || !selectedDocument}>
                  Queue approved document upload
                </button>
              </div>
            </div>
          )}
          <section className="mt-4 rounded-lg border border-[#dfe8e1] bg-[#f8faf8] p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-xs font-semibold text-ink">Final bid review and authorization</h3>
                <p className="mt-1 text-[9px] leading-4 text-[#78857e]">
                  Prepare and download the exact package, inspect the live tender after all portal edits,
                  review the complete visible form state, then authorize one final submission.
                </p>
              </div>
              <button
                className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50"
                onClick={() => void prepareFinalPackage()}
                disabled={busy || !selectedTenderId}
              >
                Prepare and download bid package
              </button>
            </div>
            {packageHash && selectedTender && (
              <div className="mt-4 space-y-3 rounded-lg bg-white p-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-[10px] font-semibold text-ink">
                      {selectedCompany?.legal_name || selectedCompany?.name || "Company identity unavailable"}
                    </p>
                    <p className="mt-1 text-[9px] text-[#65736c]">
                      Registration {selectedCompany?.registration_number || "not recorded"} · GSTIN {selectedCompany?.gstin || "not recorded"}
                    </p>
                    <p className="mt-1 text-[9px] text-[#65736c]">
                      Tender {selectedTender.external_id} · {selectedTender.buyer || "Buyer not recorded"} · {selectedTender.title}
                    </p>
                  </div>
                  <button
                    className="text-[9px] font-semibold text-forest hover:underline"
                    onClick={downloadPackageAgain}
                    disabled={!packageBlob}
                  >
                    Download reviewed ZIP again
                  </button>
                </div>
                <p className="break-all rounded bg-[#f8faf8] p-2 text-[8px] text-[#65736c]">
                  Exact package SHA-256: {packageHash}
                </p>
                <div>
                  <p className="text-[9px] font-semibold text-[#68766e]">Documents in package</p>
                  <ul className="mt-1 space-y-1 text-[9px] text-[#65736c]">
                    {packageItems.map((item) => {
                      const generated = generatedDocuments.find((doc) => doc.id === item.source_id);
                      return (
                        <li key={item.key} className="rounded bg-[#f8faf8] p-2">
                          <span>
                            {item.filename} · {item.source_type === "company_document" ? "verified company evidence" : "approved annexure"}
                            {generated?.source_snapshot?.length
                              ? ` · ${generated.source_snapshot.length} linked source record(s)`
                              : ""}
                          </span>
                          <span className="mt-1 block break-all">
                            Version {String(item.version)} · source SHA-256 {item.source_sha256}
                          </span>
                          {!!generated?.source_snapshot?.length && (
                            <details className="mt-1">
                              <summary className="cursor-pointer">Supporting evidence sources</summary>
                              <pre className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap">{JSON.stringify(generated.source_snapshot, null, 2)}</pre>
                            </details>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </div>
                <div>
                  <p className="text-[9px] font-semibold text-[#68766e]">Portal upload evidence</p>
                  <ul className="mt-1 space-y-1 text-[9px] text-[#65736c]">
                    {jobs.filter(
                      (job) =>
                        job.kind === "upload_approved_document" &&
                        job.payload.tender_id === selectedTender.id,
                    ).map((job) => {
                      const upload = job.result?.upload as Record<string, unknown> | undefined;
                      return (
                        <li key={job.id}>
                          {String(job.payload.filename ?? job.payload.document_id)} · {job.status}
                          {upload ? ` · ${String(upload.status)} · ${String(upload.message)}` : ""}
                        </li>
                      );
                    })}
                    {!jobs.some(
                      (job) =>
                        job.kind === "upload_approved_document" &&
                        job.payload.tender_id === selectedTender.id,
                    ) && <li>No portal upload evidence has been recorded for this tender.</li>}
                  </ul>
                </div>
                <div>
                  <p className="text-[9px] font-semibold text-[#68766e]">Requirement and readiness evidence</p>
                  {packageReadiness?.blocking_gaps.length ? (
                    <ul className="mt-1 list-disc pl-4 text-[9px] text-[#9b5b47]">
                      {packageReadiness.blocking_gaps.map((gap) => <li key={gap}>{gap}</li>)}
                    </ul>
                  ) : (
                    <p className="mt-1 text-[9px] text-[#65736c]">
                      {packageReadiness?.requirements.length ?? 0} requirements checked; package readiness reports no blocking gaps.
                    </p>
                  )}
                  {!!packageReadiness?.requirements.length && (
                    <details className="mt-2 text-[9px] text-[#65736c]">
                      <summary className="cursor-pointer font-medium">Inspect requirement sources and traceability</summary>
                      <ul className="mt-2 space-y-2">
                        {packageReadiness.requirements.map((requirement) => (
                          <li key={requirement.id} className="rounded bg-[#f8faf8] p-2">
                            <span>{requirement.mandatory ? "Mandatory" : "Optional"} · {requirement.description}</span>
                            <span className="block mt-1">
                              {requirement.source_traceable ? "Source verified" : "Source unresolved"}
                              {requirement.source.filename ? ` · ${requirement.source.filename}` : ""}
                              {requirement.source.quote ? ` · “${requirement.source.quote}”` : ""}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
                <div>
                  <p className="text-[9px] font-semibold text-[#68766e]">Live portal fields and declarations</p>
                  {observedFields.length ? (
                    <ul className="mt-1 max-h-56 space-y-1 overflow-auto text-[9px] text-[#65736c]">
                      {observedFields.map((field, index) => (
                        <li key={`${field.label}-${field.type}-${index}`} className="rounded bg-[#f8faf8] p-2">
                          <span className="font-medium">{field.label}</span>
                          <span> · {field.type}{field.required ? " · required" : ""}{field.review_only ? " · human-review-only" : ""}</span>
                          <span className="block mt-1 break-words">
                            Value: {typeof field.value === "boolean" ? String(field.value) : field.value || "(blank)"}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-[9px] text-[#9b5b47]">No fresh portal field snapshot is available.</p>
                  )}
                  <p className="mt-2 text-[8px] leading-4 text-[#87938c]">
                    Passwords, OTP, CAPTCHA, MFA, banking credentials, and DSC secrets are intentionally excluded from capture.
                  </p>
                </div>
                {Array.isArray(latestInspection?.result?.visible_notices) && (
                  <div>
                    <p className="text-[9px] font-semibold text-[#68766e]">Portal validation notices</p>
                    <ul className="mt-1 space-y-1 text-[9px] text-[#65736c]">
                      {(latestInspection.result.visible_notices as unknown[]).map((notice, index) => (
                        <li key={index}>{String(notice)}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {Array.isArray(latestInspection?.result?.visible_tables) && (
                  <details className="text-[9px] text-[#65736c]">
                    <summary className="cursor-pointer font-medium">Visible item/pricing tables and portal data</summary>
                    <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-[#f8faf8] p-2">
                      {JSON.stringify(latestInspection.result.visible_tables, null, 2)}
                    </pre>
                  </details>
                )}
                {visibleFinalActions.length > 0 && (
                  <label className="block text-[9px] font-medium text-[#68766e]">
                    Exact final control observed on the inspected page
                    <select
                      className={`${inputClass} mt-1`}
                      value={submitButtonLabel}
                      onChange={(event) => {
                        setSubmitButtonLabel(event.target.value);
                        setFinalReviewConfirmed(false);
                      }}
                    >
                      <option value="">Select inspected submit control</option>
                      {visibleFinalActions.map((label) => <option key={label} value={label}>{label}</option>)}
                    </select>
                  </label>
                )}
                <p className="text-[9px] text-[#65736c]">
                  Inspection status: {latestInspection?.result?.tender_identity_verified === true ? "tender identity verified" : "inspection required"}
                  {latestInspection ? ` · ${new Date(latestInspection.created_at).toLocaleString()}` : ""}
                </p>
                {typeof latestInspection?.result?.visible_text === "string" && (
                  <details className="text-[9px] text-[#65736c]">
                    <summary className="cursor-pointer font-medium">Full visible tender page text</summary>
                    <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-[#f8faf8] p-2">
                      {latestInspection.result.visible_text}
                    </pre>
                  </details>
                )}
                <label className="flex items-start gap-2 border-t border-[#edf1ee] pt-3 text-[9px] leading-4 text-[#4f5c55]">
                  <input
                    type="checkbox"
                    checked={finalReviewConfirmed}
                    onChange={(event) => setFinalReviewConfirmed(event.target.checked)}
                    disabled={!finalReviewReady}
                  />
                  I reviewed the company, tender, package, visible fields, declarations, requirements, and portal notices shown above and authorize final submission for this exact package hash.
                </label>
                {!finalReviewReady && (
                  <p className="text-[9px] text-[#9b5b47]">
                    Authorization is unavailable until the package is current, the live tender has been inspected after packaging, required fields are populated, and no later field or upload changes exist.
                  </p>
                )}
                <button
                  className="w-full rounded-lg bg-forest px-4 py-3 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
                  onClick={() => void authorizeFinalSubmission()}
                  disabled={busy || !finalReviewReady || !finalReviewConfirmed}
                >
                  AUTHORIZE FINAL GEM BID SUBMISSION
                </button>
              </div>
            )}
          </section>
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
                      {typeof job.result.submission_status === "string" && (
                        <p className="rounded bg-[#f0f3f1] p-2 text-[9px] font-semibold text-[#4f5c55]">
                          Final submission outcome: {job.result.submission_status}
                          {typeof job.result.submission_reference === "string"
                            ? ` · acknowledgement ${job.result.submission_reference}`
                            : ""}
                        </p>
                      )}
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
