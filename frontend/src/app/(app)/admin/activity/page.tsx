import type { Metadata } from "next";

import { AdminActivityPage } from "@/components/admin/AdminActivityPage";

export const metadata: Metadata = {
  title: "Admin activity | InnoValuation",
};

export default function Page() {
  return <AdminActivityPage />;
}
