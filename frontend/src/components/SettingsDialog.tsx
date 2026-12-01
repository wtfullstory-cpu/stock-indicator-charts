import { useEffect, useRef, useState } from "react";
import { getAppInfo, getSettings, shutdownApp } from "../api";
import type { AppInfo, KeyStatus } from "../api";
import KeyFields from "./KeyFields";
import "./SettingsDialog.css";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function SettingsDialog({ onClose, onShowWelcome }: { onClose: () => void; onShowWelcome: () => void }) {
  const [status, setStatus] = useState<KeyStatus | null>(null);
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [closed, setClosed] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    let alive = true;
    getSettings().then((s) => alive && setStatus(s), (e) => alive && setError(msg(e)));
    getAppInfo().then((i) => alive && setInfo(i), (e) => alive && setError(msg(e)));
    return () => {
      alive = false;
    };
  }, []);

  async function quit() {
    try {
      await shutdownApp();
      setClosed(true);
    } catch (e) {
      setError(msg(e));
    }
  }

  return (
    <div className="dialog__backdrop">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title" tabIndex={-1} ref={ref}>
        <div className="dialog__head">
          <h2 id="settings-title" className="dialog__title">설정</h2>
          <button type="button" onClick={onClose}>닫기</button>
        </div>
        {error && <p className="dialog__error" role="alert">{error}</p>}
        {closed ? (
          <p>프로그램을 종료했습니다. 이 창을 닫아 주세요.</p>
        ) : (
          <>
            <KeyFields status={status} onStatus={setStatus} />
            <div className="dialog__foot">
              {info && <span className="dialog__version">버전 {info.version}</span>}
              <button type="button" onClick={onShowWelcome}>처음 안내 다시 보기</button>
              {info?.packaged && <button type="button" onClick={quit}>프로그램 종료</button>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
