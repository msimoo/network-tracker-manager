import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

const LAB_OU = "00000000-0000-0000-0000-000000000100";
const PILOT_USERS_OU = "00000000-0000-0000-0000-000000000101";
const PILOT_COMPUTERS_OU = "00000000-0000-0000-0000-000000000102";
const ALICE = "00000000-0000-0000-0000-000000000201";

const USER = {
  subject: "fixture-user",
  display_name: "Fixture User",
  role: "helpdesk",
  scopes: ["ou:pilot"],
};

const LAB = {
  id: LAB_OU,
  parent_id: null,
  object_type: "ou",
  name: "AD-NMS Lab",
  distinguished_name: "OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: null,
};

const PILOT_USERS = {
  id: PILOT_USERS_OU,
  parent_id: LAB_OU,
  object_type: "ou",
  name: "Pilot Users",
  distinguished_name: "OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: null,
};

const PILOT_COMPUTERS = {
  id: PILOT_COMPUTERS_OU,
  parent_id: LAB_OU,
  object_type: "ou",
  name: "Pilot Computers",
  distinguished_name: "OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: null,
};

function alice(locked: boolean) {
  return {
    id: ALICE,
    parent_id: PILOT_USERS_OU,
    object_type: "user",
    name: "Alice Helpdesk Test",
    distinguished_name: "CN=Alice Helpdesk Test,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
    account_locked: locked,
  };
}

const BOB = {
  id: "00000000-0000-0000-0000-000000000202",
  parent_id: PILOT_USERS_OU,
  object_type: "user",
  name: "Bob Warehouse",
  distinguished_name: "CN=Bob Warehouse,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
  account_locked: false,
};

function jsonResponse(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response;
}

type Handler = (url: string, init?: RequestInit) => Response;

function stubFetch(handler: Handler) {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    handler(String(input), init),
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

function directory(locked: boolean): Handler {
  return (url) => {
    if (url.includes("parent_id=" + LAB_OU)) {
      return jsonResponse({ items: [PILOT_USERS, PILOT_COMPUTERS], next_cursor: null });
    }
    if (url.includes("parent_id=" + PILOT_USERS_OU)) {
      return jsonResponse({ items: [alice(locked), BOB], next_cursor: null });
    }
    if (url.startsWith("/api/v1/ad/objects")) {
      return jsonResponse({ items: [LAB], next_cursor: null });
    }
    return jsonResponse({ detail: "Not found" }, 404);
  };
}

async function expandPilotUsers() {
  fireEvent.click(await screen.findByRole("button", { name: /AD-NMS Lab/ }));
  fireEvent.click(await screen.findByRole("button", { name: /Pilot Users/ }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("offers sign-in when no session exists", async () => {
    stubFetch(() => jsonResponse({ detail: "Authentication required" }, 401));

    render(<App />);

    expect(await screen.findByRole("button", { name: "Local fixture sign-in" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Organization sign-in" })).toHaveAttribute(
      "href",
      "/api/v1/auth/login",
    );
  });

  it("loads the assigned role after local sign-in", async () => {
    let signedIn = false;
    stubFetch((url) => {
      if (url.includes("/auth/dev-session")) {
        signedIn = true;
        return jsonResponse({ csrf_token: "token" });
      }
      if (url.includes("/auth/me")) {
        return signedIn ? jsonResponse(USER) : jsonResponse({ detail: "Authentication required" }, 401);
      }
      return directory(true)(url);
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Local fixture sign-in" }));

    expect(await screen.findByText("helpdesk")).toBeInTheDocument();
    expect(screen.getByText("ou:pilot")).toBeInTheDocument();
  });

  it("browses the directory tree and reports lock state", async () => {
    stubFetch((url) => (url.includes("/auth/me") ? jsonResponse(USER) : directory(true)(url)));

    render(<App />);
    await expandPilotUsers();

    expect(await screen.findByText("Alice Helpdesk Test")).toBeInTheDocument();
    expect(screen.getByText("Locked")).toBeInTheDocument();
    expect(screen.getByText("Bob Warehouse")).toBeInTheDocument();
  });

  it("unlocks a locked account and refreshes its state", async () => {
    let locked = true;
    const fetchMock = stubFetch((url, init) => {
      if (url.includes("/auth/me")) {
        return jsonResponse(USER);
      }
      if (url.includes("/unlock") && init?.method === "POST") {
        locked = false;
        return jsonResponse({
          operation_id: "0f3d2f7a-1111-2222-3333-444455556666",
          target_id: ALICE,
          action: "unlock",
          outcome: "succeeded",
          detail_code: null,
          deduplicated: false,
        });
      }
      return directory(locked)(url);
    });

    render(<App />);
    await expandPilotUsers();
    fireEvent.click(await screen.findByRole("button", { name: "Unlock Alice Helpdesk Test" }));

    expect(await screen.findByText("Alice Helpdesk Test unlocked")).toBeInTheDocument();
    const aliceRow = (await screen.findByText("Alice Helpdesk Test")).closest("div.node");
    expect(within(aliceRow as HTMLElement).getByText("Active")).toBeInTheDocument();
    const unlockCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/unlock"));
    expect(unlockCall).toBeDefined();
    const body = JSON.parse(String(unlockCall?.[1]?.body));
    expect(body.request_key).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  });

  it("submits a password reset without keeping the password in the form", async () => {
    const fetchMock = stubFetch((url, init) => {
      if (url.includes("/auth/me")) {
        return jsonResponse(USER);
      }
      if (url.includes("/reset-password") && init?.method === "POST") {
        return jsonResponse({
          operation_id: "9a8b7c6d-1111-2222-3333-444455556666",
          target_id: ALICE,
          action: "reset_password",
          outcome: "succeeded",
          detail_code: null,
          deduplicated: false,
        });
      }
      return directory(true)(url);
    });

    render(<App />);
    await expandPilotUsers();
    fireEvent.click(await screen.findByRole("button", { name: "Reset password for Alice Helpdesk Test" }));

    const form = await screen.findByRole("form", { name: /Reset password for Alice Helpdesk Test/ });
    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "CorrectHorse12!" },
    });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "DifferentHorse12!" },
    });
    fireEvent.submit(form);
    expect(await screen.findByText("Passwords do not match")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "CorrectHorse12!" },
    });
    fireEvent.submit(form);

    expect(await screen.findByText(/Password reset for Alice Helpdesk Test/)).toBeInTheDocument();
    const resetCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/reset-password"));
    const body = JSON.parse(String(resetCall?.[1]?.body));
    expect(body.new_password).toBe("CorrectHorse12!");
    expect(body.request_key).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    await waitFor(() =>
      expect(
        screen.queryByRole("form", { name: /Reset password for Alice Helpdesk Test/ }),
      ).not.toBeInTheDocument(),
    );
  });

  it("surfaces a policy rejection from the API", async () => {
    stubFetch((url, init) => {
      if (url.includes("/auth/me")) {
        return jsonResponse(USER);
      }
      if (url.includes("/reset-password") && init?.method === "POST") {
        return jsonResponse({ detail: "Password does not meet the domain password policy" }, 422);
      }
      return directory(true)(url);
    });

    render(<App />);
    await expandPilotUsers();
    fireEvent.click(await screen.findByRole("button", { name: "Reset password for Alice Helpdesk Test" }));

    const form = await screen.findByRole("form", { name: /Reset password for Alice Helpdesk Test/ });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "alllowercase123" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "alllowercase123" } });
    fireEvent.submit(form);

    expect(
      await screen.findByText("Password does not meet the domain password policy"),
    ).toBeInTheDocument();
  });
});
