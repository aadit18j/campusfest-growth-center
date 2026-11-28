"""SQLite storage: schema, source import (with de-duplication), seed data for app tables.

Source tables mirror the supplied CampusFest attendee dataset one to one (snake_case names).
App tables (owners, campaign_plan, tasks, assumptions, guardrails, pending_actions, chat, audit_log)
hold the management layer that sits on top of the source data.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import config

_lock = threading.RLock()

# sheet name -> (table name, primary key, ordered columns)
SOURCE_TABLES = {
    "Event": ("event", None, ["event_name", "history_start", "history_end", "event_starts_at", "event_ends_at", "timezone", "currency", "fictional"]),
    "Targets": ("targets", "target_version", ["target_version", "effective_at", "identified_external_people_goal", "registration_goal", "unique_external_visitors_goal", "marketing_budget_inr"]),
    "Campaigns": ("campaigns", "campaign_id", ["campaign_id", "campaign_name", "channel", "target_audience", "objective", "owner_id", "owner_name", "created_at", "planned_start_at", "planned_end_at"]),
    "Daily Marketing": ("campaign_daily", "activity_id", ["activity_id", "campaign_id", "campaign_name", "owner_id", "owner_name", "activity_date", "impressions", "clicks", "reported_reach", "landing_page_sessions", "registration_starts", "marketing_spend_inr", "platform"]),
    "People": ("people", "person_id", ["person_id", "person_name", "person_type", "first_seen_at", "first_touch_source", "first_campaign_id", "first_campaign_name", "owner_id", "owner_name"]),
    "Interest and Engagement": ("lead_interactions", "interaction_id", ["interaction_id", "person_id", "person_name", "campaign_id", "campaign_name", "owner_id", "owner_name", "occurred_at", "event_type", "detail"]),
    "Registrations": ("registrations", "registration_id", ["registration_id", "person_id", "person_name", "campaign_id", "campaign_name", "owner_id", "owner_name", "registered_at"]),
    "Registration History": ("registration_history", "history_id", ["history_id", "registration_id", "person_id", "person_name", "campaign_id", "campaign_name", "owner_id", "owner_name", "effective_at", "status"]),
    "Check-ins": ("checkins", "event_id", ["event_id", "person_id", "person_name", "registration_id", "campaign_id", "campaign_name", "owner_id", "owner_name", "occurred_at", "result", "verification", "source"]),
}

NUMERIC_COLS = {
    "targets": ["identified_external_people_goal", "registration_goal", "unique_external_visitors_goal", "marketing_budget_inr"],
    "campaign_daily": ["impressions", "clicks", "reported_reach", "landing_page_sessions", "registration_starts", "marketing_spend_inr"],
}
DATE_ONLY_COLS = {"campaign_daily": ["activity_date"], "event": ["history_start", "history_end"]}

APP_SCHEMA = """
CREATE TABLE IF NOT EXISTS owners (owner_id TEXT PRIMARY KEY, owner_name TEXT NOT NULL, role TEXT);
CREATE TABLE IF NOT EXISTS campaign_plan (
    campaign_id TEXT PRIMARY KEY, planned_budget_inr REAL, mgmt_status TEXT DEFAULT 'active',
    show_rate_prior REAL, notes TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS tasks (
    task_id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT, campaign_id TEXT,
    owner_id TEXT, due_date TEXT, status TEXT DEFAULT 'todo', priority TEXT DEFAULT 'medium',
    source TEXT DEFAULT 'manual', linked_insight TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS assumptions (key TEXT PRIMARY KEY, value REAL, label TEXT, basis TEXT, description TEXT);
CREATE TABLE IF NOT EXISTS guardrails (key TEXT PRIMARY KEY, value REAL, label TEXT, description TEXT);
CREATE TABLE IF NOT EXISTS pending_actions (
    action_id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, action_type TEXT, payload TEXT,
    rationale TEXT, status TEXT DEFAULT 'pending', created_at TEXT, resolved_at TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS chat_sessions (session_id TEXT PRIMARY KEY, title TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, display TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT, entity TEXT, entity_id TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

OWNER_ROLES = {
    "T03": "Partnerships and ambassador programme lead",
    "T04": "Performance marketing and search lead",
    "T05": "Creator and community lead",
    "T06": "Referral programme lead",
}

DEFAULT_ASSUMPTIONS = [
    # key, value, label, basis, description
    ("show_rate_prior", 0.72, "Show rate prior (confirmed to attended)", "external benchmark",
     "Used for projections before the event. PheedLoop analysis of 1,070+ live events: free events have a median no-show rate of about 28%."),
    ("walkin_share", 0.06, "Walk-in share of verified visitors", "assumption",
     "Walk-ins (no registration) as a share of total verified visitors. Used only for pre-event projections."),
    ("registration_close_days", 2, "Registration closes N days before the event", "assumption",
     "Run-rate projections stop accruing new registrations this many days before the event starts."),
    ("run_rate_window_days", 14, "Run-rate window (days)", "assumption",
     "Trailing window used to project future registrations per campaign."),
    ("pending_confirm_rate", 0.85, "Share of 'interested' registrations that confirm", "assumption",
     "Applied to registrations currently in 'interested' status when projecting attendance."),
]

DEFAULT_GUARDRAILS = [
    ("cpr_scale_max", 90, "Scale if 14-day cost per registration is below (INR)",
     "Cheap, still-growing campaigns get more budget."),
    ("cpr_stop_min", 250, "Stop or restructure if 14-day cost per registration is above (INR)",
     "Above this the campaign costs more than about 2.5x the blended average."),
    ("ctr_fatigue_ratio", 0.65, "Flag creative fatigue if 7-day CTR falls below this share of the campaign's launch CTR",
     "Launch CTR = first 21 active days."),
    ("reg_rate_min", 0.70, "Flag if the 21-day matured identified-to-registered rate is below",
     "Signals a landing page or form problem for that audience."),
    ("cancel_rate_max", 0.08, "Flag if cancellations exceed this share of registrations", "Early warning for show-up risk."),
    ("engagement_depth_min", 0.45, "Flag if share of registrants who downloaded the brochure is below",
     "Brochure downloaders attended at 82% vs 71% for non-downloaders in CampusFest 2025."),
    ("show_rate_min", 0.65, "Post-event: flag if confirmed-to-attended rate is below", "Show-up quality check."),
    ("cpa_scale_max", 100, "Post-event: scale next edition if cost per verified attendee is below (INR)", ""),
    ("cpa_stop_min", 250, "Post-event: cut next edition if cost per verified attendee is above (INR)", ""),
    ("pacing_warn_ratio", 0.95, "Warn if projected outcome is below this share of the goal", ""),
]


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(readonly: bool = False) -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if readonly:
        uri = f"file:{config.DB_PATH.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    else:
        conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def tx():
    """Serialized write transaction."""
    with _lock:
        conn = connect()
        try:
            yield conn
            conn.commit()
            bump_version(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def bump_version(conn: sqlite3.Connection) -> None:
    cur = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
    v = int(cur[0]) + 1 if cur else 1
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('data_version', ?)", (str(v),))


def data_version() -> int:
    conn = connect()
    try:
        r = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
        return int(r[0]) if r else 0
    finally:
        conn.close()


def get_meta(key: str, default=None):
    conn = connect()
    try:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default
    finally:
        conn.close()


def audit(conn: sqlite3.Connection, actor: str, action: str, entity: str, entity_id, detail) -> None:
    conn.execute(
        "INSERT INTO audit_log(ts, actor, action, entity, entity_id, detail) VALUES(?,?,?,?,?,?)",
        (now_str(), actor, action, entity, str(entity_id), json.dumps(detail, default=str) if not isinstance(detail, str) else detail),
    )


def _fmt_ts(v, date_only=False):
    if pd.isna(v) or v == "":
        return None
    ts = pd.Timestamp(v)
    if ts.tzinfo is not None:  # normalize to IST wall clock
        ts = ts.tz_convert("Asia/Kolkata").tz_localize(None)
    return ts.strftime("%Y-%m-%d") if date_only else ts.strftime("%Y-%m-%d %H:%M:%S")


def _source_schema_sql() -> str:
    parts = []
    for _sheet, (table, pk, cols) in SOURCE_TABLES.items():
        defs = []
        for c in cols:
            typ = "REAL" if c in NUMERIC_COLS.get(table, []) else "TEXT"
            defs.append(f"{c} {typ}" + (" PRIMARY KEY" if c == pk else ""))
        parts.append(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(defs)});")
    return "\n".join(parts)


def import_workbook(path: Path, actor: str = "system") -> dict:
    """(Re)build every source table from an attendee workbook. Exact duplicate rows that share a
    stable ID are import retries and are kept once; a conflicting duplicate ID keeps the latest row
    and is reported. App tables are reset to their seeds."""
    xls = pd.ExcelFile(path)
    missing = [s for s in SOURCE_TABLES if s not in xls.sheet_names]
    if missing:
        raise ValueError(f"Workbook is missing sheets: {missing}")

    report = {"file": Path(path).name, "imported_at": now_str(), "tables": {}}
    frames = {}
    for sheet, (table, pk, cols) in SOURCE_TABLES.items():
        df = xls.parse(sheet)
        lack = [c for c in cols if c not in df.columns]
        if lack:
            raise ValueError(f"Sheet '{sheet}' is missing columns: {lack}")
        df = df[cols].copy()
        raw = len(df)
        for c in cols:
            if c.endswith("_at") or c in DATE_ONLY_COLS.get(table, []):
                df[c] = df[c].map(lambda v, d=(c in DATE_ONLY_COLS.get(table, [])): _fmt_ts(v, d))
            elif c in NUMERIC_COLS.get(table, []):
                df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
            else:
                df[c] = df[c].map(lambda v: None if pd.isna(v) else (str(v).strip() if not isinstance(v, (bool,)) else str(v)))
        exact = int(df.duplicated().sum())
        df = df.drop_duplicates()
        conflicts = 0
        if pk:
            conflicts = int(df.duplicated(pk).sum())
            df = df.drop_duplicates(pk, keep="last")
        frames[table] = df
        report["tables"][table] = {"rows_in_file": raw, "exact_duplicates_removed": exact,
                                   "conflicting_ids_resolved": conflicts, "rows_loaded": len(df)}

    with _lock:
        conn = connect()
        try:
            for _sheet, (table, _pk, _cols) in SOURCE_TABLES.items():
                conn.execute(f"DROP TABLE IF EXISTS {table}")
            for t in ["owners", "campaign_plan", "tasks", "assumptions", "guardrails", "pending_actions",
                      "chat_sessions", "chat_messages", "audit_log"]:
                conn.execute(f"DROP TABLE IF EXISTS {t}")
            conn.executescript(_source_schema_sql())
            conn.executescript(APP_SCHEMA)
            for table, df in frames.items():
                cols = list(df.columns)
                conn.executemany(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    df.astype(object).where(pd.notna(df), None).values.tolist(),
                )
            _seed_app_tables(conn, frames)
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('import_report', ?)", (json.dumps(report),))
            audit(conn, actor, "import", "dataset", Path(path).name, report)
            bump_version(conn)
            conn.commit()
        finally:
            conn.close()
    return report


def _seed_app_tables(conn: sqlite3.Connection, frames: dict) -> None:
    camps = frames["campaigns"]
    owners = camps[["owner_id", "owner_name"]].drop_duplicates()
    for oid, oname in owners.values:
        conn.execute("INSERT OR REPLACE INTO owners VALUES(?,?,?)", (oid, oname, OWNER_ROLES.get(oid, "Campaign owner")))

    # Planned budget per campaign: the approved total split by observed spend share.
    # The source has no per-campaign budget, so this is a labelled planning assumption.
    targets = frames["targets"].sort_values("effective_at")
    budget = float(targets.iloc[-1]["marketing_budget_inr"]) if len(targets) else 0.0
    spend = frames["campaign_daily"].groupby("campaign_id")["marketing_spend_inr"].sum()
    total = float(spend.sum()) or 1.0
    for cid in camps["campaign_id"]:
        planned = round(budget * float(spend.get(cid, 0)) / total / 500) * 500
        conn.execute("INSERT INTO campaign_plan VALUES(?,?,?,?,?,?)",
                     (cid, planned, "active", None, "Planned budget is simulated: approved total split by spend share.", now_str()))

    for row in DEFAULT_ASSUMPTIONS:
        conn.execute("INSERT INTO assumptions VALUES(?,?,?,?,?)", row)
    for row in DEFAULT_GUARDRAILS:
        conn.execute("INSERT INTO guardrails VALUES(?,?,?,?)", row)

    # A small set of simulated tasks so the execution board reflects a running team.
    seed_tasks = [
        ("Brief 12 new partner college clubs", "Share the group registration kit with club heads.", "C04", "T03", "2025-03-14", "done", "high"),
        ("Rotate Paid Social creatives", "CTR has been sliding since early March. Ship 3 new creatives.", "C02", "T04", "2025-03-12", "done", "high"),
        ("Referral leaderboard for top inviters", "Weekly leaderboard plus merch for the top 20 inviters.", "C05", "T06", "2025-03-20", "in_progress", "medium"),
        ("Ambassador day-of check-in desk roster", "Assign ambassadors to the manual check-in desk for both days.", "C01", "T03", "2025-04-10", "todo", "medium"),
        ("Creator content audit", "Compare creator posts by registrations generated, not views.", "C03", "T05", "2025-03-25", "todo", "medium"),
        ("Community group opt-out review", "Check opt-out spikes before the next community newsletter.", "C07", "T05", "2025-03-28", "todo", "low"),
        ("Search landing page FAQ refresh", "Add schedule, venue and entry rules to the FAQ.", "C06", "T04", "2025-03-18", "done", "low"),
    ]
    for t, d, c, o, due, st, pr in seed_tasks:
        conn.execute(
            "INSERT INTO tasks(title, description, campaign_id, owner_id, due_date, status, priority, source, linked_insight, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (t, d, c, o, due, st, pr, "seed (simulated)", None, now_str(), now_str()),
        )


def ensure_db() -> None:
    """Create the database from the bundled source workbook on first run."""
    if not config.DB_PATH.exists():
        import_workbook(config.SOURCE_XLSX)
        return
    conn = connect()
    try:
        ok = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='checkins'").fetchone()
    finally:
        conn.close()
    if not ok:
        import_workbook(config.SOURCE_XLSX)


def read_table(table: str) -> pd.DataFrame:
    conn = connect()
    try:
        return pd.read_sql_query(f"SELECT * FROM {table}", conn)
    finally:
        conn.close()
