"""Embedded AI Growth Analyst.

Design choices
* The LLM never sees raw tables in its prompt and never does mental math on its own: it calls
  deterministic tools (the same analytics engine the dashboard uses), a read-only SQL tool for
  unfamiliar questions, and a calculator.
* It cannot change data. It can only PROPOSE actions; a human confirms or rejects each one in the UI.
* Provider neutral: Claude (Anthropic SDK) or Gemini (REST), chosen by which key is configured.
"""
from __future__ import annotations

import ast
import json
import operator
import os
import re
import sqlite3
import time
import uuid

import pandas as pd

from . import analytics as A
from . import config, db, planning

# ------------------------------------------------------------------------------------------ prompt
SYSTEM_PROMPT = """You are the Growth Analyst copilot inside the CampusFest Growth Center, the command center a festival team uses to grow ACTUAL ATTENDANCE (Challenge A: attendee growth). You answer with the team's live data, diagnose performance, recommend actions, and turn agreed actions into tracked tasks.

GROUND RULES
1. Numbers come only from the DATA SNAPSHOT attached to the latest user message or from tools called in this conversation. Never estimate, recall or invent a figure. The snapshot is computed by the same engine as the dashboard for the selected date; answer from it when it is enough, and call tools only for what it lacks (trends, funnels, turnout drivers, SQL, optimiser, what-ifs, tasks, actions). When you need several tools, request them together in one turn. For any new arithmetic (sums, ratios, differences, what-ifs) call `calculate` and show the formula briefly.
2. Respect the selected date (as_of). Each user message states it. Nothing after that date exists. If the user asks about another date, pass as_of explicitly.
3. Use the official definitions:
   - Verified visitors = distinct EXTERNAL people with a check-in where result='admitted' AND verification='verified'. Denied, pending, unverified, internal, staff and test records never count. Repeat scans of one person count once.
   - Registered people = distinct external people with a registration created on or before the date, whatever their current status. Current status = latest registration_history version on or before the date.
   - Identified people = distinct external people first seen on or before the date.
   - Spend = net posted marketing ledger (debits less credits; credits are negative rows) with activity_date on or before the date.
   - Daily marketing metrics (impressions, clicks, reach, sessions, registration_starts) are anonymous EVENTS, not people. Reach summed across days is not unique reach. Never add them to people counts.
   - Campaign attribution = the campaign recorded on the registration (first-touch source). Walk-ins are unattributed. Attribution is not proof of incremental impact.
4. Separate evidence from assumption. Tag claims inline: [data] for observed values, [derived] for values you calculated from data, [assumption] for anything from the assumptions table, guardrails, response-curve elasticities or the next-edition planning model. Projections and optimiser outputs are always [assumption]-driven.
5. Be honest about limits. If the data cannot answer (for example demographics, age, gender, college or city of a person, venue capacity, ticket price or revenue, sponsor payments, weather, competitor events, reasons people did not attend, true causal lift, unique reach), say clearly that the data cannot support an answer, say what data would be needed, and offer the closest answerable proxy. If a sample is small (under about 30 people) say the result is directional.
6. Actions: you cannot change data yourself. When the user wants something done (create or update a task, pause or scale a campaign, change a planned budget, change an assumption or guardrail), call `propose_actions` with complete, specific fields (title, owner, campaign, due date, priority, and the evidence in the description). Then tell the user the proposal is waiting for their confirmation in the chat panel. Never say an action is done unless a tool result says it was confirmed and executed.
7. For questions the specialised tools do not cover, use `query_database` (SQLite, SELECT only). Apply the same rules: filter person_type='external' via the people table, admitted+verified for attendance, latest history version for status, and the date filter. Check results for plausibility.
8. Recommendations must cite the numbers behind them, the expected effect, and the confidence (high / medium / low) with the reason.

STYLE
- Lead with the direct answer in one or two sentences. Then the key numbers (short bullets or a compact markdown table). Then a recommendation or next step if useful.
- Keep it under about 220 words unless the user asks for depth. Use INR and Indian digit grouping is not required; use commas.
- Do not use em dashes. Plain, professional language.
- For follow-up questions, use the context of the conversation but re-query when the date or scope changes.

DATA MODEL (SQLite tables available to query_database)
- event(event_name, history_start, history_end, event_starts_at, event_ends_at, timezone, currency, fictional)
- targets(target_version, effective_at, identified_external_people_goal, registration_goal, unique_external_visitors_goal, marketing_budget_inr)  -- the version effective on a date applies
- campaigns(campaign_id, campaign_name, channel, target_audience, objective, owner_id, owner_name, created_at, planned_start_at, planned_end_at)
- campaign_daily(activity_id, campaign_id, campaign_name, owner_id, owner_name, activity_date, impressions, clicks, reported_reach, landing_page_sessions, registration_starts, marketing_spend_inr, platform)
- people(person_id, person_name, person_type[external|internal|staff|test], first_seen_at, first_touch_source[campaign|walk_in|internal_registration|event_access], first_campaign_id, first_campaign_name, owner_id, owner_name)  -- names can repeat; person_id is identity
- lead_interactions(interaction_id, person_id, person_name, campaign_id, campaign_name, owner_id, owner_name, occurred_at, event_type[page_visit|brochure_download|registration_start|event_question_submitted|nurture_email_sent|nurture_email_opened|nurture_email_clicked|opted_out], detail)
- registrations(registration_id, person_id, person_name, campaign_id, campaign_name, owner_id, owner_name, registered_at)
- registration_history(history_id, registration_id, person_id, ..., effective_at, status[interested|confirmed|cancelled|waitlisted])
- checkins(event_id, person_id, person_name, registration_id, campaign_id, campaign_name, owner_id, owner_name, occurred_at, result[admitted|denied|pending], verification[verified|unverified], source[scanner|manual])
- Management layer: owners(owner_id, owner_name, role), campaign_plan(campaign_id, planned_budget_inr [simulated planning assumption], mgmt_status, show_rate_prior, notes), tasks(task_id, title, description, campaign_id, owner_id, due_date, status[todo|in_progress|blocked|done], priority, source, linked_insight), assumptions(key, value, label, basis, description), guardrails(key, value, label, description), audit_log.
- Timestamps are IST text 'YYYY-MM-DD HH:MM:SS'; activity_date is 'YYYY-MM-DD'. Exact duplicate import rows were removed at load (see the data quality report in get_overview).
"""

# ------------------------------------------------------------------------------------------ tools
_AS_OF = {"type": "string", "description": "Date YYYY-MM-DD (end of day IST). Omit to use the date selected in the UI."}
_CAMPAIGN = {"type": "string", "description": "Campaign id (C01..), name or channel. Omit for all campaigns."}

TOOLS = [
    {"name": "get_overview",
     "description": "Headline KPIs at a date: identified, registered, status counts, verified visitors (registered vs walk-in), spend vs budget, cost per registration and per visitor, progress vs the target version in effect, time elapsed, projection to the visitor goal, and a data-quality report.",
     "input_schema": {"type": "object", "properties": {"as_of": _AS_OF}}},
    {"name": "get_campaign_performance",
     "description": "Per-campaign scorecard at a date: spend, planned budget, anonymous funnel events, identified, registered, confirmed, cancelled, waitlisted, attended, CTR (overall, launch, last 7 days), registration rate (overall and 21-day matured), confirm, cancel and show rates, cost per identified, registration and attendee, last-14-day vs previous-14-day spend and registrations, brochure share, opt-out rate, the guardrail decision (SCALE/CHANGE/STOP/HOLD) with reasons, and the biggest funnel bottleneck.",
     "input_schema": {"type": "object", "properties": {"as_of": _AS_OF, "campaign": _CAMPAIGN}}},
    {"name": "get_funnel",
     "description": "Funnel from impressions to verified attendees for the portfolio or one campaign, with step conversion rates.",
     "input_schema": {"type": "object", "properties": {"as_of": _AS_OF, "campaign": _CAMPAIGN}}},
    {"name": "get_trend",
     "description": "Daily or weekly time series up to the date for one metric, portfolio or one campaign. Metrics: registrations, identified, spend, impressions, clicks, ctr, landing_page_sessions, registration_starts, cost_per_registration, cancellations, visitors, cum_registrations, cum_spend.",
     "input_schema": {"type": "object", "properties": {
         "metric": {"type": "string"}, "campaign": _CAMPAIGN, "as_of": _AS_OF,
         "granularity": {"type": "string", "enum": ["daily", "weekly"]},
         "last_n": {"type": "integer", "description": "Only return the last N periods."}}, "required": ["metric"]}},
    {"name": "get_alerts",
     "description": "Prioritised alerts at a date: goal pacing risk, budget overruns, guardrail breaches per campaign (scale/change/stop) and overdue tasks.",
     "input_schema": {"type": "object", "properties": {"as_of": _AS_OF}}},
    {"name": "get_projection",
     "description": "Projected final verified visitors with low/high range, gap to goal and per-campaign build-up. Uses only data up to the date plus the editable assumptions (show-rate prior, walk-in share, run-rate window).",
     "input_schema": {"type": "object", "properties": {"as_of": _AS_OF}}},
    {"name": "get_showup_drivers",
     "description": "After the event: which signals separate confirmed registrants who attended from no-shows (brochure download, questions, emails, opt-outs, lead time, campaign) plus a logistic regression with cross-validated AUC. Associations, not causal effects.",
     "input_schema": {"type": "object", "properties": {"as_of": _AS_OF}}},
    {"name": "optimise_budget",
     "description": "Recommended budget split across campaigns that maximises expected verified attendees on diminishing-returns response curves (planning assumption). Returns current vs recommended spend, expected attendees and marginal cost per attendee.",
     "input_schema": {"type": "object", "properties": {"total_budget_inr": {"type": "number"}, "as_of": _AS_OF}}},
    {"name": "simulate_budget_move",
     "description": "What-if: move INR from one campaign to another and see the modelled change in expected attendees.",
     "input_schema": {"type": "object", "properties": {
         "moves": {"type": "array", "items": {"type": "object", "properties": {
             "from": {"type": "string"}, "to": {"type": "string"}, "amount_inr": {"type": "number"}}, "required": ["amount_inr"]}},
         "as_of": _AS_OF}, "required": ["moves"]}},
    {"name": "get_next_edition_plan",
     "description": "The next-edition target model (base or stretch): waterfall of five growth bets, funnel by audience segment, cost per visitor and the venue/gate capacity check. Built on 2025 outcomes plus labelled assumptions.",
     "input_schema": {"type": "object", "properties": {"scenario": {"type": "string", "enum": ["base", "stretch"]}}}},
    {"name": "list_tasks",
     "description": "Tasks in the execution tracker with owner, campaign, due date, status, priority, source and overdue flag.",
     "input_schema": {"type": "object", "properties": {
         "status": {"type": "string", "enum": ["todo", "in_progress", "blocked", "done"]},
         "owner": {"type": "string"}, "campaign": _CAMPAIGN}}},
    {"name": "query_database",
     "description": "Run one read-only SQLite SELECT (or WITH) query for questions the other tools do not cover. Returns up to 200 rows. Remember the metric rules (external only, admitted+verified, latest status, date filters).",
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}},
    {"name": "calculate",
     "description": "Evaluate an arithmetic expression exactly (+ - * / ** %, parentheses, round, min, max, abs, sum). Use for every calculation you report.",
     "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]}},
    {"name": "propose_actions",
     "description": "Propose one or more changes for the user to confirm in the UI. Nothing changes until they confirm. Types: create_task (title, description, campaign, owner, due_date, priority), update_task (task_id plus fields to change: status, owner, due_date, priority, title, description), set_campaign_status (campaign, status: active|paused|stopped), set_campaign_budget (campaign, planned_budget_inr), update_assumption (key, value), update_guardrail (key, value).",
     "input_schema": {"type": "object", "properties": {
         "rationale": {"type": "string", "description": "Why, citing the data."},
         "actions": {"type": "array", "items": {"type": "object", "properties": {
             "type": {"type": "string", "enum": ["create_task", "update_task", "set_campaign_status", "set_campaign_budget", "update_assumption", "update_guardrail"]},
             "title": {"type": "string"}, "description": {"type": "string"}, "campaign": {"type": "string"},
             "owner": {"type": "string"}, "due_date": {"type": "string"},
             "priority": {"type": "string", "enum": ["low", "medium", "high"]},
             "task_id": {"type": "integer"}, "status": {"type": "string"},
             "planned_budget_inr": {"type": "number"}, "key": {"type": "string"}, "value": {"type": "number"}},
             "required": ["type"]}}},
         "required": ["actions", "rationale"]}},
]

_TREND_COLS = {"registrations", "identified", "impressions", "clicks", "ctr", "landing_page_sessions", "registration_starts",
               "cost_per_registration", "cancellations", "visitors", "cum_registrations", "cum_spend", "cum_identified", "cum_visitors"}


def _trim_campaign_rows(rows):
    drop = {"planned_start", "planned_end", "reported_reach_summed"}
    return [{k: v for k, v in r.items() if k not in drop} for r in rows]


def execute_tool(name: str, args: dict, ctx: dict) -> dict:
    args = args or {}
    as_of = args.get("as_of") or ctx.get("as_of")
    try:
        if name == "get_overview":
            o = A.overview(as_of)
            o["projection"].pop("by_campaign", None)
            o["targets"].pop("history", None)
            return o
        if name == "get_campaign_performance":
            rows = A.campaign_table(as_of)
            if args.get("campaign"):
                cid = A.resolve_campaign(args["campaign"])
                if not cid:
                    return {"error": f"Unknown campaign '{args['campaign']}'.", "known": list(A.campaign_name_map().values())}
                rows = [r for r in rows if r["campaign_id"] == cid]
            return {"as_of": str(A.resolve_as_of(as_of).date()), "phase": A.phase(A.resolve_as_of(as_of)), "campaigns": _trim_campaign_rows(rows)}
        if name == "get_funnel":
            return A.funnel(as_of, args.get("campaign"))
        if name == "get_trend":
            metric = str(args.get("metric", "registrations")).strip().lower()
            if metric == "spend":
                metric = "marketing_spend_inr"
            if metric not in _TREND_COLS | {"marketing_spend_inr"}:
                return {"error": f"Unknown metric '{metric}'.", "available": sorted(_TREND_COLS | {"spend"})}
            ts = A.timeseries(as_of, args.get("campaign"), "W" if args.get("granularity") == "weekly" else "D")
            rows = [{"period": r["date"], metric: r.get(metric)} for r in ts["rows"]]
            if args.get("last_n"):
                rows = rows[-int(args["last_n"]):]
            elif len(rows) > 60:
                rows = rows[-60:]
            return {"as_of": ts["as_of"], "campaign_id": ts["campaign_id"], "granularity": "weekly (week ending Sunday)" if ts["freq"] == "W" else "daily", "metric": metric, "rows": rows}
        if name == "get_alerts":
            return {"as_of": str(A.resolve_as_of(as_of).date()), "alerts": A.alerts(as_of)}
        if name == "get_projection":
            return A.projection(as_of)
        if name == "get_showup_drivers":
            return A.showup_drivers(as_of)
        if name == "optimise_budget":
            return A.optimise_budget(args.get("total_budget_inr"), as_of)
        if name == "simulate_budget_move":
            return A.simulate_reallocation(args.get("moves", []), as_of)
        if name == "get_next_edition_plan":
            s = planning.scenario(args.get("scenario", "base"))
            s.pop("evidence_2025", None)
            return s
        if name == "list_tasks":
            return {"tasks": A.task_list(args.get("status"), args.get("owner"), args.get("campaign"), as_of)}
        if name == "query_database":
            return run_readonly_sql(args.get("sql", ""))
        if name == "calculate":
            return {"expression": args.get("expression"), "result": safe_calc(str(args.get("expression", "")))}
        if name == "propose_actions":
            return propose_actions(args, ctx)
        return {"error": f"Unknown tool {name}"}
    except Exception as e:  # surface errors to the model so it can recover or say so
        return {"error": f"{type(e).__name__}: {e}"}


# ------------------------------------------------------------------------------------------ SQL + calc
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex|trigger)\b", re.I)


def run_readonly_sql(sql: str) -> dict:
    q = sql.strip().rstrip(";")
    if not re.match(r"^(select|with)\b", q, re.I) or ";" in q or _FORBIDDEN.search(q):
        return {"error": "Only a single read-only SELECT/WITH statement is allowed."}
    conn = db.connect(readonly=True)
    start = time.time()
    conn.set_progress_handler(lambda: 1 if time.time() - start > 5 else 0, 10000)
    try:
        cur = conn.execute(q)
        cols = [c[0] for c in cur.description] if cur.description else []
        rows = cur.fetchmany(201)
        return {"columns": cols, "rows": [list(r) for r in rows[:200]], "row_count_returned": min(len(rows), 200),
                "truncated": len(rows) > 200}
    except sqlite3.Error as e:
        return {"error": f"SQL error: {e}"}
    finally:
        conn.close()


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"round": round, "min": min, "max": max, "abs": abs, "sum": lambda *a: sum(a[0]) if len(a) == 1 else sum(a)}


def safe_calc(expr: str):
    expr = expr.replace(",", "") if re.fullmatch(r"[\d,.\s+\-*/()%]+", expr) else expr

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        if isinstance(n, (ast.List, ast.Tuple)):
            return [ev(e) for e in n.elts]
        raise ValueError("Unsupported expression")

    v = ev(ast.parse(expr, mode="eval"))
    return round(v, 6) if isinstance(v, float) else v


# ------------------------------------------------------------------------------------------ actions
VALID_STATUS = {"todo", "in_progress", "blocked", "done"}


def _resolve_owner(ref):
    if not ref:
        return None
    d = A.load()
    s = str(ref).strip().lower()
    for _, r in d.owners.iterrows():
        if s in (r["owner_id"].lower(), r["owner_name"].lower()) or s in r["owner_name"].lower():
            return r["owner_id"]
    return None


def normalise_action(a: dict) -> dict:
    t = a.get("type")
    out = {"type": t}
    if t == "create_task":
        cid = A.resolve_campaign(a.get("campaign")) if a.get("campaign") else None
        owner = _resolve_owner(a.get("owner"))
        if not owner and cid:
            owner = A.load().campaigns.set_index("campaign_id").loc[cid, "owner_id"]
        out.update(title=(a.get("title") or "Untitled task")[:160], description=a.get("description") or "",
                   campaign_id=cid, owner_id=owner, due_date=(a.get("due_date") or "")[:10] or None,
                   priority=a.get("priority") if a.get("priority") in ("low", "medium", "high") else "medium")
    elif t == "update_task":
        fields = {}
        for k in ["status", "due_date", "priority", "title", "description"]:
            if a.get(k):
                fields[k] = a[k]
        if a.get("owner"):
            fields["owner_id"] = _resolve_owner(a["owner"])
        if "status" in fields and fields["status"] not in VALID_STATUS:
            raise ValueError(f"status must be one of {sorted(VALID_STATUS)}")
        out.update(task_id=int(a.get("task_id")), fields=fields)
    elif t == "set_campaign_status":
        cid = A.resolve_campaign(a.get("campaign"))
        st = (a.get("status") or "").lower()
        if not cid or st not in ("active", "paused", "stopped"):
            raise ValueError("Need a known campaign and status active|paused|stopped")
        out.update(campaign_id=cid, status=st)
    elif t == "set_campaign_budget":
        cid = A.resolve_campaign(a.get("campaign"))
        if not cid or a.get("planned_budget_inr") is None:
            raise ValueError("Need a known campaign and planned_budget_inr")
        out.update(campaign_id=cid, planned_budget_inr=float(a["planned_budget_inr"]))
    elif t in ("update_assumption", "update_guardrail"):
        out.update(key=a.get("key"), value=float(a.get("value")))
    else:
        raise ValueError(f"Unknown action type {t}")
    return out


def describe_action(a: dict) -> str:
    names = A.campaign_name_map()
    owners = dict(zip(A.load().owners["owner_id"], A.load().owners["owner_name"]))
    t = a["type"]
    if t == "create_task":
        return f"Create task '{a['title']}' for {owners.get(a.get('owner_id'), 'unassigned')}" + (f" on {names.get(a['campaign_id'])}" if a.get("campaign_id") else "") + (f", due {a['due_date']}" if a.get("due_date") else "") + f", priority {a['priority']}"
    if t == "update_task":
        return f"Update task #{a['task_id']}: " + ", ".join(f"{k} -> {owners.get(v, v) if k == 'owner_id' else v}" for k, v in a["fields"].items())
    if t == "set_campaign_status":
        return f"Set {names.get(a['campaign_id'])} to {a['status']}"
    if t == "set_campaign_budget":
        return f"Set planned budget of {names.get(a['campaign_id'])} to INR {a['planned_budget_inr']:,.0f}"
    return f"Set {t.replace('update_', '')} '{a['key']}' to {a['value']}"


def propose_actions(args: dict, ctx: dict) -> dict:
    created, errors = [], []
    with db.tx() as conn:
        for a in args.get("actions", []):
            try:
                n = normalise_action(a)
                if n["type"] in ("update_assumption", "update_guardrail"):
                    table = "assumptions" if n["type"] == "update_assumption" else "guardrails"
                    if not conn.execute(f"SELECT 1 FROM {table} WHERE key=?", (n["key"],)).fetchone():
                        raise ValueError(f"Unknown {table[:-1]} key '{n['key']}'")
                if n["type"] == "update_task" and not conn.execute("SELECT 1 FROM tasks WHERE task_id=?", (n["task_id"],)).fetchone():
                    raise ValueError(f"Task #{n['task_id']} does not exist")
                cur = conn.execute("INSERT INTO pending_actions(session_id, action_type, payload, rationale, status, created_at) VALUES(?,?,?,?,?,?)",
                                   (ctx.get("session_id"), n["type"], json.dumps(n), args.get("rationale", ""), "pending", db.now_str()))
                created.append({"action_id": cur.lastrowid, "summary": describe_action(n)})
            except Exception as e:
                errors.append({"input": a, "error": str(e)})
    ctx.setdefault("proposed", []).extend(created)
    return {"status": "awaiting_user_confirmation", "proposed": created, "errors": errors,
            "note": "Nothing has changed yet. The user must click Confirm on each proposal in the chat panel."}


def execute_action(action_id: int, actor: str = "user") -> dict:
    with db.tx() as conn:
        row = conn.execute("SELECT * FROM pending_actions WHERE action_id=?", (action_id,)).fetchone()
        if not row:
            raise ValueError("Action not found")
        if row["status"] != "pending":
            return {"status": row["status"], "result": row["result"]}
        a = json.loads(row["payload"])
        t = a["type"]
        if t == "create_task":
            cur = conn.execute(
                "INSERT INTO tasks(title, description, campaign_id, owner_id, due_date, status, priority, source, linked_insight, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (a["title"], a.get("description"), a.get("campaign_id"), a.get("owner_id"), a.get("due_date"), "todo", a.get("priority", "medium"),
                 "ai copilot", row["rationale"], db.now_str(), db.now_str()))
            result = f"Task #{cur.lastrowid} created"
            db.audit(conn, actor, "create", "task", cur.lastrowid, {"via": "ai proposal", "action_id": action_id, **a})
        elif t == "update_task":
            sets = ", ".join(f"{k}=?" for k in a["fields"]) + ", updated_at=?"
            conn.execute(f"UPDATE tasks SET {sets} WHERE task_id=?", (*a["fields"].values(), db.now_str(), a["task_id"]))
            result = f"Task #{a['task_id']} updated"
            db.audit(conn, actor, "update", "task", a["task_id"], {"via": "ai proposal", "action_id": action_id, **a["fields"]})
        elif t == "set_campaign_status":
            conn.execute("UPDATE campaign_plan SET mgmt_status=?, updated_at=? WHERE campaign_id=?", (a["status"], db.now_str(), a["campaign_id"]))
            result = f"{a['campaign_id']} set to {a['status']}"
            db.audit(conn, actor, "update", "campaign_plan", a["campaign_id"], {"mgmt_status": a["status"], "action_id": action_id})
        elif t == "set_campaign_budget":
            conn.execute("UPDATE campaign_plan SET planned_budget_inr=?, updated_at=? WHERE campaign_id=?", (a["planned_budget_inr"], db.now_str(), a["campaign_id"]))
            result = f"{a['campaign_id']} planned budget set to INR {a['planned_budget_inr']:,.0f}"
            db.audit(conn, actor, "update", "campaign_plan", a["campaign_id"], {"planned_budget_inr": a["planned_budget_inr"], "action_id": action_id})
        else:
            table = "assumptions" if t == "update_assumption" else "guardrails"
            conn.execute(f"UPDATE {table} SET value=? WHERE key=?", (a["value"], a["key"]))
            result = f"{table[:-1]} {a['key']} set to {a['value']}"
            db.audit(conn, actor, "update", table, a["key"], {"value": a["value"], "action_id": action_id})
        conn.execute("UPDATE pending_actions SET status='confirmed', resolved_at=?, result=? WHERE action_id=?", (db.now_str(), result, action_id))
    return {"status": "confirmed", "result": result}


def reject_action(action_id: int) -> dict:
    with db.tx() as conn:
        conn.execute("UPDATE pending_actions SET status='rejected', resolved_at=?, result='Rejected by user' WHERE action_id=? AND status='pending'", (db.now_str(), action_id))
    return {"status": "rejected"}


# ------------------------------------------------------------------------------------------ providers
_runtime_keys: dict = {}


def set_runtime_key(provider: str, key: str) -> None:
    _runtime_keys[provider] = key.strip()


def server_key_configured() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def provider_status() -> dict:
    ak = _runtime_keys.get("anthropic") or os.getenv("ANTHROPIC_API_KEY")
    gk = _runtime_keys.get("gemini") or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    forced = config.LLM_PROVIDER
    if forced == "gemini" and gk:
        p = "gemini"
    elif forced in ("anthropic", "claude") and ak:
        p = "anthropic"
    else:
        p = "anthropic" if ak else ("gemini" if gk else None)
    model = config.CLAUDE_MODEL if p == "anthropic" else config.GEMINI_MODEL if p == "gemini" else None
    return {"provider": p, "model": model, "configured": p is not None, "key_managed_by_server": server_key_configured()}


def _claude_loop(messages: list, ctx: dict, trace: list) -> str:
    import anthropic

    key = _runtime_keys.get("anthropic") or os.getenv("ANTHROPIC_API_KEY")
    client = anthropic.Anthropic(api_key=key, base_url=os.getenv("CLAUDE_API_BASE_URL", "https://api.anthropic.com"), timeout=120.0)
    msgs = list(messages)
    for _ in range(config.MAX_AGENT_STEPS):
        resp = client.beta.messages.create(
            model=config.CLAUDE_MODEL, max_tokens=16000,
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            tools=TOOLS, messages=msgs,
            output_config={"effort": config.CLAUDE_EFFORT},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            return "I can't help with that request."
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        msgs.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use" or not tool_uses:
            text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
            if resp.stop_reason == "max_tokens":
                text += "\n\n(Answer was cut off at the length limit. Ask me to continue.)"
            return text
        results = []
        for tu in tool_uses:
            out = execute_tool(tu.name, dict(tu.input or {}), ctx)
            trace.append({"tool": tu.name, "input": dict(tu.input or {}), "output_preview": _preview(out)})
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps(out, default=str)[:60000],
                            **({"is_error": True} if isinstance(out, dict) and "error" in out else {})})
        msgs.append({"role": "user", "content": results})
    return "I hit the step limit while analysing. Try a narrower question."


def _gemini_schema(s):
    if isinstance(s, dict):
        o = {}
        for k, v in s.items():
            if k == "type":
                o["type"] = str(v).upper()
            elif k in ("properties",):
                o[k] = {pk: _gemini_schema(pv) for pk, pv in v.items()}
            elif k in ("items",):
                o[k] = _gemini_schema(v)
            elif k in ("description", "enum", "required"):
                o[k] = v
        return o
    return s


class ProviderQuotaError(RuntimeError):
    pass


_gemini_state = {"model": None}


def _retry_delay(err_json: dict) -> float:
    for d in (err_json.get("error") or {}).get("details", []) or []:
        if "retryDelay" in d:
            try:
                return float(str(d["retryDelay"]).rstrip("s"))
            except ValueError:
                pass
    return 0.0


def _gemini_post(body: dict, key: str, contents: list):
    """POST generateContent with a wait-and-retry on short rate limits and fallback to lighter models,
    because Gemini free-tier quotas apply per model."""
    import httpx

    base = os.getenv("GEMINI_API_BASE", "https://generativelanguage.googleapis.com")
    fallbacks = os.getenv("GEMINI_FALLBACK_MODELS", "gemini-flash-lite-latest,gemini-flash-latest")
    models = [config.GEMINI_MODEL] + [m.strip() for m in fallbacks.split(",") if m.strip() and m.strip() != config.GEMINI_MODEL]
    if _gemini_state["model"] in models:  # start from the model that last worked
        models.remove(_gemini_state["model"])
        models.insert(0, _gemini_state["model"])
    last = None
    for i, model in enumerate(models):
        if i > 0:  # thought signatures are model specific; drop them when switching model
            for c in contents:
                for part in c.get("parts", []):
                    part.pop("thoughtSignature", None)
        for attempt in range(2):
            r = httpx.post(f"{base}/v1beta/models/{model}:generateContent", json=body, headers={"x-goog-api-key": key}, timeout=120)
            if r.status_code == 200:
                _gemini_state["model"] = model
                return r.json(), model
            try:
                ej = r.json()
            except ValueError:
                ej = {}
            last = (r.status_code, (ej.get("error") or {}).get("message", r.text[:300]))
            if r.status_code == 429:
                delay = _retry_delay(ej)
                if attempt == 0 and 0 < delay <= 25:
                    time.sleep(delay + 0.5)
                    continue
                break  # quota exhausted for this model: try the next one
            if r.status_code == 404 or (r.status_code == 400 and "not found" in str(last[1]).lower()):
                break  # model id not available on this key
            raise RuntimeError(f"Gemini API error {r.status_code}: {str(last[1])[:300]}")
    if last and last[0] == 429:
        raise ProviderQuotaError("The free Gemini quota for this demo is used up for the moment (a Google limit, not an app error). "
                                 "Please try again in a minute, or later today when the daily quota resets. Every dashboard view keeps working.")
    raise RuntimeError(f"Gemini API error {last[0] if last else '?'}: {str(last[1] if last else '')[:300]}")


def _gemini_loop(history: list, ctx: dict, trace: list) -> str:
    key = _runtime_keys.get("gemini") or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    contents = [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]} for m in history]
    decls = [{"name": t["name"], "description": t["description"], "parameters": _gemini_schema(t["input_schema"])} for t in TOOLS]
    for _ in range(config.MAX_AGENT_STEPS):
        body = {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]}, "contents": contents,
                "tools": [{"functionDeclarations": decls}], "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}}}
        data, model = _gemini_post(body, key, contents)
        ctx["model_used"] = model
        cand = (data.get("candidates") or [{}])[0]
        content = cand.get("content") or {"role": "model", "parts": []}
        parts = content.get("parts", [])
        contents.append(content)  # keep thought signatures intact
        calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if not calls:
            return "\n".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought")).strip() or "(no answer)"
        resp_parts = []
        for c in calls:
            out = execute_tool(c["name"], c.get("args") or {}, ctx)
            trace.append({"tool": c["name"], "input": c.get("args") or {}, "output_preview": _preview(out)})
            resp_parts.append({"functionResponse": {"name": c["name"], "response": out if isinstance(out, dict) else {"result": out}}})
        contents.append({"role": "user", "parts": resp_parts})
    return "I hit the step limit while analysing. Try a narrower question."


def _preview(out) -> str:
    s = json.dumps(out, default=str)
    return s[:600] + ("..." if len(s) > 600 else "")


# ------------------------------------------------------------------------------------------ chat
def new_session() -> str:
    sid = uuid.uuid4().hex[:12]
    with db.tx() as conn:
        conn.execute("INSERT INTO chat_sessions VALUES(?,?,?,?)", (sid, "New conversation", db.now_str(), db.now_str()))
    return sid


def get_messages(session_id: str) -> list[dict]:
    conn = db.connect()
    try:
        rows = conn.execute("SELECT * FROM chat_messages WHERE session_id=? ORDER BY id", (session_id,)).fetchall()
        acts = conn.execute("SELECT * FROM pending_actions WHERE session_id=? ORDER BY action_id", (session_id,)).fetchall()
    finally:
        conn.close()
    act_map = {a["action_id"]: dict(a) for a in acts}
    out = []
    for r in rows:
        disp = json.loads(r["display"]) if r["display"] else {}
        ids = [p["action_id"] for p in disp.get("proposed", [])]
        disp["actions"] = [{**act_map[i], "summary": describe_action(json.loads(act_map[i]["payload"]))} for i in ids if i in act_map]
        out.append({"id": r["id"], "role": r["role"], "content": r["content"], "created_at": r["created_at"], **disp})
    return out


def _history_for_llm(session_id: str) -> list[dict]:
    """Prior turns as plain text (tool internals and thinking are not replayed), with the outcome of
    any proposed actions appended so follow-ups know what was confirmed."""
    msgs = get_messages(session_id)
    hist = []
    for m in msgs[-16:]:
        text = m["content"]
        if m["role"] == "assistant" and m.get("actions"):
            text += "\n\n[Action outcomes: " + "; ".join(f"#{a['action_id']} {a['summary']} -> {a['status']}{(' (' + a['result'] + ')') if a.get('result') else ''}" for a in m["actions"]) + "]"
        hist.append({"role": m["role"], "content": text})
    while hist and hist[0]["role"] != "user":
        hist.pop(0)
    return hist


_SNAP_FIELDS = ["campaign_id", "campaign_name", "owner_name", "mgmt_status", "decision", "reasons", "planned_budget_inr", "spend_inr",
                "identified", "registered", "confirmed", "cancelled", "waitlisted", "attended", "registration_rate_matured_21d",
                "cost_per_registration", "cpr_14d", "cpr_prev_14d", "cost_per_attendee", "show_rate_confirmed", "show_rate_registered",
                "brochure_share", "cancel_rate", "ctr_launch", "ctr_7d", "bottleneck"]


def snapshot(as_of: str) -> dict:
    """Compact, engine-computed context for the selected date, so most questions need a single model call."""
    o = A.overview(as_of)
    o["projection"].pop("by_campaign", None)
    o["targets"].pop("history", None)
    o.pop("definitions", None)
    o["data_quality"].pop("import_report", None)
    camps = [{k: r.get(k) for k in _SNAP_FIELDS} for r in A.campaign_table(as_of)]
    tasks = A.task_list(as_of=as_of)
    open_tasks = [{k: t.get(k) for k in ["task_id", "title", "owner_name", "campaign_name", "due_date", "status", "priority", "overdue"]}
                  for t in tasks if t["status"] != "done"]
    return A.clean({"overview": o, "campaigns": camps, "alerts": A.alerts(as_of)[:8], "open_tasks": open_tasks[:15],
                    "tasks_total": len(tasks), "note": "Computed by the analytics engine at end of the selected date (IST). Use tools for anything not here."})


def chat(session_id: str, user_text: str, as_of: str | None = None) -> dict:
    status = provider_status()
    eod = A.resolve_as_of(as_of)
    as_of_str = eod.strftime("%Y-%m-%d")
    ph = A.phase(eod)
    ctx = {"session_id": session_id, "as_of": as_of_str}
    snap = json.dumps(snapshot(as_of_str), separators=(",", ":"), default=str)
    framed = (f"[Selected date in the UI: {as_of_str} ({ph.replace('_', ' ')}). Latest data date: {A.latest_data_date().date()}.]\n"
              f"<data_snapshot>{snap}</data_snapshot>\n\nQuestion: {user_text}")
    trace: list = []
    with db.tx() as conn:
        conn.execute("INSERT INTO chat_messages(session_id, role, content, display, created_at) VALUES(?,?,?,?,?)",
                     (session_id, "user", user_text, json.dumps({"as_of": as_of_str}), db.now_str()))
        conn.execute("UPDATE chat_sessions SET updated_at=?, title=CASE WHEN title='New conversation' THEN ? ELSE title END WHERE session_id=?",
                     (db.now_str(), user_text[:60], session_id))
    if not status["configured"]:
        answer = ("The AI copilot is not connected to a model yet. Add an Anthropic key (ANTHROPIC_API_KEY) or a free Gemini key "
                  "(GEMINI_API_KEY) as an environment variable, or paste one in Settings. Every dashboard number, the optimiser "
                  "and the task tracker work without it.")
        error = "not_configured"
    else:
        history = _history_for_llm(session_id)[:-1] + [{"role": "user", "content": framed}]
        error = None
        try:
            if status["provider"] == "anthropic":
                msgs = [{"role": h["role"], "content": h["content"]} for h in history]
                answer = _claude_loop(msgs, ctx, trace)
            else:
                answer = _gemini_loop(history, ctx, trace)
        except ProviderQuotaError as e:
            answer = str(e)
            error = "provider_quota"
        except Exception as e:
            answer = f"The model call failed: {type(e).__name__}: {str(e)[:300]}"
            error = "provider_error"
    if ctx.get("model_used"):
        status = {**status, "model": ctx["model_used"]}
    display = {"as_of": as_of_str, "trace": trace, "proposed": ctx.get("proposed", []), "provider": status, "error": error}
    with db.tx() as conn:
        cur = conn.execute("INSERT INTO chat_messages(session_id, role, content, display, created_at) VALUES(?,?,?,?,?)",
                           (session_id, "assistant", answer, json.dumps(display, default=str), db.now_str()))
        mid = cur.lastrowid
    return next(m for m in get_messages(session_id) if m["id"] == mid)
