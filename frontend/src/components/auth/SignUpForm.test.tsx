import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { stubApi } from "@/test/api";

import { SignUpForm } from "./SignUpForm";

describe("SignUpForm", () => {
  it("signs up with accepted terms and shows the check-inbox message", async () => {
    const calls = stubApi({
      "POST /api/v1/auth/sign-up": { message: "Check your inbox." },
    });
    const user = userEvent.setup();

    render(<SignUpForm />);
    await user.type(screen.getByLabelText("Full name"), "New Person");
    await user.type(screen.getByLabelText("Email address"), "new.acme@innovaluation.enterprises");
    await user.type(screen.getByLabelText("Create password"), "a-long-password");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Create your account" }));

    expect(calls[0]?.body).toEqual({
      name: "New Person",
      email: "new.acme@innovaluation.enterprises",
      password: "a-long-password",
      accepted_terms: true,
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Check your inbox.");
  });

  it("explains a short password and an incomplete email instead of sending them", async () => {
    const calls = stubApi({});
    const user = userEvent.setup();

    render(<SignUpForm />);
    await user.type(screen.getByRole("textbox", { name: "Full name" }), "New Person");
    await user.type(screen.getByLabelText("Email address"), "new@example");
    await user.type(screen.getByLabelText("Create password"), "short");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Create your account" }));

    expect(
      screen.getByText("Enter a full email address, like name@company.com."),
    ).toBeInTheDocument();
    expect(screen.getByText("Use at least 8 characters.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("does not submit until the terms are accepted", async () => {
    const calls = stubApi({});

    render(<SignUpForm />);
    expect(
      screen.getByRole("button", {
        name: "Create your account",
      })
    ).toBeDisabled();
    expect(calls).toHaveLength(0);
  });
});
