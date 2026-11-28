"""FastAPI app: REST API for the dashboard, management tool and AI copilot, plus the static frontend."""
from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import shutil
import tempfile
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, analytics as A, config, db, planning

@asynccontextmanager
async def lifespan(_app):
    db.ensure_db()
    yield


app = FastAPI(title="CampusFest Growth Center", version="1.0", lifespan=lifespan)


@app.middleware("http")
async def _no_cache_static(request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.exception_handler(ValueError)
async def _value_error(_req, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# ------------------------------------------------------------------------------------------ read
@app.get("/api/meta")
def meta():
    d = A.load()
    return A.clean({
        "event": {k: d.event[k] for k in ["event_name", "history_start", "history_end", "event_starts_at", "event_ends_at", "timezone", "currency"]},
        "latest_data_date": A.latest_data_date(d).strftime("%Y-%m-%d"),
        "campaigns": d.campaigns[["campaign_id", "campaign_name", "channel", "owner_id", "owner_name", "target_audience", "objective", "planned_start_at", "planned_end_at"]].to_dict("records"),
        "owners": d.owners.to_dict("records"),
        "provider": agent.provider_status(),
        "data_version": db.data_version(),
        "import_report": db.get_meta("import_report"),
    })


@app.get("/api/overview")
def overview(as_of: str | None = None):
    return A.overview(as_of)


@app.get("/api/campaigns")
def campaigns(as_of: str | None = None):
    return A.campaign_table(as_of)


@app.get("/api/funnel")
def funnel(as_of: str | None = None, campaign: str | None = None):
    return A.funnel(as_of, campaign)


@app.get("/api/timeseries")
def timeseries(as_of: str | None = None, campaign: str | None = None, freq: str = "D"):
    return A.timeseries(as_of, campaign, freq)


@app.get("/api/alerts")
def alerts(as_of: str | None = None):
    return A.alerts(as_of)


@app.get("/api/drivers")
def drivers(as_of: str | None = None):
    return A.showup_drivers(as_of)


@app.get("/api/optimise")
def optimise(as_of: str | None = None, budget: float | None = None):
    return A.optimise_budget(budget, as_of)


class SimBody(BaseModel):
    moves: list[dict]
    as_of: str | None = None


@app.post("/api/simulate")
def simulate(body: SimBody):
    return A.simulate_reallocation(body.moves, body.as_of)


@app.get("/api/plan")
def plan(scenario: str = "base"):
    if scenario not in planning.SCENARIOS:
        raise HTTPException(400, "scenario must be base or stretch")
    return planning.scenario(scenario)


# ------------------------------------------------------------------------------------------ tasks
class TaskBody(BaseModel):
    title: str | None = None
    description: str | None = None
    campaign_id: str | None = None
    owner_id: str | None = None
    due_date: str | None = None
    status: str | None = None
    priority: str | None = None


@app.get("/api/tasks")
def tasks(as_of: str | None = None, status: str | None = None, owner: str | None = None, campaign: str | None = None):
    return A.task_list(status, owner, campaign, as_of)


def _check_task(fields: dict):
    if "status" in fields and fields["status"] not in agent.VALID_STATUS:
        raise ValueError(f"status must be one of {sorted(agent.VALID_STATUS)}")
    if "priority" in fields and fields["priority"] not in ("low", "medium", "high"):
        raise ValueError("priority must be low, medium or high")
    if fields.get("due_date"):
        fields["due_date"] = pd.Timestamp(fields["due_date"]).strftime("%Y-%m-%d")


@app.post("/api/tasks")
def create_task(body: TaskBody):
    f = {k: v for k, v in body.model_dump().items() if v not in (None, "")}
    if not f.get("title"):
        raise ValueError("title is required")
    f.setdefault("status", "todo"); f.setdefault("priority", "medium")
    _check_task(f)
    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO tasks(title, description, campaign_id, owner_id, due_date, status, priority, source, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (f["title"], f.get("description"), f.get("campaign_id"), f.get("owner_id"), f.get("due_date"), f["status"], f["priority"], "manual", db.now_str(), db.now_str()))
        db.audit(conn, "user", "create", "task", cur.lastrowid, f)
    return {"task_id": cur.lastrowid}


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, body: TaskBody):
    f = {k: v for k, v in body.model_dump().items() if v is not None}
    _check_task(f)
    if not f:
        return {"ok": True}
    with db.tx() as conn:
        if not conn.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
            raise HTTPException(404, "task not found")
        conn.execute(f"UPDATE tasks SET {', '.join(k + '=?' for k in f)}, updated_at=? WHERE task_id=?", (*f.values(), db.now_str(), task_id))
        db.audit(conn, "user", "update", "task", task_id, f)
    return {"ok": True}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    with db.tx() as conn:
        conn.execute("DELETE FROM tasks WHERE task_id=?", (task_id,))
        db.audit(conn, "user", "delete", "task", task_id, {})
    return {"ok": True}


# ------------------------------------------------------------------------------------------ plan, assumptions, guardrails
class PlanBody(BaseModel):
    planned_budget_inr: float | None = None
    mgmt_status: str | None = None
    show_rate_prior: float | None = None
    notes: str | None = None


@app.patch("/api/campaign_plan/{campaign_id}")
def update_plan(campaign_id: str, body: PlanBody):
    f = {k: v for k, v in body.model_dump().items() if v is not None}
    if "mgmt_status" in f and f["mgmt_status"] not in ("active", "paused", "stopped"):
        raise ValueError("mgmt_status must be active, paused or stopped")
    if "show_rate_prior" in f and not (0 < f["show_rate_prior"] <= 1):
        raise ValueError("show_rate_prior must be between 0 and 1")
    with db.tx() as conn:
        conn.execute(f"UPDATE campaign_plan SET {', '.join(k + '=?' for k in f)}, updated_at=? WHERE campaign_id=?", (*f.values(), db.now_str(), campaign_id))
        db.audit(conn, "user", "update", "campaign_plan", campaign_id, f)
    return {"ok": True}


class KV(BaseModel):
    value: float


def _kv_table(table):
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]
    finally:
        conn.close()


@app.get("/api/assumptions")
def assumptions():
    return _kv_table("assumptions")


@app.get("/api/guardrails")
def guardrails():
    return _kv_table("guardrails")


@app.patch("/api/kv/{table}/{key}")
def update_kv(table: str, key: str, body: KV):
    if table not in ("assumptions", "guardrails"):
        raise HTTPException(404)
    with db.tx() as conn:
        if not conn.execute(f"SELECT 1 FROM {table} WHERE key=?", (key,)).fetchone():
            raise HTTPException(404, "unknown key")
        conn.execute(f"UPDATE {table} SET value=? WHERE key=?", (body.value, key))
        db.audit(conn, "user", "update", table, key, {"value": body.value})
    return {"ok": True}


# ------------------------------------------------------------------------------------------ data editor
EDITABLE = {sheet_t[0]: (sheet_t[1], sheet_t[2]) for sheet_t in db.SOURCE_TABLES.values()}
ENUMS = {
    "person_type": {"external", "internal", "staff", "test"},
    "first_touch_source": {"campaign", "internal_registration", "walk_in", "event_access"},
    "status": {"interested", "confirmed", "cancelled", "waitlisted"},
    "result": {"admitted", "denied", "pending"},
    "verification": {"verified", "unverified"},
    "source": {"scanner", "manual"},
    "event_type": {"page_visit", "brochure_download", "registration_start", "event_question_submitted", "nurture_email_sent",
                   "nurture_email_opened", "nurture_email_clicked", "opted_out"},
}
ID_PREFIX = {"campaign_daily": "AD-UI-", "people": "UI-P", "lead_interactions": "LI-UI-", "registrations": "R-UI-",
             "registration_history": "RH-UI-", "checkins": "CHK-UI-", "targets": "Target version ", "campaigns": "C-UI-"}


@app.get("/api/tables")
def tables():
    return [{"table": t, "primary_key": pk, "columns": cols, "enums": {c: sorted(ENUMS[c]) for c in cols if c in ENUMS}}
            for t, (pk, cols) in EDITABLE.items()]


@app.get("/api/table/{table}")
def read_rows(table: str, q: str | None = None, limit: int = 50, offset: int = 0, sort: str | None = None, desc: bool = True):
    if table not in EDITABLE:
        raise HTTPException(404)
    pk, cols = EDITABLE[table]
    where, params = "", []
    if q:
        where = "WHERE " + " OR ".join(f"CAST({c} AS TEXT) LIKE ?" for c in cols)
        params = [f"%{q}%"] * len(cols)
    order = sort if sort in cols else (pk or cols[0])
    conn = db.connect()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM {table} {where}", params).fetchone()[0]
        rows = [dict(r) for r in conn.execute(f"SELECT rowid AS _rowid, * FROM {table} {where} ORDER BY {order} {'DESC' if desc else 'ASC'} LIMIT ? OFFSET ?", (*params, min(limit, 500), offset))]
    finally:
        conn.close()
    return {"table": table, "primary_key": pk, "columns": cols, "total": total, "rows": rows}


def _normalise_row(table: str, row: dict, partial: bool = False) -> dict:
    pk, cols = EDITABLE[table]
    out = {}
    for c, v in row.items():
        if c not in cols:
            continue
        if v == "" or v is None:
            out[c] = None
            continue
        if c in db.NUMERIC_COLS.get(table, []):
            out[c] = float(v)
        elif c in db.DATE_ONLY_COLS.get(table, []):
            out[c] = pd.Timestamp(v).strftime("%Y-%m-%d")
        elif c.endswith("_at"):
            out[c] = pd.Timestamp(v).strftime("%Y-%m-%d %H:%M:%S")
        elif c in ENUMS:
            if v not in ENUMS[c]:
                raise ValueError(f"{c} must be one of {sorted(ENUMS[c])}")
            out[c] = v
        else:
            out[c] = str(v)
    # keep denormalised names in sync with ids
    d = A.load()
    if out.get("campaign_id") and "campaign_name" in cols:
        out["campaign_name"] = A.campaign_name_map(d).get(out["campaign_id"], out.get("campaign_name"))
        if "owner_id" in cols and not out.get("owner_id"):
            own = d.campaigns.set_index("campaign_id").get("owner_id", pd.Series()).get(out["campaign_id"])
            if own:
                out["owner_id"] = own
    if out.get("owner_id") and "owner_name" in cols:
        out["owner_name"] = dict(zip(d.owners["owner_id"], d.owners["owner_name"])).get(out["owner_id"], out.get("owner_name"))
    if out.get("person_id") and "person_name" in cols and not out.get("person_name"):
        nm = d.people.set_index("person_id")["person_name"].get(out["person_id"])
        if nm:
            out["person_name"] = nm
    if out.get("first_campaign_id") and "first_campaign_name" in cols:
        out["first_campaign_name"] = A.campaign_name_map(d).get(out["first_campaign_id"])
    return out


@app.post("/api/table/{table}")
def insert_row(table: str, row: dict):
    if table not in EDITABLE:
        raise HTTPException(404)
    pk, cols = EDITABLE[table]
    r = _normalise_row(table, row)
    with db.tx() as conn:
        if pk and not r.get(pk):
            n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] + 1
            r[pk] = f"{ID_PREFIX.get(table, 'UI-')}{n:05d}"
            while conn.execute(f"SELECT 1 FROM {table} WHERE {pk}=?", (r[pk],)).fetchone():
                n += 1
                r[pk] = f"{ID_PREFIX.get(table, 'UI-')}{n:05d}"
        elif pk and conn.execute(f"SELECT 1 FROM {table} WHERE {pk}=?", (r[pk],)).fetchone():
            raise ValueError(f"{pk} {r[pk]} already exists")
        keys = list(r)
        conn.execute(f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})", [r[k] for k in keys])
        db.audit(conn, "user", "insert", table, r.get(pk), r)
    return {"ok": True, "row": r}


@app.patch("/api/table/{table}/{rowid}")
def update_row(table: str, rowid: int, row: dict):
    if table not in EDITABLE:
        raise HTTPException(404)
    r = _normalise_row(table, row, partial=True)
    if not r:
        return {"ok": True}
    with db.tx() as conn:
        before = conn.execute(f"SELECT * FROM {table} WHERE rowid=?", (rowid,)).fetchone()
        if not before:
            raise HTTPException(404, "row not found")
        conn.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in r)} WHERE rowid=?", (*r.values(), rowid))
        db.audit(conn, "user", "update", table, rowid, {"before": {k: before[k] for k in r}, "after": r})
    return {"ok": True}


@app.delete("/api/table/{table}/{rowid}")
def delete_row(table: str, rowid: int):
    if table not in EDITABLE:
        raise HTTPException(404)
    with db.tx() as conn:
        before = conn.execute(f"SELECT * FROM {table} WHERE rowid=?", (rowid,)).fetchone()
        conn.execute(f"DELETE FROM {table} WHERE rowid=?", (rowid,))
        db.audit(conn, "user", "delete", table, rowid, dict(before) if before else {})
    return {"ok": True}


# Quick records: the common day-to-day data changes, with the bookkeeping done for the user.
class StatusChange(BaseModel):
    registration_id: str
    status: str
    effective_at: str | None = None


@app.post("/api/quick/status")
def quick_status(b: StatusChange):
    if b.status not in ENUMS["status"]:
        raise ValueError(f"status must be one of {sorted(ENUMS['status'])}")
    d = A.load()
    reg = d.registrations[d.registrations["registration_id"] == b.registration_id]
    if reg.empty:
        raise ValueError(f"Unknown registration {b.registration_id}")
    r = reg.iloc[0]
    when = pd.Timestamp(b.effective_at) if b.effective_at else A.resolve_as_of(None).normalize() + pd.Timedelta(hours=12)
    return insert_row("registration_history", {"registration_id": b.registration_id, "person_id": r["person_id"], "person_name": r["person_name"],
                                               "campaign_id": r["campaign_id"], "owner_id": r["owner_id"], "effective_at": str(when), "status": b.status})


class SpendEntry(BaseModel):
    campaign_id: str
    activity_date: str
    marketing_spend_inr: float = 0
    impressions: float = 0
    clicks: float = 0
    reported_reach: float = 0
    landing_page_sessions: float = 0
    registration_starts: float = 0


@app.post("/api/quick/spend")
def quick_spend(b: SpendEntry):
    return insert_row("campaign_daily", {**b.model_dump(), "platform": "manual entry"})


class CheckinEntry(BaseModel):
    person_id: str
    occurred_at: str
    result: str = "admitted"
    verification: str = "verified"
    source: str = "manual"


@app.post("/api/quick/checkin")
def quick_checkin(b: CheckinEntry):
    d = A.load()
    p = d.people[d.people["person_id"] == b.person_id]
    if p.empty:
        raise ValueError(f"Unknown person {b.person_id}")
    reg = d.registrations[d.registrations["person_id"] == b.person_id]
    row = {**b.model_dump(), "person_name": p.iloc[0]["person_name"],
           "registration_id": reg.iloc[0]["registration_id"] if len(reg) else None,
           "campaign_id": reg.iloc[0]["campaign_id"] if len(reg) else None}
    return insert_row("checkins", row)


class TargetEntry(BaseModel):
    target_version: str
    effective_at: str
    identified_external_people_goal: float
    registration_goal: float
    unique_external_visitors_goal: float
    marketing_budget_inr: float


@app.post("/api/quick/target")
def quick_target(b: TargetEntry):
    return insert_row("targets", b.model_dump())


# ------------------------------------------------------------------------------------------ import / reset / audit
@app.post("/api/import")
async def import_file(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".xlsx"):
        raise ValueError("Upload the attendee workbook as .xlsx")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        shutil.copyfileobj(file.file, tmp)
        path = Path(tmp.name)
    try:
        report = db.import_workbook(path, actor="user")
    finally:
        path.unlink(missing_ok=True)
    return report


@app.post("/api/reset")
def reset():
    return db.import_workbook(config.SOURCE_XLSX, actor="user")


@app.get("/api/audit")
def audit(limit: int = 100):
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]
    finally:
        conn.close()


# ------------------------------------------------------------------------------------------ chat
class ChatBody(BaseModel):
    message: str
    as_of: str | None = None


class KeyBody(BaseModel):
    provider: str
    key: str


@app.post("/api/chat/session")
def chat_new():
    return {"session_id": agent.new_session()}


@app.get("/api/chat/sessions")
def chat_sessions():
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM chat_sessions ORDER BY updated_at DESC LIMIT 30")]
    finally:
        conn.close()


@app.get("/api/chat/{session_id}")
def chat_get(session_id: str):
    return agent.get_messages(session_id)


# Public deployments: cap AI usage per visitor and per day so a shared link cannot drain the API quota.
CHAT_PER_HOUR = int(os.getenv("CHAT_RATE_PER_HOUR", "60"))
CHAT_PER_DAY = int(os.getenv("CHAT_DAILY_CAP", "600"))
MAX_MESSAGE_CHARS = 2000
_chat_hits: dict[str, deque] = defaultdict(deque)
_chat_day: deque = deque()
_rate_lock = threading.Lock()


def _check_rate(request: Request) -> None:
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "local")
    now = time.time()
    with _rate_lock:
        q = _chat_hits[ip]
        while q and now - q[0] > 3600:
            q.popleft()
        while _chat_day and now - _chat_day[0] > 86400:
            _chat_day.popleft()
        if len(q) >= CHAT_PER_HOUR:
            raise HTTPException(429, f"Limit of {CHAT_PER_HOUR} questions per hour reached. Please try again later.")
        if len(_chat_day) >= CHAT_PER_DAY:
            raise HTTPException(429, "The daily question limit for this demo has been reached. Please try again tomorrow.")
        q.append(now)
        _chat_day.append(now)


@app.post("/api/chat/{session_id}")
def chat_send(session_id: str, body: ChatBody, request: Request):
    msg = body.message.strip()
    if not msg:
        raise ValueError("Empty message")
    if len(msg) > MAX_MESSAGE_CHARS:
        raise ValueError(f"Please keep questions under {MAX_MESSAGE_CHARS} characters.")
    if agent.provider_status()["configured"]:
        _check_rate(request)
    return agent.chat(session_id, msg, body.as_of)


@app.post("/api/actions/{action_id}/confirm")
def action_confirm(action_id: int):
    return agent.execute_action(action_id)


@app.post("/api/actions/{action_id}/reject")
def action_reject(action_id: int):
    return agent.reject_action(action_id)


@app.get("/api/actions")
def actions(status: str | None = "pending"):
    conn = db.connect()
    try:
        rows = conn.execute("SELECT * FROM pending_actions WHERE (? IS NULL OR status=?) ORDER BY action_id DESC LIMIT 50", (status, status)).fetchall()
    finally:
        conn.close()
    return [{**dict(r), "summary": agent.describe_action(json.loads(r["payload"]))} for r in rows]


@app.post("/api/settings/key")
def set_key(b: KeyBody):
    if b.provider not in ("anthropic", "gemini"):
        raise ValueError("provider must be anthropic or gemini")
    if agent.server_key_configured():
        raise HTTPException(403, "The AI key is managed by the server for this deployment.")
    if not b.key.strip():
        raise ValueError("Paste a key")
    agent.set_runtime_key(b.provider, b.key)
    return agent.provider_status()


# ------------------------------------------------------------------------------------------ static
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(config.FRONTEND_DIR / "index.html")
