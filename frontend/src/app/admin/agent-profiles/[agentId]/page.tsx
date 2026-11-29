import { Suspense } from "react";

import AppHeader from "@/components/AppHeader";

import AgentProfileDetailClient from "./AgentProfileDetailClient";


type PageProps = {
  params: Promise<{ agentId: string }>;
};

async function AgentProfileContent({ params }: PageProps) {
  const { agentId } = await params;
  return <AgentProfileDetailClient agentId={agentId} />;
}

export default function AgentProfilePage({ params }: PageProps) {
  return (
    <Suspense
      fallback={
        <main className="app-page">
          <AppHeader />
          <div className="app-content">
            <p>Loading agent profile...</p>
          </div>
        </main>
      }
    >
      <AgentProfileContent params={params} />
    </Suspense>
  );
}
