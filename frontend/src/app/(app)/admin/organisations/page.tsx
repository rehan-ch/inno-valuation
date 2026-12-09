import type { Metadata } from "next";

import { AdminOrganisationsPage } from "@/components/admin/AdminOrganisationsPage";

export const metadata: Metadata = {
  title: "Organisations | InnoValuation",
};

export default function Page() {
  return <AdminOrganisationsPage />;
}
