import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { Flow, howLong, took } from "./flow.jsx";
import { api } from "./api.js";

vi.mock("./api.js", () => ({ api: { flow: vi.fn(), todo: vi.fn() } }));
afterEach(() => vi.clearAllMocks());

const ticket = (o) => ({ todo_id: "t1", title: "Approve the drill", asks: "core-a", since: "x", hours: 120,
  question: "May we run it on Saturday?", ...o });
const BOARD = {
  area: "rnd", log_complete_from: null,
  operator: { reason: "operator", count: 12, oldest_hours: 120,
    tickets: [ticket(), ticket({ todo_id: "t2", title: "Pick a logo", question: "no question written", hours: null })] },
  lead: { days: 7, n: 105, median_hours: 2.2, p25_hours: 0.3, p75_hours: 20.8, untimed: 12 },
  weeks: [
    { to: "2026-12-18", taken: 40, completed: 27, median_hours: 26.4, inventory: 480 },
    { to: "2026-12-25", taken: 226, completed: 105, median_hours: 2.2, inventory: 601 },
  ],
  inventory: [
    { stage: "taken", count: 601, oldest_hours: 3200, reasons: [
      { reason: "not stated", count: 363, oldest_hours: 3200, tickets: [] },
      { reason: "in_work", count: 238, oldest_hours: 90, tickets: [] }] },
    { stage: "review", count: 645, oldest_hours: 1176, reasons: [
      { reason: "review", count: 645, oldest_hours: 1176, tickets: [{ todo_id: "t3", title: "Old review", asks: "aito-core", waiting_on: null, hours: 1176 }] }] },
    { stage: "not_taken", count: 0, oldest_hours: null, reasons: [] },
  ],
  problems: { days: 30, total: 15, few: true, undated: 0,
    causes: [{ name: "missed_case", count: 6 }, { name: "fragile_test", count: 5 }], origins: [{ name: "always there", count: 4 }] },
  speed: { days: 7, closed: 16, reached: 2, closed_without_time: 101,
    medians: [{ status: "ready", n: 205, median_hours: 2.5 }, { status: "prog", n: 0, median_hours: null }] },
};

describe("R&D flow", () => {
  it("shows each question for the operator, how long it waited and who asks", async () => {
    api.flow.mockResolvedValue(BOARD);
    render(<Flow />);
    const row = (await screen.findByText("May we run it on Saturday?")).closest("li");
    expect(within(row).getByText("5 d")).toBeInTheDocument();
    expect(within(row).getByText("core-a")).toBeInTheDocument();
    expect(screen.getByText("no question written")).toBeInTheDocument();
    expect(screen.getByText("10 more")).toBeInTheDocument();
  });

  it("shows the server's error instead of a blank page", async () => {
    api.flow.mockRejectedValue(new Error("HTTP 500"));
    render(<Flow />);
    expect(await screen.findByText(/HTTP 500/)).toBeInTheDocument();
  });

  it("opens a ticket's text in place", async () => {
    api.flow.mockResolvedValue(BOARD);
    api.todo.mockResolvedValue({ detail: "The whole brief." });
    render(<Flow />);
    fireEvent.click((await screen.findByText("Approve the drill")).closest("button"));
    expect(await screen.findByText("The whole brief.")).toBeInTheDocument();
    expect(api.todo).toHaveBeenCalledWith("t1");
  });

  it("leads with the time from taken to completed, its spread and the week before", async () => {
    api.flow.mockResolvedValue(BOARD);
    render(<Flow />);
    const lead = (await screen.findByText("Taken to completed")).closest(".block");
    expect(within(lead).getByText("2.2 h", { selector: ".flow-lead" })).toBeInTheDocument();
    expect(lead).toHaveTextContent("Median of 105 tickets completed in 7 days; the middle half took 18 min to 21 h. The week before: 26 h.");
    expect(lead).toHaveTextContent("12 more were completed with no start in the log");
    const rows = within(lead).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("25 Dec2261052.2 h601");      // newest first
    expect(rows).toHaveLength(3);
  });

  it("says when nothing was completed instead of showing a time", async () => {
    api.flow.mockResolvedValue({ ...BOARD, lead: { days: 7, n: 0, median_hours: null, p25_hours: null, p75_hours: null, untimed: 0 }, weeks: [] });
    render(<Flow />);
    expect(await screen.findByText("No ticket was completed in 7 days.")).toBeInTheDocument();
  });

  it("shows the inventory by stage, with the reasons that hold it", async () => {
    api.flow.mockResolvedValue(BOARD);
    render(<Flow />);
    expect(await screen.findByText("Taken, not completed (601)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^no reason given/ })).toHaveTextContent("363");
    expect(screen.getByRole("button", { name: /^in work/ })).toHaveTextContent("238");
    expect(screen.queryByText(/^Not taken/)).toBeNull();            // an empty stage is left out
  });

  it("puts the longest wait beside each count, and lists the tickets on a click", async () => {
    api.flow.mockResolvedValue(BOARD);
    render(<Flow />);
    const review = await screen.findByRole("button", { name: /^waits for review/ });
    expect(review).toHaveTextContent("645");
    expect(review).toHaveTextContent("oldest 49 d");
    expect(screen.queryByText("Old review")).toBeNull();
    fireEvent.click(review);
    expect(screen.getByText("Old review")).toBeInTheDocument();
  });

  it("gives the sample size with every share and says what is left out", async () => {
    api.flow.mockResolvedValue(BOARD);
    render(<Flow />);
    expect(await screen.findByText("5 of 15")).toBeInTheDocument();
    expect(screen.getByText("Too few to read a pattern.")).toBeInTheDocument();
    expect(screen.getByText(/101 closed tickets with no closing time/)).toBeInTheDocument();
    expect(screen.getByText(/Status history isn't complete yet/)).toBeInTheDocument();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("words a wait", () => {
    expect([null, 0.4, 7.2, 47, 49].map(howLong)).toEqual(["?", "< 1 h", "7 h", "47 h", "2 d"]);
    expect([null, 0.3, 2.2, 20.8, 26.4, 80].map(took)).toEqual(["–", "18 min", "2.2 h", "21 h", "26 h", "3.3 d"]);
  });
});
