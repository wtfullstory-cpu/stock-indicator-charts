export type Market = "KR" | "US";
export type Unit = "price" | "ratio" | "percent" | "amount" | "per_share";

export interface SecurityRef {
  market: Market;
  code: string;
  name: string;
  currency: "KRW" | "USD";
}
export interface IndicatorInfo {
  id: string;
  label: string;
  unit: Unit;
  available: boolean;
}
export interface Status {
  loaded: boolean;
  refreshing: boolean;
  updated_at: string | null;
  error: string | null;
}

const CONNECT_ERROR = "서버에 연결하지 못했습니다.";

async function request<T>(url: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url);
  } catch {
    throw new Error(CONNECT_ERROR);
  }
  if (!res.ok) {
    let detail: unknown;
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail;
    } catch {
      detail = undefined;
    }
    throw new Error(typeof detail === "string" && detail ? detail : CONNECT_ERROR);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;

export function searchSecurities(q: string): Promise<{ results: SecurityRef[]; notice: string | null }> {
  return request(`/api/search?q=${enc(q)}`);
}

export function getSecurity(
  market: Market,
  code: string,
): Promise<{ security: SecurityRef; indicators: IndicatorInfo[]; status: Status }> {
  return request(`/api/securities/${enc(market)}/${enc(code)}`);
}

export function getStatus(market: Market, code: string): Promise<Status> {
  return request(`/api/securities/${enc(market)}/${enc(code)}/status`);
}

export function getSeries(
  market: Market,
  code: string,
  ids: string[],
  start: string | null,
  end: string | null = null,
): Promise<{ dates: string[]; series: Record<string, (number | null)[]> }> {
  let url = `/api/securities/${enc(market)}/${enc(code)}/series?ids=${enc(ids.join(","))}`;
  if (start !== null) url += `&start=${enc(start)}`;
  if (end !== null) url += `&end=${enc(end)}`;
  return request(url);
}
