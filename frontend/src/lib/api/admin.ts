// /api/v1/admin: the admin panel, for platform staff only (everyone else gets 404).
// Accounts, organisations and how the platform runs; never a client's results.
import { getJson, postJson } from "./client";
import type {
  AdminAiUsageOut,
  AdminAuditActionOut,
  AdminAuditPageOut,
  AdminOrganisationOut,
  AdminOrganisationPageOut,
  AdminOverviewOut,
  AdminReportChecksOut,
  AdminUserDetailOut,
  AdminUserPageOut,
  MessageOut,
} from "./types";

const BASE = "/admin";

function query(values: Record<string, string | number | null | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

export function getOverview(): Promise<AdminOverviewOut> {
  return getJson(`${BASE}/overview`);
}

export function getReportChecks(): Promise<AdminReportChecksOut> {
  return getJson(`${BASE}/reports`);
}

export function sendTestEmail(): Promise<MessageOut> {
  return postJson(`${BASE}/test-email`);
}

export function listUsers(q: string, page: number): Promise<AdminUserPageOut> {
  return getJson(`${BASE}/users${query({ q, page })}`);
}

export function getUser(id: string): Promise<AdminUserDetailOut> {
  return getJson(`${BASE}/users/${id}`);
}

export function disableUser(id: string): Promise<AdminUserDetailOut> {
  return postJson(`${BASE}/users/${id}/disable`);
}

export function enableUser(id: string): Promise<AdminUserDetailOut> {
  return postJson(`${BASE}/users/${id}/enable`);
}

export type OrganisationStatusFilter = "" | "active" | "archived";

export function listOrganisations(
  q: string,
  status: OrganisationStatusFilter,
  page: number,
): Promise<AdminOrganisationPageOut> {
  return getJson(`${BASE}/organisations${query({ q, status, page })}`);
}

export function archiveOrganisation(id: string): Promise<AdminOrganisationOut> {
  return postJson(`${BASE}/organisations/${id}/archive`);
}

export function restoreOrganisation(id: string): Promise<AdminOrganisationOut> {
  return postJson(`${BASE}/organisations/${id}/restore`);
}

export function getAiUsage(days: number): Promise<AdminAiUsageOut> {
  return getJson(`${BASE}/ai-usage${query({ days })}`);
}

export function listAdminEvents(action: string, before?: string | null): Promise<AdminAuditPageOut> {
  return getJson(`${BASE}/audit${query({ action, before })}`);
}

export function listAdminActions(): Promise<AdminAuditActionOut[]> {
  return getJson(`${BASE}/audit/actions`);
}
