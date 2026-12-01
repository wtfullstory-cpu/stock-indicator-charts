import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import App from "./App";
import * as api from "./api";
import type { SecurityRef } from "./api";

vi.mock("./api");
vi.mock("./components/ChartPanel", () => ({
  default: ({ panel, onClose, revision }: { panel: { id: string; name: string }; onClose: () => void; revision?: number }) => (
    <div data-testid="panel" data-revision={revision}>
      {panel.name}
      <button onClick={onClose}>닫기 {panel.id}</button>
    </div>
  ),
}));
vi.mock("./components/SearchBox", () => ({
  default: ({ onSelect, revision }: { onSelect: (s: SecurityRef) => void; revision?: number }) => (
    <button data-revision={revision} onClick={() => onSelect({ market: "KR", code: "005930", name: "삼성전자", currency: "KRW" })}>선택</button>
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

const apiDone = () => new Promise((r) => setTimeout(r, 0));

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
  await act(apiDone);
  expect(api.getSettings).toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("welcome is not shown when a key is set, and the flag is stored so deleting the key later keeps it hidden", async () => {
  vi.mocked(api.getSettings).mockResolvedValue(status(true));
  render(<App />);
  await act(apiDone);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(localStorage.getItem("welcome:v1")).toBe("done");
});

test("page still works when settings fail to load; opening settings retries the load", async () => {
  vi.mocked(api.getSettings).mockRejectedValueOnce(new Error("서버에 연결하지 못했습니다.")).mockResolvedValue(status(true));
  render(<App />);
  await act(apiDone);
  expect(screen.getByText("선택")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "설정" }));
  expect(await screen.findByRole("dialog", { name: "설정" })).toBeInTheDocument();
  expect(await screen.findByText("저장됨")).toBeInTheDocument();
  expect(api.getSettings).toHaveBeenCalledTimes(2);
});

test("a key saved in Settings shows in Welcome reopened from Settings", async () => {
  localStorage.setItem("welcome:v1", "done");
  vi.mocked(api.saveKeys).mockResolvedValue(status(true));
  render(<App />);
  await act(apiDone);
  fireEvent.click(screen.getByRole("button", { name: "설정" }));
  await userEvent.type(await screen.findByLabelText("DART 키 (한국 종목)"), "abc");
  await userEvent.click(screen.getAllByRole("button", { name: "저장" })[0]);
  await screen.findByText("저장됨");
  await userEvent.click(screen.getByRole("button", { name: "처음 안내 다시 보기" }));
  const welcome = await screen.findByRole("dialog", { name: "처음 오셨네요" });
  expect(screen.queryByRole("dialog", { name: "설정" })).not.toBeInTheDocument();
  expect(within(welcome).getByText("저장됨")).toBeInTheDocument();
  expect(within(welcome).getByRole("button", { name: "시작하기" })).toBeEnabled();
});

test("while Welcome is open the rest of the app is inert and Escape closes only Welcome", async () => {
  render(<App />);
  await screen.findByRole("dialog", { name: "처음 오셨네요" });
  expect(screen.getByRole("button", { name: "설정", hidden: true }).closest("[inert]")).not.toBeNull();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "설정" }).closest("[inert]")).toBeNull();
});

test("Escape closes Settings and focus returns to the settings button", async () => {
  localStorage.setItem("welcome:v1", "done");
  render(<App />);
  await act(apiDone);
  const btn = screen.getByRole("button", { name: "설정" });
  await userEvent.click(btn);
  await screen.findByRole("dialog", { name: "설정" });
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(btn).toHaveFocus();
});

test("saving a key bumps the revision passed to the search box and panels", async () => {
  localStorage.setItem("welcome:v1", "done");
  vi.mocked(api.saveKeys).mockResolvedValue(status(true));
  render(<App />);
  await act(apiDone);
  fireEvent.click(screen.getByText("선택"));
  expect(screen.getByText("선택")).toHaveAttribute("data-revision", "0");
  expect(screen.getByTestId("panel")).toHaveAttribute("data-revision", "0");
  fireEvent.click(screen.getByRole("button", { name: "설정" }));
  await userEvent.type(await screen.findByLabelText("DART 키 (한국 종목)"), "abc");
  await userEvent.click(screen.getAllByRole("button", { name: "저장" })[0]);
  await screen.findByText("저장됨");
  expect(screen.getByText("선택")).toHaveAttribute("data-revision", "1");
  expect(screen.getByTestId("panel")).toHaveAttribute("data-revision", "1");
});
