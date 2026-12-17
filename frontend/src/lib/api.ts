const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

let accessToken: string | null = null;

export type ApiError = {
  error?: { code?: string; message?: string; request_id?: string };
};

export type User = {
  id: string;
  email: string;
  full_name: string;
};

export type Company = {
  id: string;
  name: string;
  legal_name: string | null;
  registration_number: string | null;
  gstin: string | null;
  address: string | null;
  created_at: string;
};

export type Conversation = {
  id: string;
  company_id: string;
  title: string;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
  preview: string | null;
};

export type ConversationAttachment = {
  id: string;
  filename: string;
  sha256: string;
  category: string;
};

export type AgentActivity = {
  tool: string;
  status: string;
  summary: string;
};

export type ConversationMessage = {
  id: string;
  conversation_id: string;
  company_id: string;
  role: "user" | "assistant";
  content: string;
  attachments: ConversationAttachment[];
  details: {
    status?: string;
    model_id?: string;
    activity?: AgentActivity[];
    input_tokens?: number;
    output_tokens?: number;
    [key: string]: unknown;
  };
  created_at: string;
};

export type AgentPlanStep = {
  title: string;
  rationale: string;
  status: "pending" | "in_progress" | "completed" | "blocked";
};

export type AgentExecutionEvent = {
  id: string;
  sequence: number;
  kind: string;
  status: string;
  detail: Record<string, unknown>;
  created_at: string;
};

export type AgentExecution = {
  id: string;
  company_id: string;
  conversation_id: string;
  user_message_id: string;
  status: "queued" | "running" | "paused" | "awaiting_user" | "interrupted" | "failed" | "completed" | "cancelled";
  plan: AgentPlanStep[];
  pending_question: { question: string; options: string[] } | null;
  pause_requested: boolean;
  cancel_requested: boolean;
  attempt_count: number;
  tool_call_count: number;
  input_tokens: number;
  output_tokens: number;
  error_code: string | null;
  error_message: string | null;
  heartbeat_at: string | null;
  started_at: string | null;
  paused_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  events: AgentExecutionEvent[];
};

export type AgentExecutionStart = {
  execution: AgentExecution;
  message: ConversationMessage;
};

export type SharedBrowserObservation = {
  job_id: string;
  tender_id: string | null;
  observed_at: string;
  login_required: boolean;
  security_challenge_detected: boolean;
  requires_human_intervention: boolean;
  tender_identity_verified: boolean;
  current_url: string | null;
  page_title: string;
  browser_state: { running: boolean; open_tab_count: number };
  screenshot_available: boolean;
  visible_text: string;
  main_headings: string[];
  visible_notices: string[];
  visible_buttons: string[];
  visible_fields: { label: string; type: string; required: boolean }[];
  table_headings: string[][];
};

export type SharedBrowserState = {
  can_control: boolean;
  connected: boolean;
  devices: { id: string; name: string; last_seen_at: string | null }[];
  latest_job: {
    id: string;
    kind: string;
    status: string;
    tender_id: string | null;
    updated_at: string;
  } | null;
  latest_observation: SharedBrowserObservation | null;
  screenshot_job_id: string | null;
};

export type CompanyRole = "owner" | "admin" | "editor" | "viewer";

export type DocumentTemplateField = {
  key: string;
  label: string;
  locator: string;
  required: boolean;
  field_type: "mandatory" | "conditional" | "optional" | "declaration";
  semantic_key: string | null;
  prepopulated: boolean;
  requires_human_confirmation: boolean;
  review_excerpt: string | null;
};

export type DocumentTemplateAnalysis = {
  filename: string;
  format: string;
  table_count: number;
  paragraph_count: number;
  fields: DocumentTemplateField[];
  missing_fields: string[];
  prepopulated_fields: string[];
  declarations_requiring_confirmation: string[];
};

export type BidReadiness = {
  readiness: "READY_FOR_HUMAN_REVIEW" | "REVIEW_REQUIRED";
  blocking_gaps: string[];
  missing_document_categories: string[];
  required_company_document_categories: string[];
  requirements: {
    id: string;
    kind: string;
    description: string;
    mandatory: boolean;
    source_traceable: boolean;
    source: Record<string, unknown>;
  }[];
  workflow: Record<string, string>;
};

export type CompanyMember = {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: CompanyRole;
  created_at: string;
};

export type CompanyInvitation = {
  id: string;
  company_id: string;
  email: string;
  role: Exclude<CompanyRole, "owner">;
  status: "pending" | "delivery_failed" | "accepted" | "revoked" | "expired";
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
};

export type DashboardSummary = {
  company_count: number;
  document_count: number;
  pending_document_verification_count: number;
  active_tender_count: number | null;
  matching_tender_count: number | null;
  tenders_requiring_attention_count: number | null;
  missing_document_count: number | null;
  pending_approval_count: number | null;
  recent_automation_activity_count: number | null;
  participation_count: number | null;
};

export const documentCategories = [
  "gst_certificate",
  "pan",
  "udyam_msme",
  "itr",
  "turnover_statement",
  "audited_financial_statement",
  "bank_details",
  "cancelled_cheque",
  "work_order",
  "experience_certificate",
  "oem_authorization",
  "manufacturer_certificate",
  "product_catalogue",
  "product_datasheet",
  "technical_certificate",
  "other",
] as const;

export type DocumentCategory = (typeof documentCategories)[number];

export type CompanyDocument = {
  id: string;
  company_id: string;
  category: DocumentCategory;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  status: string;
  expires_on: string | null;
  uploaded_at: string;
  updated_at: string;
  versions_count: number;
  extraction_status: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
};

export type CompanyDocumentVersion = {
  id: string;
  version_number: number;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  expires_on: string | null;
  created_at: string;
};

export type DocumentExtraction = {
  status: string;
  method: string;
  extracted_text: string;
  source_map: { locator?: string; page_number?: number; start: number | null; end: number | null }[];
  character_count: number;
  created_at: string;
};

export type VaultFact = {
  id: string;
  company_id: string;
  document_id: string | null;
  source_version_id: string | null;
  fact_key: string;
  fact_value: Record<string, unknown>;
  normalized_value: Record<string, unknown> | null;
  page_number: number | null;
  source_locator: string | null;
  supporting_text: string | null;
  confidence: number | null;
  verification_status: "UNVERIFIED" | "AI_EXTRACTED" | "HUMAN_VERIFIED" | "EXPIRED" | "DISPUTED" | "UNKNOWN";
  verified_by: string | null;
  verified_at: string | null;
  review_note: string | null;
  created_at: string;
  updated_at: string | null;
};

export type FactRevision = {
  id: string;
  fact_id: string;
  changed_by: string;
  previous_source_version_id: string | null;
  new_source_version_id: string | null;
  previous_value: Record<string, unknown>;
  new_value: Record<string, unknown>;
  previous_normalized_value: Record<string, unknown> | null;
  new_normalized_value: Record<string, unknown> | null;
  previous_evidence: Record<string, unknown>;
  new_evidence: Record<string, unknown>;
  previous_status: VaultFact["verification_status"];
  new_status: VaultFact["verification_status"];
  previous_review_note: string | null;
  new_review_note: string | null;
  review_note: string | null;
  created_at: string;
};

export type VaultCompleteness = {
  required_categories: DocumentCategory[];
  satisfied_categories: DocumentCategory[];
  missing_categories: DocumentCategory[];
  unverified_categories: DocumentCategory[];
  expired_categories: DocumentCategory[];
  completeness_percent: number | null;
};

export type TenderStatus = "open" | "closed" | "cancelled" | "awarded";
export type TenderDocumentType =
  | "notice"
  | "eligibility"
  | "technical"
  | "financial"
  | "corrigendum"
  | "other";
export type RequirementKind =
  | "eligibility"
  | "technical"
  | "financial"
  | "bid_security"
  | "delivery"
  | "warranty"
  | "preference"
  | "other";

export type Tender = {
  id: string;
  company_id: string;
  external_id: string;
  title: string;
  buyer: string | null;
  category: string | null;
  description: string | null;
  status: TenderStatus;
  source_url: string | null;
  published_at: string | null;
  closing_at: string | null;
  created_at: string;
  updated_at: string;
};

export type TenderDocument = {
  id: string;
  tender_id: string;
  filename: string;
  document_type: TenderDocumentType;
  content_type: string;
  size_bytes: number;
  sha256: string;
  version_number: number;
  extraction_status: string;
  extraction_method: string;
  character_count: number;
  created_at: string;
};

export type TenderRequirement = {
  id: string;
  tender_id: string;
  kind: RequirementKind;
  description: string;
  source_document_id: string | null;
  source_evidence: Record<string, unknown>;
  is_mandatory: boolean;
  evaluation_rule: EvaluationRule | null;
};

export type EvaluationRuleType =
  | "manual_review"
  | "company_fact"
  | "document_category"
  | "product_specification";
export type ComparisonOperator =
  | "eq"
  | "gt"
  | "gte"
  | "lt"
  | "lte"
  | "contains"
  | "exists";

export type EvaluationRule = {
  type: EvaluationRuleType;
  fact_key?: string | null;
  value_path?: string | null;
  operator?: ComparisonOperator | null;
  expected_value?: string | number | boolean | null;
  document_category?: DocumentCategory | null;
};

export type Product = {
  id: string;
  company_id: string;
  name: string;
  sku: string | null;
  specifications: Record<string, unknown>;
  review_status: "UNVERIFIED" | "HUMAN_VERIFIED" | "DISPUTED";
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  linked_document_count: number;
  created_at: string;
  updated_at: string;
};

export type ProductSourceDocument = {
  link_id: string;
  document_id: string;
  category: DocumentCategory;
  filename: string;
  status: string;
  expires_on: string | null;
  sha256: string;
};

export type ProductWithDocuments = Product & {
  source_documents: ProductSourceDocument[];
};

export type EligibilityCheck = {
  id: string;
  company_id: string;
  tender_id: string;
  status: "NOT_READY" | "REVIEW_REQUIRED" | "READY_FOR_HUMAN_REVIEW";
  results: {
    generated_at: string;
    rule_engine: string;
    mandatory_requirement_count: number;
    requirement_count: number;
    requirements: {
      requirement_id: string;
      kind: RequirementKind;
      description: string;
      is_mandatory: boolean;
      rule_type: EvaluationRuleType;
      outcome: "MET" | "NOT_MET" | "UNKNOWN";
      explanation: string;
      evidence: Record<string, unknown>[];
      product_comparisons: {
        product_id: string;
        product_name: string;
        sku: string | null;
        outcome: "MET" | "NOT_MET" | "UNKNOWN";
        source_document_ids: string[];
      }[];
      tender_source_document_id: string | null;
      tender_source_evidence: Record<string, unknown>;
    }[];
    status_explanation: string;
  };
  created_by: string;
  created_at: string;
};

export type DraftSectionInput = {
  heading: string;
  body: string;
  source_fact_ids: string[];
  source_document_ids: string[];
  tender_sources?: {
    document_id: string;
    quote: string;
    source_locator?: string | null;
    page_number?: number | null;
  }[];
};

export type GeneratedDocument = {
  id: string;
  company_id: string;
  tender_id: string | null;
  title: string;
  document_kind: string;
  status: "draft" | "pending_approval" | "approved" | "rejected" | string;
  current_version: number;
  content_hash: string;
  sections: {
    heading: string;
    body: string;
    sources: {
      source_type: "fact" | "document" | "tender_document";
      id: string;
      label: string;
      [key: string]: unknown;
    }[];
  }[];
  source_snapshot: Record<string, unknown>[];
  created_by: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  created_at: string;
  updated_at: string;
};

export type GeneratedDocumentVersion = {
  id: string;
  generated_document_id: string;
  version_number: number;
  content_hash: string;
  sections: GeneratedDocument["sections"];
  source_snapshot: Record<string, unknown>[];
  created_by: string;
  created_at: string;
};

export type DocumentApproval = {
  id: string;
  company_id: string;
  requested_by: string;
  status: "pending" | "approved" | "rejected";
  payload: {
    kind: "generated_document";
    document_id: string;
    version: number;
  };
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  created_at: string;
};

export type AgentDevice = {
  id: string;
  name: string;
  revoked_at: string | null;
  last_seen_at: string | null;
  created_at: string;
};

export type AgentDeviceRegistered = AgentDevice & {
  access_token: string;
};

export type TechnicalBid = {
  id: string;
  status: string;
  content_hash: string;
  readiness: Record<string, unknown>;
  fields: Record<string, unknown>[];
};

export type CommercialBid = {
  id: string;
  status: string;
  content_hash: string;
  currency: string;
  items: Record<string, unknown>[];
  totals: Record<string, unknown>;
  calculation_trace: Record<string, unknown>[];
  validation_errors: Record<string, unknown>[];
};

export type AttachmentVerification = {
  id: string;
  document_id: string;
  expected_slot: string;
  actual_slot: string | null;
  filename: string;
  sha256: string;
  mime_type: string;
  size_bytes: number;
  upload_result: string;
  portal_readback_result: Record<string, unknown>;
  status: string;
  verified_at: string | null;
  created_at: string;
};

export type PortalReconciliation = {
  id: string;
  inspection_job_id: string;
  intended_values_hash: string;
  actual_values_hash: string;
  results: Record<string, unknown>[];
  status: string;
  blocking_mismatches: number;
  created_at: string;
};

export type BidExecution = {
  id: string;
  company_id: string;
  tender_id: string;
  stage: string;
  previous_stage: string | null;
  current_operation: string | null;
  status: string;
  package_sha256: string | null;
  package_version: string | null;
  technical_bid_hash: string | null;
  commercial_bid_hash: string | null;
  attachment_manifest_hash: string | null;
  portal_snapshot_sha256: string | null;
  checkpoints: Record<string, unknown>[];
  error_code: string | null;
  error_message: string | null;
  retry_count: number;
  paused_at: string | null;
  cancelled_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type AgentJob = {
  id: string;
  company_id: string;
  kind: string;
  status: string;
  checkpoint: Record<string, unknown>;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  device_id: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
};

export type ParticipationChecklist = {
  legal_compliance_confirmed: boolean;
  eligibility_reviewed: boolean;
  documents_reviewed: boolean;
  commercial_terms_reviewed: boolean;
};

export type Participation = {
  id: string;
  company_id: string;
  tender_id: string;
  status:
    | "draft"
    | "preparing"
    | "awaiting_human_review"
    | "ready_for_submission"
    | "recorded_as_submitted"
    | "withdrawn";
  eligibility_check_id: string | null;
  generated_document_id: string | null;
  checklist: ParticipationChecklist;
  created_by: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  external_reference: string | null;
  submitted_at: string | null;
  created_at: string;
  updated_at: string;
};

export type ParticipationEvent = {
  id: string;
  participation_id: string;
  actor_id: string | null;
  action: string;
  details: Record<string, unknown>;
  created_at: string;
};

export type Corrigendum = {
  id: string;
  tender_id: string;
  external_id: string;
  title: string;
  summary: string;
  published_at: string | null;
  revised_closing_at: string | null;
  source_url: string | null;
  source_document_id: string | null;
  content_hash: string | null;
  created_at: string;
};

export type TenderAnalysisCandidate = {
  kind: RequirementKind;
  description: string;
  source_document_id: string;
  source_filename: string;
  source_locator: string | null;
  page_number: number | null;
  evidence_quote: string;
};

export type TenderAnalysis = {
  tender: Tender;
  document_count: number;
  extracted_document_count: number;
  documents_requiring_ocr: string[];
  requirement_count: number;
  corrigendum_count: number;
  candidate_requirements: TenderAnalysisCandidate[];
  source_gaps: string[];
  analysis_method: string;
  review_required: boolean;
  limitations: string[];
};

export type TenderAIAnalysis = {
  model_id: string;
  candidate_requirements: TenderAnalysis["candidate_requirements"];
  source_gaps: string[];
  input_tokens: number;
  output_tokens: number;
  estimated_cost_microusd: number | null;
  human_review_required: true;
  external_processing_confirmed: true;
};

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  const isFormData =
    typeof FormData !== "undefined" && init.body instanceof FormData;
  if (init.body && !isFormData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function apiDownload(path: string): Promise<Blob> {
  const headers = new Headers();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(`${API_BASE}${path}`, {
    headers,
    credentials: "include",
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }
  return response.blob();
}

export async function apiDownloadRequest(
  path: string,
  init: RequestInit,
): Promise<Blob> {
  const { blob } = await apiDownloadRequestWithHeaders(path, init);
  return blob;
}

export async function apiDownloadRequestWithHeaders(
  path: string,
  init: RequestInit,
): Promise<{ blob: Blob; headers: Headers }> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }
  return { blob: await response.blob(), headers: response.headers };
}

export async function apiUploadDownload(
  path: string,
  form: FormData,
): Promise<Blob> {
  const headers = new Headers();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers,
    body: form,
    credentials: "include",
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }
  return response.blob();
}

export async function apiUploadWithHeaders(
  path: string,
  form: FormData,
): Promise<{ blob: Blob; headers: Headers }> {
  const headers = new Headers();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers,
    body: form,
    credentials: "include",
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }
  return { blob: await response.blob(), headers: response.headers };
}

export async function refreshAccessToken(): Promise<boolean> {
  try {
    const response = await apiRequest<{ access_token: string }>("/auth/refresh", {
      method: "POST",
      headers: { "X-Requested-With": "BidPilot" },
    });
    setAccessToken(response.access_token);
    return true;
  } catch {
    setAccessToken(null);
    return false;
  }
}
