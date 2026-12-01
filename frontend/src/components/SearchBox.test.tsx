import { act, fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import SearchBox from "./SearchBox";
import * as api from "../api";

vi.mock("../api");
const mocked = vi.mocked(api);

const samsung: api.SecurityRef = { market: "KR", code: "005930", name: "삼성전자", currency: "KRW" };
const aapl: api.SecurityRef = { market: "US", code: "AAPL", name: "Apple", currency: "USD" };

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

const input = () => screen.getByRole("textbox", { name: "종목 검색" });
async function type(text: string) {
  fireEvent.change(input(), { target: { value: text } });
  await act(async () => { await vi.advanceTimersByTimeAsync(250); });
}

test("debounces and shows results", async () => {
  mocked.searchSecurities.mockResolvedValue({ results: [samsung], notice: null });
  render(<SearchBox onSelect={() => {}} />);
  expect(input()).toHaveAttribute("placeholder", "종목 검색: 삼성전자, 005930, AAPL");
  fireEvent.change(input(), { target: { value: "삼성" } });
  await act(async () => { await vi.advanceTimersByTimeAsync(200); });
  expect(mocked.searchSecurities).not.toHaveBeenCalled();
  await act(async () => { await vi.advanceTimersByTimeAsync(60); });
  expect(mocked.searchSecurities).toHaveBeenCalledTimes(1);
  expect(mocked.searchSecurities).toHaveBeenCalledWith("삼성");
  expect(screen.getByRole("option", { name: "삼성전자 005930 · KR" })).toBeInTheDocument();
});

test("stale response is ignored", async () => {
  let resolveFirst!: (v: { results: api.SecurityRef[]; notice: string | null }) => void;
  mocked.searchSecurities
    .mockReturnValueOnce(new Promise((r) => { resolveFirst = r; }))
    .mockResolvedValueOnce({ results: [aapl], notice: null });
  render(<SearchBox onSelect={() => {}} />);
  await type("s");
  await type("aa");
  expect(screen.getByRole("option", { name: "Apple AAPL · US" })).toBeInTheDocument();
  await act(async () => { resolveFirst({ results: [samsung], notice: null }); });
  expect(screen.queryByRole("option", { name: /삼성전자/ })).not.toBeInTheDocument();
  expect(screen.getByRole("option", { name: "Apple AAPL · US" })).toBeInTheDocument();
});

test("shows notice when a market is unavailable", async () => {
  mocked.searchSecurities.mockResolvedValue({ results: [samsung], notice: "미국 종목 검색을 쓸 수 없습니다" });
  render(<SearchBox onSelect={() => {}} />);
  await type("삼성");
  expect(screen.getByText("미국 종목 검색을 쓸 수 없습니다")).toBeInTheDocument();
});

test("enter selects highlighted result and clears", async () => {
  mocked.searchSecurities.mockResolvedValue({ results: [samsung, aapl], notice: null });
  const onSelect = vi.fn();
  render(<SearchBox onSelect={onSelect} />);
  await type("a");
  fireEvent.keyDown(input(), { key: "ArrowDown" });
  fireEvent.keyDown(input(), { key: "ArrowDown" });
  fireEvent.keyDown(input(), { key: "ArrowUp" });
  fireEvent.keyDown(input(), { key: "Enter" });
  expect(onSelect).toHaveBeenCalledWith(samsung);
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  expect(input()).toHaveValue("");
});

test("click selects; escape closes", async () => {
  mocked.searchSecurities.mockResolvedValue({ results: [samsung, aapl], notice: null });
  const onSelect = vi.fn();
  render(<SearchBox onSelect={onSelect} />);
  await type("a");
  fireEvent.click(screen.getByRole("option", { name: "Apple AAPL · US" }));
  expect(onSelect).toHaveBeenCalledWith(aapl);
  await type("a");
  fireEvent.keyDown(input(), { key: "Escape" });
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  expect(input()).toHaveValue("");
});

test("empty query shows nothing and makes no request; empty results message; error message", async () => {
  render(<SearchBox onSelect={() => {}} />);
  await type("   ");
  expect(mocked.searchSecurities).not.toHaveBeenCalled();
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  mocked.searchSecurities.mockResolvedValueOnce({ results: [], notice: null });
  await type("zzz");
  expect(screen.getByText("검색 결과가 없습니다")).toBeInTheDocument();
  mocked.searchSecurities.mockRejectedValueOnce(new Error("서버에 연결하지 못했습니다."));
  await type("zzzz");
  expect(screen.getByText("서버에 연결하지 못했습니다.")).toBeInTheDocument();
  expect(screen.queryByText("검색 결과가 없습니다")).not.toBeInTheDocument();
});

test("enter with nothing highlighted selects the first result", async () => {
  mocked.searchSecurities.mockResolvedValue({ results: [samsung, aapl], notice: null });
  const onSelect = vi.fn();
  render(<SearchBox onSelect={onSelect} />);
  await type("a");
  fireEvent.keyDown(input(), { key: "Enter" });
  expect(onSelect).toHaveBeenCalledWith(samsung);
  expect(input()).toHaveValue("");
});

test("enter with no results does nothing", async () => {
  mocked.searchSecurities.mockResolvedValue({ results: [], notice: null });
  const onSelect = vi.fn();
  render(<SearchBox onSelect={onSelect} />);
  await type("zzz");
  fireEvent.keyDown(input(), { key: "Enter" });
  expect(onSelect).not.toHaveBeenCalled();
});

test("re-runs the current query when the key revision changes", async () => {
  mocked.searchSecurities.mockResolvedValueOnce({ results: [], notice: "DART 키를 넣어 주세요" });
  const { rerender } = render(<SearchBox onSelect={() => {}} revision={0} />);
  await type("삼성전자");
  expect(screen.getByText("DART 키를 넣어 주세요")).toBeInTheDocument();
  mocked.searchSecurities.mockResolvedValueOnce({ results: [samsung], notice: null });
  rerender(<SearchBox onSelect={() => {}} revision={1} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(250); });
  expect(mocked.searchSecurities).toHaveBeenCalledTimes(2);
  expect(mocked.searchSecurities).toHaveBeenLastCalledWith("삼성전자");
  expect(screen.getByRole("option", { name: "삼성전자 005930 · KR" })).toBeInTheDocument();
  expect(screen.queryByText("DART 키를 넣어 주세요")).not.toBeInTheDocument();
});

test("a revision change with an empty query does not search", async () => {
  const { rerender } = render(<SearchBox onSelect={() => {}} revision={0} />);
  rerender(<SearchBox onSelect={() => {}} revision={1} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(500); });
  expect(mocked.searchSecurities).not.toHaveBeenCalled();
});
