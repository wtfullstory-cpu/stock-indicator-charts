import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getSecurity, getSeries, getStatus } from "../api";
import type { IndicatorInfo, Market, SecurityRef, Status } from "../api";
import { buildChart, indicatorColor, panelRange, periodStart } from "../chartOption";
import type { Period } from "../chartOption";
import EChart from "./EChart";
import "./ChartPanel.css";

export interface PanelState {
  id: string;
  market: Market;
  code: string;
  name: string;
  period: Period;
  indicators: string[];
  start?: string;
  end?: string;
}

interface Props {
  panel: PanelState;
  onChange: (p: PanelState) => void;
  onClose: () => void;
  /** Changes when an API key is saved or deleted; reloads the security info. */
  revision?: number;
}

interface Info {
  security: SecurityRef;
  indicators: IndicatorInfo[];
  status: Status;
}
interface Data {
  dates: string[];
  series: Record<string, (number | null)[]>;
}

const PERIODS: { id: Period; label: string }[] = [
  { id: "1Y", label: "1년" },
  { id: "3Y", label: "3년" },
  { id: "5Y", label: "5년" },
  { id: "10Y", label: "10년" },
  { id: "ALL", label: "전체" },
];

const LOADING = "데이터를 받아오는 중입니다. 처음 여는 종목은 수십 초 걸릴 수 있습니다.";
const BAD_RANGE = "시작일이 종료일보다 늦습니다";
const EMPTY_RANGE = "이 기간에는 표시할 데이터가 없습니다";
const UNAVAILABLE ="이 종목은 계산할 수 없는 지표입니다";

function pad(n: number): string {
  return String(n).padStart(2, "0");
}
function formatUpdated(iso: string): string {
  const d = new Date(iso);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export default function ChartPanel({ panel, onChange, onClose, revision = 0 }: Props) {
  const [info, setInfo] = useState<Info | null>(null);
  const [infoError, setInfoError] = useState<string | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [data, setData] = useState<Data | null>(null);
  const [dataError, setDataError] = useState<string | null>(null);
  const [infoKey, setInfoKey] = useState(0);
  const [seriesKey, setSeriesKey] = useState(0);

  const mounted = useRef(true);
  const reqId = useRef(0);
  const panelRef = useRef(panel);
  panelRef.current = panel;
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // Load security info on open.
  const { market, code } = panel;
  useEffect(() => {
    let cancelled = false;
    setInfoError(null);
    getSecurity(market, code).then(
      (r) => {
        if (cancelled) return;
        setInfo(r);
        setStatus(r.status);
      },
      (e) => {
        if (!cancelled) setInfoError(message(e));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [market, code, infoKey, revision]);

  // Effective indicators: drop unavailable ones. When none of the selection is
  // available, display per / price for now without overwriting the saved selection.
  const { effective, fallback } = useMemo(() => {
    if (!info || !info.status.loaded) return { effective: panel.indicators, fallback: false };
    const ok = new Set(info.indicators.filter((i) => i.available).map((i) => i.id));
    const kept = panel.indicators.filter((id) => ok.has(id));
    if (kept.length === 0 && panel.indicators.length > 0) {
      const shown = ok.has("per") ? ["per"] : ok.has("price") ? ["price"] : panel.indicators;
      return { effective: shown, fallback: true };
    }
    return { effective: kept, fallback: false };
  }, [info, panel.indicators]);
  const effectiveKey = effective.join(",");
  const noData =
    info !== null &&
    effective.length > 0 &&
    (!info.status.loaded || !effective.some((id) => info.indicators.some((i) => i.id === id && i.available)));

  // Save the selection with unavailable indicators dropped (never the display-only fallback).
  useEffect(() => {
    if (info && !fallback && effectiveKey !== panelRef.current.indicators.join(",")) {
      onChangeRef.current({ ...panelRef.current, indicators: effective });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info, effectiveKey, fallback]);

  const custom = panel.period === "CUSTOM";
  const badRange = custom && !!panel.start && !!panel.end && panel.start > panel.end;

  // Fetch series.
  useEffect(() => {
    if (!info || noData || effective.length === 0 || badRange) return;
    const id = ++reqId.current;
    setDataError(null);
    const range = panelRange(panel, new Date());
    getSeries(market, code, effective, range.start, range.end).then(
      (r) => {
        if (mounted.current && id === reqId.current) setData(r);
      },
      (e) => {
        if (mounted.current && id === reqId.current) setDataError(message(e));
      },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info, noData, market, code, panel.period, panel.start, panel.end, badRange, effectiveKey, seriesKey]);

  // Poll while refreshing.
  const refreshing = status?.refreshing ?? false;
  useEffect(() => {
    if (!refreshing) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      timer = setTimeout(() => {
        getStatus(market, code).then(
          (s) => {
            if (cancelled) return;
            setStatus(s);
            if (s.refreshing) tick();
            else setInfoKey((k) => k + 1);
          },
          () => {
            if (!cancelled) tick();
          },
        );
      }, 2000);
    };
    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [refreshing, market, code]);

  const selected = useMemo(
    () => (info ? info.indicators.filter((i) => effective.includes(i.id)) : []),
    [info, effective],
  );
  const model = useMemo(() => {
    if (!info || !data || selected.length === 0) return null;
    return buildChart(
      data.dates,
      data.series,
      selected,
      info.security.currency,
      info.indicators.map((i) => i.id),
    );
  }, [info, data, selected]);

  // Nothing to draw: no dates in the range, or no value for any selected indicator.
  const emptyRange =
    data !== null &&
    selected.length > 0 &&
    !selected.some((i) => (data.series[i.id] ?? []).some((v) => v !== null && v !== undefined));

  const shownStart = custom
    ? (panel.start ?? "")
    : (periodStart(panel.period, new Date()) ?? data?.dates[0] ?? "");
  const shownEnd = custom ? (panel.end ?? "") : localToday();
  // Browsers fire onChange with intermediate values while typing ("0002-01-02") and allow 5-digit years.
  const validDate = (v: string) => /^\d{4}-\d{2}-\d{2}$/.test(v) && Number(v.slice(0, 4)) >= 1900;
  const editStart = (v: string) => {
    if (!validDate(v) || !shownEnd) return;
    onChange({ ...panel, period: "CUSTOM", start: v, end: shownEnd });
  };
  const editEnd = (v: string) => {
    if (!validDate(v) || !shownStart) return;
    onChange({ ...panel, period: "CUSTOM", start: shownStart, end: v });
  };

  const allIds = useMemo(() => (info ? info.indicators.map((i) => i.id) : []), [info]);

  const toggle = useCallback(
    (id: string) => {
      if (!info) return;
      const set = new Set(effective);
      if (set.has(id)) set.delete(id);
      else set.add(id);
      onChange({ ...panel, indicators: info.indicators.map((i) => i.id).filter((i) => set.has(i)) });
    },
    [info, effective, onChange, panel],
  );

  let statusText = "";
  let statusError = false;
  if (status) {
    // "저장된 데이터 없음" only when nothing is loaded; loaded prices with a failed
    // fundamentals fetch and no successful update yet say so instead.
    const updated = status.updated_at
      ? `마지막 갱신 ${formatUpdated(status.updated_at)}`
      : status.loaded
        ? "재무 데이터 갱신 실패"
        : "저장된 데이터 없음";
    if (status.error) {
      statusText = `${status.error} · ${updated}`;
      statusError = true;
    } else if (status.updated_at) {
      statusText = updated;
    }
  }
  const excludedText =
    model && model.excluded.length > 0
      ? `${model.excluded.join(", ")}: 이 기간에 양수 값이 없어 변화율로 표시할 수 없습니다`
      : "";

  let body;
  if (infoError) {
    body = (
      <div>
        {infoError}
        <button className="chart-panel__retry" onClick={() => setInfoKey((k) => k + 1)}>
          다시 시도
        </button>
      </div>
    );
  } else if (!info) {
    body = <div>{LOADING}</div>;
  } else if (noData) {
    body = (
      <div>
        {status?.error ?? info.status.error ?? "데이터가 없습니다"}
        <button className="chart-panel__retry" onClick={() => setInfoKey((k) => k + 1)}>
          다시 시도
        </button>
      </div>
    );
  } else if (effective.length === 0) {
    body = <div>지표를 선택해 주세요</div>;
  } else if (badRange) {
    body = <div>{BAD_RANGE}</div>;
  } else if (dataError) {
    body = (
      <div>
        {dataError}
        <button className="chart-panel__retry" onClick={() => setSeriesKey((k) => k + 1)}>
          다시 시도
        </button>
      </div>
    );
  } else if (emptyRange) {
    body = <div>{EMPTY_RANGE}</div>;
  } else if (model) {
    body = <EChart option={model.option} />;
  } else {
    body = <div>{LOADING}</div>;
  }

  return (
    <section className="chart-panel" aria-label={`${panel.name} 그래프`}>
      <div className="chart-panel__head">
        <span className="chart-panel__title">{panel.name}</span>
        <span className="chart-panel__code">{panel.code}</span>
        <button className="chart-panel__close" aria-label="닫기" onClick={onClose}>
          ×
        </button>
      </div>
      <div className="chart-panel__periods">
        {PERIODS.map((p) => (
          <button
            key={p.id}
            className="chart-panel__period"
            aria-pressed={panel.period === p.id}
            onClick={() => onChange({ ...panel, period: p.id })}
          >
            {p.label}
          </button>
        ))}
      </div>
      <div className="chart-panel__dates">
        <label>
          시작일
          <input type="date" min="1900-01-01" max="9999-12-31" value={shownStart} onChange={(e) => editStart(e.target.value)} />
        </label>
        <label>
          종료일
          <input type="date" min="1900-01-01" max="9999-12-31" value={shownEnd} onChange={(e) => editEnd(e.target.value)} />
        </label>
      </div>
      <div className="chart-panel__indicators">
        {(info?.indicators ?? []).map((ind) => {
          const checked = effective.includes(ind.id);
          const cls = [
            "chart-panel__indicator",
            checked ? "chart-panel__indicator--on" : "",
            ind.available ? "" : "chart-panel__indicator--disabled",
          ].join(" ");
          return (
            <label key={ind.id} className={cls} title={ind.available ? undefined : UNAVAILABLE}>
              <input
                type="checkbox"
                checked={checked}
                disabled={!ind.available}
                onChange={() => toggle(ind.id)}
              />
              <span
                className="chart-panel__swatch"
                style={{ backgroundColor: indicatorColor(ind.id, allIds) }}
                aria-hidden="true"
              />
              {ind.label}
            </label>
          );
        })}
      </div>
      <div className="chart-panel__chart">{body}</div>
      <div className={`chart-panel__status${statusError ? " chart-panel__status--error" : ""}`}>
        {[statusText, excludedText].filter(Boolean).join(" | ")}
      </div>
    </section>
  );
}
