import type { Metadata } from "next";

import { AdminAiUsagePage } from "@/components/admin/AdminAiUsagePage";

export const metadata: Metadata = {
  title: "AI usage | InnoValuation",
};

export default function Page() {
  return <AdminAiUsagePage />;
}
