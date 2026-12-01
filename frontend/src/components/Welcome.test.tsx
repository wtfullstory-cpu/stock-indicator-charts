import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import Welcome from "./Welcome";
import * as api from "../api";
import { useKeyStatus } from "../useKeyStatus";

vi.mock("../api");
const mocked = vi.mocked(api);

const st = (dart: boolean): api.KeyStatus => ({ keys: { dart: { set: dart }, alphavantage: { set: false } } });

function Harness({ onClose }: { onClose: () => void }) {
  const keyStatus = useKeyStatus();
  return <Welcome keyStatus={keyStatus} onClose={onClose} />;
}

afterEach(() => vi.resetAllMocks());

test("start is disabled until a key is saved; later always works", async () => {
  mocked.getSettings.mockResolvedValue(st(false));
  const onClose = vi.fn();
  render(<Harness onClose={onClose} />);
  expect(screen.getByRole("button", { name: "시작하기" })).toBeDisabled();
  expect(screen.getByText(/하루 25회/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "나중에" }));
  expect(onClose).toHaveBeenCalledTimes(1);
});

test("saving a key through its fields enables start", async () => {
  mocked.getSettings.mockResolvedValue(st(false));
  mocked.saveKeys.mockResolvedValue(st(true));
  const onClose = vi.fn();
  render(<Harness onClose={onClose} />);
  await userEvent.type(screen.getByLabelText("DART 키 (한국 종목)"), "abc");
  await userEvent.click(screen.getAllByRole("button", { name: "저장" })[0]);
  const start = screen.getByRole("button", { name: "시작하기" });
  await screen.findByText("저장됨");
  expect(start).toBeEnabled();
  await userEvent.click(start);
  expect(onClose).toHaveBeenCalled();
});

test("shows disclaimer and both issuer links", async () => {
  mocked.getSettings.mockResolvedValue(st(false));
  render(<Harness onClose={() => {}} />);
  expect(screen.getByText(/투자 권유가 아닙니다/)).toBeInTheDocument();
  const links = screen.getAllByRole("link", { name: "발급 방법" });
  expect(links.map((l) => l.getAttribute("href"))).toEqual([
    "https://opendart.fss.or.kr/",
    "https://www.alphavantage.co/support/#api-key",
  ]);
  for (const l of links) {
    expect(l).toHaveAttribute("target", "_blank");
    expect(l).toHaveAttribute("rel", "noreferrer");
  }
});

test("a failed save keeps the typed value and shows the server error", async () => {
  mocked.getSettings.mockResolvedValue(st(false));
  mocked.saveKeys.mockRejectedValue(new Error("저장 실패"));
  render(<Harness onClose={() => {}} />);
  const input = screen.getByLabelText("DART 키 (한국 종목)");
  await userEvent.type(input, "abc");
  await userEvent.click(screen.getAllByRole("button", { name: "저장" })[0]);
  expect(await screen.findByText("저장 실패")).toBeInTheDocument();
  expect(input).toHaveValue("abc");
});
