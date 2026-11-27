import { buildChart, periodStart, tooltipLines } from "./chartOption";
import type { IndicatorInfo } from "./api";

const PER: IndicatorInfo = { id: "per", label: "PER", unit: "ratio", available: true };
const PBR: IndicatorInfo = { id: "pbr", label: "PBR", unit: "ratio", available: true };
const EPS: IndicatorInfo = { id: "eps", label: "EPS", unit: "per_share", available: true };
const dates = ["2024-01-01", "2024-01-02", "2024-01-03"];

// PER: base 12.0 -> 14.2 is 118.33 (118). PBR: base 1.5 -> 1.31 is 87.3 (87).
const series = {
  per: [12.0, 14.2, 15],
  pbr: [1.5, 1.31, 1.4],
  eps: [-1, -2, -3],
};

test("periodStart", () => {
  expect(periodStart("5Y", new Date("2026-11-27"))).toBe("2021-11-27");
  expect(periodStart("1Y", new Date("2026-11-27"))).toBe("2025-11-27");
  expect(periodStart("ALL", new Date("2026-11-27"))).toBeNull();
});

test("single indicator uses actual values", () => {
  const { option } = buildChart(dates, series, [PER], "KRW");
  const s = (option.series as any[])[0];
  expect(s.data[1][1]).toBe(14.2);
  expect(s.data[1][0]).toBe("2024-01-02");
  expect((option.xAxis as any).type).toBe("time");
  expect(s.showSymbol).toBe(false);
  expect(s.connectNulls).toBe(false);
  expect((option.yAxis as any).axisLabel.formatter(14.2)).toBe("14.20배");
});

test("two indicators are rebased and axis is named", () => {
  const { option, excluded } = buildChart(dates, series, [PER, PBR], "KRW");
  expect((option.yAxis as any).name).toBe("시작 = 100");
  const s = option.series as any[];
  expect(s).toHaveLength(2);
  expect(s[0].data[0][1]).toBe(100);
  expect(s[1].data[1][1]).toBeCloseTo(87.33, 1);
  expect(excluded).toEqual([]);
});

test("indicator without positive values is excluded", () => {
  const { option, excluded } = buildChart(dates, series, [PER, EPS], "KRW");
  expect(excluded).toEqual(["EPS"]);
  expect((option.series as any[]).map((s) => s.name)).toEqual(["PER"]);
});

test("tooltip lines show actual value and index", () => {
  expect(tooltipLines(1, dates, series, [PER, PBR], "KRW")).toEqual(["PER 14.20배 (118)", "PBR 1.31배 (87)"]);
});

test("tooltip single indicator has no index", () => {
  expect(tooltipLines(1, dates, series, [PER], "KRW")).toEqual(["PER 14.20배"]);
});

test("tooltip shows dash for null", () => {
  const s = { per: [12, null, 15], pbr: [1.5, 1.31, 1.4] };
  expect(tooltipLines(1, dates, s, [PER, PBR], "KRW")).toEqual(["PER –", "PBR 1.31배 (87)"]);
});

test("tooltip keeps excluded indicator with real value only", () => {
  const lines = tooltipLines(1, dates, series, [PER, EPS], "KRW");
  expect(lines).toEqual(["PER 14.20배 (118)", "EPS -2원"]);
});

test("colors stay stable by position in full list", () => {
  const all = ["per", "pbr", "eps"];
  const a = buildChart(dates, series, [PBR, EPS], "KRW", all).option.series as any[];
  const b = buildChart(dates, series, [PBR], "KRW", all).option.series as any[];
  expect(a[0].lineStyle.color).toBe(b[0].lineStyle.color);
});
