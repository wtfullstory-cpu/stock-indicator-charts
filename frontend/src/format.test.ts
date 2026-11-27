import { formatValue } from "./format";

test("formats", () => {
  expect(formatValue(14.2, "ratio", "KRW")).toBe("14.20배");
  expect(formatValue(258_935_494_000_000, "amount", "KRW")).toBe("258.9조원");
  expect(formatValue(656_700_000_000, "amount", "KRW")).toBe("6,567억원");
  expect(formatValue(383_285_000_000, "amount", "USD")).toBe("$383.3B");
  expect(formatValue(-0.8, "per_share", "USD")).toBe("-$0.80");
  expect(formatValue(71500, "price", "KRW")).toBe("71,500원");
  expect(formatValue(null, "percent", "USD")).toBe("–");
});

test("percent, USD millions and negative KRW amounts", () => {
  expect(formatValue(12.345, "percent", "KRW")).toBe("12.3%");
  expect(formatValue(950_000_000, "amount", "USD")).toBe("$950.0M");
  expect(formatValue(189.84, "price", "USD")).toBe("$189.84");
  expect(formatValue(-656_700_000_000, "amount", "KRW")).toBe("-6,567억원");
});
