import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "./App";

describe("App", () => {
  it("shows the bootstrap state", () => {
    render(<App />);

    expect(screen.getByRole("heading", { name: "AD-NMS" })).toBeInTheDocument();
    expect(screen.getByText(/fixture mode are ready/i)).toBeInTheDocument();
  });
});

