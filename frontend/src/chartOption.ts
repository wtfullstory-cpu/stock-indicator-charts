import type { EChartsCoreOption } from "echarts/core";
import type { IndicatorInfo } from "./api";
import { formatValue } from "./format";
import { rebase } from "./rebase";

export type Period = "1Y" | "3Y" | "5Y" | "10Y" | "ALL";
type Currency = "KRW" | "USD";
type Series = Record<string, (number | null)[]>;

export interface ChartModel {
  option: EChartsCoreOption;
  excluded: string[];
}

export const PALETTE = [
  "#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2",
  "#db2777", "#65a30d", "#ea580c", "#4f46e5", "#0d9488", "#78716c",
];

const YEARS: Record<Exclude<Period, "ALL">, number> = { "1Y": 1, "3Y": 3, "5Y": 5, "10Y": 10 };

export function periodStart(period: Period, today: Date): string | null {
  if (period === "ALL") return null;
  const d = new Date(Date.UTC(today.getUTCFullYear() - YEARS[period], today.getUTCMonth(), today.getUTCDate()));
  return d.toISOString().slice(0, 10);
}

export function tooltipLines(
  index: number,
  dates: string[],
  series: Series,
  selected: IndicatorInfo[],
  currency: Currency,
): string[] {
  void dates;
  const multi = selected.length >= 2;
  return selected.map((ind) => {
    const raw = series[ind.id] ?? [];
    const v = raw[index] ?? null;
    if (v === null) return `${ind.label} –`;
    let line = `${ind.label} ${formatValue(v, ind.unit, currency)}`;
    if (multi) {
      const r = rebase(raw);
      const rv = r ? r.values[index] : null;
      if (rv !== null && rv !== undefined) line += ` (${Math.round(rv)})`;
    }
    return line;
  });
}

export function buildChart(
  dates: string[],
  series: Series,
  selected: IndicatorInfo[],
  currency: Currency,
  paletteIds?: string[],
): ChartModel {
  const multi = selected.length >= 2;
  const order = paletteIds ?? selected.map((s) => s.id);
  const excluded: string[] = [];
  const lines: object[] = [];

  for (const ind of selected) {
    const raw = series[ind.id] ?? [];
    let values: (number | null)[] = raw;
    if (multi) {
      const r = rebase(raw);
      if (!r) {
        excluded.push(ind.label);
        continue;
      }
      values = r.values;
    }
    const pos = Math.max(order.indexOf(ind.id), 0);
    const color = PALETTE[pos % PALETTE.length];
    lines.push({
      name: ind.label,
      type: "line",
      showSymbol: false,
      connectNulls: false,
      step: false,
      lineStyle: { width: 1.5, color },
      itemStyle: { color },
      data: dates.map((d, i) => [d, values[i] ?? null]),
    });
  }

  const only = selected[0];
  const option: EChartsCoreOption = {
    animation: false,
    color: PALETTE,
    grid: { left: 64, right: 24, top: 48, bottom: 56 },
    legend: { top: 4, type: "scroll" },
    tooltip: {
      trigger: "axis",
      formatter: (params: unknown) => {
        const p = (Array.isArray(params) ? params : [params]) as { dataIndex: number }[];
        if (p.length === 0) return "";
        const i = p[0].dataIndex;
        return [dates[i], ...tooltipLines(i, dates, series, selected, currency)].join("<br/>");
      },
    },
    xAxis: { type: "time" },
    yAxis: multi
      ? { type: "value", name: "시작 = 100", scale: true }
      : {
          type: "value",
          scale: true,
          axisLabel: { formatter: (v: number) => formatValue(v, only.unit, currency) },
        },
    dataZoom: [{ type: "inside", filterMode: "none" }],
    series: lines,
  };
  return { option, excluded };
}
