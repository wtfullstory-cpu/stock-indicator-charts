from app.models import Quarter, RawPeriod

_FLOW = ("revenue", "operating_income", "net_income", "operating_cash_flow", "capex")


def _as_quarter(p: RawPeriod, **flow: float | None) -> Quarter:
    vals = {f: getattr(p, f) for f in _FLOW}
    vals.update(flow)
    return Quarter(
        period_end=p.period_end,
        filed=p.filed,
        equity=p.equity,
        total_equity=p.total_equity,
        total_liabilities=p.total_liabilities,
        **vals,
    )


def to_quarters(raw: list[RawPeriod]) -> list[Quarter]:
    """Filing-level periods -> standalone quarters, ascending by period_end."""
    best: dict[tuple[int, str], RawPeriod] = {}
    for p in raw:
        key = (p.fiscal_year, p.kind)
        if key not in best or p.filed < best[key].filed:
            best[key] = p

    out: list[Quarter] = []
    for (fy, kind), p in best.items():
        if kind != "FY":
            out.append(_as_quarter(p))
            continue
        qs = [best.get((fy, k)) for k in ("Q1", "Q2", "Q3")]
        if any(q is None for q in qs):
            continue
        flow: dict[str, float | None] = {}
        for f in _FLOW:
            parts = [getattr(q, f) for q in qs]
            total = getattr(p, f)
            flow[f] = None if total is None or any(v is None for v in parts) else total - sum(parts)
        out.append(_as_quarter(p, **flow))
    out.sort(key=lambda q: q.period_end)
    return out
