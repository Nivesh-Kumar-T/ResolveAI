import { dashboardMode } from "@/lib/server-config";
import { forward } from "@/lib/proxy";

export const dynamic = "force-dynamic";
async function handler(request: Request, context: { params: Promise<{ action: string }> }) {
  const { action } = await context.params;
  if (!dashboardMode().demoEnabled) return new Response("Local demo is disabled", { status: 403 });
  if (!(request.method === "GET" && action === "status") &&
      !(request.method === "POST" && ["run", "recover"].includes(action))) {
    return new Response("Endpoint unavailable", { status: 404 });
  }
  const base = process.env.DEMO_BASE_URL;
  if (!base) return new Response("Demo controller is not configured", { status: 503 });
  return forward(request, new URL("/" + action, base), 8192);
}
export { handler as GET, handler as POST };
