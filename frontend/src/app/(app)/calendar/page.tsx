import type { Metadata } from "next";

import { CalendarView } from "@/components/maintenance/operations-views";

export const metadata: Metadata = { title: "Maintenance Calendar" };

export default function Page() {
  return <CalendarView />;
}
