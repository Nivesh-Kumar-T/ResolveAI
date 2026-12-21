import "server-only";

export function dashboardMode() {
  const readOnly = process.env.DASHBOARD_READ_ONLY?.toLowerCase() === "true";
  const appEnv = process.env.APP_ENV ?? "development";
  return { readOnly, strictAuth: appEnv === "production" || process.env.AUTH_REQUIRED?.toLowerCase() === "true", demoEnabled: !readOnly && ["development", "test"].includes(appEnv) &&
    process.env.DEMO_ENABLED?.toLowerCase() === "true" };
}
