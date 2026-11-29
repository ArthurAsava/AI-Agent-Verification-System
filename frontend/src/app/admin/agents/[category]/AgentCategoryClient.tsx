"use client";

import Link from "next/link";
import useSWR from "swr";

import AppHeader from "@/components/AppHeader";
import { getAdminAgents } from "@/lib/verification/reviewer-api";
import type {
  AdminAgentCategory,
  AdminAgentRecord,
} from "@/lib/verification/reviewer-types";

const CATEGORY_DETAILS: Record<
  AdminAgentCategory,
  { title: string; description: string }
> = {
  all: {
    title: "All submitted profiles",
    description:
      "Every Verity profile that has submitted personal details, across all current verification statuses.",
  },
  waiting: {
    title: "Agents waiting for review",
    description:
      "Profiles that are still in onboarding or awaiting a staff verification decision.",
  },
  approved: {
    title: "Approved & active agents",
    description:
      "Agents whose profiles have been approved by a Verity administrator or reviewer.",
  },
  rejected: {
    title: "Rejected agents",
    description:
      "Agents whose current verification submission was rejected.",
  },
};

function isAgentCategory(value: string): value is AdminAgentCategory {
  return value === "all" || value === "waiting" || value === "approved" || value === "rejected";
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

export default function AgentCategoryClient({ category }: { category: string }) {
  const validCategory = isAgentCategory(category) ? category : null;
  const details = validCategory ? CATEGORY_DETAILS[validCategory] : null;
  const query = useSWR(
    validCategory ? ["admin-agent-category", validCategory] : null,
    ([, currentCategory]: [string, AdminAgentCategory]) =>
      getAdminAgents(currentCategory),
    { revalidateOnFocus: false },
  );

  const errorMessage =
    query.error instanceof Error
      ? query.error.message
      : query.error
        ? "Unable to load these agents."
        : null;

  if (!validCategory || !details) {
    return (
      <main className="app-page">
        <AppHeader />
        <div className="app-content workspace-stack">
          <section className="app-panel">
            <h1 className="app-title">Agent category not found.</h1>
            <Link className="button button--dark" href="/admin">
              Return to admin dashboard
            </Link>
          </section>
        </div>
      </main>
    );
  }

  const agents = query.data?.agents ?? [];

  return (
    <main className="app-page">
      <AppHeader />
      <div className="app-content workspace-stack">
        <header className="workspace-heading">
          <div>
            <p className="app-eyebrow">Administrator directory</p>
            <h1 className="app-title">{details.title}</h1>
            <p className="app-subtitle">{details.description}</p>
          </div>
          <div className="flex gap-3">
            {category === "waiting" && (
              <Link className="button button--gold" href="/reviewer">
                Open review queue
              </Link>
            )}
            <Link className="button button--dark" href="/admin">
              Back to admin dashboard
            </Link>
          </div>
        </header>

        {query.isLoading && <p role="status">Loading agent records...</p>}

        {errorMessage && (
          <section className="app-panel" role="alert">
            <h2>Could not load agents.</h2>
            <p>{errorMessage}</p>
          </section>
        )}

        {!query.isLoading && !errorMessage && agents.length === 0 && (
          <section className="app-panel">
            <h2>No agents in this category.</h2>
            <p>Agent records will appear here as their verification status changes.</p>
          </section>
        )}

        {!query.isLoading && !errorMessage && agents.length > 0 && (
          <section className="workspace-stack" aria-label={details.title}>
            {agents.map((agent) => (
              <Link
                className="app-panel block transition hover:border-violet-400 hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-violet-400"
                href={`/admin/agent-profiles/${encodeURIComponent(agent.id)}`}
                key={agent.id}
              >
                <div className="profile-summary__heading">
                  <div>
                    <p className="app-eyebrow">{statusLabel(agent.status)}</p>
                    <h2>
                      {agent.first_name} {agent.last_name}
                    </h2>
                  </div>
                  <p className="status-message">Updated {formatDateTime(agent.updated_at)}</p>
                </div>

                <p className="mt-5 text-sm font-semibold text-violet-700">
                  View profile details →
                </p>
              </Link>
            ))}
          </section>
        )}
      </div>
    </main>
  );
}
