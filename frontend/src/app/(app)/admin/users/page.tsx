import type { Metadata } from "next";

import { UsersView } from "@/components/admin/admin-views";

export const metadata: Metadata = { title: "User Management" };

export default function Page() {
  return <UsersView />;
}
