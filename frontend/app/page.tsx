import { Inbox } from "lucide-react";
import { Suspense } from "react";
import { HealthLoading, HealthPanel } from "@/components/health-panel";
import { Card } from "@/components/ui/card";

export const dynamic = "force-dynamic";

export default function OverviewPage() {
  return (
    <div className="space-y-8">
      <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">Overview</h1>
      <section aria-labelledby="health-heading">
        <h2 id="health-heading" className="mb-3 text-xl font-semibold tracking-tight">System health</h2>
        <Suspense fallback={<HealthLoading />}><HealthPanel /></Suspense>
      </section>
      <section aria-labelledby="incident-heading">
        <h2 id="incident-heading" className="mb-3 text-xl font-semibold tracking-tight">Incidents</h2>
        <Card className="flex items-start gap-4 p-5 sm:p-6">
          <Inbox aria-hidden="true" size={21} className="mt-0.5 shrink-0 text-muted-foreground" />
          <div>
            <p className="font-semibold">No incident records available</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Incidents will appear here once detection is connected.
            </p>
          </div>
        </Card>
      </section>
    </div>
  );
}
