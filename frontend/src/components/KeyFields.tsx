import { useState } from "react";
import { saveKeys } from "../api";
import type { KeyName, KeyStatus } from "../api";

const KEYS: { name: KeyName; label: string; help: string }[] = [
  { name: "dart", label: "DART 키 (한국 종목)", help: "https://opendart.fss.or.kr/" },
  { name: "alphavantage", label: "Alpha Vantage 키 (미국 종목)", help: "https://www.alphavantage.co/support/#api-key" },
];

function KeyRow({
  name, label, help, isSet, onStatus,
}: {
  name: KeyName; label: string; help: string; isSet: boolean | null; onStatus: (s: KeyStatus) => void;
}) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = `key-${name}`;

  async function run(keys: Partial<Record<KeyName, string | null>>, clear: boolean) {
    setBusy(true);
    setError(null);
    try {
      const status = await saveKeys(keys);
      if (clear) setValue("");
      onStatus(status);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="key-row">
      <div className="key-row__head">
        <label className="key-row__label" htmlFor={id}>{label}</label>
        <span className={`key-row__status${isSet ? " key-row__status--set" : ""}`}>
          {isSet === null ? "" : isSet ? "저장됨" : "없음"}
        </span>
        <a className="key-row__help" href={help} target="_blank" rel="noreferrer">발급 방법</a>
      </div>
      <div className="key-row__controls">
        <input
          id={id}
          className="key-row__input"
          type="password"
          autoComplete="off"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button type="button" disabled={busy || value.trim() === ""} onClick={() => run({ [name]: value }, true)}>저장</button>
        {isSet && (
          <button type="button" disabled={busy} onClick={() => run({ [name]: null }, false)}>삭제</button>
        )}
      </div>
      {error && <p className="key-row__error" role="alert">{error}</p>}
    </div>
  );
}

export default function KeyFields({ status, onStatus }: { status: KeyStatus | null; onStatus: (s: KeyStatus) => void }) {
  return (
    <div className="key-fields">
      {KEYS.map((k) => (
        <KeyRow key={k.name} {...k} isSet={status ? status.keys[k.name].set : null} onStatus={onStatus} />
      ))}
    </div>
  );
}
