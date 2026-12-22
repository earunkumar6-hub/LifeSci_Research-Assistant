"""AI usage meter: actual token accounting, cost estimates, budgets and alerts."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from backend.config import MODEL_PRICING, get_settings
from backend.models.database import AIUsageLog, Budget, SessionLocal


def estimate_cost(model: str, input_tokens: int, cached: int, output_tokens: int) -> float:
    """Estimate only. Reasoning tokens are billed as output tokens and are already included in output_tokens."""
    price = MODEL_PRICING.get(model)
    if not price:
        return 0.0
    uncached = max(input_tokens - cached, 0)
    return round((uncached * price["input"] + cached * price["cached_input"] + output_tokens * price["output"]) / 1_000_000, 6)


def get_budget(db) -> Budget:
    b = db.get(Budget, 1)
    if not b:
        s = get_settings()
        b = Budget(
            id=1,
            monthly_budget_usd=s.MONTHLY_BUDGET_USD,
            project_budget_usd=s.PROJECT_BUDGET_USD,
            daily_token_limit=s.DAILY_TOKEN_LIMIT,
            per_request_token_limit=s.PER_REQUEST_TOKEN_LIMIT,
            warning_threshold_percent=s.WARNING_THRESHOLD_PERCENT,
            hard_stop_threshold_percent=s.HARD_STOP_THRESHOLD_PERCENT,
        )
        db.add(b)
        db.commit()
    return b


def budget_dict(b: Budget) -> dict:
    return {c: getattr(b, c) for c in (
        "monthly_budget_usd", "project_budget_usd", "daily_token_limit",
        "per_request_token_limit", "warning_threshold_percent", "hard_stop_threshold_percent")}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _month_start() -> datetime:
    n = _now()
    return n.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _day_start() -> datetime:
    return _now().replace(hour=0, minute=0, second=0, microsecond=0)


def _sum(db, col, *filters):
    return db.query(func.coalesce(func.sum(col), 0)).filter(*filters).scalar()


def check_budget(project_id: str | None, estimated_tokens: int) -> tuple[bool, str]:
    """Called before each AI request. Returns (allowed, reason)."""
    with SessionLocal() as db:
        b = get_budget(db)
        stop = b.hard_stop_threshold_percent / 100
        if estimated_tokens > b.per_request_token_limit:
            return False, f"Request (~{estimated_tokens} tokens) exceeds per-request limit {b.per_request_token_limit}"
        month_cost = _sum(db, AIUsageLog.estimated_cost_usd, AIUsageLog.created_at >= _month_start())
        if month_cost >= b.monthly_budget_usd * stop:
            return False, "Monthly AI budget reached"
        if project_id:
            proj_cost = _sum(db, AIUsageLog.estimated_cost_usd, AIUsageLog.project_id == project_id)
            if proj_cost >= b.project_budget_usd * stop:
                return False, "Project AI budget reached"
        day_tokens = _sum(db, AIUsageLog.total_tokens, AIUsageLog.created_at >= _day_start())
        if day_tokens + estimated_tokens > b.daily_token_limit:
            return False, "Daily token limit reached"
    return True, ""


def record(**fields) -> None:
    with SessionLocal() as db:
        db.add(AIUsageLog(**fields))
        db.commit()


def _filtered(db, f: dict):
    q = db.query(AIUsageLog)
    if f.get("start"):
        q = q.filter(AIUsageLog.created_at >= f["start"])
    if f.get("end"):
        q = q.filter(AIUsageLog.created_at < f["end"] + timedelta(days=1))
    for key in ("project_id", "model", "operation", "provider"):
        if f.get(key):
            q = q.filter(getattr(AIUsageLog, key) == f[key])
    return q


def _totals(rows) -> dict:
    t = {k: 0 for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")}
    cost = 0.0
    for r in rows:
        for k in t:
            t[k] += getattr(r, k) or 0
        cost += r.estimated_cost_usd or 0
    t["estimated_cost_usd"] = round(cost, 6)
    t["requests"] = len(rows)
    t["cached_token_percentage"] = round(100 * t["cached_input_tokens"] / t["input_tokens"], 2) if t["input_tokens"] else 0
    return t


def summary(db, f: dict) -> dict:
    rows = _filtered(db, f).order_by(AIUsageLog.created_at).all()
    now = _now()

    def since(dt):
        return sum(r.total_tokens or 0 for r in rows if _aware(r.created_at) >= dt)

    by_op = group(rows, "operation")
    top = max(by_op, key=lambda x: x["total_tokens"])["key"] if by_op else None
    return {
        **_totals(rows),
        "current_request_tokens": rows[-1].total_tokens if rows else 0,
        "today_tokens": since(_day_start()),
        "this_week_tokens": since(now - timedelta(days=7)),
        "this_month_tokens": since(_month_start()),
        "top_operation": top,
        "failed_requests": sum(1 for r in rows if r.status != "success"),
        "note": "Costs are estimates based on configured model pricing.",
    }


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def group(rows, attr: str) -> list[dict]:
    buckets = defaultdict(list)
    for r in rows:
        key = _aware(r.created_at).strftime("%Y-%m-%d" if attr == "day" else "%Y-%m") if attr in ("day", "month") else getattr(r, attr)
        buckets[key or "unknown"].append(r)
    return [{"key": k, **_totals(v)} for k, v in sorted(buckets.items())]


def grouped(db, f: dict, attr: str) -> list[dict]:
    return group(_filtered(db, f).all(), attr)


def logs(db, f: dict) -> list[dict]:
    rows = _filtered(db, f).order_by(AIUsageLog.created_at.desc()).all()
    return [{c.name: getattr(r, c.name) for c in AIUsageLog.__table__.columns} for r in rows]


def budget_status(db) -> dict:
    b = get_budget(db)
    month_cost = _sum(db, AIUsageLog.estimated_cost_usd, AIUsageLog.created_at >= _month_start())
    day_tokens = _sum(db, AIUsageLog.total_tokens, AIUsageLog.created_at >= _day_start())
    alerts = []
    warn, stop = b.warning_threshold_percent, b.hard_stop_threshold_percent

    def pct(used, limit):
        return round(100 * used / limit, 1) if limit else 0

    m_pct = pct(month_cost, b.monthly_budget_usd)
    if m_pct >= stop:
        alerts.append({"type": "100_percent_monthly_budget", "message": f"Monthly budget exhausted ({m_pct}%)"})
    elif m_pct >= warn:
        alerts.append({"type": "80_percent_monthly_budget", "message": f"Monthly budget at {m_pct}%"})

    projects = []
    for pid, cost in db.query(AIUsageLog.project_id, func.sum(AIUsageLog.estimated_cost_usd)).group_by(AIUsageLog.project_id):
        if not pid:
            continue
        p_pct = pct(cost or 0, b.project_budget_usd)
        projects.append({"project_id": pid, "cost_usd": round(cost or 0, 6), "percent": p_pct})
        if p_pct >= stop:
            alerts.append({"type": "100_percent_project_budget", "project_id": pid, "message": f"Project budget exhausted ({p_pct}%)"})
        elif p_pct >= warn:
            alerts.append({"type": "80_percent_project_budget", "project_id": pid, "message": f"Project budget at {p_pct}%"})

    recent = db.query(AIUsageLog).filter(AIUsageLog.created_at >= _now() - timedelta(hours=24)).all()
    for r in recent:
        if (r.total_tokens or 0) >= b.per_request_token_limit * warn / 100:
            alerts.append({"type": "unusually_high_token_request", "request_id": r.request_id,
                           "message": f"{r.operation} used {r.total_tokens} tokens"})
    failed = [r for r in recent if r.status != "success" and _aware(r.created_at) >= _now() - timedelta(hours=1)]
    if len(failed) >= 3:
        alerts.append({"type": "repeated_failed_requests", "message": f"{len(failed)} failed AI requests in the last hour"})

    return {
        "budget": budget_dict(b),
        "month_cost_usd": round(month_cost, 6),
        "monthly_remaining_usd": round(max(b.monthly_budget_usd - month_cost, 0), 6),
        "monthly_percent": m_pct,
        "today_tokens": day_tokens,
        "daily_percent": pct(day_tokens, b.daily_token_limit),
        "projects": projects,
        "alerts": alerts,
        "note": "Costs are estimates based on configured model pricing.",
    }
