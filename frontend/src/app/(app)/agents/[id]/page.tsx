import type { Metadata } from "next";
import { Suspense } from "react";

import { InvestigationView } from "@/components/agents/investigation-view";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Investigation" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 w-full" />}>
      <InvestigationView />
    </Suspense>
  );
}
