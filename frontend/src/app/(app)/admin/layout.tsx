"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { AdminNav } from "@/components/admin/AdminNav";
import { useMe } from "@/components/app/me-context";
import { buttonClass } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";

/** The admin panel (P8.08), for platform staff only. The API refuses everyone else too;
 * this only keeps them from a page of errors. */
export default function AdminLayout({ children }: { children: ReactNode }) {
  const { me } = useMe();
  if (!me.is_platform_admin) {
    return (
      <EmptyState
        title="Page not found"
        action={
          <Link href="/dashboard" className={buttonClass("secondary", "sm")}>
            Back to the dashboard
          </Link>
        }
      />
    );
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title="Admin"
        description="Accounts, organisations and how the platform runs. Client results are not shown here."
      />
      <AdminNav />
      {children}
    </div>
  );
}
