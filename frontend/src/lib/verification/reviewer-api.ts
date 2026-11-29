
import { createClient } from "@/lib/supabase/client";

import type {
  BiometricReviewDecisionRequest,
  BiometricReviewDecisionResponse,
  BiometricReviewQueueResponse,
  AdminDashboardSummary,
  AdminAgentCategory,
  AdminAgentIdentityReport,
  AdminAgentRecord,
  AdminDocument,
  AdminAgentListResponse,
  ReviewQueueResponse,
  ReviewerAccessEntry,
  ReviewerAccessListResponse,
  ReviewerAccessUpdateRequest,
  ReviewerCase,
  VerificationDecisionRequest,
  VerificationDecisionResponse,
} from "./reviewer-types";

const API_URL = (
  process.env.NEXT_PUBLIC_API_URL ??
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

export class ReviewerApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = "ReviewerApiError";
  }
}

async function getAccessToken(): Promise<string> {
  const supabase = createClient();

  const {
    data: { session },
    error,
  } = await supabase.auth.getSession();

  if (error || !session?.access_token) {
    throw new ReviewerApiError(
      "Please sign in to continue.",
      401,
    );
  }

  return session.access_token;
}

async function reviewerRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = await getAccessToken();

  const response = await fetch(
    `${API_URL}/verification${path}`,
    {
      ...options,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
        ...(options.body
          ? { "Content-Type": "application/json" }
          : {}),
        ...options.headers,
      },
    },
  );

  if (!response.ok) {
    let message = "Reviewer request failed.";

    try {
      const body = await response.json();

      if (typeof body.detail === "string") {
        message = body.detail;
      }
    } catch {
      // Preserve the generic error message.
    }

    if (response.status === 403) {
      message = "You do not have reviewer permission.";
    }

    if (response.status === 409) {
      message =
        "This case has changed. Refresh before deciding.";
    }

    throw new ReviewerApiError(
      message,
      response.status,
    );
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function getReviewQueue(
  signal?: AbortSignal,
): Promise<ReviewQueueResponse> {
  return reviewerRequest<ReviewQueueResponse>(
    "/review-queue",
    { signal },
  );
}

export function getReviewerCase(
  caseId: string,
  signal?: AbortSignal,
): Promise<ReviewerCase> {
  return reviewerRequest<ReviewerCase>(
    `/cases/${encodeURIComponent(caseId)}`,
    { signal },
  );
}

export function getAdminDashboardSummary(
  signal?: AbortSignal,
): Promise<AdminDashboardSummary> {
  return reviewerRequest<AdminDashboardSummary>(
    "/admin/summary",
    { signal },
  );
}

export function getAdminAgents(
  category: AdminAgentCategory,
  signal?: AbortSignal,
): Promise<AdminAgentListResponse> {
  return reviewerRequest<AdminAgentListResponse>(
    `/admin/agents/${encodeURIComponent(category)}`,
    { signal },
  );
}

export function getAdminAgent(
  agentId: string,
  signal?: AbortSignal,
): Promise<AdminAgentRecord> {
  return reviewerRequest<AdminAgentRecord>(
    `/admin/agent-profiles/${encodeURIComponent(agentId)}`,
    { signal },
  );
}

export function getAdminAgentIdentityReport(
  agentId: string,
  signal?: AbortSignal,
): Promise<AdminAgentIdentityReport> {
  return reviewerRequest<AdminAgentIdentityReport>(
    `/admin/agent-profiles/${encodeURIComponent(agentId)}/identity-report`,
    { signal },
  );
}

export function getReviewerAccess(
  signal?: AbortSignal,
): Promise<ReviewerAccessListResponse> {
  return reviewerRequest<ReviewerAccessListResponse>(
    "/admin/reviewers",
    { signal },
  );
}

export function updateReviewerAccess(
  userId: string,
  payload: ReviewerAccessUpdateRequest,
): Promise<ReviewerAccessEntry> {
  return reviewerRequest<ReviewerAccessEntry>(
    `/admin/reviewers/${encodeURIComponent(userId)}`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export function submitReviewerDecision(
  caseId: string,
  payload: VerificationDecisionRequest,
): Promise<VerificationDecisionResponse> {
  return reviewerRequest<VerificationDecisionResponse>(
    `/cases/${encodeURIComponent(caseId)}/decision`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function getBiometricReviewQueue(
  signal?: AbortSignal,
): Promise<BiometricReviewQueueResponse> {
  return reviewerRequest<BiometricReviewQueueResponse>(
    "/biometric-reviews",
    { signal },
  );
}

export function submitBiometricReviewDecision(
  checkId: string,
  payload: BiometricReviewDecisionRequest,
): Promise<BiometricReviewDecisionResponse> {
  return reviewerRequest<BiometricReviewDecisionResponse>(
    `/biometric-reviews/${encodeURIComponent(checkId)}/decision`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function downloadBiometricReviewDocument(
  checkId: string,
  documentId: string,
): Promise<{ blob: Blob; mimeType: string }> {
  const token = await getAccessToken();
  const response = await fetch(
    `${API_URL}/verification/biometric-reviews/${encodeURIComponent(
      checkId,
    )}/documents/${encodeURIComponent(documentId)}/download`,
    {
      cache: "no-store",
      headers: {
        Accept: "application/octet-stream",
        Authorization: `Bearer ${token}`,
      },
    },
  );

  if (!response.ok) {
    let message = "Unable to open the review document.";

    try {
      const body = await response.json();
      if (typeof body.detail === "string") {
        message = body.detail;
      }
    } catch {
      // Preserve the generic error message.
    }

    if (response.status === 403) {
      message = "You do not have reviewer permission.";
    }

    throw new ReviewerApiError(message, response.status);
  }

  return {
    blob: await response.blob(),
    mimeType:
      response.headers.get("content-type") ??
      "application/octet-stream",
  };
}

function adminDocumentsPath(agentId: string) {
  return `/admin/agent-profiles/${encodeURIComponent(agentId)}/documents`;
}

export function getAdminDocuments(agentId: string) {
  return reviewerRequest<AdminDocument[]>(adminDocumentsPath(agentId));
}

export function compareAdminDocument(agentId: string, documentId: string) {
  return reviewerRequest<void>(
    `${adminDocumentsPath(agentId)}/${encodeURIComponent(documentId)}/compare`,
    { method: "POST" },
  );
}

export async function downloadAdminDocument(agentId: string, documentId: string) {
  const token = await getAccessToken();
  const response = await fetch(
    `${API_URL}/verification${adminDocumentsPath(agentId)}/${encodeURIComponent(documentId)}/download`,
    { cache: "no-store", headers: { Authorization: `Bearer ${token}` } },
  );
  if (!response.ok) {
    throw new ReviewerApiError("Unable to download this document.", response.status);
  }
  return response.blob();
}
