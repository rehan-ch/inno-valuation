"use client";

import { useCallback, useState } from "react";

import { Pager, SearchForm } from "@/components/admin/Pager";
import { errorMessage, useLoad } from "@/components/admin/useLoad";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ConfirmButton } from "@/components/ui/ConfirmButton";
import { EmptyState } from "@/components/ui/EmptyState";
import { SelectField } from "@/components/ui/fields";
import { Loading } from "@/components/ui/Loading";
import { Table, Td, Th } from "@/components/ui/Table";
import { archiveOrganisation, listOrganisations, restoreOrganisation } from "@/lib/api/admin";
import type { OrganisationStatusFilter } from "@/lib/api/admin";
import type { AdminOrganisationOut } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

/** Organisations with counts only (never their results), and archive or restore. */
export function AdminOrganisationsPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<OrganisationStatusFilter>("");
  const [page, setPage] = useState(1);
  const load = useCallback(() => listOrganisations(q, status, page), [q, status, page]);
  const [state, set] = useLoad(load);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function change(org: AdminOrganisationOut, action: "archive" | "restore") {
    setBusy(org.id);
    setError(null);
    try {
      const updated = await (action === "archive"
        ? archiveOrganisation(org.id)
        : restoreOrganisation(org.id));
      set((data) => ({
        ...data,
        organisations: data.organisations.map((o) => (o.id === updated.id ? updated : o)),
      }));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-end gap-4">
        <SearchForm
          label="Organisation name"
          initial={q}
          onSearch={(value) => {
            setQ(value);
            setPage(1);
          }}
        />
        <div className="w-44">
          <SelectField
            label="Status"
            compact
            value={status}
            onChange={(event) => {
              setStatus(event.target.value as OrganisationStatusFilter);
              setPage(1);
            }}
          >
            <option value="">Any</option>
            <option value="active">Active</option>
            <option value="archived">Archived</option>
          </SelectField>
        </div>
      </div>
      <p className="mt-3 text-sm text-neutral-600">
        Archiving makes an organisation view-only for everyone in it and stops its AI requests and
        reports. Nothing is deleted, and its owners see who archived it in their activity log.
      </p>
      {error && (
        <div className="mt-4">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
      <div className="mt-4">
        {state.kind === "loading" && <Loading variant="inline">Loading organisations...</Loading>}
        {state.kind === "error" && <Alert tone="error">{state.message}</Alert>}
        {state.kind === "ready" && state.data.organisations.length === 0 && (
          <EmptyState title="No organisation matches" />
        )}
        {state.kind === "ready" && state.data.organisations.length > 0 && (
          <>
            <p className="mb-2 text-sm text-neutral-600">
              {state.data.total === 1 ? "1 organisation" : `${state.data.total} organisations`}
            </p>
            <Table
              caption="Organisations, newest first"
              head={
                <>
                  <Th>Organisation</Th>
                  <Th>Status</Th>
                  <Th>Members</Th>
                  <Th>Readiness results</Th>
                  <Th>Ideas</Th>
                  <Th>Created</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </>
              }
            >
              {state.data.organisations.map((org) => (
                <tr key={org.id}>
                  <Td className="font-medium text-neutral-900">{org.name}</Td>
                  <Td>
                    <Badge tone={org.status === "active" ? "green" : "neutral"}>
                      {org.status === "active" ? "Active" : "Archived"}
                    </Badge>
                  </Td>
                  <Td className="tabular-nums">{org.members}</Td>
                  <Td className="tabular-nums">{org.readiness_results}</Td>
                  <Td className="tabular-nums">{org.ideas}</Td>
                  <Td className="whitespace-nowrap tabular-nums">{formatDate(org.created_at)}</Td>
                  <Td className="text-right">
                    {org.status === "active" ? (
                      <ConfirmButton
                        size="sm"
                        label="Archive"
                        confirmLabel="Archive it"
                        busy={busy === org.id}
                        disabled={busy !== null && busy !== org.id}
                        onConfirm={() => void change(org, "archive")}
                      />
                    ) : (
                      <Button
                        variant="secondary"
                        size="sm"
                        busy={busy === org.id}
                        disabled={busy !== null && busy !== org.id}
                        onClick={() => void change(org, "restore")}
                      >
                        Restore
                      </Button>
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
            <Pager
              page={state.data.page}
              pageSize={state.data.page_size}
              total={state.data.total}
              onPage={setPage}
            />
          </>
        )}
      </div>
    </Card>
  );
}
