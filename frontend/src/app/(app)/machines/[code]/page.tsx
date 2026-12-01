import type { Metadata } from "next";
import { Suspense } from "react";

import { MachineDetailView } from "@/components/machines/machine-detail-view";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Machine" };

export default function MachinePage() {
  // The view reads the machine ID with useParams, which suspends during prerender.
  return (
    <Suspense fallback={<Skeleton className="h-64 w-full" />}>
      <MachineDetailView />
    </Suspense>
  );
}
