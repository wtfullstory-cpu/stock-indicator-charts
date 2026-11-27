import type { Unit } from "./api";

type Currency = "KRW" | "USD";

const EOK = 1e8;
const JO = 1e12;

function fixed(n: number, digits: number): string {
  return n.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatValue(v: number | null, unit: Unit, currency: Currency): string {
  if (v === null) return "–";
  const sign = v < 0 ? "-" : "";
  const abs = Math.abs(v);
  switch (unit) {
    case "ratio":
      return `${sign}${fixed(abs, 2)}배`;
    case "percent":
      return `${sign}${fixed(abs, 1)}%`;
    case "price":
    case "per_share":
      return currency === "KRW" ? `${sign}${fixed(abs, 0)}원` : `${sign}$${fixed(abs, 2)}`;
    case "amount":
      if (currency === "KRW") {
        return abs >= JO ? `${sign}${fixed(abs / JO, 1)}조원` : `${sign}${fixed(abs / EOK, 0)}억원`;
      }
      return abs >= 1e9 ? `${sign}$${fixed(abs / 1e9, 1)}B` : `${sign}$${fixed(abs / 1e6, 1)}M`;
  }
}
