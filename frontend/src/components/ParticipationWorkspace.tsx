"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  Company,
  EligibilityCheck,
  GeneratedDocument,
  Participation,
  ParticipationChecklist,
  ParticipationEvent,
  Tender,
} from "@/lib/api";

const checklistItems: {
  key: keyof ParticipationChecklist;
  label: string;
}[] = [
  { key: "legal_compliance_confirmed", label: "Human confirmed legal and mandatory declarations" },
  { key: "eligibility_reviewed", label: "Human reviewed the eligibility report and evidence" },
  { key: "documents_reviewed", label: "Human reviewed the approved document and attachments" },
  { key: "commercial_terms_reviewed", label: "Human reviewed pricing and commercial terms" },
];

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function statusStyle(status: string) {
  if (status === "ready_for_submission" || status === "recorded_as_submitted") {
    return "bg-[#eaf4ec] text-[#356344]";
  }
  if (status === "withdrawn") return "bg-[#f0f3f1] text-[#65736c]";
  if (status === "awaiting_human_review") return "bg-[#fff6e5] text-[#8a682e]";
  return "bg-[#edf4fb] text-[#4773a2]";
}

export default function ParticipationWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [documents, setDocuments] = useState<GeneratedDocument[]>([]);
  const [participations, setParticipations] = useState<Participation[]>([]);
  const [tenderId, setTenderId] = useState("");
  const [checks, setChecks] = useState<EligibilityCheck[]>([]);
  const [checkId, setCheckId] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [events, setEvents] = useState<ParticipationEvent[]>([]);
  const [reviewNote, setReviewNote] = useState("");
  const [externalReference, setExternalReference] = useState("");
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
    if (!companyId) {
      setTenders([]);
      setDocuments([]);
      setParticipations([]);
      setSelectedId("");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [nextTenders, nextDocuments, nextParticipations] = await Promise.all([
        apiRequest<Tender[]>(`/companies/${companyId}/tenders`),
        apiRequest<GeneratedDocument[]>(`/companies/${companyId}/generated-documents`),
        apiRequest<Participation[]>(`/companies/${companyId}/participations`),
      ]);
      setTenders(nextTenders);
      setDocuments(nextDocuments);
      setParticipations(nextParticipations);
      setTenderId((current) =>
        nextTenders.some((tender) => tender.id === current)
          ? current
          : (nextTenders[0]?.id ?? ""),
      );
      setSelectedId((current) =>
        nextParticipations.some((participation) => participation.id === current)
          ? current
          : (nextParticipations[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    setTenders([]);
    setDocuments([]);
    setParticipations([]);
    setChecks([]);
    setSelectedId("");
    setTenderId("");
    void loadWorkspace();
  }, [loadWorkspace]);

  useEffect(() => {
    if (!companyId || !tenderId) {
      setChecks([]);
      setCheckId("");
      return;
    }
    let active = true;
    void apiRequest<EligibilityCheck[]>(
      `/companies/${companyId}/tenders/${tenderId}/eligibility/checks`,
    )
      .then((nextChecks) => {
        if (active) {
          setChecks(nextChecks);
          setCheckId((current) =>
            nextChecks.some((check) => check.id === current)
              ? current
              : (nextChecks[0]?.id ?? ""),
          );
        }
      })
      .catch((cause: unknown) => {
        if (active) setError(messageFrom(cause));
      });
    return () => {
      active = false;
    };
  }, [companyId, tenderId]);

  const selected = useMemo(
    () => participations.find((participation) => participation.id === selectedId) ?? null,
    [participations, selectedId],
  );
  const currentTender = tenders.find((tender) => tender.id === tenderId);
  const currentChecks = checks.filter((check) => check.tender_id === tenderId);
  const approvedDocuments = documents.filter(
    (document) =>
      document.status === "approved" &&
      (document.tender_id === null || document.tender_id === tenderId),
  );

  useEffect(() => {
    if (!companyId || !selectedId) {
      setEvents([]);
      return;
    }
    void apiRequest<ParticipationEvent[]>(
      `/companies/${companyId}/participations/${selectedId}/events`,
    )
      .then(setEvents)
      .catch((cause: unknown) => setError(messageFrom(cause)));
  }, [companyId, selectedId]);

  async function createParticipation() {
    if (!companyId || !tenderId || !checkId || !documentId) return;
    setBusy(true);
    setError("");
    try {
      const participation = await apiRequest<Participation>(
        `/companies/${companyId}/participations`,
        {
          method: "POST",
          body: JSON.stringify({
            tender_id: tenderId,
            eligibility_check_id: checkId,
            generated_document_id: documentId,
          }),
        },
      );
      setSelectedId(participation.id);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function updateChecklist(
    key: keyof ParticipationChecklist,
    value: boolean,
  ) {
    if (!companyId || !selected) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<Participation>(
        `/companies/${companyId}/participations/${selected.id}/checklist`,
        { method: "PATCH", body: JSON.stringify({ [key]: value }) },
      );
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
      await apiRequest<Participation>(
        `/companies/${companyId}/participations/${selected.id}/submit-for-review`,
        { method: "POST" },
      );
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function reviewParticipation(status: "approved" | "rejected") {
    if (!companyId || !selected) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<Participation>(
        `/companies/${companyId}/participations/${selected.id}/review`,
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

  async function recordSubmission() {
    if (!companyId || !selected) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<Participation>(
        `/companies/${companyId}/participations/${selected.id}/record-submission`,
        {
          method: "POST",
          body: JSON.stringify({
            external_reference: externalReference,
            human_submitted: true,
          }),
        },
      );
      setExternalReference("");
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function withdraw() {
    if (!companyId || !selected) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<Participation>(
        `/companies/${companyId}/participations/${selected.id}/withdraw`,
        { method: "POST" },
      );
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
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">Guided participation</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">Coordinate a human-led bid.</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
            Track preparation, independent review, and your own submission reference. BidPilot never
            fills a portal form or submits a bid; a person remains responsible for every declaration
            and the final transaction.
          </p>
        </div>
        <select className={`${inputClass} md:w-64`} value={companyId} onChange={(event) => setCompanyId(event.target.value)} aria-label="Select company">
          <option value="">Select a company</option>
          {companies.map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </select>
      </div>

      {error && <div role="alert" className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]">{error}</div>}
      {loading && <p className="mb-4 text-xs text-[#78857e]">Loading participation records…</p>}
      {!companyId ? (
        <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
          <h2 className="text-sm font-semibold text-ink">Create a company workspace first</h2>
        </section>
      ) : (
        <div className="grid gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
          <div className="space-y-5">
            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Start a participation record</h2>
              <div className="mt-4 space-y-3">
                <select className={inputClass} value={tenderId} onChange={(event) => setTenderId(event.target.value)}>
                  <option value="">Select a tender</option>
                  {tenders.map((tender) => <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>)}
                </select>
                <select className={inputClass} value={checkId} onChange={(event) => setCheckId(event.target.value)} disabled={!tenderId}>
                  <option value="">Select an eligibility report</option>
                  {currentChecks.map((check) => <option key={check.id} value={check.id}>{check.status} · {new Date(check.created_at).toLocaleString()}</option>)}
                </select>
                <select className={inputClass} value={documentId} onChange={(event) => setDocumentId(event.target.value)}>
                  <option value="">Select an approved document</option>
                  {approvedDocuments.map((document) => <option key={document.id} value={document.id}>{document.title} · v{document.current_version}</option>)}
                </select>
                <button className="w-full rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50" onClick={() => void createParticipation()} disabled={busy || !tenderId || !checkId || !documentId}>
                  Create preparation record
                </button>
              </div>
            </section>
            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-ink">Participation history</h2>
                <span className="text-[10px] text-[#87938c]">{participations.length}</span>
              </div>
              <div className="mt-3 space-y-2">
                {participations.map((participation) => {
                  const tender = tenders.find((item) => item.id === participation.tender_id);
                  return (
                    <button key={participation.id} className={`w-full rounded-lg border p-3 text-left ${participation.id === selectedId ? "border-[#9cc2aa] bg-[#f1f7f2]" : "border-[#edf1ee]"}`} onClick={() => setSelectedId(participation.id)}>
                      <span className="block truncate text-xs font-medium text-ink">{tender?.title ?? "Tender"}</span>
                      <span className={`mt-2 inline-block rounded-full px-2 py-1 text-[8px] font-semibold ${statusStyle(participation.status)}`}>{participation.status.replace(/_/g, " ")}</span>
                    </button>
                  );
                })}
                {!participations.length && <p className="text-xs text-[#87938c]">No participation records yet.</p>}
              </div>
            </section>
          </div>

          {selected ? (
            <div className="space-y-5">
              <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <span className={`rounded-full px-2.5 py-1 text-[9px] font-semibold ${statusStyle(selected.status)}`}>{selected.status.replace(/_/g, " ")}</span>
                    <h2 className="mt-3 text-lg font-semibold text-ink">{tenders.find((tender) => tender.id === selected.tender_id)?.title ?? "Tender participation"}</h2>
                    <p className="mt-1 text-[10px] text-[#87938c]">Created {new Date(selected.created_at).toLocaleString()}</p>
                  </div>
                  {!["recorded_as_submitted", "withdrawn"].includes(selected.status) && (
                    <button className="text-[10px] font-semibold text-[#9b5b47] hover:underline" onClick={() => void withdraw()} disabled={busy}>Withdraw record</button>
                  )}
                </div>

                <div className="mt-5 border-t border-[#edf1ee] pt-4">
                  <h3 className="text-xs font-semibold text-ink">Human preparation checklist</h3>
                  <p className="mt-1 text-[10px] leading-4 text-[#87938c]">Only check an item after the responsible person has completed it.</p>
                  <div className="mt-3 space-y-3">
                    {checklistItems.map((item) => (
                      <label key={item.key} className="flex items-start gap-2 text-xs leading-5 text-[#526158]">
                        <input type="checkbox" checked={selected.checklist[item.key]} disabled={busy || !["draft", "preparing"].includes(selected.status)} onChange={(event) => void updateChecklist(item.key, event.target.checked)} />
                        {item.label}
                      </label>
                    ))}
                  </div>
                  {selected.status === "preparing" && (
                    <button className="mt-4 rounded-lg bg-forest px-4 py-2 text-xs font-semibold text-white disabled:opacity-50" onClick={() => void submitForReview()} disabled={busy}>
                      Request independent review
                    </button>
                  )}
                </div>

                {selected.status === "awaiting_human_review" && (
                  <div className="mt-5 border-t border-[#edf1ee] pt-4">
                    <h3 className="text-xs font-semibold text-ink">Independent review</h3>
                    <p className="mt-1 text-[10px] leading-4 text-[#87938c]">An owner or admin other than the requester must approve or reject.</p>
                    <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                      <input className={inputClass} value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="Required explanation if rejecting" maxLength={2000} />
                      <button className="rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white" onClick={() => void reviewParticipation("approved")} disabled={busy}>Approve readiness</button>
                      <button className="rounded-lg border border-[#e4cfc8] px-3 py-2 text-[10px] font-semibold text-[#934e37] disabled:opacity-50" onClick={() => void reviewParticipation("rejected")} disabled={busy || !reviewNote.trim()}>Return for changes</button>
                    </div>
                  </div>
                )}

                {selected.status === "ready_for_submission" && (
                  <div className="mt-5 border-t border-[#edf1ee] pt-4">
                    <h3 className="text-xs font-semibold text-ink">Record a human-submitted bid</h3>
                    <p className="mt-1 text-[10px] leading-4 text-[#87938c]">First complete the submission yourself on the procurement portal. This only records the reference; it does not transmit a bid.</p>
                    <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                      <input className={inputClass} value={externalReference} onChange={(event) => setExternalReference(event.target.value)} placeholder="Portal acknowledgement/reference" maxLength={255} />
                      <button className="rounded-lg bg-forest px-3 py-2 text-[10px] font-semibold text-white disabled:opacity-50" onClick={() => void recordSubmission()} disabled={busy || !externalReference.trim()}>
                        I submitted manually
                      </button>
                    </div>
                  </div>
                )}

                {selected.review_note && <p className="mt-4 rounded-lg bg-[#fff7f4] p-3 text-xs text-[#934e37]">{selected.review_note}</p>}
                {selected.external_reference && <p className="mt-4 text-xs text-[#526158]">Recorded portal reference: <span className="font-semibold">{selected.external_reference}</span></p>}
              </section>

              <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
                <h2 className="text-sm font-semibold text-ink">Activity history</h2>
                <div className="mt-3 space-y-2">
                  {events.map((event) => (
                    <div key={event.id} className="flex justify-between gap-3 border-b border-[#edf1ee] pb-2 text-[10px] last:border-0">
                      <span className="font-medium text-[#526158]">{event.action.replace(/_/g, " ")}</span>
                      <span className="text-[#87938c]">{new Date(event.created_at).toLocaleString()}</span>
                    </div>
                  ))}
                  {!events.length && <p className="text-xs text-[#87938c]">No activity recorded yet.</p>}
                </div>
              </section>
            </div>
          ) : (
            <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
              <h2 className="text-sm font-semibold text-ink">Create or select a participation record</h2>
            </section>
          )}
        </div>
      )}
      <p className="mt-5 text-[10px] leading-5 text-[#9aa49e]">
        A readiness approval is an internal workflow checkpoint, not a legal determination. Portal entry, payment, declarations, final submission, and confirmation remain human actions.
      </p>
    </div>
  );
}
