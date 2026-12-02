"use client";

import { RefreshCw } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { Button } from "@/components/ui/button";

export function RetryButton({ label = "Refresh status" }: { label?: string }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return (
    <Button variant="outline" disabled={pending} onClick={() => startTransition(() => router.refresh())}>
      <RefreshCw aria-hidden="true" size={15} className={pending ? "motion-safe:animate-spin" : undefined} />
      {pending ? "Checking…" : label}
    </Button>
  );
}
