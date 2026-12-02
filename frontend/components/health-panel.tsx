import { CircleAlert, Database, Radio, Server } from "lucide-react";
import { Card } from "@/components/ui/card";
import { RetryButton } from "@/components/retry-button";
import { getReadiness } from "@/lib/api";

export async function HealthPanel() {
  try {
    const health = await getReadiness();
    const checks = [
      { name: "API readiness", status: health.status === "ready" ? "Ready" : "Unavailable", icon: Server },
      { name: "PostgreSQL", status: health.components.postgres === "up" ? "Connected" : "Unavailable", icon: Database },
      { name: "Redis", status: health.components.redis === "up" ? "Connected" : "Unavailable", icon: Radio },
    ];

    return (
      <Card aria-label="Backend health">
        <ul className="divide-y divide-border px-5 sm:px-6">
          {checks.map(({ name, status, icon: Icon }) => (
            <li key={name} className="flex flex-wrap items-center justify-between gap-3 py-4">
              <span className="flex items-center gap-3 font-medium">
                <Icon aria-hidden="true" size={18} className="text-muted-foreground" />
                {name}
              </span>
              <span className={status === "Unavailable" ? "status status-down" : "status status-up"}>
                {status}
              </span>
            </li>
          ))}
        </ul>
      </Card>
    );
  } catch {
    return (
      <Card className="p-5 sm:p-6">
        <div role="alert" className="mb-4">
          <p className="flex items-center gap-2 font-semibold">
            <CircleAlert aria-hidden="true" size={18} /> Could not load backend health
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            Check that the backend is running and try again.
          </p>
        </div>
        <RetryButton label="Try again" />
      </Card>
    );
  }
}

export function HealthLoading() {
  return <Card className="p-6 text-muted-foreground"><p role="status">Checking backend health…</p></Card>;
}
