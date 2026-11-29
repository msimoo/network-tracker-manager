import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("offers sign-in when no session exists", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));

    render(<App />);

    expect(await screen.findByRole("button", { name: "Local fixture sign-in" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Organization sign-in" })).toHaveAttribute(
      "href",
      "/api/v1/auth/login",
    );
  });

  it("loads the assigned role after local sign-in", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 401 })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ csrf_token: "token" }) })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          display_name: "Fixture User",
          role: "platform_admin",
          scopes: ["fixture:local"],
        }),
      });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Local fixture sign-in" }));

    expect(await screen.findByText("platform_admin")).toBeInTheDocument();
    expect(screen.getByText("fixture:local")).toBeInTheDocument();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
  });
});
