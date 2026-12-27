// The R&D flow lives as a tab on the R&D page (docs/46), with a link of its own.
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, within, fireEvent } from "@testing-library/react";
import App from "./App.jsx";
import { setPublicDemo } from "./session.js";

const demo = vi.hoisted(() => ({ on: false }));
vi.mock("./flow.jsx", () => ({ Flow: () => <div>the flow board</div> }));
// every call but `me` stays pending: these tests are about where the page is
vi.mock("./api.js", async (original) => {
  const real = await original();
  return { ...real, api: new Proxy({}, { get: (_, k) => k === "me"
    ? () => Promise.resolve({ name: "Ada", public_demo: demo.on }) : () => new Promise(() => {}) }) };
});

const at = (hash) => { window.location.hash = hash; return render(<App />); };
const tabs = (c) => [...c.querySelectorAll(".tabs .tab")].map((b) => b.textContent);
const activeTab = (c) => c.querySelector(".tabs .tab.active")?.textContent;

beforeEach(() => localStorage.setItem("asst-open", "false"));
afterEach(() => { window.location.hash = ""; demo.on = false; setPublicDemo(false); });

describe("R&D flow as a tab", () => {
  it("sits beside the to-do list, which still opens first", () => {
    const { container } = at("#/rnd");
    expect(tabs(container)).toEqual(["To do", "Flow", "Documents", "Data"]);
    expect(activeTab(container)).toBe("To do");
    fireEvent.click(screen.getByRole("button", { name: "Flow" }));
    expect(screen.getByText("the flow board")).toBeInTheDocument();
  });

  it("has no menu entry of its own", () => {
    const { container } = at("#/rnd");
    const nav = within(container.querySelector("nav"));
    expect(nav.getByRole("button", { name: "R&D" })).toBeInTheDocument();
    expect(nav.queryByRole("button", { name: "R&D flow" })).toBeNull();
  });

  it.each(["#/rnd/flow", "#/flow"])("opens straight from %s, with R&D lit in the menu", (hash) => {
    const { container } = at(hash);
    expect(screen.getByText("the flow board")).toBeInTheDocument();
    expect(activeTab(container)).toBe("Flow");
    expect(container.querySelector(".nav-item.active").textContent).toBe("R&D");
  });

  it("is not offered in the public demo, whose data has no wait reasons", async () => {
    demo.on = true;
    const { container } = at("#/flow");
    await screen.findByText("Public demo");
    expect(tabs(container)).toEqual(["To do", "Documents"]);
    expect(activeTab(container)).toBe("To do");
    expect(screen.queryByText("the flow board")).toBeNull();
  });
});
