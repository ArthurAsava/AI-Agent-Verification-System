"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import useSWR from "swr";

import AppHeader from "@/components/AppHeader";
import {
  downloadAdminDocument,
  getAdminAgent,
  getAdminAgentIdentityReport,
  getAdminDocuments,
} from "@/lib/verification/reviewer-api";
import type {
  AdminAgentIdentityReport,
  AdminAgentRecord,
  AdminDocument,
} from "@/lib/verification/reviewer-types";


function isUuid(value: string) {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}

function formatDate(value: string | null) {
  if (!value) return "Not provided";

  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;

  return new Intl.DateTimeFormat("en", {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(date);
}

function formatDateTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;

  return new Intl.DateTimeFormat("en", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function statusLabel(status: AdminAgentRecord["status"]) {
  switch (status) {
    case "under_review":
      return "Awaiting review";
    case "approved":
      return "Approved";
    case "rejected":
      return "Rejected";
    case "pending":
      return "Onboarding in progress";
    case "suspended":
      return "Suspended";
  }
}

function sexLabel(avatarVariant: AdminAgentRecord["avatar_variant"]) {
  if (!avatarVariant) return "Not provided";
  return avatarVariant.charAt(0).toUpperCase() + avatarVariant.slice(1);
}

function reportStatusLabel(status: AdminAgentIdentityReport["status"]) {
  switch (status) {
    case "match":
      return "Submitted details match the comparable identity evidence.";
    case "mismatch":
      return "One or more submitted details do not match the identity evidence.";
    case "needs_review":
      return "Some identity fields could not be compared and need manual review.";
    default:
      return "No submitted document can be compared with the profile yet.";
  }
}

function documentReportStatusLabel(status: string) {
  switch (status) {
    case "match":
      return "Matches profile";
    case "mismatch":
      return "Mismatch found";
    case "incomplete":
      return "Manual review needed";
    case "not_applicable":
      return "Supporting document";
    default:
      return "Analysis unavailable";
  }
}

type DocumentPreview = {
  documentType: string;
  mimeType: string;
  objectUrl: string;
};

export default function AgentProfileDetailClient({
  agentId,
}: {
  agentId: string;
}) {
  const validAgentId = isUuid(agentId);
  const query = useSWR(
    validAgentId ? ["admin-agent-profile", agentId] : null,
    ([, currentAgentId]: [string, string]) => getAdminAgent(currentAgentId),
    { revalidateOnFocus: false },
  );
  const agent = query.data;
  const documents = useSWR(
    agent ? ["admin-agent-documents", agentId] : null,
    ([, currentAgentId]: [string, string]) => getAdminDocuments(currentAgentId),
    { revalidateOnFocus: false },
  );
  const [reportRequested, setReportRequested] = useState(false);
  const comparisonReport = useSWR(
    agent && reportRequested
      ? ["admin-agent-identity-report", agentId]
      : null,
    ([, currentAgentId]: [string, string]) =>
      getAdminAgentIdentityReport(currentAgentId),
    { revalidateOnFocus: false },
  );
  const [pending, setPending] = useState<string | null>(null);
  const [documentError, setDocumentError] = useState<string | null>(null);
  const [preview, setPreview] = useState<DocumentPreview | null>(null);
  const previewUrlRef = useRef<string | null>(null);

  useEffect(() => {
    return () => {
      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
      }
    };
  }, []);

  async function openDocument(document: AdminDocument) {
    setPending(document.id);
    setDocumentError(null);
    try {
      const blob = await downloadAdminDocument(agentId, document.id);
      const objectUrl = URL.createObjectURL(blob);

      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
      }
      previewUrlRef.current = objectUrl;
      setPreview({
        documentType: document.document_type.replaceAll("_", " "),
        mimeType: blob.type || "application/octet-stream",
        objectUrl,
      });
    } catch (error) {
      setDocumentError(
        error instanceof Error ? error.message : "Document preview failed.",
      );
    } finally {
      setPending(null);
    }
  }
  const errorMessage =
    query.error instanceof Error
      ? query.error.message
      : query.error
        ? "Unable to load this profile."
        : null;

  return (
    <main className="app-page">
      <AppHeader />
      <div className="app-content workspace-stack">
        <header className="workspace-heading">
          <div>
            <p className="app-eyebrow">Administrator profile view</p>
            <h1 className="app-title">
              {agent ? `${agent.first_name} ${agent.last_name}` : "Agent profile"}
            </h1>
            <p className="app-subtitle">
              Profile information is visible only to authorised Verity administrators.
            </p>
          </div>
          <Link className="button button--dark" href="/admin/agents/all">
            Back to all profiles
          </Link>
        </header>

        {!validAgentId && (
          <section className="app-panel" role="alert">
            <h2>Profile not found.</h2>
            <p>The requested profile reference is invalid.</p>
          </section>
        )}

        {validAgentId && query.isLoading && (
          <p role="status">Loading profile details...</p>
        )}

        {validAgentId && errorMessage && (
          <section className="app-panel" role="alert">
            <h2>Could not load this profile.</h2>
            <p>{errorMessage}</p>
          </section>
        )}

        {agent && !errorMessage && (
          <section className="app-panel" aria-label="Agent profile details">
            <div className="profile-summary__heading">
              <div>
                <p className="app-eyebrow">{statusLabel(agent.status)}</p>
                <h2>
                  {agent.first_name} {agent.last_name}
                </h2>
              </div>
              <p className="status-message">Updated {formatDateTime(agent.updated_at)}</p>
            </div>

            <dl className="profile-details-grid">
              <div><dt>First name</dt><dd>{agent.first_name}</dd></div>
              <div><dt>Last name</dt><dd>{agent.last_name}</dd></div>
              <div><dt>Date of birth</dt><dd>{formatDate(agent.date_of_birth)}</dd></div>
              <div><dt>Sex</dt><dd>{sexLabel(agent.avatar_variant)}</dd></div>
              <div><dt>Primary residence</dt><dd>{agent.primary_residence ?? "Not provided"}</dd></div>
              <div><dt>Nationality</dt><dd>{agent.nationality ?? "Not provided"}</dd></div>
              <div><dt>Phone number</dt><dd>{agent.phone_number ?? "Not provided"}</dd></div>
              <div><dt>Verification status</dt><dd>{statusLabel(agent.status)}</dd></div>
              <div><dt>Profile reference</dt><dd>{agent.id}</dd></div>
              <div><dt>User reference</dt><dd>{agent.user_id}</dd></div>
              <div><dt>Profile created</dt><dd>{formatDateTime(agent.created_at)}</dd></div>
              <div><dt>Last updated</dt><dd>{formatDateTime(agent.updated_at)}</dd></div>
            </dl>
          </section>
        )}
        {agent && (
          <section className="app-panel workspace-stack" aria-label="Submitted documents">
            <div>
              <p className="app-eyebrow">Submitted identity evidence</p>
              <h2>Documents</h2>
              <p>
                Open a document only for this review session. Files are retrieved
                through the protected backend and are never public storage links.
              </p>
            </div>
            {documents.isLoading && <p role="status">Loading documents...</p>}
            {documents.error && <p role="alert">Unable to load submitted documents.</p>}
            {documentError && <p role="alert">{documentError}</p>}
            {documents.data?.length === 0 && <p>No documents submitted.</p>}
            {documents.data?.map((document) => (
              <article key={document.id} className="workspace-stack">
                <h3>{document.document_type.replaceAll("_", " ")}</h3>
                {document.original_filename && <p>{document.original_filename}</p>}
                <div>
                  <button
                    type="button"
                    className="button button--gold"
                    disabled={pending !== null}
                    onClick={() => void openDocument(document)}
                  >
                    View document
                  </button>
                </div>
                {pending === document.id && (
                  <p role="status">Opening document...</p>
                )}
              </article>
            ))}

            {preview && (
              <div className="admin-document-preview">
                <div className="profile-summary__heading">
                  <h3 className="capitalize">{preview.documentType}</h3>
                  <button
                    className="button button--dark"
                    type="button"
                    onClick={() => {
                      if (previewUrlRef.current) {
                        URL.revokeObjectURL(previewUrlRef.current);
                        previewUrlRef.current = null;
                      }
                      setPreview(null);
                    }}
                  >
                    Close preview
                  </button>
                </div>
                {preview.mimeType.startsWith("image/") ? (
                  // Blob URLs are intentionally never sent to a remote image optimizer.
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={preview.objectUrl}
                    alt="Submitted identity evidence"
                    className="admin-document-preview__image"
                  />
                ) : (
                  <iframe
                    title="Submitted identity evidence"
                    src={preview.objectUrl}
                    className="admin-document-preview__frame"
                  />
                )}
              </div>
            )}

            <div className="admin-document-preview" aria-live="polite">
              <p className="app-eyebrow">Profile comparison report</p>
              <h3>Do the submitted details match the documents?</h3>
              <p>
                This compares full name, date of birth, and sex where they can
                be safely extracted. It does not expose document OCR values.
              </p>
              <button
                type="button"
                className="button button--dark"
                disabled={comparisonReport.isLoading}
                onClick={() => {
                  setReportRequested(true);
                  if (reportRequested) {
                    void comparisonReport.mutate();
                  }
                }}
              >
                {comparisonReport.isLoading
                  ? "Generating report..."
                  : reportRequested
                    ? "Refresh report"
                    : "Generate report"}
              </button>

              {comparisonReport.error && (
                <p className="security-delete-error" role="alert">
                  Unable to generate the profile comparison report.
                </p>
              )}

              {comparisonReport.data && (
                <div className="workspace-stack">
                  <p className="status-message">
                    {reportStatusLabel(comparisonReport.data.status)}
                  </p>
                  {comparisonReport.data.documents.map((report) => (
                    <article key={report.document_id} className="workspace-stack">
                      <div>
                        <strong className="capitalize">
                          {report.document_type.replaceAll("_", " ")}
                        </strong>
                        <p>{documentReportStatusLabel(report.status)}</p>
                      </div>
                      {report.comparisons.length > 0 && (
                        <ul className="security-session-list">
                          {report.comparisons.map((comparison) => (
                            <li key={comparison.field_name}>
                              <strong className="capitalize">
                                {comparison.field_name.replaceAll("_", " ")}
                              </strong>
                              <span>{comparison.message}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                      {report.warnings.length > 0 && (
                        <ul>
                          {report.warnings.map((warning) => (
                            <li key={warning}>{warning}</li>
                          ))}
                        </ul>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
