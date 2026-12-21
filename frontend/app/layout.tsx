import type { Metadata } from "next";
import type { ReactNode } from "react";
import { DashboardShell } from "@/components/dashboard-shell";
import { dashboardMode } from "@/lib/server-config";
import "./globals.css";
export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: { default: "ResolveAI", template: "%s | ResolveAI" },
  description: "ResolveAI observability and incident investigation workspace",
};
export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en" suppressHydrationWarning><body className="min-h-dvh antialiased">
    <a href="#content" className="sr-only focus:not-sr-only focus:fixed focus:z-50 focus:bg-card focus:p-3">Skip to content</a>
    <DashboardShell {...dashboardMode()}>{children}</DashboardShell>
  </body></html>;
}
