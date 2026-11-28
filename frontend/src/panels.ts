import type { PanelState } from "./components/ChartPanel";
import type { SecurityRef } from "./api";
import type { Period } from "./chartOption";

const KEY = "panels:v1";
const PERIODS: Period[] = ["1Y", "3Y", "5Y", "10Y", "ALL", "CUSTOM"];
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const isDate = (v: unknown): v is string => typeof v === "string" && DATE.test(v) && !Number.isNaN(Date.parse(v));

const nonEmpty = (v: unknown): v is string => typeof v === "string" && v.length > 0;

function isPanel(v: unknown): v is PanelState {
  if (typeof v !== "object" || v === null) return false;
  const o = v as Record<string, unknown>;
  return (
    nonEmpty(o.id) &&
    nonEmpty(o.code) &&
    nonEmpty(o.name) &&
    (o.market === "KR" || o.market === "US") &&
    PERIODS.includes(o.period as Period) &&
    Array.isArray(o.indicators) &&
    o.indicators.every((i) => typeof i === "string") &&
    (o.period !== "CUSTOM" || (isDate(o.start) && isDate(o.end)))
  );
}

export function loadPanels(): PanelState[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw === null) return [];
    const data: unknown = JSON.parse(raw);
    return Array.isArray(data) ? data.filter(isPanel) : [];
  } catch {
    return [];
  }
}

export function savePanels(panels: PanelState[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(panels));
  } catch {
    // storage unavailable or full: persistence is best-effort
  }
}

function makeId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return `p-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export function newPanel(sec: SecurityRef): PanelState {
  return { id: makeId(), market: sec.market, code: sec.code, name: sec.name, period: "5Y", indicators: ["per"] };
}
