import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import Welcome from "./Welcome";
import type { KeyStatus } from "../api";

vi.mock("../api");

const st = (dart: boolean): KeyStatus => ({ keys: { dart: { set: dart }, alphavantage: { set: false } } });

test("start is disabled until a key is saved; later always works", async () => {
  const onClose = vi.fn();
  const { rerender } = render(<Welcome status={st(false)} onStatus={() => {}} onClose={onClose} />);
  expect(screen.getByRole("button", { name: "시작하기" })).toBeDisabled();
  expect(screen.getByText(/하루 25회/)).toBeInTheDocument();
  expect(screen.getByLabelText("DART 키 (한국 종목)")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "나중에" }));
  expect(onClose).toHaveBeenCalledTimes(1);
  rerender(<Welcome status={st(true)} onStatus={() => {}} onClose={onClose} />);
  await userEvent.click(screen.getByRole("button", { name: "시작하기" }));
  expect(onClose).toHaveBeenCalledTimes(2);
});
