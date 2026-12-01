import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import SettingsDialog from "./SettingsDialog";
import * as api from "../api";

vi.mock("../api");
const mocked = vi.mocked(api);

const status = (dart: boolean, av = false): api.KeyStatus => ({ keys: { dart: { set: dart }, alphavantage: { set: av } } });

function setup(s = status(false), packaged = false) {
  mocked.getSettings.mockResolvedValue(s);
  mocked.getAppInfo.mockResolvedValue({ app: "stock-indicator-charts", version: "0.1.0", packaged });
  const onClose = vi.fn();
  const onShowWelcome = vi.fn();
  render(<SettingsDialog onClose={onClose} onShowWelcome={onShowWelcome} />);
  return { onClose, onShowWelcome };
}

afterEach(() => vi.resetAllMocks());

test("shows status per key and version; links to issuer", async () => {
  setup(status(true));
  expect(await screen.findByText("저장됨")).toBeInTheDocument();
  expect(screen.getByText("없음")).toBeInTheDocument();
  expect(await screen.findByText("버전 0.1.0")).toBeInTheDocument();
  const links = screen.getAllByRole("link", { name: "발급 방법" });
  expect(links[0]).toHaveAttribute("href", "https://opendart.fss.or.kr/");
  expect(links[1]).toHaveAttribute("href", "https://www.alphavantage.co/support/#api-key");
  for (const l of links) {
    expect(l).toHaveAttribute("target", "_blank");
    expect(l).toHaveAttribute("rel", "noreferrer");
  }
  expect(screen.getByRole("dialog", { name: "설정" })).toHaveFocus();
});

test("input is a password field, empty even when key is set; save disabled when blank", async () => {
  setup(status(true));
  await screen.findByText("저장됨");
  const input = screen.getByLabelText("DART 키 (한국 종목)");
  expect(input).toHaveAttribute("type", "password");
  expect(input).toHaveValue("");
  expect(screen.getAllByRole("button", { name: "저장" })[0]).toBeDisabled();
});

test("save sends key, clears input, shows saved", async () => {
  setup();
  mocked.saveKeys.mockResolvedValue(status(true));
  await screen.findByText("버전 0.1.0");
  const input = screen.getByLabelText("DART 키 (한국 종목)");
  await userEvent.type(input, "abc");
  await userEvent.click(screen.getAllByRole("button", { name: "저장" })[0]);
  await screen.findByText("저장됨");
  expect(mocked.saveKeys).toHaveBeenCalledWith({ dart: "abc" });
  expect(input).toHaveValue("");
});

test("delete sends null", async () => {
  setup(status(true));
  mocked.saveKeys.mockResolvedValue(status(false));
  await userEvent.click(await screen.findByRole("button", { name: "삭제" }));
  expect(mocked.saveKeys).toHaveBeenCalledWith({ dart: null });
  await waitFor(() => expect(screen.queryByRole("button", { name: "삭제" })).not.toBeInTheDocument());
});

test("server error shown under key", async () => {
  setup();
  mocked.saveKeys.mockRejectedValue(new Error("보안 저장소를 사용할 수 없습니다"));
  await screen.findByText("버전 0.1.0");
  await userEvent.type(screen.getByLabelText("DART 키 (한국 종목)"), "abc");
  await userEvent.click(screen.getAllByRole("button", { name: "저장" })[0]);
  expect(await screen.findByText("보안 저장소를 사용할 수 없습니다")).toBeInTheDocument();
});

test("shutdown button hidden when not packaged", async () => {
  setup();
  await screen.findByText("버전 0.1.0");
  expect(screen.queryByRole("button", { name: "프로그램 종료" })).not.toBeInTheDocument();
});

test("shutdown when packaged shows closed message", async () => {
  setup(status(false), true);
  mocked.shutdownApp.mockResolvedValue();
  await userEvent.click(await screen.findByRole("button", { name: "프로그램 종료" }));
  expect(await screen.findByText("프로그램을 종료했습니다. 이 창을 닫아 주세요.")).toBeInTheDocument();
});

test("close button, Escape and welcome button", async () => {
  const { onClose, onShowWelcome } = setup();
  await screen.findByText("버전 0.1.0");
  await userEvent.click(screen.getByRole("button", { name: "닫기" }));
  expect(onClose).toHaveBeenCalledTimes(1);
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledTimes(2);
  await userEvent.click(screen.getByRole("button", { name: "처음 안내 다시 보기" }));
  expect(onShowWelcome).toHaveBeenCalled();
});

test("load failure shows error text", async () => {
  mocked.getSettings.mockRejectedValue(new Error("서버에 연결하지 못했습니다."));
  mocked.getAppInfo.mockRejectedValue(new Error("서버에 연결하지 못했습니다."));
  render(<SettingsDialog onClose={() => {}} onShowWelcome={() => {}} />);
  expect((await screen.findAllByText("서버에 연결하지 못했습니다.")).length).toBeGreaterThan(0);
});
