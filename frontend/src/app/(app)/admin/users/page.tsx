import type { Metadata } from "next";

import { AdminUsersPage } from "@/components/admin/AdminUsersPage";

export const metadata: Metadata = {
  title: "Accounts | InnoValuation",
};

export default function Page() {
  return <AdminUsersPage />;
}
