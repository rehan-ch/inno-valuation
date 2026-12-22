import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { errorResponse, fakeMe, stubApi } from "@/test/api";
import { routerPush, setLocation } from "@/test/navigation";

import { SignInForm } from "./SignInForm";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationMock());

async function fillAndSubmit() {
  const user = userEvent.setup();
  await user.type(screen.getByRole("textbox", { name: "Email address" }), "owner.acme@innovaluation.enterprises");
  await user.type(screen.getByLabelText("Password", { exact: true }), "a-long-password");
  await user.click(screen.getByRole("button", { name: "Sign in to workspace" }));
}

describe("SignInForm", () => {
  beforeEach(() => {
    setLocation("/sign-in");
    routerPush.mockClear();
  });

  it("signs in and goes to the team page", async () => {
    const calls = stubApi({ "POST /api/v1/auth/sign-in": fakeMe() });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(calls[0]?.body).toEqual({ email: "owner.acme@innovaluation.enterprises", password: "a-long-password" });
    expect(routerPush).toHaveBeenCalledWith("/dashboard");
  });

  it("follows a safe ?next= path and keeps the fragment", async () => {
    setLocation("/sign-in?next=%2Finvitations%2Faccept#token=tok1");
    stubApi({ "POST /api/v1/auth/sign-in": fakeMe() });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(routerPush).toHaveBeenCalledWith("/invitations/accept#token=tok1");
  });

  it("follows a ?next= with a query, as the resolved path", async () => {
    setLocation("/sign-in?next=%2Fteam%3Fx%3D1");
    stubApi({ "POST /api/v1/auth/sign-in": fakeMe() });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(routerPush).toHaveBeenCalledWith("/team?x=1");
  });

  it.each([
    // URL parsers drop tabs and newlines, so /\t/evil.com is really //evil.com.
    ["a tab", "%2F%09%2Fevil.com"],
    ["a newline", "%2F%0A%2Fevil.com"],
    ["a carriage return", "%2F%0D%2Fevil.com"],
    ["a scheme-relative URL", "%2F%2Fevil.com"],
    // URL parsers normalise backslashes, so /\evil.com is really //evil.com.
    ["a backslash path", "%2F%5Cevil.com"],
    ["an absolute URL", "https%3A%2F%2Fevil.com"],
  ])("ignores a ?next= that would leave the site, like %s", async (_name, next) => {
    setLocation(`/sign-in?next=${next}`);
    stubApi({ "POST /api/v1/auth/sign-in": fakeMe() });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(routerPush).toHaveBeenCalledWith("/dashboard");
  });

  it("sends a new user without organisations to create one", async () => {
    stubApi({
      "POST /api/v1/auth/sign-in": fakeMe({ active_organisation_id: null, memberships: [] }),
    });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(routerPush).toHaveBeenCalledWith("/organisations/new");
  });

  it.each([
    ["no ?next=", "/sign-in", "/admin"],
    ["an organisation's page", "/sign-in?next=%2Fdashboard", "/admin"],
    ["an invitation", "/sign-in?next=%2Finvitations%2Faccept#token=tok1", "/admin"],
    ["an admin page", "/sign-in?next=%2Fadmin%2Fusers%3Fpage%3D2", "/admin/users?page=2"],
  ])("sends a platform admin to the admin panel, with %s", async (_name, from, to) => {
    setLocation(from);
    stubApi({
      "POST /api/v1/auth/sign-in": fakeMe({
        is_platform_admin: true,
        active_organisation_id: null,
        memberships: [],
      }),
    });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(routerPush).toHaveBeenCalledExactlyOnceWith(to);
  });

  it("shows the backend message for wrong credentials", async () => {
    stubApi({
      "POST /api/v1/auth/sign-in": errorResponse(
        "invalid_credentials",
        "The email or password is not correct.",
        401,
      ),
    });

    render(<SignInForm />);
    await fillAndSubmit();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The email or password is not correct.",
    );
    expect(routerPush).not.toHaveBeenCalled();
  });

  it("offers to resend the confirmation email when the address is not verified", async () => {
    const calls = stubApi({
      "POST /api/v1/auth/sign-in": errorResponse(
        "email_not_verified",
        "Please confirm your email first. Check your inbox.",
        403,
      ),
      "POST /api/v1/auth/verify-email/resend": { message: "Check your inbox." },
    });

    render(<SignInForm />);
    await fillAndSubmit();
    await userEvent.click(
      await screen.findByRole("button", { name: "Send the confirmation email again" }),
    );

    expect(calls.at(-1)).toMatchObject({
      path: "/api/v1/auth/verify-email/resend",
      body: { email: "owner.acme@innovaluation.enterprises" },
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Check your inbox");
  });
});
