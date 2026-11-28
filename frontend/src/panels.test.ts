import { loadPanels, newPanel, savePanels } from "./panels";
import type { PanelState } from "./components/ChartPanel";

const KEY = "panels:v1";
const p = (over: Partial<PanelState> = {}): PanelState => ({
  id: "a", market: "KR", code: "005930", name: "삼성전자", period: "5Y", indicators: ["per"], ...over,
});

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

test("save then load roundtrip", () => {
  const list = [p(), p({ id: "b", market: "US", code: "AAPL", name: "Apple", period: "ALL", indicators: [] })];
  savePanels(list);
  expect(loadPanels()).toEqual(list);
});

test("corrupt json returns empty", () => {
  localStorage.setItem(KEY, "{oops");
  expect(loadPanels()).toEqual([]);
  localStorage.setItem(KEY, '{"a":1}');
  expect(loadPanels()).toEqual([]);
});

test("invalid items are dropped, valid kept", () => {
  localStorage.setItem(
    KEY,
    JSON.stringify([p({ id: "1" }), p({ id: "2", period: "7Y" as never }), p({ id: "3", market: "JP" as never }),
      p({ id: "", name: "x" }), { ...p({ id: "5" }), indicators: [1] }, null, p({ id: "6" })]),
  );
  expect(loadPanels().map((x) => x.id)).toEqual(["1", "6"]);
});

test("storage throwing returns empty and save does not throw", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("full"); });
  expect(loadPanels()).toEqual([]);
  expect(() => savePanels([p()])).not.toThrow();
});

test("newPanel defaults", () => {
  const a = newPanel({ market: "US", code: "AAPL", name: "Apple", currency: "USD" });
  const b = newPanel({ market: "US", code: "AAPL", name: "Apple", currency: "USD" });
  expect(a).toMatchObject({ market: "US", code: "AAPL", name: "Apple", period: "5Y", indicators: ["per"] });
  expect(a.id).toBeTruthy();
  expect(a.id).not.toBe(b.id);
});

test("CUSTOM panel with valid dates is restored", () => {
  const list = [p({ period: "CUSTOM", start: "2020-01-02", end: "2021-01-02" })];
  localStorage.setItem(KEY, JSON.stringify(list));
  expect(loadPanels()).toEqual(list);
});

test("CUSTOM panel with missing or malformed dates is restored as 5Y without start/end", () => {
  localStorage.setItem(
    KEY,
    JSON.stringify([
      p({ id: "1", period: "CUSTOM", start: "2020-01-02" }),
      p({ id: "2", period: "CUSTOM", end: "2020-01-02" }),
      p({ id: "3", period: "CUSTOM", start: "2020-1-2", end: "2021-01-02" }),
      p({ id: "4", period: "CUSTOM", start: "2020-01-02", end: "yesterday" }),
      p({ id: "5", period: "CUSTOM" }),
      p({ id: "6" }),
      p({ id: "7", period: "CUSTOM", start: "2021-02-31", end: "2021-03-01" }),
    ]),
  );
  const got = loadPanels();
  expect(got.map((x) => x.id)).toEqual(["1", "2", "3", "4", "5", "6", "7"]);
  for (const x of got) {
    expect(x.period).toBe("5Y");
    expect("start" in x || "end" in x).toBe(false);
  }
});

test("a panel that is invalid for another reason is still dropped", () => {
  localStorage.setItem(KEY, JSON.stringify([p({ id: "1", period: "CUSTOM", code: "" })]));
  expect(loadPanels()).toEqual([]);
});
