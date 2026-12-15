"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  Company,
  ComparisonOperator,
  documentCategories,
  DocumentCategory,
  EligibilityCheck,
  EvaluationRule,
  EvaluationRuleType,
  Tender,
  TenderRequirement,
} from "@/lib/api";

type ExpectedKind = "string" | "number" | "boolean";

const ruleTypes: EvaluationRuleType[] = [
  "manual_review",
  "company_fact",
  "document_category",
  "product_specification",
];
const operators: ComparisonOperator[] = [
  "eq",
  "gt",
  "gte",
  "lt",
  "lte",
  "contains",
  "exists",
];

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function outcomeClass(outcome: string) {
  if (outcome === "MET" || outcome === "READY_FOR_HUMAN_REVIEW") {
    return "bg-[#eaf4ec] text-[#356344]";
  }
  if (outcome === "NOT_MET" || outcome === "NOT_READY") {
    return "bg-[#fff0eb] text-[#9b5039]";
  }
  return "bg-[#fff6e5] text-[#8a682e]";
}

function initialExpectedKind(rule: EvaluationRule | null): ExpectedKind {
  if (typeof rule?.expected_value === "number") return "number";
  if (typeof rule?.expected_value === "boolean") return "boolean";
  return "string";
}

function RuleEditor({
  requirement,
  disabled,
  onSave,
}: {
  requirement: TenderRequirement;
  disabled: boolean;
  onSave: (mandatory: boolean, rule: EvaluationRule) => Promise<void>;
}) {
  const [type, setType] = useState<EvaluationRuleType>(
    requirement.evaluation_rule?.type ?? "manual_review",
  );
  const [mandatory, setMandatory] = useState(requirement.is_mandatory);
  const [factKey, setFactKey] = useState(requirement.evaluation_rule?.fact_key ?? "");
  const [valuePath, setValuePath] = useState(requirement.evaluation_rule?.value_path ?? "");
  const [operator, setOperator] = useState<ComparisonOperator>(
    requirement.evaluation_rule?.operator ?? "eq",
  );
  const [expectedKind, setExpectedKind] = useState<ExpectedKind>(
    initialExpectedKind(requirement.evaluation_rule),
  );
  const [expectedValue, setExpectedValue] = useState(
    requirement.evaluation_rule?.expected_value == null
      ? ""
      : String(requirement.evaluation_rule.expected_value),
  );
  const [category, setCategory] = useState<DocumentCategory>(
    requirement.evaluation_rule?.document_category ?? "other",
  );
  const [error, setError] = useState("");

  useEffect(() => {
    const rule = requirement.evaluation_rule;
    setType(rule?.type ?? "manual_review");
    setMandatory(requirement.is_mandatory);
    setFactKey(rule?.fact_key ?? "");
    setValuePath(rule?.value_path ?? "");
    setOperator(rule?.operator ?? "eq");
    setExpectedKind(initialExpectedKind(rule));
    setExpectedValue(rule?.expected_value == null ? "" : String(rule.expected_value));
    setCategory(rule?.document_category ?? "other");
  }, [requirement]);

  const inputClass =
    "w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2 text-[11px] text-ink outline-none focus:border-forest";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      let rule: EvaluationRule = { type };
      if (type === "document_category") {
        rule = { type, document_category: category };
      } else if (type === "company_fact" || type === "product_specification") {
        if (!valuePath.trim()) throw new Error("Enter a dot-separated value path.");
        if (type === "company_fact" && !factKey.trim()) {
          throw new Error("Enter a fact key.");
        }
        rule = {
          type,
          ...(type === "company_fact" ? { fact_key: factKey.trim() } : {}),
          value_path: valuePath.trim(),
          operator,
        };
        if (operator !== "exists") {
          if (!expectedValue.trim()) throw new Error("Enter an expected value.");
          if (expectedKind === "number") {
            const parsed = Number(expectedValue);
            if (!Number.isFinite(parsed)) throw new Error("Expected value must be a finite number.");
            rule.expected_value = parsed;
          } else if (expectedKind === "boolean") {
            rule.expected_value = expectedValue === "true";
          } else {
            rule.expected_value = expectedValue;
          }
        }
      }
      await onSave(mandatory, rule);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  }

  return (
    <form className="mt-4 rounded-lg border border-[#edf1ee] bg-[#fbfcfb] p-3" onSubmit={(event) => void submit(event)}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-[10px] font-medium text-[#68766e]">
          <input type="checkbox" checked={mandatory} onChange={(event) => setMandatory(event.target.checked)} />
          Mandatory requirement
        </label>
        <label className="flex items-center gap-2 text-[10px] font-medium text-[#68766e]">
          Rule
          <select className={inputClass} value={type} onChange={(event) => setType(event.target.value as EvaluationRuleType)}>
            {ruleTypes.map((option) => (
              <option key={option} value={option}>{option.replace(/_/g, " ")}</option>
            ))}
          </select>
        </label>
      </div>

      {type === "document_category" && (
        <label className="mt-3 block text-[10px] font-medium text-[#68766e]">
          Required document category
          <select className={`${inputClass} mt-1`} value={category} onChange={(event) => setCategory(event.target.value as DocumentCategory)}>
            {documentCategories.map((option) => (
              <option key={option} value={option}>{option.replace(/_/g, " ")}</option>
            ))}
          </select>
        </label>
      )}

      {(type === "company_fact" || type === "product_specification") && (
        <div className="mt-3 grid gap-2 md:grid-cols-2">
          {type === "company_fact" && (
            <label className="text-[10px] font-medium text-[#68766e]">
              Fact key
              <input className={`${inputClass} mt-1`} value={factKey} onChange={(event) => setFactKey(event.target.value)} placeholder="e.g. annual_turnover" maxLength={120} />
            </label>
          )}
          <label className="text-[10px] font-medium text-[#68766e]">
            Value path
            <input className={`${inputClass} mt-1`} value={valuePath} onChange={(event) => setValuePath(event.target.value)} placeholder="e.g. amount.inr or capacity" maxLength={255} />
          </label>
          <label className="text-[10px] font-medium text-[#68766e]">
            Comparison
            <select className={`${inputClass} mt-1`} value={operator} onChange={(event) => setOperator(event.target.value as ComparisonOperator)}>
              {operators.map((option) => (
                <option key={option} value={option}>{option}</option>
              ))}
            </select>
          </label>
          {operator !== "exists" && (
            <div className="grid grid-cols-[minmax(0,1fr)_120px] gap-2">
              <label className="text-[10px] font-medium text-[#68766e]">
                Expected value
                {expectedKind === "boolean" ? (
                  <select className={`${inputClass} mt-1`} value={expectedValue} onChange={(event) => setExpectedValue(event.target.value)}>
                    <option value="">Select…</option>
                    <option value="true">true</option>
                    <option value="false">false</option>
                  </select>
                ) : (
                  <input className={`${inputClass} mt-1`} value={expectedValue} onChange={(event) => setExpectedValue(event.target.value)} placeholder="Expected value" />
                )}
              </label>
              <label className="text-[10px] font-medium text-[#68766e]">
                Value type
                <select className={`${inputClass} mt-1`} value={expectedKind} onChange={(event) => setExpectedKind(event.target.value as ExpectedKind)}>
                  <option value="string">Text</option>
                  <option value="number">Number</option>
                  <option value="boolean">Boolean</option>
                </select>
              </label>
            </div>
          )}
        </div>
      )}

      {error && <p role="alert" className="mt-2 text-[10px] text-[#a2533c]">{error}</p>}
      <button className="mt-3 rounded-lg border border-[#dfe8e1] px-3 py-2 text-[10px] font-semibold text-forest disabled:opacity-50" type="submit" disabled={disabled}>
        Save rule
      </button>
    </form>
  );
}

export default function EligibilityWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [tenderId, setTenderId] = useState("");
  const [requirements, setRequirements] = useState<TenderRequirement[]>([]);
  const [checks, setChecks] = useState<EligibilityCheck[]>([]);
  const [selectedCheckId, setSelectedCheckId] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
    }
  }, [companies, companyId]);

  const loadTenders = useCallback(async () => {
    if (!companyId) {
      setTenders([]);
      setTenderId("");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const next = await apiRequest<Tender[]>(`/companies/${companyId}/tenders`);
      setTenders(next);
      setTenderId((current) =>
        next.some((tender) => tender.id === current) ? current : (next[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    setTenders([]);
    setTenderId("");
    setRequirements([]);
    setChecks([]);
    setSelectedCheckId("");
    void loadTenders();
  }, [companyId, loadTenders]);

  const loadTenderData = useCallback(async () => {
    if (!companyId || !tenderId) {
      setRequirements([]);
      setChecks([]);
      setSelectedCheckId("");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [nextRequirements, nextChecks] = await Promise.all([
        apiRequest<TenderRequirement[]>(
          `/companies/${companyId}/tenders/${tenderId}/requirements`,
        ),
        apiRequest<EligibilityCheck[]>(
          `/companies/${companyId}/tenders/${tenderId}/eligibility/checks`,
        ),
      ]);
      setRequirements(nextRequirements);
      setChecks(nextChecks);
      setSelectedCheckId((current) =>
        nextChecks.some((check) => check.id === current)
          ? current
          : (nextChecks[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId, tenderId]);

  useEffect(() => {
    setRequirements([]);
    setChecks([]);
    setSelectedCheckId("");
    void loadTenderData();
  }, [loadTenderData]);

  const selectedCheck = useMemo(
    () => checks.find((check) => check.id === selectedCheckId) ?? null,
    [checks, selectedCheckId],
  );

  async function saveRequirement(
    requirement: TenderRequirement,
    mandatory: boolean,
    rule: EvaluationRule,
  ) {
    if (!companyId || !tenderId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<TenderRequirement>(
        `/companies/${companyId}/tenders/${tenderId}/requirements/${requirement.id}`,
        {
          method: "PATCH",
          body: JSON.stringify({ is_mandatory: mandatory, evaluation_rule: rule }),
        },
      );
      await loadTenderData();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function evaluate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId || !tenderId) return;
    setBusy(true);
    setError("");
    try {
      const check = await apiRequest<EligibilityCheck>(
        `/companies/${companyId}/tenders/${tenderId}/eligibility/evaluate`,
        { method: "POST" },
      );
      setChecks((current) => [check, ...current.filter((item) => item.id !== check.id)]);
      setSelectedCheckId(check.id);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  const inputClass =
    "w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-xs text-ink outline-none focus:border-forest";

  return (
    <div>
      <div className="mb-6">
        <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">
          Deterministic evaluation
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">
          Review tender readiness with evidence.
        </h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
          Configure transparent rules, then compare them with current verified company facts,
          documents, and human-reviewed product specifications. Reports are decision support,
          never a legal eligibility decision.
        </p>
      </div>

      {error && (
        <div role="alert" className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]">
          {error}
        </div>
      )}

      <section className="mb-5 grid gap-3 rounded-xl border border-[#e8ede9] bg-white p-4 shadow-soft md:grid-cols-[1fr_1.5fr_auto] md:items-end">
        <label className="text-[10px] font-medium text-[#748178]">
          Company
          <select className={`${inputClass} mt-1`} value={companyId} onChange={(event) => setCompanyId(event.target.value)}>
            <option value="">Select a company</option>
            {companies.map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
          </select>
        </label>
        <label className="text-[10px] font-medium text-[#748178]">
          Tender
          <select className={`${inputClass} mt-1`} value={tenderId} onChange={(event) => setTenderId(event.target.value)} disabled={!companyId}>
            <option value="">Select a tender</option>
            {tenders.map((tender) => <option key={tender.id} value={tender.id}>{tender.external_id} · {tender.title}</option>)}
          </select>
        </label>
        <form onSubmit={(event) => void evaluate(event)}>
          <button className="w-full rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50 md:w-auto" disabled={busy || !tenderId}>
            {busy ? "Working…" : "Run evaluation"}
          </button>
        </form>
      </section>

      {loading && <p className="mb-4 text-xs text-[#78857e]">Loading tender information…</p>}
      {!companyId ? (
        <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
          <h2 className="text-sm font-semibold text-ink">Create a company workspace first</h2>
        </section>
      ) : !tenderId ? (
        <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
          <h2 className="text-sm font-semibold text-ink">Add a tender to configure its requirements</h2>
          <p className="mt-2 text-xs text-[#78857e]">Tender intake is currently managed in Tender Intelligence.</p>
        </section>
      ) : (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_390px]">
          <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-ink">Requirement rules</h2>
                <p className="mt-1 text-[11px] leading-5 text-[#87938c]">
                  Rules are explicit and repeatable. Requirements still need human interpretation.
                </p>
              </div>
              <span className="rounded-full bg-[#f0f4f1] px-2.5 py-1 text-[10px] text-[#66746b]">
                {requirements.length} total
              </span>
            </div>
            {requirements.length ? (
              <div className="mt-4 space-y-4">
                {requirements.map((requirement) => (
                  <article key={requirement.id} className="rounded-xl border border-[#edf1ee] p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full bg-[#f0f4f1] px-2 py-1 text-[9px] font-medium uppercase tracking-wide text-[#66746b]">{requirement.kind.replace(/_/g, " ")}</span>
                      <span className={`rounded-full px-2 py-1 text-[9px] font-medium ${requirement.is_mandatory ? "bg-[#fff6e5] text-[#8a682e]" : "bg-[#f0f4f1] text-[#66746b]"}`}>
                        {requirement.is_mandatory ? "Mandatory" : "Optional"}
                      </span>
                    </div>
                    <p className="mt-2 text-xs leading-5 text-ink">{requirement.description}</p>
                    {requirement.source_evidence && Object.keys(requirement.source_evidence).length > 0 && (
                      <details className="mt-2 text-[10px] text-[#78857e]">
                        <summary className="cursor-pointer">Tender source evidence</summary>
                        <pre className="mt-2 overflow-auto rounded bg-[#f7f9f7] p-2 text-[9px]">{JSON.stringify(requirement.source_evidence, null, 2)}</pre>
                      </details>
                    )}
                    <RuleEditor
                      requirement={requirement}
                      disabled={busy}
                      onSave={(mandatory, rule) => saveRequirement(requirement, mandatory, rule)}
                    />
                  </article>
                ))}
              </div>
            ) : (
              <p className="mt-5 rounded-lg bg-[#f7f9f7] p-4 text-xs leading-5 text-[#78857e]">
                No requirements recorded. Add confirmed requirements in Tender Intelligence before running a useful evaluation.
              </p>
            )}
          </section>

          <aside className="space-y-5">
            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Saved reports</h2>
              {checks.length ? (
                <div className="mt-3 space-y-2">
                  {checks.map((check) => (
                    <button
                      key={check.id}
                      className={`flex w-full items-center justify-between gap-2 rounded-lg border p-3 text-left ${
                        check.id === selectedCheckId ? "border-[#9cc2aa] bg-[#f1f7f2]" : "border-[#edf1ee]"
                      }`}
                      onClick={() => setSelectedCheckId(check.id)}
                    >
                      <span>
                        <span className="block text-[10px] font-medium text-ink">{new Date(check.created_at).toLocaleString()}</span>
                        <span className="mt-1 block text-[9px] text-[#87938c]">{check.results.requirement_count} requirements</span>
                      </span>
                      <span className={`rounded-full px-2 py-1 text-[9px] font-semibold ${outcomeClass(check.status)}`}>
                        {check.status.replace(/_/g, " ")}
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="mt-3 text-xs leading-5 text-[#87938c]">No saved evaluations. Running a check stores a timestamped report.</p>
              )}
            </section>

            {selectedCheck && (
              <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-ink">Evaluation result</h2>
                  <span className={`rounded-full px-2 py-1 text-[9px] font-semibold ${outcomeClass(selectedCheck.status)}`}>
                    {selectedCheck.status.replace(/_/g, " ")}
                  </span>
                </div>
                <p className="mt-2 text-[10px] leading-5 text-[#78857e]">{selectedCheck.results.status_explanation}</p>
                <div className="mt-4 space-y-3">
                  {selectedCheck.results.requirements.map((result) => (
                    <article key={result.requirement_id} className="rounded-lg border border-[#edf1ee] p-3">
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-[10px] font-medium leading-4 text-ink">{result.description}</p>
                        <span className={`shrink-0 rounded-full px-2 py-1 text-[8px] font-semibold ${outcomeClass(result.outcome)}`}>
                          {result.outcome}
                        </span>
                      </div>
                      <p className="mt-2 text-[9px] leading-4 text-[#78857e]">{result.explanation}</p>
                      <p className="mt-1 text-[8px] uppercase tracking-wide text-[#9aa49e]">
                        {result.rule_type.replace(/_/g, " ")} · {result.is_mandatory ? "mandatory" : "optional"}
                      </p>
                      {result.evidence.length > 0 && (
                        <details className="mt-2 text-[9px] text-[#68766e]">
                          <summary className="cursor-pointer">{result.evidence.length} evidence item(s)</summary>
                          <pre className="mt-1 overflow-auto rounded bg-[#f7f9f7] p-2 text-[8px]">{JSON.stringify(result.evidence, null, 2)}</pre>
                        </details>
                      )}
                      {result.product_comparisons.length > 0 && (
                        <div className="mt-2 border-t border-[#edf1ee] pt-2">
                          <p className="text-[9px] font-semibold text-[#68766e]">Product comparisons</p>
                          {result.product_comparisons.map((comparison) => (
                            <div key={comparison.product_id} className="mt-1 flex items-center justify-between gap-2 text-[9px]">
                              <span className="text-[#78857e]">{comparison.product_name}{comparison.sku ? ` · ${comparison.sku}` : ""}</span>
                              <span className={`rounded-full px-1.5 py-0.5 font-semibold ${outcomeClass(comparison.outcome)}`}>{comparison.outcome}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </article>
                  ))}
                </div>
                <p className="mt-4 text-[9px] text-[#9aa49e]">
                  Rule engine: {selectedCheck.results.rule_engine} · generated {new Date(selectedCheck.results.generated_at).toLocaleString()}
                </p>
              </section>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
