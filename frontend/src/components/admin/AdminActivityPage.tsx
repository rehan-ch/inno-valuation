"use client";

import { useCallback, useState } from "react";

import { errorMessage, useLoad } from "@/components/admin/useLoad";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { SelectField } from "@/components/ui/fields";
import { Loading } from "@/components/ui/Loading";
import { Table, Td, Th } from "@/components/ui/Table";
import { listAdminActions, listAdminEvents } from "@/lib/api/admin";
import type { AdminAuditActionOut, AdminAuditPageOut } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";

/** The platform's own trail: sign-ins, account changes and every admin action. Each
 * organisation's own work is in its activity log, not here. */
export function AdminActivityPage() {
  const [action, setAction] = useState("");
  const load = useCallback(
    async (): Promise<[AdminAuditActionOut[], AdminAuditPageOut]> =>
      Promise.all([listAdminActions(), listAdminEvents(action)]),
    [action],
  );
  const [state, set] = useLoad(load);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);

  if (state.kind === "loading") return <Loading>Loading the activity...</Loading>;
  if (state.kind === "error") return <Alert tone="error">{state.message}</Alert>;
  const [actions, page] = state.data;

  async function loadMore() {
    if (!page.next_before) return;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const next = await listAdminEvents(action, page.next_before);
      set(([kinds, current]) => [
        kinds,
        { events: [...current.events, ...next.events], next_before: next.next_before },
      ]);
    } catch (err) {
      setMoreError(errorMessage(err));
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <Card>
      <div className="w-72">
        <SelectField
          label="Action"
          compact
          value={action}
          onChange={(event) => setAction(event.target.value)}
        >
          <option value="">Every action</option>
          {actions.map((kind) => (
            <option key={kind.action} value={kind.action}>
              {kind.label}
            </option>
          ))}
        </SelectField>
      </div>
      <div className="mt-4">
        {page.events.length === 0 ? (
          <EmptyState title="Nothing recorded" />
        ) : (
          <Table
            caption="Platform activity, newest first"
            head={
              <>
                <Th>When (UTC)</Th>
                <Th>What</Th>
                <Th>Who</Th>
                <Th>Account or organisation</Th>
              </>
            }
          >
            {page.events.map((event) => (
              <tr key={event.id}>
                <Td className="whitespace-nowrap tabular-nums text-neutral-600">
                  {formatDateTime(event.at)}
                </Td>
                <Td className="font-medium text-neutral-900">{event.action_label}</Td>
                <Td>{event.actor ?? <span className="text-neutral-500">No one signed in</span>}</Td>
                <Td className="text-neutral-600">{event.subject ?? ""}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      {moreError && (
        <div className="mt-3">
          <Alert tone="error">{moreError}</Alert>
        </div>
      )}
      {page.next_before && (
        <div className="mt-4 text-center">
          <Button variant="secondary" size="sm" busy={loadingMore} onClick={() => void loadMore()}>
            Show earlier entries
          </Button>
        </div>
      )}
    </Card>
  );
}
