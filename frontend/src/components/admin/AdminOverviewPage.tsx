"use client";

import { useState } from "react";

import { errorMessage, useLoad } from "@/components/admin/useLoad";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Loading } from "@/components/ui/Loading";
import { Table, Td, Th } from "@/components/ui/Table";
import { getOverview, getReportChecks, sendTestEmail } from "@/lib/api/admin";
import type { AdminOverviewOut, AdminReportChecksOut } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";

async function loadAll(): Promise<[AdminOverviewOut, AdminReportChecksOut]> {
  return Promise.all([getOverview(), getReportChecks()]);
}

function Stat({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="rounded-md border border-neutral-200 px-4 py-3">
      <p className="text-xs text-neutral-500">{label}</p>
      <p className="mt-1 text-lg font-semibold tabular-nums text-neutral-900">{value}</p>
      {note && <p className="text-xs text-neutral-500">{note}</p>}
    </div>
  );
}

/** How the platform runs: its services, its size, the method version in use, whether
 * reports are made, and a test email to prove delivery. */
export function AdminOverviewPage() {
  const [state] = useLoad(loadAll);
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  if (state.kind === "loading") return <Loading>Loading the overview...</Loading>;
  if (state.kind === "error") return <Alert tone="error">{state.message}</Alert>;
  const [overview, reports] = state.data;
  const { totals, method } = overview;

  async function testEmail() {
    setSending(true);
    setSent(null);
    try {
      const answer = await sendTestEmail();
      setSent({ tone: "success", text: answer.message });
    } catch (err) {
      setSent({ tone: "error", text: errorMessage(err) });
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader
          title="Services"
          description={`Environment ${overview.environment}, version ${overview.version}.`}
          actions={
            <Button variant="secondary" size="sm" busy={sending} onClick={() => void testEmail()}>
              Send me a test email
            </Button>
          }
        />
        {sent && (
          <div className="mt-3">
            <Alert tone={sent.tone}>{sent.text}</Alert>
          </div>
        )}
        <ul className="mt-4 divide-y divide-neutral-200">
          {overview.checks.map((check) => (
            <li key={check.name} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
              <span className="text-sm font-medium text-neutral-900">{check.name}</span>
              <span className="flex items-center gap-3 text-sm text-neutral-600">
                {check.detail}
                <Badge tone={check.ok ? "green" : "red"}>{check.ok ? "Working" : "Needs attention"}</Badge>
              </span>
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <CardHeader title="Size" />
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          <Stat
            label="Accounts"
            value={totals.users}
            note={`${totals.active_users} active, ${totals.unverified_users} unconfirmed`}
          />
          <Stat label="Platform admins" value={totals.platform_admins} />
          <Stat
            label="Organisations"
            value={totals.organisations}
            note={`${totals.archived_organisations} archived`}
          />
          <Stat label="Final readiness results" value={totals.readiness_results} />
          <Stat label="Ideas" value={totals.ideas} />
          <Stat label="Confirmed idea scorings" value={totals.confirmed_iq_assessments} />
          <Stat label="PDF reports made" value={totals.reports_ready} />
          <Stat
            label="AI requests, last day"
            value={totals.ai_runs_last_day}
            note={`USD ${totals.ai_cost_usd_last_30_days} in the last 30 days`}
          />
        </div>
      </Card>

      <Card>
        <CardHeader
          title="PDF reports"
          description={`Asked for in the last ${reports.days} days.`}
        />
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label="Ready" value={reports.ready} />
          <Stat label="Waiting" value={reports.queued} />
          <Stat label="Being drawn" value={reports.rendering} />
          <Stat label="Failed" value={reports.failed} />
        </div>
        {reports.failures.length > 0 && (
          <div className="mt-4">
            <Table
              caption="Failed reports, newest first"
              head={
                <>
                  <Th>When (UTC)</Th>
                  <Th>Organisation</Th>
                  <Th>Reason</Th>
                </>
              }
            >
              {reports.failures.map((failure) => (
                <tr key={failure.id}>
                  <Td className="whitespace-nowrap tabular-nums">{formatDateTime(failure.created_at)}</Td>
                  <Td>{failure.organisation_name}</Td>
                  <Td className="text-neutral-600">{failure.error ?? "No reason recorded."}</Td>
                </tr>
              ))}
            </Table>
          </div>
        )}
      </Card>

      <Card>
        <CardHeader
          title="Method version"
          description="What the app scores with and which AI prompts it uses. Read-only."
        />
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <Table
            caption="Question set versions"
            head={
              <>
                <Th>Question set</Th>
                <Th>Dimensions</Th>
                <Th>Questions</Th>
              </>
            }
          >
            {method.question_sets.map((set) => (
              <tr key={set.version}>
                <Td>
                  Version {set.version} {set.current && <Badge tone="blue">In use</Badge>}
                </Td>
                <Td className="tabular-nums">{set.dimensions}</Td>
                <Td className="tabular-nums">{set.questions}</Td>
              </tr>
            ))}
          </Table>
          <Table
            caption="AI prompts"
            head={
              <>
                <Th>AI request</Th>
                <Th>Model</Th>
                <Th>Prompt</Th>
              </>
            }
          >
            {method.touchpoints.map((touchpoint) => (
              <tr key={touchpoint.key}>
                <Td>
                  {touchpoint.key.replaceAll("_", " ")}{" "}
                  {!touchpoint.enabled && <Badge tone="amber">Off</Badge>}
                </Td>
                <Td className="text-neutral-600">{touchpoint.model}</Td>
                <Td className="tabular-nums">v{touchpoint.prompt_version}</Td>
              </tr>
            ))}
          </Table>
        </div>
        <p className="mt-3 text-xs text-neutral-500">
          PDF report template version {method.report_template_version}.
        </p>
      </Card>
    </div>
  );
}
