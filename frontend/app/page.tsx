import { Suspense } from "react";
import { HealthLoading, HealthPanel } from "@/components/health-panel";
import { OverviewDashboard } from "@/components/overview-dashboard";
export const dynamic="force-dynamic";
export default function OverviewPage(){
  return <div className="space-y-4"><OverviewDashboard/><Suspense fallback={<HealthLoading/>}><HealthPanel/></Suspense></div>;
}
