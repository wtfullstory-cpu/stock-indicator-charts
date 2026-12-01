import { useEffect, useRef } from "react";
import type { KeyStatus } from "../api";
import KeyFields from "./KeyFields";
import "./SettingsDialog.css";

export const DISCLAIMER = "투자 권유가 아닙니다. 데이터는 각자 발급받은 키로 출처에서 직접 받으며 정확성을 보장하지 않습니다.";

export default function Welcome({
  status, onStatus, onClose,
}: { status: KeyStatus | null; onStatus: (s: KeyStatus) => void; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const anySet = !!status && (status.keys.dart.set || status.keys.alphavantage.set);

  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="dialog__backdrop">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="welcome-title" tabIndex={-1} ref={ref}>
        <h2 id="welcome-title" className="dialog__title">처음 오셨네요</h2>
        <p className="dialog__text">종목을 검색해 주가와 재무 지표를 그래프로 비교해 보는 프로그램입니다.</p>
        <p className="dialog__text">
          한국 종목은 DART, 미국 종목은 Alpha Vantage에서 데이터를 받아 오므로 각각의 키가 필요합니다.
          둘 다 무료이며, Alpha Vantage는 하루 25회까지 요청할 수 있습니다.
        </p>
        <KeyFields status={status} onStatus={onStatus} />
        <p className="dialog__text dialog__disclaimer">{DISCLAIMER}</p>
        <div className="dialog__actions">
          <button type="button" onClick={onClose}>나중에</button>
          <button type="button" disabled={!anySet} onClick={onClose}>시작하기</button>
        </div>
      </div>
    </div>
  );
}
