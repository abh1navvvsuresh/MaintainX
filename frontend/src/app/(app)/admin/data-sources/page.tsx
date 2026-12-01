import type { Metadata } from "next";

import { DataSourcesView } from "@/components/live/data-sources-view";

export const metadata: Metadata = { title: "Data Sources" };

export default function Page() {
  return <DataSourcesView />;
}
