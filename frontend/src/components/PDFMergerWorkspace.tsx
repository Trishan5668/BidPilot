"use client";

import { DragEvent, useEffect, useMemo, useState } from "react";
import { apiRequest, apiUploadWithHeaders, Company } from "@/lib/api";

type InspectionItem = {
  file_index: number;
  filename: string;
  size_bytes: number;
  status: "ready" | "error";
  page_count: number | null;
  interactive_field_count: number;
  signature_field_count: number;
  message: string | null;
};

type MergeFile = {
  id: string;
  file: File;
  included: boolean;
  status: "checking" | "ready" | "error";
  pageCount: number;
  interactiveFieldCount: number;
  signatureFieldCount: number;
  pageRanges: string;
  rotations: Record<number, number>;
  error: string;
};

type MergeInspection = { items: InspectionItem[] };
type MergePlan = {
  sources: {
    file_index: number;
    page_ranges: string;
    rotations: { page_number: number; degrees: number }[];
  }[];
  confirm_related_bundle: boolean;
  acknowledge_pdf_features: boolean;
};

const MAX_FILES = 10;
const MAX_FILE_BYTES = 25 * 1024 * 1024;

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "PDF processing failed.";
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function newId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export default function PDFMergerWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [files, setFiles] = useState<MergeFile[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewPage, setPreviewPage] = useState(1);
  const [mergedUrl, setMergedUrl] = useState("");
  const [mergedPageCount, setMergedPageCount] = useState(0);
  const [mergeConfirmed, setMergeConfirmed] = useState(false);
  const [featuresAcknowledged, setFeaturesAcknowledged] = useState(false);
  const [draggedId, setDraggedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const inputClass =
    "w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-xs text-ink outline-none focus:border-forest";

  const selectedFile = useMemo(
    () => files.find((item) => item.id === selectedId) ?? null,
    [files, selectedId],
  );
  const includedFiles = files.filter((item) => item.included);
  const allReady =
    includedFiles.length >= 2 && includedFiles.every((item) => item.status === "ready");

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
    }
  }, [companies, companyId]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      if (mergedUrl) URL.revokeObjectURL(mergedUrl);
    };
  }, [mergedUrl, previewUrl]);

  useEffect(() => {
    setFiles([]);
    setSelectedId("");
    setMergeConfirmed(false);
    setFeaturesAcknowledged(false);
    setMergedUrl((current) => {
      if (current) URL.revokeObjectURL(current);
      return "";
    });
    setPreviewUrl((current) => {
      if (current) URL.revokeObjectURL(current);
      return "";
    });
    setWarnings([]);
    setError("");
    setNotice("");
  }, [companyId]);

  function replacePreviewUrl(url: string) {
    setPreviewUrl((previous) => {
      if (previous) URL.revokeObjectURL(previous);
      return url;
    });
  }

  function replaceMergedUrl(url: string) {
    setMergedUrl((previous) => {
      if (previous) URL.revokeObjectURL(previous);
      return url;
    });
  }

  async function addFiles(incoming: File[]) {
    if (!companyId || incoming.length === 0) return;
    setError("");
    setNotice("");
    setMergeConfirmed(false);
    setFeaturesAcknowledged(false);
    setWarnings([]);
    replaceMergedUrl("");
    const candidates = incoming.map<MergeFile>((file) => ({
      id: newId(),
      file,
      included: true,
      status: file.size > MAX_FILE_BYTES ? "error" : "checking",
      pageCount: 0,
      interactiveFieldCount: 0,
      signatureFieldCount: 0,
      pageRanges: "",
      rotations: {},
      error: file.size > MAX_FILE_BYTES ? "The PDF exceeds the 25 MiB limit." : "",
    }));
    const combined = [...files, ...candidates];
    if (combined.length > MAX_FILES) {
      setError("Select no more than 10 PDFs for one merge.");
      return;
    }
    setFiles(combined);
    if (!selectedId) setSelectedId(candidates[0].id);
    const inspectable = candidates.filter((item) => item.status === "checking");
    if (!inspectable.length) return;
    const form = new FormData();
    inspectable.forEach((item) => form.append("files", item.file));
    try {
      const result = await apiRequest<MergeInspection>(
        `/companies/${companyId}/pdf-tools/inspect`,
        { method: "POST", body: form },
      );
      setFiles((current) =>
        current.map((item) => {
          const index = inspectable.findIndex((candidate) => candidate.id === item.id);
          if (index < 0) return item;
          const inspected = result.items[index];
          if (!inspected || inspected.status !== "ready") {
            return {
              ...item,
              status: "error",
              error: inspected?.message ?? "The server could not inspect this PDF.",
            };
          }
          return {
            ...item,
            status: "ready",
            pageCount: inspected.page_count ?? 0,
            interactiveFieldCount: inspected.interactive_field_count,
            signatureFieldCount: inspected.signature_field_count,
            error: "",
          };
        }),
      );
    } catch (cause) {
      const message = messageFrom(cause);
      setError(message);
      setFiles((current) =>
        current.map((item) =>
          inspectable.some((candidate) => candidate.id === item.id)
            ? { ...item, status: "error", error: message }
            : item,
        ),
      );
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    const dropped = Array.from(event.dataTransfer.files).filter(
      (file) => file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf"),
    );
    if (!dropped.length) {
      setError("Drop PDF files here. Other file types are not supported.");
      return;
    }
    void addFiles(dropped);
  }

  function moveFile(sourceId: string, targetId: string) {
    if (!sourceId || !targetId || sourceId === targetId) return;
    setFiles((current) => {
      const sourceIndex = current.findIndex((item) => item.id === sourceId);
      const targetIndex = current.findIndex((item) => item.id === targetId);
      if (sourceIndex < 0 || targetIndex < 0) return current;
      const reordered = [...current];
      const [moved] = reordered.splice(sourceIndex, 1);
      reordered.splice(targetIndex, 0, moved);
      return reordered;
    });
    setMergeConfirmed(false);
    replaceMergedUrl("");
  }

  function removeFile(id: string) {
    setFiles((current) => current.filter((item) => item.id !== id));
    if (selectedId === id) {
      setSelectedId(files.find((item) => item.id !== id)?.id ?? "");
      setPreviewPage(1);
      replacePreviewUrl("");
    }
    setMergeConfirmed(false);
    replaceMergedUrl("");
  }

  async function previewSourcePage() {
    if (!companyId || !selectedFile || selectedFile.status !== "ready") return;
    setPreviewing(true);
    setError("");
    try {
      const form = new FormData();
      form.set("file", selectedFile.file);
      form.set("page_number", String(previewPage));
      const { blob } = await apiUploadWithHeaders(
        `/companies/${companyId}/pdf-tools/preview`,
        form,
      );
      replacePreviewUrl(URL.createObjectURL(blob));
    } catch (cause) {
      setError(messageFrom(cause));
      replacePreviewUrl("");
    } finally {
      setPreviewing(false);
    }
  }

  function updateCurrentRotation() {
    if (!selectedFile) return;
    setFiles((current) =>
      current.map((item) =>
        item.id === selectedFile.id
          ? {
              ...item,
              rotations: {
                ...item.rotations,
                [previewPage]: ((item.rotations[previewPage] ?? 0) + 90) % 360,
              },
            }
          : item,
      ),
    );
    setMergeConfirmed(false);
    replaceMergedUrl("");
  }

  async function mergePDFs() {
    if (!companyId || !allReady) return;
    setBusy(true);
    setError("");
    setNotice("");
    setWarnings([]);
    try {
      const form = new FormData();
      includedFiles.forEach((item) => form.append("files", item.file));
      const plan: MergePlan = {
        sources: includedFiles.map((item, file_index) => ({
          file_index,
          page_ranges: item.pageRanges,
          rotations: Object.entries(item.rotations)
            .filter(([, degrees]) => degrees !== 0)
            .map(([page, degrees]) => ({
              page_number: Number(page),
              degrees,
            })),
        })),
        confirm_related_bundle: mergeConfirmed,
        acknowledge_pdf_features: featuresAcknowledged,
      };
      form.set("merge_plan", JSON.stringify(plan));
      const { blob, headers } = await apiUploadWithHeaders(
        `/companies/${companyId}/pdf-tools/merge`,
        form,
      );
      const pageCount = Number(headers.get("X-PDF-Page-Count") ?? "0");
      const outputWarnings = JSON.parse(headers.get("X-PDF-Warnings") ?? "[]") as string[];
      replaceMergedUrl(URL.createObjectURL(blob));
      setMergedPageCount(pageCount);
      setWarnings(outputWarnings);
      setNotice(`Merged PDF generated and validated (${pageCount} pages).`);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  function downloadMergedPDF() {
    if (!mergedUrl) return;
    const anchor = window.document.createElement("a");
    anchor.href = mergedUrl;
    anchor.download = "merged-bid-documents.pdf";
    anchor.click();
  }

  if (!companies.length) {
    return (
      <div className="rounded-2xl border border-[#e7ece8] bg-white p-8 text-sm text-[#65736c]">
        Create or join a company before using PDF Tools.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-forest">
            PDF Tools
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-ink">Merge PDFs</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#718078]">
            Reorder source files, choose page ranges, preview and rotate pages, then create a
            downloadable combined PDF. Source files are not changed or stored by this tool.
          </p>
        </div>
        <label className="min-w-[220px] text-[10px] font-semibold text-[#68766e]">
          Company workspace
          <select
            className={`${inputClass} mt-1`}
            value={companyId}
            onChange={(event) => setCompanyId(event.target.value)}
            disabled={busy || previewing}
          >
            {companies.map((company) => (
              <option key={company.id} value={company.id}>
                {company.legal_name || company.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-[#efd4cc] bg-[#fff4f0] p-3 text-xs text-[#8e4935]">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-lg border border-[#d5e8d9] bg-[#f0f8f1] p-3 text-xs text-[#356344]">
          {notice}
        </p>
      )}

      <section
        onDragOver={(event) => event.preventDefault()}
        onDrop={handleDrop}
        className="rounded-2xl border-2 border-dashed border-[#cbd9ce] bg-white p-6 text-center"
      >
        <p className="text-sm font-semibold text-ink">Add PDF documents</p>
        <p className="mt-1 text-xs text-[#7b8981]">
          Drop files here or choose up to 10 PDFs. Maximum 25 MiB per file, 100 MiB total.
        </p>
        <label className="mt-4 inline-flex cursor-pointer rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#244b38]">
          Choose PDFs
          <input
            type="file"
            accept="application/pdf,.pdf"
            multiple
            className="sr-only"
            onChange={(event) => {
              void addFiles(Array.from(event.currentTarget.files ?? []));
              event.currentTarget.value = "";
            }}
          />
        </label>
      </section>

      {files.length > 0 && (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(360px,0.95fr)]">
          <section className="rounded-2xl border border-[#e7ece8] bg-white p-5">
            <div className="mb-4 flex items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-ink">Merge order and page selection</h2>
                <p className="mt-1 text-[10px] text-[#829089]">
                  Drag rows or use the arrow controls to change order.
                </p>
              </div>
              <button
                type="button"
                disabled={previewing}
                onClick={() => {
                  setFiles([]);
                  setSelectedId("");
                  setMergeConfirmed(false);
                  setFeaturesAcknowledged(false);
                  replacePreviewUrl("");
                  replaceMergedUrl("");
                }}
                className="text-[10px] font-semibold text-[#9b5039] hover:underline"
              >
                Clear all
              </button>
            </div>
            <ol className="space-y-2">
              {files.map((item, index) => (
                <li
                  key={item.id}
                  draggable
                  onDragStart={() => setDraggedId(item.id)}
                  onDragOver={(event) => event.preventDefault()}
                  onDrop={(event) => {
                    event.preventDefault();
                    moveFile(draggedId, item.id);
                    setDraggedId("");
                  }}
                  onDragEnd={() => setDraggedId("")}
                  className={`rounded-xl border p-3 ${
                    item.id === selectedId ? "border-[#9ab9a0] bg-[#f8fbf8]" : "border-[#edf1ee]"
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <label className="mt-1 flex shrink-0 items-center gap-1 text-[9px] text-[#68766e]">
                      <input
                        type="checkbox"
                        checked={item.included}
                        onChange={(event) => {
                          setFiles((current) =>
                            current.map((candidate) =>
                              candidate.id === item.id
                                ? { ...candidate, included: event.target.checked }
                                : candidate,
                            ),
                          );
                          setMergeConfirmed(false);
                          replaceMergedUrl("");
                        }}
                        aria-label={`Include ${item.file.name} in merge`}
                      />
                      Include
                    </label>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedId(item.id);
                        setPreviewPage(1);
                        replacePreviewUrl("");
                      }}
                      className="min-w-0 flex-1 text-left"
                    >
                      <span className="flex items-center gap-2 text-xs font-semibold text-ink">
                        <span className="grid h-5 w-5 shrink-0 place-items-center rounded bg-[#eaf1eb] text-[10px] text-forest">
                          {index + 1}
                        </span>
                        <span className="truncate">{item.file.name}</span>
                      </span>
                      <span className="mt-1 block pl-7 text-[10px] text-[#829089]">
                        {item.status === "checking"
                          ? "Inspecting PDF…"
                          : item.status === "ready"
                            ? `${item.pageCount} pages · ${formatBytes(item.file.size)}`
                            : `Needs attention · ${formatBytes(item.file.size)}`}
                      </span>
                      {item.error && (
                        <span className="mt-1 block pl-7 text-[10px] text-[#9b5039]">
                          {item.error}
                        </span>
                      )}
                    </button>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        aria-label={`Move ${item.file.name} up`}
                        disabled={index === 0}
                        onClick={() => moveFile(item.id, files[index - 1]?.id ?? "")}
                        className="rounded border border-[#dfe6e1] px-2 py-1 text-xs text-forest disabled:opacity-40"
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        aria-label={`Move ${item.file.name} down`}
                        disabled={index === files.length - 1}
                        onClick={() => moveFile(item.id, files[index + 1]?.id ?? "")}
                        className="rounded border border-[#dfe6e1] px-2 py-1 text-xs text-forest disabled:opacity-40"
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        aria-label={`Remove ${item.file.name}`}
                        onClick={() => removeFile(item.id)}
                        className="rounded px-2 py-1 text-xs text-[#9b5039] hover:bg-[#fff4f0]"
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                  {item.status === "ready" && (
                    <div className="mt-3 pl-7">
                      <label className="text-[10px] font-semibold text-[#68766e]">
                        Page ranges
                        <input
                          className={`${inputClass} mt-1`}
                          value={item.pageRanges}
                          onChange={(event) => {
                            setFiles((current) =>
                              current.map((candidate) =>
                                candidate.id === item.id
                                  ? { ...candidate, pageRanges: event.target.value }
                                  : candidate,
                              ),
                            );
                            setMergeConfirmed(false);
                            replaceMergedUrl("");
                          }}
                          placeholder={`All pages (1-${item.pageCount}) or e.g. 1-3,5`}
                        />
                      </label>
                      {(item.interactiveFieldCount > 0 || item.signatureFieldCount > 0) && (
                        <p className="mt-2 text-[10px] leading-4 text-[#8a682e]">
                          Found {item.interactiveFieldCount} interactive form field(s)
                          {item.signatureFieldCount > 0
                            ? `, including ${item.signatureFieldCount} signature field(s)`
                            : ""}
                          . Their behavior and signature validity may not carry over.
                        </p>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ol>

            <div className="mt-5 space-y-3 border-t border-[#edf1ee] pt-4">
              <label className="flex items-start gap-2 text-[10px] leading-4 text-[#68766e]">
                <input
                  type="checkbox"
                  checked={mergeConfirmed}
                  onChange={(event) => setMergeConfirmed(event.target.checked)}
                />
                I reviewed the order and confirm these PDFs are intended to be combined as one bid
                or evidence package.
              </label>
              <label className="flex items-start gap-2 text-[10px] leading-4 text-[#68766e]">
                <input
                  type="checkbox"
                  checked={featuresAcknowledged}
                  onChange={(event) => setFeaturesAcknowledged(event.target.checked)}
                />
                I understand a new merged file is created; source digital signatures will not
                validate that output, and interactive form fields may no longer be editable.
              </label>
              <button
                type="button"
                disabled={busy || !allReady || !mergeConfirmed || !featuresAcknowledged}
                onClick={() => void mergePDFs()}
                className="w-full rounded-lg bg-forest px-4 py-3 text-xs font-semibold text-white hover:bg-[#244b38] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy ? "Merging and validating…" : "Merge selected PDFs"}
              </button>
            </div>
          </section>

          <section className="space-y-5">
            <div className="rounded-2xl border border-[#e7ece8] bg-white p-5">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-ink">Source page preview</h2>
                  <p className="mt-1 text-[10px] text-[#829089]">
                    Preview the selected page before combining.
                  </p>
                </div>
                {selectedFile?.status === "ready" && (
                  <span className="text-[10px] text-[#68766e]">
                    Page {previewPage} of {selectedFile.pageCount}
                  </span>
                )}
              </div>
              {selectedFile?.status === "ready" ? (
                <>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={previewPage <= 1 || previewing}
                      onClick={() => {
                        setPreviewPage((current) => Math.max(1, current - 1));
                        replacePreviewUrl("");
                      }}
                      className="rounded border border-[#dfe6e1] px-3 py-1.5 text-[10px] disabled:opacity-40"
                    >
                      Previous page
                    </button>
                    <button
                      type="button"
                      disabled={previewPage >= selectedFile.pageCount || previewing}
                      onClick={() => {
                        setPreviewPage((current) =>
                          Math.min(selectedFile.pageCount, current + 1),
                        );
                        replacePreviewUrl("");
                      }}
                      className="rounded border border-[#dfe6e1] px-3 py-1.5 text-[10px] disabled:opacity-40"
                    >
                      Next page
                    </button>
                    <button
                      type="button"
                      disabled={previewing}
                      onClick={updateCurrentRotation}
                      className="rounded border border-[#dfe6e1] px-3 py-1.5 text-[10px] text-forest"
                    >
                      Rotate page 90° · current {selectedFile.rotations[previewPage] ?? 0}°
                    </button>
                    <button
                      type="button"
                      onClick={() => void previewSourcePage()}
                      disabled={previewing}
                      className="ml-auto rounded bg-[#eaf1eb] px-3 py-1.5 text-[10px] font-semibold text-forest disabled:opacity-50"
                    >
                      {previewing ? "Rendering…" : "Preview page"}
                    </button>
                  </div>
                  <div className="mt-3 grid min-h-[260px] place-items-center overflow-hidden rounded-xl border border-[#edf1ee] bg-[#f7f9f7] p-3">
                    {previewUrl ? (
                      <img
                        src={previewUrl}
                        alt={`${selectedFile.file.name}, page ${previewPage}`}
                        className="max-h-[55vh] max-w-full object-contain"
                        style={{
                          transform: `rotate(${selectedFile.rotations[previewPage] ?? 0}deg)`,
                        }}
                      />
                    ) : (
                      <p className="text-xs text-[#87938c]">Select “Preview page” to render it.</p>
                    )}
                  </div>
                </>
              ) : (
                <p className="mt-4 rounded-lg bg-[#f7f9f7] p-4 text-xs text-[#87938c]">
                  Choose a ready PDF in the list to inspect its pages.
                </p>
              )}
            </div>

            {mergedUrl && (
              <div className="rounded-2xl border border-[#e7ece8] bg-white p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-semibold text-ink">Merged PDF preview</h2>
                    <p className="mt-1 text-[10px] text-[#829089]">
                      Output passed PDF reopen and page-count validation · {mergedPageCount} pages
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={downloadMergedPDF}
                    className="rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white"
                  >
                    Download PDF
                  </button>
                </div>
                {warnings.length > 0 && (
                  <ul className="mt-3 space-y-1 text-[10px] leading-4 text-[#8a682e]">
                    {warnings.map((warning) => <li key={warning}>{warning}</li>)}
                  </ul>
                )}
                <iframe
                  title="Merged PDF preview"
                  src={`${mergedUrl}#page=1`}
                  className="mt-3 h-[460px] w-full rounded-lg border border-[#edf1ee]"
                />
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
