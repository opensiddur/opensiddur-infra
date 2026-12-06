// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { BuildProblems } from "./BuildProblems";
afterEach(cleanup);
it("lists each settings problem with its fix", () => {
  render(<BuildProblems build={{ results: { build: { state: "failed", message: "m", problems: [
    { message: "The book includes urn:x-opensiddur:test:front.", fix: "Add “Synthetic Book” (en) to Text priorities on the Sources tab." },
    { message: "No project carries urn:x-opensiddur:test:gone.", fix: null },
  ] } } }} />);
  const list = screen.getByRole("region", { name: "Settings problems" });
  expect(list.querySelectorAll("li").length).toBe(2);
  expect(screen.getByText("Fix: Add “Synthetic Book” (en) to Text priorities on the Sources tab.")).toBeTruthy();
  expect(screen.getAllByText(/^Fix:/).length).toBe(1);
  expect(screen.getByText(/worker\.log/)).toBeTruthy();
});
it("renders nothing for a build without settings problems", () => {
  const { container } = render(<BuildProblems build={{ results: { pdf: { state: "failed", message: "x" } } }} />);
  expect(container.innerHTML).toBe("");
});
