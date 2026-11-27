import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import App from "./App";
import type { SecurityRef } from "./api";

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

beforeEach(() => localStorage.clear());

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
