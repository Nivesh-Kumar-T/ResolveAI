import type { Metadata } from "next";
import { Waypoints } from "lucide-react";
import type { ReactNode } from "react";
import { Navigation } from "@/components/navigation";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "ResolveAI", template: "%s | ResolveAI" },
  description: "ResolveAI incident investigation dashboard",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-dvh antialiased">
        <a href="#content" className="sr-only focus:not-sr-only focus:fixed focus:z-10 focus:bg-white focus:p-3">
          Skip to content
        </a>
        <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
          <aside className="bg-[#142031] px-4 py-4 text-white lg:px-5 lg:py-8">
            <div className="mb-4 flex items-center gap-3 px-2 lg:mb-10">
              <span className="grid size-9 place-items-center rounded-lg bg-orange-300 text-slate-900">
                <Waypoints aria-hidden="true" size={20} />
              </span>
              <span className="text-lg font-bold tracking-tight">ResolveAI</span>
            </div>
            <Navigation />
          </aside>
          <main id="content" className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8 lg:px-12 lg:py-14">
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
