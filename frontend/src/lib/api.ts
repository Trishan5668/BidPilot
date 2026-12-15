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
