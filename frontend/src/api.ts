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

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await (init ? fetch(url, init) : fetch(url));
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

export type KeyName = "dart" | "alphavantage";
export interface KeyStatus {
  keys: Record<KeyName, { set: boolean }>;
}
export interface AppInfo {
  app: string;
  version: string;
  packaged: boolean;
}

function sendJson<T>(method: "PUT" | "POST", url: string, body: unknown): Promise<T> {
  return request(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

export function getAppInfo(): Promise<AppInfo> {
  return request("/api/app");
}

export function getSettings(): Promise<KeyStatus> {
  return request("/api/settings");
}

export function saveKeys(keys: Partial<Record<KeyName, string | null>>): Promise<KeyStatus> {
  return sendJson("PUT", "/api/settings", { keys });
}

export async function shutdownApp(): Promise<void> {
  await sendJson("POST", "/api/shutdown", {});
}
