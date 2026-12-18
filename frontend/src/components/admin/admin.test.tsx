import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AdminLayout from "@/app/(app)/admin/layout";
import type {
  AdminOrganisationOut,
  AdminOverviewOut,
  AdminReportChecksOut,
  AdminUserOut,
} from "@/lib/api/types";
import { errorResponse, fakeMe, stubApi } from "@/test/api";
import { renderWithMe } from "@/test/me";
import { setLocation } from "@/test/navigation";

import { AdminActivityPage } from "./AdminActivityPage";
import { AdminAiUsagePage } from "./AdminAiUsagePage";
import { AdminOrganisationsPage } from "./AdminOrganisationsPage";
import { AdminOverviewPage } from "./AdminOverviewPage";
import { AdminUsersPage } from "./AdminUsersPage";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationMock());

const ADMIN = fakeMe({ is_platform_admin: true });

function user(overrides: Partial<AdminUserOut> = {}): AdminUserOut {
  return {
    id: "33333333-3333-3333-3333-333333333333",
    name: "Pat Person",
    email: "pat.acme@innovaluation.enterprises",
    email_verified: true,
    active: true,
    platform_admin: false,
    created_at: "2026-12-01T10:00:00Z",
    last_sign_in_at: null,
    organisations: 1,
    ...overrides,
  };
}

function organisation(overrides: Partial<AdminOrganisationOut> = {}): AdminOrganisationOut {
  return {
    id: "44444444-4444-4444-4444-444444444444",
    name: "Northwind",
    status: "active",
    created_at: "2026-12-01T10:00:00Z",
    members: 3,
    readiness_results: 2,
    ideas: 4,
    ...overrides,
  };
}

const OVERVIEW: AdminOverviewOut = {
  environment: "production",
  version: "0.1.0",
  checks: [
    { name: "Database", ok: true, detail: "Reachable." },
    { name: "Background worker", ok: false, detail: "No worker answered." },
  ],
  totals: {
    users: 10,
    active_users: 9,
    unverified_users: 1,
    platform_admins: 1,
    organisations: 3,
    archived_organisations: 0,
    readiness_results: 2,
    ideas: 5,
    confirmed_iq_assessments: 4,
    reports_ready: 6,
    ai_runs_last_day: 7,
    ai_cost_usd_last_30_days: "1.2346",
  },
  method: {
    question_sets: [{ version: 1, dimensions: 12, questions: 60, current: true }],
    touchpoints: [
      { key: "propose_iq_scores", model: "claude-opus-5-5", prompt_version: "2", enabled: true },
    ],
    report_template_version: 1,
  },
};

const REPORTS: AdminReportChecksOut = {
  days: 7,
  queued: 0,
  rendering: 0,
  ready: 5,
  failed: 1,
  failures: [
    {
      id: "r1",
      organisation_id: "44444444-4444-4444-4444-444444444444",
      organisation_name: "Northwind",
      created_at: "2026-12-08T09:00:00Z",
      error: "The report was not drawn in time.",
    },
  ],
};

describe("admin panel", () => {
  beforeEach(() => setLocation("/admin"));

  it("is closed to anyone who is not platform staff", () => {
    renderWithMe(
      <AdminLayout>
        <p>Admin content</p>
      </AdminLayout>,
      fakeMe(),
    );
    expect(screen.getByText("Page not found")).toBeInTheDocument();
    expect(screen.queryByText("Admin content")).not.toBeInTheDocument();
  });

  it("shows its sections to platform staff", () => {
    renderWithMe(
      <AdminLayout>
        <p>Admin content</p>
      </AdminLayout>,
      ADMIN,
    );
    expect(screen.getByText("Admin content")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Admin sections" });
    expect(within(nav).getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Accounts" })).toHaveAttribute("href", "/admin/users");
  });

  it("shows the services, the method version and failed reports, and sends a test email", async () => {
    const calls = stubApi({
      "GET /api/v1/admin/overview": OVERVIEW,
      "GET /api/v1/admin/reports": REPORTS,
      "POST /api/v1/admin/test-email": { message: "A test email is on its way to staff.acme@innovaluation.enterprises." },
    });
    const clicker = userEvent.setup();
    renderWithMe(<AdminOverviewPage />, ADMIN);

    expect(await screen.findByText("No worker answered.")).toBeInTheDocument();
    expect(screen.getByText("Needs attention")).toBeInTheDocument();
    expect(screen.getByText("The report was not drawn in time.")).toBeInTheDocument();
    expect(screen.getByText("USD 1.2346 in the last 30 days")).toBeInTheDocument();
    expect(screen.getByText("v2")).toBeInTheDocument();

    await clicker.click(screen.getByRole("button", { name: "Send me a test email" }));
    expect(await screen.findByText("A test email is on its way to staff.acme@innovaluation.enterprises.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("searches accounts, shows their organisations and disables one after asking", async () => {
    const pat = user();
    const calls = stubApi({
      "GET /api/v1/admin/users": { users: [pat, user({ id: ADMIN.id, name: "Me", email: ADMIN.email })], total: 2, page: 1, page_size: 25 },
      "GET /api/v1/admin/users/33333333-3333-3333-3333-333333333333": {
        ...pat,
        memberships: [
          { organisation_id: "o1", organisation_name: "Northwind", organisation_status: "active", role: "owner" },
        ],
      },
      "POST /api/v1/admin/users/33333333-3333-3333-3333-333333333333/disable": {
        ...pat,
        active: false,
        memberships: [],
      },
    });
    const clicker = userEvent.setup();
    renderWithMe(<AdminUsersPage />, ADMIN);

    expect(await screen.findByText("pat.acme@innovaluation.enterprises")).toBeInTheDocument();
    expect(screen.getByText("You")).toBeInTheDocument();

    await clicker.type(screen.getByRole("searchbox", { name: "Name or email" }), "pat");
    await clicker.click(screen.getByRole("button", { name: "Search" }));
    const searched = calls.filter((c) => c.path === "/api/v1/admin/users").at(-1);
    expect(searched).toBeDefined();
    expect(new URL(String(vi.mocked(fetch).mock.calls.at(-1)?.[0])).searchParams.get("q")).toBe("pat");

    await clicker.click(await screen.findByRole("button", { name: "Show the organisations of Pat Person" }));
    expect(await screen.findByText("Northwind")).toBeInTheDocument();

    await clicker.click(screen.getByRole("button", { name: "Disable" }));
    expect(calls.some((c) => c.path.endsWith("/disable"))).toBe(false);
    await clicker.click(screen.getByRole("button", { name: "Disable and sign out" }));
    expect(await screen.findByText("Disabled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enable" })).toBeInTheDocument();
  });

  it("archives an organisation after asking, and shows a refusal", async () => {
    stubApi({
      "GET /api/v1/admin/organisations": { organisations: [organisation()], total: 1, page: 1, page_size: 25 },
      "POST /api/v1/admin/organisations/44444444-4444-4444-4444-444444444444/archive": organisation({ status: "archived" }),
    });
    const clicker = userEvent.setup();
    renderWithMe(<AdminOrganisationsPage />, ADMIN);

    expect(await screen.findByText("Northwind")).toBeInTheDocument();
    await clicker.click(screen.getByRole("button", { name: "Archive" }));
    await clicker.click(screen.getByRole("button", { name: "Archive it" }));
    expect(await screen.findByRole("button", { name: "Restore" })).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Archived")).toBeInTheDocument();

    stubApi({
      "GET /api/v1/admin/organisations": { organisations: [organisation({ status: "archived" })], total: 1, page: 1, page_size: 25 },
      "POST /api/v1/admin/organisations/44444444-4444-4444-4444-444444444444/restore": errorResponse(
        "not_found",
        "Organisation not found.",
        404,
      ),
    });
    await clicker.click(screen.getByRole("button", { name: "Restore" }));
    expect(await screen.findByText("Organisation not found.")).toBeInTheDocument();
  });

  it("shows AI cost by kind, organisation and day", async () => {
    const line = (key: string, label: string, cost: string) => ({
      key,
      label,
      runs: 2,
      failed: 0,
      input_tokens: 1200,
      output_tokens: 300,
      cost_usd: cost,
    });
    stubApi({
      "GET /api/v1/admin/ai-usage": {
        days: 30,
        total: line("total", "All requests", "3.5000"),
        by_day: [line("2026-12-09", "2026-12-09", "3.5000")],
        by_touchpoint: [line("propose_iq_scores", "propose iq scores", "3.0000")],
        top_organisations: [line("o1", "Big spender", "3.0000")],
        spent_last_24_hours_usd: "3.5000",
        daily_spend_limit_usd: "100.00",
      },
    });
    renderWithMe(<AdminAiUsagePage />, ADMIN);
    expect(await screen.findByText("USD 3.5000 in the last 30 days")).toBeInTheDocument();
    expect(screen.getByText("Big spender")).toBeInTheDocument();
    expect(screen.getByText("propose iq scores")).toBeInTheDocument();
    expect(
      screen.getByText(/Last 24 hours: USD 3\.5000 of the daily limit of USD 100\.00/),
    ).toBeInTheDocument();
  });

  it("lists the platform's own activity and filters it", async () => {
    stubApi({
      "GET /api/v1/admin/audit/actions": [{ action: "user.disabled", label: "Account disabled" }],
      "GET /api/v1/admin/audit": {
        events: [
          {
            id: "e1",
            at: "2026-12-09T10:00:00Z",
            action: "user.disabled",
            action_label: "Account disabled",
            actor: "Staff (staff.acme@innovaluation.enterprises)",
            subject: "Pat Person (pat.acme@innovaluation.enterprises)",
          },
        ],
        next_before: null,
      },
    });
    const clicker = userEvent.setup();
    renderWithMe(<AdminActivityPage />, ADMIN);
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Account disabled")).toBeInTheDocument();
    expect(within(table).getByText("Pat Person (pat.acme@innovaluation.enterprises)")).toBeInTheDocument();
    await clicker.selectOptions(screen.getByRole("combobox", { name: "Action" }), "user.disabled");
    expect(new URL(String(vi.mocked(fetch).mock.calls.at(-1)?.[0])).searchParams.get("action")).toBe(
      "user.disabled",
    );
  });
});
