import type { Metadata } from "next";

import { WorkOrdersView } from "@/components/maintenance/work-orders-view";

export const metadata: Metadata = { title: "Work Orders" };

export default function Page() {
  return <WorkOrdersView />;
}
