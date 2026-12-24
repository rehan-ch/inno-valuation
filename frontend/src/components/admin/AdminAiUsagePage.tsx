"use client";

import { useCallback, useState } from "react";

import { useLoad } from "@/components/admin/useLoad";
import { Alert } from "@/components/ui/Alert";
import { Card, CardHeader } from "@/components/ui/Card";
import { SelectField } from "@/components/ui/fields";
import { Loading } from "@/components/ui/Loading";
import { Table, Td, Th } from "@/components/ui/Table";
import { getAiUsage } from "@/lib/api/admin";
import type { AdminUsageLineOut } from "@/lib/api/types";

const WINDOWS = [7, 30, 90, 365];

function UsageTable({
  caption,
  first,
  lines,
}: {
  caption: string;
  first: string;
  lines: AdminUsageLineOut[];
}) {
  if (lines.length === 0) return <p className="text-sm text-neutral-600">No AI requests.</p>;
  return (
    <Table
      caption={caption}
      head={
        <>
          <Th>{first}</Th>
          <Th className="text-right">Requests</Th>
          <Th className="text-right">Failed</Th>
          <Th className="text-right">Tokens in</Th>
          <Th className="text-right">Tokens out</Th>
          <Th className="text-right">Cost (USD)</Th>
        </>
      }
    >
      {lines.map((line) => (
        <tr key={line.key}>
          <Td>{line.label}</Td>
          <Td className="text-right tabular-nums">{line.runs}</Td>
          <Td className="text-right tabular-nums">{line.failed}</Td>
          <Td className="text-right tabular-nums">{line.input_tokens.toLocaleString("en-GB")}</Td>
          <Td className="text-right tabular-nums">{line.output_tokens.toLocaleString("en-GB")}</Td>
          <Td className="text-right tabular-nums">{line.cost_usd}</Td>
        </tr>
      ))}
    </Table>
  );
}

/** What the AI costs: per kind of request, per organisation and per day. Costs are at the
 * list prices the server knows; a failed request counts, since it was still paid for. */
export function AdminAiUsagePage() {
  const [days, setDays] = useState(30);
  const load = useCallback(() => getAiUsage(days), [days]);
  const [state] = useLoad(load);

  return (
    <div className="space-y-6">
      <div className="w-48">
        <SelectField
          label="Period"
          compact
          value={String(days)}
          onChange={(event) => setDays(Number(event.target.value))}
        >
          {WINDOWS.map((window) => (
            <option key={window} value={window}>
              Last {window} days
            </option>
          ))}
        </SelectField>
      </div>
      {state.kind === "loading" && <Loading variant="inline">Loading AI usage...</Loading>}
      {state.kind === "error" && <Alert tone="error">{state.message}</Alert>}
      {state.kind === "ready" && (
        <>
          <Card>
            <CardHeader
              title={`USD ${state.data.total.cost_usd} in the last ${state.data.days} days`}
              description={`${state.data.total.runs} AI requests, ${state.data.total.failed} of them failed. Costs are at list prices; a failed request still counts.`}
            />
            <p className="mt-3 text-sm text-neutral-600">
              Last 24 hours: USD {state.data.spent_last_24_hours_usd} of the daily
              limit of USD {state.data.daily_spend_limit_usd}. At the limit, AI
              requests pause until older spending leaves the 24 hours.
            </p>
          </Card>
          <Card>
            <CardHeader title="By kind of request" />
            <div className="mt-4">
              <UsageTable caption="AI usage by kind of request" first="Request" lines={state.data.by_touchpoint} />
            </div>
          </Card>
          <Card>
            <CardHeader title="Organisations that spent most" />
            <div className="mt-4">
              <UsageTable caption="AI usage by organisation" first="Organisation" lines={state.data.top_organisations} />
            </div>
          </Card>
          <Card>
            <CardHeader title="By day (UTC)" />
            <div className="mt-4">
              <UsageTable caption="AI usage by day, newest first" first="Day" lines={state.data.by_day} />
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
