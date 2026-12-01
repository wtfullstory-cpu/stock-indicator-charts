import math
from datetime import date, datetime, timezone
from typing import Callable

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app import __version__
from app.calc.indicators import INDICATORS
from app.config import Settings
from app.keys import KEY_NAMES, KeyStore, KeyStoreError, resolve_keys
from app.models import Security
from app.service import Status, StockService

_NOT_FOUND = "종목을 찾을 수 없습니다."
_BLANK_KEY = "키 값이 비어 있습니다."
_BAD_BODY = "요청 형식이 올바르지 않습니다."


def _clean(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return value


def _iso(at: datetime | None) -> str | None:
    if at is None:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(timezone.utc).isoformat()


def _status_json(st: Status, refreshing: bool | None = None) -> dict:
    return {
        "loaded": st.loaded,
        "refreshing": st.refreshing if refreshing is None else refreshing,
        "updated_at": _iso(st.updated_at),
        "error": st.error,
    }


def _security_json(sec: Security) -> dict:
    return {
        "market": sec.market,
        "code": sec.code,
        "name": sec.name,
        "currency": sec.currency,
    }


def build_router(get_service: Callable[[], StockService]) -> APIRouter:
    router = APIRouter(prefix="/api")

    def find(market: str, code: str) -> tuple[StockService, Security]:
        if market not in ("KR", "US"):
            raise HTTPException(422, "시장은 KR 또는 US여야 합니다.")
        code = code.upper() if market == "US" else code
        service = get_service()
        sec = service.get_security(market, code)
        if sec is None:
            raise HTTPException(404, _NOT_FOUND)
        return service, sec

    @router.get("/search")
    def search(q: str = ""):
        results, notice = get_service().search(q)
        return {"results": [_security_json(s) for s in results], "notice": notice}

    @router.get("/securities/{market}/{code}")
    def detail(market: str, code: str, background: BackgroundTasks):
        service, sec = find(market, code)
        service.ensure_loaded(sec)
        st = service.status(sec)
        refreshing = st.refreshing
        if st.loaded:
            availability = {m.id: ok for m, ok in service.indicators(sec)}
            if service.needs_refresh(sec):
                background.add_task(service.refresh, sec)
                refreshing = True
        else:
            availability = {}
        return {
            "security": _security_json(sec),
            "indicators": [
                {
                    "id": m.id,
                    "label": m.label,
                    "unit": m.unit,
                    "available": availability.get(m.id, False),
                }
                for m in INDICATORS
            ],
            "status": _status_json(st, refreshing),
        }

    @router.get("/securities/{market}/{code}/status")
    def status(market: str, code: str):
        service, sec = find(market, code)
        return _status_json(service.status(sec))

    @router.get("/securities/{market}/{code}/series")
    def series(
        market: str,
        code: str,
        ids: str = Query(""),
        start: str | None = None,
        end: str | None = None,
    ):
        wanted = [i.strip() for i in ids.split(",") if i.strip()]
        if not wanted:
            raise HTTPException(422, "지표를 하나 이상 지정해 주세요.")
        known = {m.id for m in INDICATORS}
        for i in wanted:
            if i not in known:
                raise HTTPException(422, f"알 수 없는 지표입니다: {i}")
        start_day: date | None = None
        if start:
            try:
                start_day = date.fromisoformat(start)
            except ValueError:
                raise HTTPException(422, "시작일은 YYYY-MM-DD 형식이어야 합니다.")
        end_day: date | None = None
        if end:
            try:
                end_day = date.fromisoformat(end)
            except ValueError:
                raise HTTPException(422, "종료일은 YYYY-MM-DD 형식이어야 합니다.")
        if start_day is not None and end_day is not None and start_day > end_day:
            raise HTTPException(422, "시작일이 종료일보다 늦습니다.")
        service, sec = find(market, code)
        res = service.series(sec, wanted, start_day, end_day)
        return JSONResponse(
            {
                "dates": [d.isoformat() for d in res.dates],
                "series": {
                    k: [_clean(v) for v in vals] for k, vals in res.series.items()
                },
            }
        )

    return router


def build_settings_router(
    get_service: Callable[[], StockService],
    get_store: Callable[[], KeyStore],
    get_settings: Callable[[], Settings],
    make_fundamentals: Callable[[dict[str, str | None]], dict],
    packaged: bool,
) -> APIRouter:
    router = APIRouter(prefix="/api")

    def keys_json() -> dict:
        resolved = resolve_keys(get_settings(), get_store())
        return {"keys": {name: {"set": bool(resolved[name])} for name in KEY_NAMES}}

    @router.get("/app")
    def app_info():
        return {"app": "stock-indicator-charts", "version": __version__, "packaged": packaged}

    @router.get("/settings")
    def read_settings():
        return keys_json()

    def apply(changes: dict[str, str | None]) -> None:
        store = get_store()
        failure: KeyStoreError | None = None
        wrote = False
        try:
            for name, value in changes.items():
                if value is None:
                    store.delete(name)
                else:
                    store.set(name, value)
                wrote = True
        except KeyStoreError as exc:
            failure = exc
        if wrote:
            # keep running providers in line with what is stored, even after a partial failure
            get_service().set_fundamentals(
                make_fundamentals(resolve_keys(get_settings(), store))
            )
        if failure is not None:
            raise HTTPException(503, str(failure))

    @router.put("/settings")
    async def write_settings(request: Request):
        # Parsed by hand: FastAPI's default 422 would echo the submitted input (key values).
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(422, _BAD_BODY) from None
        keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(keys, dict) or not keys:
            raise HTTPException(422, _BAD_BODY)
        changes: dict[str, str | None] = {}
        for name, value in keys.items():
            if name not in KEY_NAMES:
                raise HTTPException(422, f"알 수 없는 키입니다: {name}")
            if value is None:
                changes[name] = None
            elif isinstance(value, str) and value.strip():
                changes[name] = value.strip()
            else:
                raise HTTPException(422, _BLANK_KEY)
        await run_in_threadpool(apply, changes)
        return keys_json()

    return router
