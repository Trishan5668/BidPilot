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

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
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
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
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
