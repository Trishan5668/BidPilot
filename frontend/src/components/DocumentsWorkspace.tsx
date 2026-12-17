"use client";

import { FormEvent, MouseEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  apiDownload,
  apiDownloadRequest,
  apiRequest,
  apiUploadDownload,
  apiUploadWithHeaders,
  Company,
  CompanyDocument,
  BidReadiness,
  DocumentTemplateAnalysis,
  DocumentApproval,
  DraftSectionInput,
  GeneratedDocument,
  GeneratedDocumentVersion,
  Tender,
  VaultFact,
} from "@/lib/api";

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function isCurrent(document: CompanyDocument) {
  return (
    document.status === "verified" &&
    (!document.expires_on || new Date(document.expires_on).getTime() >= Date.now())
  );
}

function statusStyle(status: string) {
  if (status === "approved") return "bg-[#eaf4ec] text-[#356344]";
  if (status === "rejected") return "bg-[#fff0eb] text-[#9b5039]";
  if (status === "pending_approval" || status === "pending") return "bg-[#fff6e5] text-[#8a682e]";
  return "bg-[#f0f3f1] text-[#65736c]";
}

export default function DocumentsWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [documents, setDocuments] = useState<CompanyDocument[]>([]);
  const [facts, setFacts] = useState<VaultFact[]>([]);
  const [drafts, setDrafts] = useState<GeneratedDocument[]>([]);
  const [approvals, setApprovals] = useState<DocumentApproval[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [versions, setVersions] = useState<GeneratedDocumentVersion[]>([]);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("bid_response");
  const [tenderId, setTenderId] = useState("");
  const [heading, setHeading] = useState("Draft response");
  const [body, setBody] = useState("");
  const [selectedFactIds, setSelectedFactIds] = useState<string[]>([]);
  const [selectedSourceDocumentIds, setSelectedSourceDocumentIds] = useState<string[]>([]);
  const [reviewNote, setReviewNote] = useState("");
  const [automationTemplate, setAutomationTemplate] = useState<File | null>(null);
  const [automationPdf, setAutomationPdf] = useState<File | null>(null);
  const [automationSignature, setAutomationSignature] = useState<File | null>(null);
  const [automationValues, setAutomationValues] = useState("{}");
  const [pdfFieldValues, setPdfFieldValues] = useState("{}");
  const [automationPage, setAutomationPage] = useState("1");
  const [automationRect, setAutomationRect] = useState("72,300,220,340");
  const [automationAnalysis, setAutomationAnalysis] = useState<DocumentTemplateAnalysis | null>(null);
  const [confirmedDeclarations, setConfirmedDeclarations] = useState<string[]>([]);
  const [clearedPrepopulated, setClearedPrepopulated] = useState<string[]>([]);
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewPage, setPreviewPage] = useState(1);
  const [previewedPage, setPreviewedPage] = useState<number | null>(null);
  const [previewPageCount, setPreviewPageCount] = useState(0);
  const [previewPageSize, setPreviewPageSize] = useState<[number, number] | null>(null);
  const [pdfWidgets, setPdfWidgets] = useState<Array<{ name: string; rect: number[]; value?: string }>>([]);
  const [placementLabel, setPlacementLabel] = useState("");
  const [placementValue, setPlacementValue] = useState("");
  const [placementSourceKind, setPlacementSourceKind] = useState<"verified_company_fact" | "human_confirmed">("human_confirmed");
  const [placementFactId, setPlacementFactId] = useState("");
  const [placementPosition, setPlacementPosition] = useState<[number, number] | null>(null);
  const [placementWidth, setPlacementWidth] = useState("180");
  const [placementHeight, setPlacementHeight] = useState("24");
  const [signatureAuthorized, setSignatureAuthorized] = useState(false);
  const [packageItemKeys, setPackageItemKeys] = useState<string[]>([]);
  const [bidReadiness, setBidReadiness] = useState<BidReadiness | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputClass =
    "w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-xs text-ink outline-none focus:border-forest";

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
    }
  }, [companies, companyId]);

  useEffect(() => {
    setPackageItemKeys([]);
    setBidReadiness(null);
  }, [companyId, tenderId]);

  const loadWorkspace = useCallback(async () => {
    if (!companyId) {
      setDrafts([]);
      setTenders([]);
      setDocuments([]);
      setFacts([]);
      setApprovals([]);
      setSelectedId("");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [nextDrafts, nextTenders, nextDocuments, nextFacts, nextApprovals] =
        await Promise.all([
          apiRequest<GeneratedDocument[]>(`/companies/${companyId}/generated-documents`),
          apiRequest<Tender[]>(`/companies/${companyId}/tenders`),
          apiRequest<CompanyDocument[]>(`/companies/${companyId}/documents`),
          apiRequest<VaultFact[]>(`/companies/${companyId}/facts`),
          apiRequest<DocumentApproval[]>(
            `/companies/${companyId}/approvals?status_filter=pending`,
          ),
        ]);
      setDrafts(nextDrafts);
      setTenders(nextTenders);
      setDocuments(nextDocuments);
      setFacts(nextFacts);
      setApprovals(nextApprovals);
      setSelectedId((current) =>
        nextDrafts.some((document) => document.id === current)
          ? current
          : (nextDrafts[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    setDrafts([]);
    setTenders([]);
    setDocuments([]);
    setFacts([]);
    setApprovals([]);
    setSelectedId("");
    setVersions([]);
    void loadWorkspace();
  }, [companyId, loadWorkspace]);

  const currentFacts = useMemo(
    () =>
      facts.filter(
        (fact) =>
          fact.verification_status === "HUMAN_VERIFIED" &&
          documents.some(
            (document) => document.id === fact.document_id && isCurrent(document),
          ),
      ),
    [documents, facts],
  );
  const selected = useMemo(
    () => drafts.find((draft) => draft.id === selectedId) ?? null,
    [drafts, selectedId],
  );
  const packageSources = useMemo(
    () => [
      ...documents.filter(isCurrent).map((document) => ({
        key: `company_document:${document.id}`,
        source_type: "company_document" as const,
        source_id: document.id,
        label: `${document.filename} · verified Vault evidence`,
      })),
      ...drafts
        .filter(
          (document) =>
            document.status === "approved" &&
            (document.tender_id === null || document.tender_id === tenderId),
        )
        .map((document) => ({
          key: `generated_document:${document.id}`,
          source_type: "generated_document" as const,
          source_id: document.id,
          label: `${document.title}.docx · independently approved`,
        })),
    ],
    [documents, drafts, tenderId],
  );

  useEffect(() => {
    if (!companyId || !selectedId) {
      setVersions([]);
      return;
    }
    void apiRequest<GeneratedDocumentVersion[]>(
      `/companies/${companyId}/generated-documents/${selectedId}/versions`,
    )
      .then(setVersions)
      .catch((cause: unknown) => setError(messageFrom(cause)));
  }, [companyId, selectedId]);

  function toggleValue(
    current: string[],
    value: string,
    setter: (next: string[]) => void,
  ) {
    setter(
      current.includes(value)
        ? current.filter((entry) => entry !== value)
        : [...current, value],
    );
  }

  async function createDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      const section: DraftSectionInput = {
        heading,
        body,
        source_fact_ids: selectedFactIds,
        source_document_ids: selectedSourceDocumentIds,
      };
      const draft = await apiRequest<GeneratedDocument>(
        `/companies/${companyId}/generated-documents`,
        {
          method: "POST",
          body: JSON.stringify({
            title,
            document_kind: kind,
            tender_id: tenderId || null,
            sections: [section],
          }),
        },
      );
      setTitle("");
      setBody("");
      setSelectedFactIds([]);
      setSelectedSourceDocumentIds([]);
      setSelectedId(draft.id);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function saveNewVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId || !selected) return;
    setBusy(true);
    setError("");
    try {
      const section: DraftSectionInput = {
        heading,
        body,
        source_fact_ids: selected.sections[0]?.sources
          .filter((source) => source.source_type === "fact")
          .map((source) => source.id) ?? [],
        source_document_ids: selected.sections[0]?.sources
          .filter((source) => source.source_type === "document")
          .map((source) => source.id) ?? [],
        tender_sources: selected.sections[0]?.sources
          .filter((source) => source.source_type === "tender_document")
          .map((source) => ({
            document_id: source.id,
            quote: typeof source.quote === "string" ? source.quote : "",
            source_locator:
              typeof source.source_locator === "string" ? source.source_locator : null,
            page_number:
              typeof source.page_number === "number" ? source.page_number : null,
          })) ?? [],
      };
      const next = await apiRequest<GeneratedDocument>(
        `/companies/${companyId}/generated-documents/${selected.id}`,
        {
          method: "PUT",
          body: JSON.stringify({
            title,
            document_kind: kind,
            tender_id: selected.tender_id,
            sections: [section],
          }),
        },
      );
      setSelectedId(next.id);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function submitForReview() {
    if (!companyId || !selected) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<DocumentApproval>(
        `/companies/${companyId}/generated-documents/${selected.id}/submit-for-review`,
        { method: "POST" },
      );
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function decideApproval(approvalId: string, status: "approved" | "rejected") {
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<DocumentApproval>(
        `/companies/${companyId}/approvals/${approvalId}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            status,
            review_note: status === "rejected" ? reviewNote : null,
          }),
        },
      );
      setReviewNote("");
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function downloadDraft() {
    if (!companyId || !selected) return;
    setError("");
    try {
      const blob = await apiDownload(
        `/companies/${companyId}/generated-documents/${selected.id}/download`,
      );
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = `${selected.title}.docx`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  }

  async function downloadVersion(versionNumber: number) {
    if (!companyId || !selected) return;
    setError("");
    try {
      const blob = await apiDownload(
        `/companies/${companyId}/generated-documents/${selected.id}/versions/${versionNumber}/download`,
      );
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = `${selected.title}-v${versionNumber}.docx`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  }

  async function analyzeTemplate() {
    if (!companyId || !automationTemplate) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.set("file", automationTemplate);
      const result = await apiRequest<DocumentTemplateAnalysis>(
        `/companies/${companyId}/document-automation/analyze-docx`,
        { method: "POST", body: form },
      );
      setAutomationAnalysis(result);
      setConfirmedDeclarations([]);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function fillTemplate() {
    if (!companyId || !automationTemplate) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.set("file", automationTemplate);
      form.set("values", automationValues);
      form.set("confirmed_declarations", JSON.stringify(confirmedDeclarations));
      form.set("clear_prepopulated", JSON.stringify(clearedPrepopulated));
      const blob = await apiUploadDownload(
        `/companies/${companyId}/document-automation/fill-docx`,
        form,
      );
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = `filled-${automationTemplate.name}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function previewPdf() {
    if (!companyId || !automationPdf) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.set("file", automationPdf);
      const requestedPage = previewPage;
      form.set("page_number", String(requestedPage));
      const { blob, headers } = await apiUploadWithHeaders(
        `/companies/${companyId}/document-automation/preview-pdf`,
        form,
      );
      const pageSize = JSON.parse(headers.get("X-PDF-Page-Size") ?? "null") as
        | [number, number]
        | null;
      const widgets = JSON.parse(headers.get("X-PDF-Widgets") ?? "[]") as Array<{
        name: string;
        rect: number[];
        value?: string;
      }>;
      setPreviewUrl(URL.createObjectURL(blob));
      setPreviewedPage(requestedPage);
      setPreviewPageCount(Number(headers.get("X-PDF-Page-Count") ?? 0));
      setPreviewPageSize(pageSize);
      setPdfWidgets(widgets);
      setPlacementPosition(null);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  function choosePdfPlacement(event: MouseEvent<HTMLImageElement>) {
    if (!previewPageSize || previewedPage === null || !placementLabel.trim()) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const scale = Math.min(
      bounds.width / previewPageSize[0],
      bounds.height / previewPageSize[1],
    );
    const renderedWidth = previewPageSize[0] * scale;
    const renderedHeight = previewPageSize[1] * scale;
    const offsetX = (bounds.width - renderedWidth) / 2;
    const offsetY = (bounds.height - renderedHeight) / 2;
    const displayX = event.clientX - bounds.left - offsetX;
    const displayY = event.clientY - bounds.top - offsetY;
    if (
      displayX < 0 ||
      displayY < 0 ||
      displayX > renderedWidth ||
      displayY > renderedHeight
    ) {
      return;
    }
    const x = displayX / scale;
    const y = displayY / scale;
    setPlacementPosition([Math.round(x), Math.round(y)]);
  }

  async function editPdf() {
    if (!companyId || !automationPdf) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.set("file", automationPdf);
      form.set("field_values", pdfFieldValues);
      if (placementPosition && placementLabel.trim()) {
        form.set(
          "placements",
          JSON.stringify([
            {
              key: placementLabel.trim(),
              page_number: previewedPage ?? previewPage,
              rectangle: [
                placementPosition[0],
                placementPosition[1],
                placementPosition[0] + Number(placementWidth),
                placementPosition[1] + Number(placementHeight),
              ],
              value: placementValue,
              source_kind: placementSourceKind,
              source_id: placementSourceKind === "verified_company_fact" ? placementFactId : null,
              explicitly_confirmed: placementSourceKind === "human_confirmed",
            },
          ]),
        );
      }
      if (automationSignature) {
        if (!signatureAuthorized) {
          throw new Error("Explicit authorization is required before placing a signature image.");
        }
        form.set("signature", automationSignature);
        form.set("signature_page", automationPage);
        form.set("signature_authorized", "true");
        form.set(
          "signature_rect",
          JSON.stringify(automationRect.split(",").map((value) => Number(value.trim()))),
        );
      }
      const blob = await apiUploadDownload(
        `/companies/${companyId}/document-automation/edit-pdf`,
        form,
      );
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = `edited-${automationPdf.name}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function checkBidReadiness() {
    if (!companyId || !tenderId) return;
    setBusy(true);
    setError("");
    try {
      const readiness = await apiRequest<BidReadiness>(
        `/companies/${companyId}/tenders/${tenderId}/bid-readiness`,
      );
      setBidReadiness(readiness);
    } catch (cause) {
      setError(messageFrom(cause));
      setBidReadiness(null);
    } finally {
      setBusy(false);
    }
  }

  async function downloadBidPackage() {
    if (!companyId || !tenderId || bidReadiness?.readiness !== "READY_FOR_HUMAN_REVIEW") return;
    const items = packageSources.filter((source) => packageItemKeys.includes(source.key));
    if (!items.length) {
      setError("Select the exact verified evidence and approved bid documents required in the package.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const blob = await apiDownloadRequest(
        `/companies/${companyId}/tenders/${tenderId}/bid-package`,
        {
          method: "POST",
          body: JSON.stringify({
            items,
            required_item_keys: items.map((item) => item.key),
          }),
        },
      );
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = "bid-package.zip";
      anchor.click();
      URL.revokeObjectURL(url);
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
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">Document centre</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">Create sourced bid drafts.</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
            Drafts are generated locally as DOCX files. Only current, human-verified Vault evidence
            can be attached, and every draft must be reviewed before external use.
          </p>
        </div>
        <select
          className={`${inputClass} md:w-64`}
          value={companyId}
          onChange={(event) => {
            setCompanyId(event.target.value);
            setTenderId("");
            setSelectedId("");
          }}
          aria-label="Select company"
        >
          <option value="">Select a company</option>
          {companies.map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </select>
      </div>

      {error && <div role="alert" className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]">{error}</div>}
      {loading && <p className="mb-4 text-xs text-[#78857e]">Loading document workspace…</p>}
      {!companyId ? (
        <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
          <h2 className="text-sm font-semibold text-ink">Create a company workspace first</h2>
        </section>
      ) : (
        <div className="grid gap-5 xl:grid-cols-[340px_minmax(0,1fr)]">
          <div className="space-y-5">
            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Annexure and PDF automation</h2>
              <p className="mt-1 text-[10px] leading-5 text-[#87938c]">
                Upload a real template or PDF. Generated files require human review; signature images are visual overlays only.
              </p>
              <div className="mt-4 grid gap-3 md:grid-cols-2">
                <div className="space-y-2 rounded-lg border border-[#edf1ee] p-3">
                  <p className="text-[10px] font-semibold text-[#68766e]">DOCX template</p>
                  <input
                    className={inputClass}
                    type="file"
                    accept=".docx"
                    onChange={(event) => {
                      setAutomationTemplate(event.target.files?.[0] ?? null);
                      setAutomationAnalysis(null);
                      setConfirmedDeclarations([]);
                      setClearedPrepopulated([]);
                    }}
                  />
                  <p className="text-[9px] leading-4 text-[#78857e]">
                    Map values as JSON with value, source_kind, source_id (for verified facts), and explicitly_confirmed: true. Example: {"{"}"company_name":{"{"}"value":"Acme Ltd","source_kind":"human_confirmed","explicitly_confirmed":true{"}"}{"}"}
                  </p>
                  <textarea
                    className={inputClass}
                    value={automationValues}
                    onChange={(event) => setAutomationValues(event.target.value)}
                    rows={5}
                    aria-label="Template field values JSON"
                  />
                  <div className="flex gap-2">
                    <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest" onClick={() => void analyzeTemplate()} disabled={busy || !automationTemplate}>Analyze</button>
                    <button className="rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white" onClick={() => void fillTemplate()} disabled={busy || !automationTemplate || !automationAnalysis}>Fill and download</button>
                  </div>
                  {automationAnalysis && (
                    <div className="max-h-64 space-y-3 overflow-y-auto rounded-lg bg-[#f8faf8] p-3 text-[9px] text-[#65736c]">
                      <p>
                        {automationAnalysis.fields.length} fields · {automationAnalysis.table_count} tables ·{" "}
                        {automationAnalysis.paragraph_count} paragraphs
                      </p>
                      <div>
                        <p className="font-semibold text-ink">Detected fields and location</p>
                        {automationAnalysis.fields.map((field) => (
                          <p key={`${field.key}-${field.locator}`} className="mt-1 break-words">
                            <span className="font-medium">{field.label}</span> · {field.field_type}
                            {field.prepopulated ? " · contains existing value" : ""}
                            {" · "}{field.key}
                          </p>
                        ))}
                      </div>
                      {automationAnalysis.prepopulated_fields.length > 0 && (
                        <fieldset className="rounded border border-[#e4e9e5] p-2">
                          <legend className="px-1 font-semibold text-ink">Existing values to clear</legend>
                          {automationAnalysis.prepopulated_fields.map((key) => (
                            <label key={key} className="mt-1 flex items-start gap-2">
                              <input
                                type="checkbox"
                                checked={clearedPrepopulated.includes(key)}
                                onChange={() =>
                                  toggleValue(clearedPrepopulated, key, setClearedPrepopulated)
                                }
                              />
                              <span>{key} — clear only if this example value does not apply.</span>
                            </label>
                          ))}
                        </fieldset>
                      )}
                      {automationAnalysis.declarations_requiring_confirmation.length > 0 && (
                        <fieldset className="rounded border border-[#e4e9e5] p-2">
                          <legend className="px-1 font-semibold text-ink">
                            Legal declarations — review each before confirming
                          </legend>
                          {automationAnalysis.declarations_requiring_confirmation.map((key) => {
                            const field = automationAnalysis.fields.find((item) => item.key === key);
                            return (
                              <label key={key} className="mt-2 flex items-start gap-2">
                                <input
                                  type="checkbox"
                                  checked={confirmedDeclarations.includes(key)}
                                  onChange={() =>
                                    toggleValue(
                                      confirmedDeclarations,
                                      key,
                                      setConfirmedDeclarations,
                                    )
                                  }
                                />
                                <span>
                                  {field?.review_excerpt ?? field?.label ?? key}
                                  <span className="block text-[#87938c]">{field?.locator}</span>
                                </span>
                              </label>
                            );
                          })}
                        </fieldset>
                      )}
                    </div>
                  )}
                </div>
                <div className="space-y-2 rounded-lg border border-[#edf1ee] p-3">
                  <p className="text-[10px] font-semibold text-[#68766e]">PDF preview, fields and signature</p>
                  <input
                    className={inputClass}
                    type="file"
                    accept=".pdf"
                    onChange={(event) => {
                      setAutomationPdf(event.target.files?.[0] ?? null);
                      setPreviewUrl("");
                      setPreviewedPage(null);
                      setPreviewPage(1);
                      setPreviewPageCount(0);
                      setPdfWidgets([]);
                      setPlacementPosition(null);
                    }}
                  />
                  <textarea
                    className={inputClass}
                    value={pdfFieldValues}
                    onChange={(event) => setPdfFieldValues(event.target.value)}
                    rows={3}
                    aria-label="PDF form field values JSON"
                    placeholder='{"field_name":{"value":"...","source_kind":"human_confirmed","explicitly_confirmed":true}}'
                  />
                  <p className="text-[9px] leading-4 text-[#78857e]">
                    PDF form values use the same source/confirmation metadata as DOCX fields; enter only values reviewed for this company.
                  </p>
                  <div className="flex gap-2">
                    <input
                      className={inputClass}
                      type="number"
                      min="1"
                      max={previewPageCount || undefined}
                      value={previewPage}
                      onChange={(event) => {
                        setPreviewPage(Number(event.target.value));
                        setPreviewUrl("");
                        setPreviewedPage(null);
                        setPreviewPageSize(null);
                        setPdfWidgets([]);
                        setPlacementPosition(null);
                      }}
                      aria-label="Preview page number"
                    />
                    <button
                      className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest"
                      onClick={() => void previewPdf()}
                      disabled={busy || !automationPdf}
                    >
                      Preview page
                    </button>
                  </div>
                  {previewPageCount > 0 && (
                    <p className="text-[9px] text-[#65736c]">
                      Page {previewPage} of {previewPageCount}
                      {previewPageSize
                        ? ` · ${Math.round(previewPageSize[0])} × ${Math.round(previewPageSize[1])} PDF points`
                        : ""}
                    </p>
                  )}
                  {pdfWidgets.length > 0 && (
                    <div className="rounded-lg bg-[#f8faf8] p-2 text-[9px] text-[#65736c]">
                      <p className="font-semibold text-ink">Interactive form fields on this page</p>
                      {pdfWidgets.map((widget) => (
                        <p key={widget.name} className="mt-1 break-all">
                          {widget.name}{widget.value ? ` · ${widget.value}` : ""}
                        </p>
                      ))}
                    </div>
                  )}
                  {previewUrl && (
                    <div className="relative">
                      <img
                        src={previewUrl}
                        alt={`PDF page ${previewedPage ?? previewPage} preview`}
                        onClick={choosePdfPlacement}
                        className="max-h-[28rem] w-full cursor-crosshair rounded border border-[#dfe6e1] object-contain"
                      />
                      {placementPosition && previewPageSize && (
                        <svg
                          viewBox={`0 0 ${previewPageSize[0]} ${previewPageSize[1]}`}
                          preserveAspectRatio="xMidYMid meet"
                          className="pointer-events-none absolute inset-0 h-full w-full"
                          aria-hidden="true"
                        >
                          <rect
                            x={placementPosition[0]}
                            y={placementPosition[1]}
                            width={Number(placementWidth)}
                            height={Number(placementHeight)}
                            fill="rgba(182, 63, 47, 0.16)"
                            stroke="#b63f2f"
                            strokeWidth="2"
                          />
                        </svg>
                      )}
                    </div>
                  )}
                  <p className="text-[9px] leading-4 text-[#78857e]">
                    For a non-interactive PDF, enter a field label and value, then click the preview to choose its top-left placement.
                  </p>
                  <input
                    className={inputClass}
                    value={placementLabel}
                    onChange={(event) => setPlacementLabel(event.target.value)}
                    placeholder="Placed field label"
                  />
                  <textarea
                    className={inputClass}
                    value={placementValue}
                    onChange={(event) => setPlacementValue(event.target.value)}
                    placeholder="Field value"
                    rows={2}
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input className={inputClass} value={placementWidth} onChange={(event) => setPlacementWidth(event.target.value)} placeholder="Width (points)" />
                    <input className={inputClass} value={placementHeight} onChange={(event) => setPlacementHeight(event.target.value)} placeholder="Height (points)" />
                  </div>
                  <select
                    className={inputClass}
                    value={placementSourceKind}
                    onChange={(event) =>
                      setPlacementSourceKind(event.target.value as "verified_company_fact" | "human_confirmed")
                    }
                  >
                    <option value="human_confirmed">Human-confirmed value</option>
                    <option value="verified_company_fact">Verified company fact</option>
                  </select>
                  {placementSourceKind === "verified_company_fact" && (
                    <select className={inputClass} value={placementFactId} onChange={(event) => setPlacementFactId(event.target.value)}>
                      <option value="">Select verified fact</option>
                      {currentFacts.map((fact) => (
                        <option key={fact.id} value={fact.id}>{fact.fact_key} · {fact.id}</option>
                      ))}
                    </select>
                  )}
                  <p className="text-[9px] text-[#65736c]">
                    {placementPosition
                      ? `Selected top-left: ${placementPosition[0]}, ${placementPosition[1]} points on page ${previewedPage}.`
                      : "Click the preview after entering a field label to set its position."}
                  </p>
                  <input
                    className={inputClass}
                    type="file"
                    accept=".png"
                    onChange={(event) => {
                      setAutomationSignature(event.target.files?.[0] ?? null);
                      setSignatureAuthorized(false);
                    }}
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input className={inputClass} value={automationPage} onChange={(event) => setAutomationPage(event.target.value)} placeholder="Signature page" />
                    <input className={inputClass} value={automationRect} onChange={(event) => setAutomationRect(event.target.value)} placeholder="x0,y0,x1,y1" />
                  </div>
                  <button
                    className="w-full rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50"
                    onClick={() => {
                      if (placementPosition) {
                        setAutomationPage(String(previewedPage ?? previewPage));
                        setAutomationRect([
                          placementPosition[0],
                          placementPosition[1],
                          placementPosition[0] + Number(placementWidth),
                          placementPosition[1] + Number(placementHeight),
                        ].join(","));
                      }
                    }}
                    disabled={!placementPosition}
                  >
                    Use selected position for signature
                  </button>
                  {automationSignature && (
                    <label className="flex items-start gap-2 text-[9px] leading-4 text-[#68766e]">
                      <input type="checkbox" checked={signatureAuthorized} onChange={(event) => setSignatureAuthorized(event.target.checked)} />
                      I explicitly authorize placing this image as a visual signature overlay. This is not a legally valid digital signature.
                    </label>
                  )}
                  <button className="w-full rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white disabled:opacity-50" onClick={() => void editPdf()} disabled={busy || !automationPdf || (Boolean(automationSignature) && !signatureAuthorized)}>Validate and download PDF</button>
                </div>
              </div>
            </section>

            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Start a draft</h2>
              <form className="mt-4 space-y-3" onSubmit={(event) => void createDraft(event)}>
                <input className={inputClass} value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Document title" maxLength={200} required />
                <input className={inputClass} value={kind} onChange={(event) => setKind(event.target.value)} placeholder="Document kind" maxLength={80} required />
                <select className={inputClass} value={tenderId} onChange={(event) => setTenderId(event.target.value)}>
                  <option value="">Company-level document</option>
                  {tenders.map((tender) => <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>)}
                </select>
                <input className={inputClass} value={heading} onChange={(event) => setHeading(event.target.value)} placeholder="Section heading" maxLength={200} required />
                <textarea className={inputClass} value={body} onChange={(event) => setBody(event.target.value)} rows={6} placeholder="Draft text to include in this section" required />
                <fieldset className="rounded-lg border border-[#edf1ee] p-3">
                  <legend className="px-1 text-[10px] font-semibold text-[#68766e]">Current verified facts</legend>
                  {currentFacts.length ? currentFacts.map((fact) => (
                    <label key={fact.id} className="mt-2 flex items-start gap-2 text-[10px] leading-4 text-[#68766e]">
                      <input type="checkbox" checked={selectedFactIds.includes(fact.id)} onChange={() => toggleValue(selectedFactIds, fact.id, setSelectedFactIds)} />
                      <span>{fact.fact_key} · {fact.document_id}</span>
                    </label>
                  )) : <p className="mt-2 text-[10px] text-[#87938c]">No current verified facts available.</p>}
                </fieldset>
                <fieldset className="rounded-lg border border-[#edf1ee] p-3">
                  <legend className="px-1 text-[10px] font-semibold text-[#68766e]">Current verified documents</legend>
                  {documents.filter(isCurrent).length ? documents.filter(isCurrent).map((document) => (
                    <label key={document.id} className="mt-2 flex items-start gap-2 text-[10px] leading-4 text-[#68766e]">
                      <input type="checkbox" checked={selectedSourceDocumentIds.includes(document.id)} onChange={() => toggleValue(selectedSourceDocumentIds, document.id, setSelectedSourceDocumentIds)} />
                      <span>{document.filename} · {document.category.replace(/_/g, " ")}</span>
                    </label>
                  )) : <p className="mt-2 text-[10px] text-[#87938c]">No current verified documents available.</p>}
                </fieldset>
                <button className="w-full rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50" disabled={busy}>
                  {busy ? "Generating…" : "Generate DOCX draft"}
                </button>
              </form>
            </section>

            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Bid readiness and package</h2>
              <p className="mt-1 text-[10px] leading-5 text-[#87938c]">
                Uses saved extraction, source-linked requirements, current Vault evidence, eligibility, and approved documents. AI analysis and final GeM submission are not run here.
              </p>
              <p className="mt-2 text-[10px] font-medium text-[#68766e]">
                {tenders.find((tender) => tender.id === tenderId)?.title ?? "Select a tender in Start a draft"}
              </p>
              <button
                className="mt-3 rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest"
                onClick={() => void checkBidReadiness()}
                disabled={busy || !tenderId}
              >
                Check workflow readiness
              </button>
              {bidReadiness && (
                <div className="mt-3 space-y-3 rounded-lg bg-[#f8faf8] p-3 text-[9px] text-[#65736c]">
                  <p className="font-semibold text-ink">
                    {bidReadiness.readiness.replace(/_/g, " ")}
                  </p>
                  {bidReadiness.blocking_gaps.length > 0 && (
                    <ul className="list-disc space-y-1 pl-4">
                      {bidReadiness.blocking_gaps.map((gap) => <li key={gap}>{gap}</li>)}
                    </ul>
                  )}
                  {bidReadiness.requirements.map((requirement) => (
                    <p key={requirement.id} className="border-t border-[#e6ebe7] pt-2">
                      {requirement.mandatory ? "Mandatory" : "Optional"} · {requirement.description}
                      {" · "}{requirement.source_traceable ? "source verified" : "source needs review"}
                    </p>
                  ))}
                </div>
              )}
              {packageSources.length > 0 && (
                <fieldset className="mt-4 rounded-lg border border-[#edf1ee] p-3">
                  <legend className="px-1 text-[10px] font-semibold text-[#68766e]">
                    Exact ZIP contents
                  </legend>
                  {packageSources.map((source) => (
                    <label key={source.key} className="mt-2 flex items-start gap-2 text-[9px] leading-4 text-[#68766e]">
                      <input
                        type="checkbox"
                        checked={packageItemKeys.includes(source.key)}
                        onChange={() =>
                          toggleValue(packageItemKeys, source.key, setPackageItemKeys)
                        }
                      />
                      <span>{source.label}</span>
                    </label>
                  ))}
                </fieldset>
              )}
              {tenderId && packageSources.length === 0 && (
                <p className="mt-3 text-[9px] text-[#87938c]">
                  No current verified Vault files or independently approved generated documents are available for this tender.
                </p>
              )}
              <button
                className="mt-3 w-full rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white disabled:opacity-50"
                onClick={() => void downloadBidPackage()}
                disabled={
                  busy ||
                  !tenderId ||
                  packageItemKeys.length === 0 ||
                  bidReadiness?.readiness !== "READY_FOR_HUMAN_REVIEW"
                }
              >
                Validate and download exact ZIP
              </button>
              <p className="mt-2 text-[9px] leading-4 text-[#87938c]">
                The package is blocked until mandatory requirements have traceable tender evidence, configured company evidence is current, eligibility is review-ready, and an approved bid document exists. Human review and submission remain required.
              </p>
            </section>

            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-ink">Draft documents</h2>
                <span className="text-[10px] text-[#87938c]">{drafts.length}</span>
              </div>
              <div className="mt-3 space-y-2">
                {drafts.map((draft) => (
                  <button
                    key={draft.id}
                    className={`w-full rounded-lg border p-3 text-left ${draft.id === selectedId ? "border-[#9cc2aa] bg-[#f1f7f2]" : "border-[#edf1ee]"}`}
                    onClick={() => {
                      setSelectedId(draft.id);
                      setTitle(draft.title);
                      setKind(draft.document_kind);
                      setHeading(draft.sections[0]?.heading ?? "");
                      setBody(draft.sections[0]?.body ?? "");
                    }}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium text-ink">{draft.title}</span>
                      <span className={`rounded-full px-2 py-1 text-[8px] font-semibold ${statusStyle(draft.status)}`}>{draft.status.replace(/_/g, " ")}</span>
                    </span>
                    <span className="mt-1 block text-[9px] text-[#87938c]">Version {draft.current_version} · {draft.document_kind}</span>
                  </button>
                ))}
                {!drafts.length && <p className="text-xs text-[#87938c]">No drafts yet.</p>}
              </div>
            </section>
          </div>

          <div className="space-y-5">
            {selected ? (
              <>
                <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
                  <div className="flex flex-col justify-between gap-3 md:flex-row md:items-start">
                    <div>
                      <span className={`rounded-full px-2.5 py-1 text-[9px] font-semibold ${statusStyle(selected.status)}`}>{selected.status.replace(/_/g, " ")}</span>
                      <h2 className="mt-3 text-xl font-semibold text-ink">{selected.title}</h2>
                      <p className="mt-1 text-[10px] text-[#87938c]">Version {selected.current_version} · SHA-256 {selected.content_hash.slice(0, 16)}…</p>
                      {selected.review_note && <p className="mt-2 text-xs text-[#934e37]">{selected.review_note}</p>}
                    </div>
                    <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-xs font-semibold text-forest" onClick={() => void downloadDraft()}>
                      Download DOCX
                    </button>
                  </div>
                  {selected.status !== "pending_approval" && (
                    <form className="mt-5 space-y-3 border-t border-[#edf1ee] pt-4" onSubmit={(event) => void saveNewVersion(event)}>
                      <p className="text-[10px] font-semibold text-[#68766e]">Edit to create a new draft version</p>
                      <input className={inputClass} value={title} onChange={(event) => setTitle(event.target.value)} required maxLength={200} />
                      <input className={inputClass} value={heading} onChange={(event) => setHeading(event.target.value)} required maxLength={200} />
                      <textarea className={inputClass} value={body} onChange={(event) => setBody(event.target.value)} rows={5} required />
                      <button className="rounded-lg border border-[#dfe8e1] px-3 py-2 text-xs font-semibold text-forest disabled:opacity-50" disabled={busy}>
                        Save new version
                      </button>
                      {selected.status !== "approved" && (
                        <button className="ml-2 rounded-lg bg-forest px-3 py-2 text-xs font-semibold text-white disabled:opacity-50" type="button" onClick={() => void submitForReview()} disabled={busy}>
                          Submit for approval
                        </button>
                      )}
                    </form>
                  )}
                  <div className="mt-5 border-t border-[#edf1ee] pt-4">
                    <h3 className="text-xs font-semibold text-ink">Draft content and sources</h3>
                    {selected.sections.map((section, index) => (
                      <div key={`${section.heading}-${index}`} className="mt-3 rounded-lg bg-[#f8faf8] p-3">
                        <p className="text-xs font-semibold text-ink">{section.heading}</p>
                        <p className="mt-2 whitespace-pre-wrap text-xs leading-5 text-[#526158]">{section.body}</p>
                        <div className="mt-3 flex flex-wrap gap-1">
                          {section.sources.map((source) => (
                            <span key={`${source.source_type}-${source.id}`} className="rounded-full bg-white px-2 py-1 text-[9px] text-[#65736c]">
                              {source.source_type}: {source.label}
                            </span>
                          ))}
                          {!section.sources.length && <span className="text-[9px] text-[#9b6e35]">No source links attached</span>}
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-5 border-t border-[#edf1ee] pt-4">
                    <h3 className="text-xs font-semibold text-ink">Version history</h3>
                    <div className="mt-2 space-y-2">
                      {versions.map((version) => (
                        <div key={version.id} className="flex justify-between gap-2 text-[10px] text-[#78857e]">
                          <span>Version {version.version_number} · {new Date(version.created_at).toLocaleString()}</span>
                          <span className="flex items-center gap-2">
                            {version.content_hash.slice(0, 12)}…
                            <button className="font-semibold text-forest hover:underline" onClick={() => void downloadVersion(version.version_number)}>Download</button>
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </section>
              </>
            ) : (
              <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
                <h2 className="text-sm font-semibold text-ink">Select a draft to review</h2>
                <p className="mt-2 text-xs text-[#78857e]">Generated files remain private to this company workspace.</p>
              </section>
            )}

            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Approval queue</h2>
              {approvals.length ? (
                <div className="mt-3 space-y-3">
                  {approvals.map((approval) => (
                    <div key={approval.id} className="rounded-lg border border-[#edf1ee] p-3">
                      <p className="text-xs font-medium text-ink">
                        {drafts.find((draft) => draft.id === approval.payload.document_id)?.title ?? "Generated document"}
                      </p>
                      <p className="mt-1 text-[9px] text-[#87938c]">Version {approval.payload.version} · submitted {new Date(approval.created_at).toLocaleString()}</p>
                      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                        <input className={inputClass} value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="Required reason for rejection" maxLength={2000} />
                        <button className="rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white disabled:opacity-50" onClick={() => void decideApproval(approval.id, "approved")} disabled={busy}>Approve</button>
                        <button className="rounded-lg border border-[#e4cfc8] px-3 py-2 text-[10px] font-semibold text-[#934e37] disabled:opacity-50" onClick={() => void decideApproval(approval.id, "rejected")} disabled={busy || !reviewNote.trim()}>Reject</button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mt-2 text-xs text-[#87938c]">No pending document approvals.</p>
              )}
              <p className="mt-3 text-[9px] leading-4 text-[#9aa49e]">
                Approval is an internal review only. It never submits a bid or certifies legal compliance.
              </p>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
