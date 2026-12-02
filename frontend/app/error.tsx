"use client";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

export default function RouteError({ reset }: { reset: () => void }) {
  return (
    <Card className="p-6">
      <h1 className="text-xl font-semibold">This page could not load</h1>
      <Button onClick={reset} className="mt-4">Try again</Button>
    </Card>
  );
}
