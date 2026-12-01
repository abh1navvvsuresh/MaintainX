import type { Metadata } from "next";
import { Suspense } from "react";

import { WorkOrderDetailView } from "@/components/maintenance/work-orders-view";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Work Order" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 w-full" />}>
      <WorkOrderDetailView />
    </Suspense>
  );
}
