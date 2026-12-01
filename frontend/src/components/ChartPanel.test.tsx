import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import ChartPanel from "./ChartPanel";
import type { PanelState } from "./ChartPanel";
import * as api from "../api";
import { periodStart } from "../chartOption";

vi.mock("./EChart", () => ({ default: () => <div data-testid="echart" /> }));
vi.mock("../api");

const mocked = vi.mocked(api);

const IND = (id: string, label: string, unit: api.Unit, available = true): api.IndicatorInfo => ({
  id, label, unit, available,
});
const indicators = [IND("price", "주가", "price"), IND("per", "PER", "ratio"), IND("pbr", "PBR", "ratio", false)];
const security: api.SecurityRef = { market: "KR", code: "005930", name: "삼성전자", currency: "KRW" };
const okStatus: api.Status = { loaded: true, refreshing: false, updated_at: null, error: null };
const panel: PanelState = { id: "p1", market: "KR", code: "005930", name: "삼성전자", period: "5Y", indicators: ["per"] };

function setup(inds = indicators, status = okStatus, p = panel) {
  mocked.getSecurity.mockResolvedValue({ security, indicators: inds, status });
  mocked.getSeries.mockResolvedValue({ dates: ["2024-01-01"], series: { per: [10], price: [100] } });
  const onChange = vi.fn();
  const onClose = vi.fn();
  render(<ChartPanel panel={p} onChange={onChange} onClose={onClose} />);
  return { onChange, onClose };
}

afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

test("unavailable indicator checkbox is disabled", async () => {
  setup();
  const cb = await screen.findByRole("checkbox", { name: "PBR" });
  expect(cb).toBeDisabled();
  expect(cb.closest("label")).toHaveAttribute("title", "이 종목은 계산할 수 없는 지표입니다");
  expect(screen.getByRole("checkbox", { name: "PER" })).toBeChecked();
  expect(await screen.findByTestId("echart")).toBeInTheDocument();
});

test("shows loading text before getSecurity resolves", () => {
  mocked.getSecurity.mockReturnValue(new Promise(() => {}));
  render(<ChartPanel panel={panel} onChange={() => {}} onClose={() => {}} />);
  expect(screen.getByText("데이터를 받아오는 중입니다. 처음 여는 종목은 수십 초 걸릴 수 있습니다.")).toBeInTheDocument();
});

test("shows error with last update time", async () => {
  const d = new Date(2026, 10, 27, 9, 5);
  setup(indicators, { loaded: true, refreshing: false, updated_at: d.toISOString(), error: "갱신 실패" });
  expect(await screen.findByText(/갱신 실패 · 마지막 갱신 2026-11-27 09:05/)).toBeInTheDocument();
});

test("error with a drawn chart and no update record says fundamentals failed", async () => {
  setup(indicators, { loaded: true, refreshing: false, updated_at: null, error: "DART 서버에 연결할 수 없습니다." });
  expect(await screen.findByTestId("echart")).toBeInTheDocument();
  expect(screen.getByText("DART 서버에 연결할 수 없습니다. · 재무 데이터 갱신 실패")).toBeInTheDocument();
  expect(screen.queryByText(/저장된 데이터 없음/)).not.toBeInTheDocument();
});

test("shows no stored data when error and no update record", async () => {
  setup(indicators, { loaded: false, refreshing: false, updated_at: null, error: "갱신 실패" });
  expect(await screen.findByText("갱신 실패 · 저장된 데이터 없음")).toBeInTheDocument();
});

test("defaults to price when per unavailable", async () => {
  const inds = [IND("price", "주가", "price"), IND("per", "PER", "ratio", false)];
  setup(inds);
  await waitFor(() => expect(mocked.getSeries).toHaveBeenCalled());
  expect(mocked.getSeries.mock.calls[0][2]).toEqual(["price"]);
  expect(screen.getByRole("checkbox", { name: "주가" })).toBeChecked();
  expect(await screen.findByTestId("echart")).toBeInTheDocument();
});

test("all selected indicators unavailable: shows fallback but keeps the saved selection", async () => {
  const { onChange } = setup(indicators, okStatus, { ...panel, indicators: ["pbr"] });
  await waitFor(() => expect(mocked.getSeries).toHaveBeenCalled());
  expect(mocked.getSeries.mock.calls[0][2]).toEqual(["per"]);
  expect(await screen.findByTestId("echart")).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});

test("price fallback does not overwrite the saved selection either", async () => {
  const inds = [IND("price", "주가", "price"), IND("per", "PER", "ratio", false)];
  const { onChange } = setup(inds);
  expect(await screen.findByTestId("echart")).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});

test("partly unavailable selection still drops the unavailable ones", async () => {
  const { onChange } = setup(indicators, okStatus, { ...panel, indicators: ["per", "pbr"] });
  await waitFor(() => expect(onChange).toHaveBeenCalledWith({ ...panel, indicators: ["per"] }));
});

test("polls status while refreshing then refetches series", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  setup(indicators, { ...okStatus, refreshing: true });
  mocked.getStatus.mockResolvedValue(okStatus);
  await waitFor(() => expect(mocked.getSeries).toHaveBeenCalledTimes(1));
  mocked.getSecurity.mockResolvedValue({ security, indicators, status: okStatus });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2100);
  });
  expect(mocked.getStatus).toHaveBeenCalledWith("KR", "005930");
  expect(mocked.getSecurity).toHaveBeenCalledTimes(2);
  await waitFor(() => expect(mocked.getSeries).toHaveBeenCalledTimes(2));
});

test("failed first load keeps saved indicators and shows no-data message", async () => {
  const none = indicators.map((i) => ({ ...i, available: false }));
  const { onChange } = setup(none, { loaded: false, refreshing: false, updated_at: null, error: "갱신 실패" });
  expect(await screen.findByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  expect(screen.queryByText("지표를 선택해 주세요")).not.toBeInTheDocument();
  expect(screen.getAllByText(/갱신 실패/).length).toBeGreaterThan(0);
  expect(onChange).not.toHaveBeenCalled();
  expect(mocked.getSeries).not.toHaveBeenCalled();
});

test("shows retry button when request fails", async () => {
  const user = userEvent.setup();
  mocked.getSecurity.mockResolvedValue({ security, indicators, status: okStatus });
  mocked.getSeries.mockRejectedValueOnce(new Error("서버 오류")).mockResolvedValue({ dates: ["2024-01-01"], series: { per: [1] } });
  render(<ChartPanel panel={panel} onChange={() => {}} onClose={() => {}} />);
  const retry = await screen.findByRole("button", { name: "다시 시도" });
  expect(screen.getByText(/서버 오류/)).toBeInTheDocument();
  await user.click(retry);
  expect((await screen.findAllByTestId("echart")).length).toBeGreaterThan(0);
});

test("period, indicator and close interactions", async () => {
  const { onChange, onClose } = setup();
  const user = userEvent.setup();
  expect(await screen.findByRole("button", { name: "5년" })).toHaveAttribute("aria-pressed", "true");
  await user.click(screen.getByRole("button", { name: "1년" }));
  expect(onChange).toHaveBeenLastCalledWith({ ...panel, period: "1Y" });
  await user.click(screen.getByRole("checkbox", { name: "주가" }));
  expect(onChange).toHaveBeenLastCalledWith({ ...panel, indicators: ["price", "per"] });
  await user.click(screen.getByRole("button", { name: "닫기" }));
  expect(onClose).toHaveBeenCalled();
});

test("asks to select indicators when none selected", async () => {
  setup(indicators, okStatus, { ...panel, indicators: [] });
  expect(await screen.findByText("지표를 선택해 주세요")).toBeInTheDocument();
});

async function settled(label: string): Promise<HTMLElement> {
  await screen.findByTestId("echart");
  return screen.getByLabelText(label);
}

function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

test("date inputs show the preset start and today", async () => {
  setup();
  const start = (await settled("시작일")) as HTMLInputElement;
  const end = screen.getByLabelText("종료일") as HTMLInputElement;
  expect(start.type).toBe("date");
  expect(end.type).toBe("date");
  expect(start.value).toBe(periodStart("5Y", new Date()));
  expect(end.value).toBe(localToday());
});

test("there is no CUSTOM period button", async () => {
  setup();
  await settled("시작일");
  expect(screen.queryByRole("button", { name: /custom/i })).not.toBeInTheDocument();
});

test("editing the start date switches to CUSTOM", async () => {
  const { onChange } = setup();
  const start = await settled("시작일");
  fireEvent.change(start, { target: { value: "2020-01-02" } });
  expect(onChange).toHaveBeenCalledWith({ ...panel, period: "CUSTOM", start: "2020-01-02", end: localToday() });
});

test("editing the end date switches to CUSTOM keeping the shown start", async () => {
  const { onChange } = setup();
  const end = await settled("종료일");
  fireEvent.change(end, { target: { value: "2025-05-05" } });
  expect(onChange).toHaveBeenCalledWith({
    ...panel,
    period: "CUSTOM",
    start: periodStart("5Y", new Date()),
    end: "2025-05-05",
  });
});

test("clearing a date input is ignored", async () => {
  const { onChange } = setup();
  const start = await settled("시작일");
  fireEvent.change(start, { target: { value: "" } });
  expect(onChange).not.toHaveBeenCalled();
});

test("CUSTOM panel requests its range and no period button is pressed", async () => {
  setup(indicators, okStatus, { ...panel, period: "CUSTOM", start: "2020-01-02", end: "2021-01-02" });
  await screen.findByTestId("echart");
  expect(mocked.getSeries).toHaveBeenCalledWith("KR", "005930", ["per"], "2020-01-02", "2021-01-02");
  for (const name of ["1년", "3년", "5년", "10년", "전체"]) {
    expect(screen.getByRole("button", { name })).toHaveAttribute("aria-pressed", "false");
  }
  expect((screen.getByLabelText("시작일") as HTMLInputElement).value).toBe("2020-01-02");
  expect((screen.getByLabelText("종료일") as HTMLInputElement).value).toBe("2021-01-02");
});

test("CUSTOM with start after end shows a message and does not fetch", async () => {
  setup(indicators, okStatus, { ...panel, period: "CUSTOM", start: "2022-01-02", end: "2021-01-02" });
  expect(await screen.findByText("시작일이 종료일보다 늦습니다")).toBeInTheDocument();
  expect(mocked.getSeries).not.toHaveBeenCalled();
});

test("clicking a period button sets that period", async () => {
  const { onChange } = setup(indicators, okStatus, { ...panel, period: "CUSTOM", start: "2020-01-02", end: "2021-01-02" });
  await screen.findByTestId("echart");
  await userEvent.click(screen.getByRole("button", { name: "3년" }));
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ period: "3Y" }));
});

test("each indicator checkbox label has a color swatch", async () => {
  setup();
  await screen.findByTestId("echart");
  const cb = screen.getByRole("checkbox", { name: "PER" });
  const sw = cb.closest("label")!.querySelector(".chart-panel__swatch") as HTMLElement;
  expect(sw).not.toBeNull();
  expect(sw.style.backgroundColor).toBe("rgb(37, 99, 235)");
  const price = (await screen.findByRole("checkbox", { name: "주가" })).closest("label")!.querySelector(".chart-panel__swatch") as HTMLElement;
  expect(price.style.backgroundColor).toBe("rgb(55, 65, 81)");
});

test("intermediate or out-of-range date values are ignored", async () => {
  const { onChange } = setup();
  const start = await settled("시작일");
  const end = screen.getByLabelText("종료일");
  for (const v of ["0002-01-02", "1899-12-31", "20201-01-02"]) {
    fireEvent.change(start, { target: { value: v } });
    fireEvent.change(end, { target: { value: v } });
  }
  expect(onChange).not.toHaveBeenCalled();
});

test("date inputs bound the year range", async () => {
  setup();
  const start = (await settled("시작일")) as HTMLInputElement;
  const end = screen.getByLabelText("종료일") as HTMLInputElement;
  for (const el of [start, end]) {
    expect(el.min).toBe("1900-01-01");
    expect(el.max).toBe("9999-12-31");
  }
});

test("range with no dates shows a message instead of an empty chart", async () => {
  setup();
  mocked.getSeries.mockResolvedValue({ dates: [], series: { per: [] } });
  expect(await screen.findByText("이 기간에는 표시할 데이터가 없습니다")).toBeInTheDocument();
  expect(screen.queryByTestId("echart")).not.toBeInTheDocument();
});

test("range where every selected value is empty shows the message", async () => {
  setup();
  mocked.getSeries.mockResolvedValue({ dates: ["2010-01-04", "2010-01-05"], series: { per: [null, null] } });
  expect(await screen.findByText("이 기간에는 표시할 데이터가 없습니다")).toBeInTheDocument();
  expect(screen.queryByTestId("echart")).not.toBeInTheDocument();
});

test("reloads security info when the key revision changes", async () => {
  mocked.getSecurity.mockResolvedValueOnce({
    security, indicators, status: { loaded: false, refreshing: false, updated_at: null, error: "DART 키를 넣어 주세요" },
  });
  const { rerender } = render(<ChartPanel panel={panel} revision={0} onChange={() => {}} onClose={() => {}} />);
  expect(await screen.findByText("DART 키를 넣어 주세요 · 저장된 데이터 없음")).toBeInTheDocument();
  expect(screen.queryByTestId("echart")).not.toBeInTheDocument();
  mocked.getSecurity.mockResolvedValue({ security, indicators, status: okStatus });
  mocked.getSeries.mockResolvedValue({ dates: ["2024-01-01"], series: { per: [10], price: [100] } });
  rerender(<ChartPanel panel={panel} revision={1} onChange={() => {}} onClose={() => {}} />);
  expect(await screen.findByTestId("echart")).toBeInTheDocument();
  expect(mocked.getSecurity).toHaveBeenCalledTimes(2);
});
