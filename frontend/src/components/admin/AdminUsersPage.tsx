"use client";

import { useCallback, useState } from "react";

import { Pager, SearchForm } from "@/components/admin/Pager";
import { errorMessage, useLoad } from "@/components/admin/useLoad";
import { useMe } from "@/components/app/me-context";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ConfirmButton } from "@/components/ui/ConfirmButton";
import { EmptyState } from "@/components/ui/EmptyState";
import { Loading } from "@/components/ui/Loading";
import { Table, Td, Th } from "@/components/ui/Table";
import { disableUser, enableUser, getUser, listUsers } from "@/lib/api/admin";
import type { AdminUserDetailOut, AdminUserOut } from "@/lib/api/types";
import { formatDate, formatDateTime } from "@/lib/format";

const ROLE_NAMES: Record<string, string> = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
  committee: "Committee",
  investor: "Investor",
};

function Organisations({ detail }: { detail: AdminUserDetailOut }) {
  if (detail.memberships.length === 0) {
    return <p className="text-sm text-neutral-600">Not in any organisation.</p>;
  }
  return (
    <ul className="space-y-1 text-sm">
      {detail.memberships.map((m) => (
        <li key={m.organisation_id}>
          {m.organisation_name}{" "}
          <span className="text-neutral-500">({ROLE_NAMES[m.role] ?? m.role})</span>{" "}
          {m.organisation_status === "archived" && <Badge>Archived</Badge>}
        </li>
      ))}
    </ul>
  );
}

/** Accounts: search, see which organisations someone is in, disable or enable. */
export function AdminUsersPage() {
  const { me } = useMe();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const load = useCallback(() => listUsers(q, page), [q, page]);
  const [state, set] = useLoad(load);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, AdminUserDetailOut | "loading">>({});

  async function change(user: AdminUserOut, action: "disable" | "enable") {
    setBusy(user.id);
    setError(null);
    try {
      const updated = await (action === "disable" ? disableUser(user.id) : enableUser(user.id));
      set((data) => ({
        ...data,
        users: data.users.map((u) => (u.id === updated.id ? { ...u, active: updated.active } : u)),
      }));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  function close(id: string) {
    setOpen((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== id)));
  }

  async function toggle(user: AdminUserOut) {
    if (open[user.id]) {
      close(user.id);
      return;
    }
    setOpen((current) => ({ ...current, [user.id]: "loading" }));
    try {
      const detail = await getUser(user.id);
      setOpen((current) => ({ ...current, [user.id]: detail }));
    } catch (err) {
      close(user.id);
      setError(errorMessage(err));
    }
  }

  return (
    <Card>
      <SearchForm
        label="Name or email"
        initial={q}
        onSearch={(value) => {
          setQ(value);
          setPage(1);
        }}
      />
      {error && (
        <div className="mt-4">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
      <div className="mt-4">
        {state.kind === "loading" && <Loading variant="inline">Loading accounts...</Loading>}
        {state.kind === "error" && <Alert tone="error">{state.message}</Alert>}
        {state.kind === "ready" && state.data.users.length === 0 && (
          <EmptyState title={q ? "No account matches" : "No accounts yet"} />
        )}
        {state.kind === "ready" && state.data.users.length > 0 && (
          <>
            <p className="mb-2 text-sm text-neutral-600">
              {state.data.total === 1 ? "1 account" : `${state.data.total} accounts`}
            </p>
            <Table
              caption="Accounts, newest first"
              head={
                <>
                  <Th>Account</Th>
                  <Th>Status</Th>
                  <Th>Organisations</Th>
                  <Th>Created</Th>
                  <Th>Last sign-in (UTC)</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </>
              }
            >
              {state.data.users.map((user) => {
                const detail = open[user.id];
                return (
                  <tr key={user.id}>
                    <Td className="align-top">
                      <span className="block font-medium text-neutral-900">{user.name}</span>
                      <span className="block text-neutral-600">{user.email}</span>
                      {detail && (
                        <div className="mt-2">
                          {detail === "loading" ? (
                            <span className="text-sm text-neutral-500">Loading...</span>
                          ) : (
                            <Organisations detail={detail} />
                          )}
                        </div>
                      )}
                    </Td>
                    <Td className="align-top">
                      <span className="flex flex-wrap gap-1">
                        <Badge tone={user.active ? "green" : "red"}>
                          {user.active ? "Active" : "Disabled"}
                        </Badge>
                        {!user.email_verified && <Badge tone="amber">Unconfirmed</Badge>}
                        {user.platform_admin && <Badge tone="blue">Platform admin</Badge>}
                      </span>
                    </Td>
                    <Td className="align-top">
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-expanded={Boolean(detail)}
                        aria-label={`${detail ? "Hide" : "Show"} the organisations of ${user.name}`}
                        onClick={() => void toggle(user)}
                      >
                        {user.organisations} {detail ? "(hide)" : "(show)"}
                      </Button>
                    </Td>
                    <Td className="align-top whitespace-nowrap tabular-nums">{formatDate(user.created_at)}</Td>
                    <Td className="align-top whitespace-nowrap tabular-nums">
                      {user.last_sign_in_at ? formatDateTime(user.last_sign_in_at) : "Never"}
                    </Td>
                    <Td className="align-top text-right">
                      {user.id === me.id ? (
                        <span className="text-sm text-neutral-500">You</span>
                      ) : user.active ? (
                        <ConfirmButton
                          size="sm"
                          label="Disable"
                          confirmLabel="Disable and sign out"
                          busy={busy === user.id}
                          disabled={busy !== null && busy !== user.id}
                          onConfirm={() => void change(user, "disable")}
                        />
                      ) : (
                        <Button
                          variant="secondary"
                          size="sm"
                          busy={busy === user.id}
                          disabled={busy !== null && busy !== user.id}
                          onClick={() => void change(user, "enable")}
                        >
                          Enable
                        </Button>
                      )}
                    </Td>
                  </tr>
                );
              })}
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
