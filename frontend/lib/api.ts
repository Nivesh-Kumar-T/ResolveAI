import "server-only";

type ComponentStatus = "up" | "down";

export type Readiness = {
  status: "ready" | "unavailable";
  components: { postgres: ComponentStatus; redis: ComponentStatus };
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isComponentStatus(value: unknown): value is ComponentStatus {
  return value === "up" || value === "down";
}

function isReadiness(value: unknown): value is Readiness {
  return isObject(value)
    && (value.status === "ready" || value.status === "unavailable")
    && isObject(value.components)
    && isComponentStatus(value.components.postgres)
    && isComponentStatus(value.components.redis);
}

export async function getReadiness(): Promise<Readiness> {
  const baseUrl = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
  const response = await fetch(new URL("/health/ready", baseUrl), {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });

  if (response.status !== 200 && response.status !== 503) {
    throw new Error("Unexpected readiness response");
  }

  const payload: unknown = await response.json();
  if (!isReadiness(payload) || (response.status === 200) !== (payload.status === "ready")) {
    throw new Error("Invalid readiness response");
  }
  return payload;
}
