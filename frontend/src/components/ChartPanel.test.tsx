import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import ChartPanel from "./ChartPanel";
import type { PanelState } from "./ChartPanel";
import * as api from "../api";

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
