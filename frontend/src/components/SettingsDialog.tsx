import { useEffect, useState } from "react";
import { getAppInfo, shutdownApp } from "../api";
import type { AppInfo } from "../api";
import type { KeyStatusApi } from "../useKeyStatus";
import { useDialog } from "../useDialog";
import KeyFields from "./KeyFields";
import "./SettingsDialog.css";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function SettingsDialog({
  keyStatus, onClose, onShowWelcome,
}: { keyStatus: KeyStatusApi; onClose: () => void; onShowWelcome: () => void }) {
  const { status, load, save } = keyStatus;
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [closed, setClosed] = useState(false);
  const [quitting, setQuitting] = useState(false);
  const ref = useDialog(onClose);

  useEffect(() => {
    let alive = true;
    if (!status) void load();
    getAppInfo().then((i) => alive && setInfo(i), (e) => alive && setError(msg(e)));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function quit() {
    setQuitting(true);
    try {
      await shutdownApp();
      setClosed(true);
    } catch (e) {
      setError(msg(e));
    } finally {
      setQuitting(false);
    }
  }

  return (
    <div className="dialog__backdrop">
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title" tabIndex={-1} ref={ref}>
        <div className="dialog__head">
          <h2 id="settings-title" className="dialog__title">설정</h2>
          <button type="button" onClick={onClose}>닫기</button>
        </div>
        {(error || (!status && keyStatus.error)) && <p className="dialog__error" role="alert">{error ?? keyStatus.error}</p>}
        {closed ? (
          <p role="status">프로그램을 종료했습니다. 이 창을 닫아 주세요.</p>
        ) : (
          <>
            <KeyFields status={status} save={save} />
            <div className="dialog__foot">
              {info && <span className="dialog__version">버전 {info.version}</span>}
              <button type="button" onClick={onShowWelcome}>처음 안내 다시 보기</button>
              {info?.packaged && <button type="button" disabled={quitting} onClick={quit}>프로그램 종료</button>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
