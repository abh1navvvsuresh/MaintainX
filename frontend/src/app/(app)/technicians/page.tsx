import type { Metadata } from "next";

import { TechniciansView } from "@/components/maintenance/operations-views";

export const metadata: Metadata = { title: "Technician Management" };

export default function Page() {
  return <TechniciansView />;
}
