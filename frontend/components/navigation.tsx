"use client";

import { Activity, LayoutGrid, Waypoints, BookOpen, MessageSquare, FlaskConical, PlayCircle, TriangleAlert, Server } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
const links = [
  { href: "/", label: "Overview", icon: LayoutGrid },
  { href: "/monitoring", label: "Live monitoring", icon: Activity },
  { href: "/incidents", label: "Incident investigation", icon: TriangleAlert },
  { href: "/topology", label: "Service topology", icon: Waypoints },
  { href: "/knowledge", label: "Knowledge base", icon: BookOpen },
  { href: "/assistant", label: "AI assistant", icon: MessageSquare },
  { href: "/evaluation", label: "Model evaluation", icon: FlaskConical },
  { href: "/demo", label: "Local demo control", icon: PlayCircle },
  { href: "/system", label: "System health", icon: Server },
];
export function Navigation({ demoEnabled, onNavigate }: { demoEnabled: boolean; onNavigate: () => void }) {
  const pathname = usePathname();
  return <nav aria-label="Main navigation" className="nav-list">
    {links.filter(item => item.href !== "/demo" || demoEnabled).map(({ href, label, icon: Icon }) =>
      <Link key={href} href={href} onClick={onNavigate} aria-current={pathname === href ? "page" : undefined}
        className={cn("nav-link", pathname === href && "nav-active")}><Icon size={18} aria-hidden="true"/><span>{label}</span></Link>)}
  </nav>;
}
