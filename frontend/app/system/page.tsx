import type { Metadata } from "next";
import { Suspense } from "react";
import { HealthLoading, HealthPanel } from "@/components/health-panel";
import { RetryButton } from "@/components/retry-button";

export const metadata: Metadata = { title: "System health" };
export const dynamic = "force-dynamic";

export default function SystemPage() {
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">System health</h1>
          <p className="mt-2 text-muted-foreground">Live readiness checks from the ResolveAI API.</p>
        </div>
        <RetryButton />
      </div>
      <Suspense fallback={<HealthLoading />}><HealthPanel /></Suspense>
    </div>
  );
}
