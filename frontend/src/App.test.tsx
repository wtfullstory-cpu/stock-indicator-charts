import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import App from "./App";
import * as api from "./api";
import type { SecurityRef } from "./api";

vi.mock("./api");
vi.mock("./components/ChartPanel", () => ({
  default: ({ panel, onClose }: { panel: { id: string; name: string }; onClose: () => void }) => (
    <div data-testid="panel">
      {panel.name}
      <button onClick={onClose}>닫기 {panel.id}</button>
    </div>
  ),
}));
vi.mock("./components/SearchBox", () => ({
  default: ({ onSelect }: { onSelect: (s: SecurityRef) => void }) => (
    <button onClick={() => onSelect({ market: "KR", code: "005930", name: "삼성전자", currency: "KRW" })}>선택</button>
  ),
}));

const status = (dart: boolean): api.KeyStatus => ({ keys: { dart: { set: dart }, alphavantage: { set: false } } });
const DISCLAIMER = "투자 권유가 아닙니다. 데이터는 각자 발급받은 키로 출처에서 직접 받으며 정확성을 보장하지 않습니다.";

beforeEach(() => {
  localStorage.clear();
  vi.mocked(api.getSettings).mockResolvedValue(status(false));
  vi.mocked(api.getAppInfo).mockResolvedValue({ app: "stock-indicator-charts", version: "0.1.0", packaged: false });
});
afterEach(() => vi.resetAllMocks());

test("shows empty state when there are no panels", () => {
  render(<App />);
  expect(screen.getByText("주식 지표 차트")).toBeInTheDocument();
  expect(screen.getByText("종목을 검색해 그래프 창을 열어 보세요")).toBeInTheDocument();
});

test("selecting a result adds a panel (same stock allowed twice); closing removes it", () => {
  render(<App />);
  fireEvent.click(screen.getByText("선택"));
  fireEvent.click(screen.getByText("선택"));
  expect(screen.getAllByTestId("panel")).toHaveLength(2);
  expect(screen.queryByText("종목을 검색해 그래프 창을 열어 보세요")).not.toBeInTheDocument();
  fireEvent.click(screen.getAllByText(/^닫기/)[0]);
  expect(screen.getAllByTestId("panel")).toHaveLength(1);
});

test("panels persist across unmount and mount", () => {
  const first = render(<App />);
  fireEvent.click(screen.getByText("선택"));
  first.unmount();
  render(<App />);
  expect(screen.getAllByTestId("panel")).toHaveLength(1);
  expect(screen.getByText(/삼성전자/)).toBeInTheDocument();
});

test("always renders the disclaimer", async () => {
  localStorage.setItem("welcome:v1", "done");
  render(<App />);
  expect(screen.getByText(DISCLAIMER)).toBeInTheDocument();
});

test("welcome appears with no keys and no flag; later stores flag and hides it", async () => {
  render(<App />);
  expect(await screen.findByRole("dialog", { name: "처음 오셨네요" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "나중에" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(localStorage.getItem("welcome:v1")).toBe("done");
});

test("welcome is not shown when flag is done", async () => {
  localStorage.setItem("welcome:v1", "done");
  render(<App />);
  await waitFor(() => expect(api.getSettings).toHaveBeenCalled());
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("welcome is not shown when a key is set", async () => {
  vi.mocked(api.getSettings).mockResolvedValue(status(true));
  render(<App />);
  await waitFor(() => expect(api.getSettings).toHaveBeenCalled());
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("page still works when settings fail to load; settings button opens dialog", async () => {
  vi.mocked(api.getSettings).mockRejectedValue(new Error("서버에 연결하지 못했습니다."));
  render(<App />);
  expect(screen.getByText("선택")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "설정" }));
  expect(await screen.findByRole("dialog", { name: "설정" })).toBeInTheDocument();
});
