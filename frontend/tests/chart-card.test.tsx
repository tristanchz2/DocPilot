import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ChartCard, formatTick, formatValue, niceTicks } from "../src/components/charts/ChartCard";
import type { ChartSpec } from "../src/types";

const source = {
  document_id: 1,
  filename: "report.md",
  table_index: 0,
  table_title: "Revenue by region",
  chunk_index: 2,
  rows: 3,
  header: ["Region", "2023", "2024"],
  table: [
    ["North", "1,200", "1,450"],
    ["South", "980", "1,010"],
    ["West", "640", "820"],
  ],
};

const grouped: ChartSpec = {
  title: "Revenue by region (k$)",
  form: "grouped_bar",
  x: { name: "Region", values: ["North", "South", "West"] },
  series: [
    { name: "2023", values: [1200, 980, 640] },
    { name: "2024", values: [1450, 1010, 820] },
  ],
  note: "2024 is higher in every region.",
  source,
};

describe("chart card", () => {
  it("draws grouped bars with a legend, direct labels and the source table", async () => {
    const { container } = render(<ChartCard chart={grouped} />);

    expect(screen.getByRole("img", { name: "Revenue by region (k$)" })).toBeInTheDocument();
    expect(container.querySelectorAll(".chart-bar")).toHaveLength(6);
    expect(container.querySelectorAll(".chart-value")).toHaveLength(6);
    expect(within(screen.getByRole("list", { name: "Series" })).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["2023", "2024"]);
    expect(screen.getByText("2024 is higher in every region.")).toBeInTheDocument();
    expect(screen.getByText("report.md · Table 1: Revenue by region · 3 rows")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show data" }));

    const table = screen.getByRole("table");
    expect(within(table).getByRole("columnheader", { name: "2024" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "1,450" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide data" }));
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("draws lines with markers and skips missing points", () => {
    const { container } = render(
      <ChartCard
        chart={{
          ...grouped,
          title: "Sales over time",
          form: "line",
          x: { name: "Year", values: ["2022", "2023", "2024"] },
          series: [{ name: "Sales", values: [10, null, 15] }],
          note: "",
        }}
      />
    );

    expect(container.querySelectorAll(".chart-line")).toHaveLength(1);
    expect(container.querySelectorAll(".chart-point")).toHaveLength(2);
    expect(screen.queryByRole("list", { name: "Series" })).not.toBeInTheDocument();
    expect(container.querySelector(".chart-line")?.getAttribute("d")).toMatch(/^M [\d.]+ [\d.]+ M [\d.]+ [\d.]+$/);
  });

  it("shows a single value as a stat", () => {
    render(
      <ChartCard
        chart={{
          ...grouped,
          title: "Total headcount",
          form: "stat",
          x: { name: "Office", values: ["All offices"] },
          series: [{ name: "Staff", values: [1250000] }],
          note: "",
        }}
      />
    );

    expect(screen.getByRole("img", { name: "Total headcount: 1.25M" })).toHaveTextContent("1.25M");
    expect(screen.getByText("Staff · All offices")).toBeInTheDocument();
  });

  it("formats values and picks tidy ticks", () => {
    expect([formatValue(1200), formatValue(3500000), formatValue(12.5), formatValue(0.456), formatValue(-7)]).toEqual(["1,200", "3.5M", "12.5", "0.46", "-7"]);
    expect(niceTicks(0, 1450)).toEqual([0, 500, 1000]);
    expect(niceTicks(0, 17)).toEqual([0, 5, 10, 15]);
    expect(niceTicks(0, 0)).toEqual([0]);
    expect([formatTick(5000, 18200), formatTick(0, 18200), formatTick(1500000, 3000000), formatTick(500, 1450)]).toEqual(["5k", "0", "1.5M", "500"]);
  });
});
