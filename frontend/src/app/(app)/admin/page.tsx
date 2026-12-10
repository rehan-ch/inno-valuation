import type { Metadata } from "next";

import { AdminOverviewPage } from "@/components/admin/AdminOverviewPage";

export const metadata: Metadata = {
  title: "Admin | InnoValuation",
};

export default function Page() {
  return <AdminOverviewPage />;
}
