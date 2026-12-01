import type { Metadata } from "next";

import { SystemSettingsView } from "@/components/admin/admin-views";

export const metadata: Metadata = { title: "System Settings" };

export default function Page() {
  return <SystemSettingsView />;
}
