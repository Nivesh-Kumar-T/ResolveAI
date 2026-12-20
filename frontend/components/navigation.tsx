"use client";

import { Activity, LayoutGrid, MessageSquare } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const links = [
  { href: "/", label: "Overview", icon: LayoutGrid },
  { href: "/system", label: "System health", icon: Activity },
  { href: "/knowledge", label: "Knowledge chat", icon: MessageSquare },
];

export function Navigation() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main navigation" className="flex flex-wrap gap-1 lg:flex-col">
      {links.map(({ href, label, icon: Icon }) => (
        <Link
          key={href}
          href={href}
          aria-current={pathname === href ? "page" : undefined}
          className={cn(
            "flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-300",
            pathname === href ? "bg-white/12 text-white" : "text-slate-300 hover:bg-white/8 hover:text-white",
          )}
        >
          <Icon aria-hidden="true" size={17} />
          {label}
        </Link>
      ))}
    </nav>
  );
}
