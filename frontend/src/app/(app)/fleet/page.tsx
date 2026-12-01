import type { Metadata } from "next";

import { FleetView } from "@/components/fleet/fleet-view";

export const metadata: Metadata = { title: "Fleet Overview" };

export default function FleetPage() {
  return <FleetView />;
}
