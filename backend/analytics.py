"""Analytics engine. Every number in the dashboard and every number the AI copilot quotes
comes from these functions, so the UI and the chatbot can never disagree.

Metric rules follow the dataset's source guidance:
* A selected date means the end of that day in IST. Nothing after it is visible.
* Registration status is the latest history version effective at or before the date.
* Actual attendance = distinct EXTERNAL people with an admitted AND verified check-in.
* Daily marketing rows are anonymous events, not people. Reach is not de-duplicated across days.
* Spend is net of credits (negative rows) on the posting date.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import db

_cache_lock = threading.Lock()
_cache: dict = {"version": None, "data": None, "derived": {}}

STAGE_LABELS = {
    "impressions": "Impressions (anonymous events)",
    "clicks": "Clicks (anonymous events)",
    "landing_page_sessions": "Landing page sessions (anonymous)",
    "registration_starts": "Registration form starts (anonymous)",
    "identified": "Identified external people",
    "registered": "Registered external people",
    "confirmed": "Currently confirmed",
    "attended": "Verified attendees",
}

DEFAULT_ELASTICITY = {  # response-curve exponent per channel (planning assumption, see README)
    "referrals": 0.80, "college_partners": 0.80, "ambassadors": 0.75, "community": 0.70,
    "organic": 0.50, "paid_social": 0.55, "creators": 0.55,
}
DEFAULT_CAP_MULTIPLE = 3.0  # a channel cannot absorb more than 3x its observed spend in one cycle


# --------------------------------------------------------------------------------------- loading
@dataclass
class Data:
    event: dict
    targets: pd.DataFrame
    campaigns: pd.DataFrame
    daily: pd.DataFrame
    people: pd.DataFrame
    interactions: pd.DataFrame
    registrations: pd.DataFrame
    history: pd.DataFrame
    checkins: pd.DataFrame
    plan: pd.DataFrame
    owners: pd.DataFrame
    tasks: pd.DataFrame
    assumptions: dict
    guardrails: dict


def _ts(s):
    return pd.to_datetime(s, errors="coerce")


def load() -> Data:
    v = db.data_version()
    with _cache_lock:
        if _cache["version"] == v and _cache["data"] is not None:
            return _cache["data"]
    conn = db.connect()
    try:
        q = lambda sql: pd.read_sql_query(sql, conn)
        ev = q("SELECT * FROM event").iloc[0].to_dict()
        for k in ["history_start", "history_end", "event_starts_at", "event_ends_at"]:
            ev[k] = pd.Timestamp(ev[k])
        targets = q("SELECT * FROM targets"); targets["effective_at"] = _ts(targets["effective_at"])
        campaigns = q("SELECT * FROM campaigns")
        for c in ["created_at", "planned_start_at", "planned_end_at"]:
            campaigns[c] = _ts(campaigns[c])
        daily = q("SELECT * FROM campaign_daily"); daily["activity_date"] = _ts(daily["activity_date"])
        people = q("SELECT * FROM people"); people["first_seen_at"] = _ts(people["first_seen_at"])
        inter = q("SELECT * FROM lead_interactions"); inter["occurred_at"] = _ts(inter["occurred_at"])
        regs = q("SELECT * FROM registrations"); regs["registered_at"] = _ts(regs["registered_at"])
        hist = q("SELECT * FROM registration_history"); hist["effective_at"] = _ts(hist["effective_at"])
        chk = q("SELECT * FROM checkins"); chk["occurred_at"] = _ts(chk["occurred_at"])
        plan = q("SELECT * FROM campaign_plan")
        owners = q("SELECT * FROM owners")
        tasks = q("SELECT * FROM tasks")
        assumptions = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM assumptions")}
        guardrails = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM guardrails")}
    finally:
        conn.close()
    ptype = people.set_index("person_id")["person_type"]
    for df in (regs, hist, chk, inter):
        df["person_type"] = df["person_id"].map(ptype)
    data = Data(ev, targets, campaigns, daily, people, inter, regs, hist, chk, plan, owners, tasks, assumptions, guardrails)
    with _cache_lock:
        _cache.update(version=v, data=data, derived={})
    return data


def _memo(key, fn):
    with _cache_lock:
        if key in _cache["derived"]:
            return _cache["derived"][key]
    val = fn()
    with _cache_lock:
        _cache["derived"][key] = val
    return val


# --------------------------------------------------------------------------------------- helpers
def clean(o):
    """Make results JSON safe (numpy types, NaN, timestamps)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    if isinstance(o, (pd.Timestamp,)):
        return None if pd.isna(o) else o.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(o, np.bool_):
        return bool(o)
    if o is pd.NaT:
        return None
    return o


def div(a, b):
    try:
        return None if not b else float(a) / float(b)
    except (TypeError, ValueError):
        return None


def latest_data_date(d: Data | None = None) -> pd.Timestamp:
    d = d or load()
    cands = [d.event["history_end"], d.daily["activity_date"].max(), d.people["first_seen_at"].max(),
             d.registrations["registered_at"].max(), d.history["effective_at"].max(),
             d.checkins["occurred_at"].max(), d.interactions["occurred_at"].max()]
    cands = [c for c in cands if pd.notna(c)]
    return max(cands).normalize()


def resolve_as_of(as_of=None) -> pd.Timestamp:
    """Return the end-of-day timestamp (IST) for a date string; default is the latest data date."""
    d = load()
    day = latest_data_date(d) if not as_of else pd.Timestamp(str(as_of)[:10])
    return day + pd.Timedelta(hours=23, minutes=59, seconds=59)


def phase(eod: pd.Timestamp, d: Data | None = None) -> str:
    d = d or load()
    if eod < d.event["event_starts_at"]:
        return "pre_event"
    if eod < d.event["event_ends_at"]:
        return "event_live"
    return "post_event"


def target_at(eod: pd.Timestamp, d: Data | None = None) -> dict:
    d = d or load()
    t = d.targets[d.targets["effective_at"] <= eod].sort_values("effective_at")
    if t.empty:
        t = d.targets.sort_values("effective_at").head(1)
        note = "No target version was effective yet; showing the first plan."
    else:
        note = None
    r = t.iloc[-1]
    return {"target_version": r["target_version"], "effective_at": r["effective_at"],
            "identified_goal": float(r["identified_external_people_goal"]),
            "registration_goal": float(r["registration_goal"]),
            "visitors_goal": float(r["unique_external_visitors_goal"]),
            "budget_inr": float(r["marketing_budget_inr"]), "note": note,
            "history": d.targets.sort_values("effective_at").to_dict("records")}


def campaign_name_map(d: Data | None = None) -> dict:
    d = d or load()
    return dict(zip(d.campaigns["campaign_id"], d.campaigns["campaign_name"]))


def resolve_campaign(ref, d: Data | None = None):
    """Accept a campaign id, name or channel (case-insensitive)."""
    if ref is None or ref == "":
        return None
    d = d or load()
    s = str(ref).strip().lower()
    for _, r in d.campaigns.iterrows():
        if s in (str(r["campaign_id"]).lower(), str(r["campaign_name"]).lower(), str(r["channel"]).lower()):
            return r["campaign_id"]
    for _, r in d.campaigns.iterrows():
        if s in str(r["campaign_name"]).lower():
            return r["campaign_id"]
    return None


# --------------------------------------------------------------------------------------- core state
def state(as_of=None) -> dict:
    """Person-level state as of end of day. Returned frames are already filtered and de-duplicated."""
    d = load()
    eod = resolve_as_of(as_of)
    key = ("state", eod)

    def build():
        ext_people = d.people[(d.people["person_type"] == "external") & (d.people["first_seen_at"] <= eod)]
        regs = d.registrations[(d.registrations["registered_at"] <= eod)]
        regs_ext = regs[regs["person_type"] == "external"]
        h = d.history[d.history["effective_at"] <= eod].sort_values(["registration_id", "effective_at", "history_id"])
        latest = h.groupby("registration_id").tail(1).set_index("registration_id")["status"]
        regs_ext = regs_ext.assign(status=regs_ext["registration_id"].map(latest).fillna("interested"))
        chk = d.checkins[d.checkins["occurred_at"] <= eod]
        verified = chk[(chk["result"] == "admitted") & (chk["verification"] == "verified")]
        verified_ext = verified[verified["person_type"] == "external"]
        first_visit = verified_ext.sort_values("occurred_at").groupby("person_id").head(1)
        reg_campaign = d.registrations.drop_duplicates("person_id").set_index("person_id")["campaign_id"]
        first_visit = first_visit.assign(
            attributed_campaign=first_visit["person_id"].map(reg_campaign).fillna(first_visit["campaign_id"]).fillna("UNATTRIBUTED"),
            registered=first_visit["person_id"].isin(regs_ext["person_id"]))
        daily = d.daily[d.daily["activity_date"] <= eod]
        inter = d.interactions[d.interactions["occurred_at"] <= eod]
        return dict(eod=eod, people=ext_people, regs=regs_ext, all_regs=regs, checkins=chk, verified=verified_ext,
                    visitors=first_visit, daily=daily, inter=inter)

    return _memo(key, build)


def overview(as_of=None) -> dict:
    d = load()
    s = state(as_of)
    eod = s["eod"]
    tgt = target_at(eod, d)
    regs = s["regs"]
    status_counts = regs.drop_duplicates("registration_id")["status"].value_counts().to_dict()
    visitors = s["visitors"]
    spend = float(s["daily"]["marketing_spend_inr"].sum())
    n_ident = int(s["people"]["person_id"].nunique())
    n_reg = int(regs["person_id"].nunique())
    n_vis = int(visitors["person_id"].nunique())
    walkins = int((~visitors["registered"]).sum())
    attended_reg = int(visitors["registered"].sum())
    start, ev_start = d.event["history_start"], d.event["event_starts_at"]
    elapsed = max(0.0, min(1.0, (eod - start) / (ev_start - start)))
    proj = projection(as_of)
    ph = phase(eod, d)
    excluded = d.people[d.people["person_type"] != "external"]["person_type"].value_counts().to_dict()
    raw_checkins = s["checkins"]
    out = {
        "as_of": eod.strftime("%Y-%m-%d"), "phase": ph,
        "event": {"name": d.event["event_name"], "starts_at": d.event["event_starts_at"], "ends_at": d.event["event_ends_at"],
                  "days_to_event": int((ev_start.normalize() - eod.normalize()).days)},
        "targets": tgt,
        "kpis": {
            "identified_external_people": n_ident,
            "registered_external_people": n_reg,
            "status_counts": status_counts,
            "confirmed": int(status_counts.get("confirmed", 0)),
            "verified_unique_external_visitors": n_vis,
            "visitors_registered": attended_reg,
            "visitors_walk_in": walkins,
            "spend_inr": spend,
            "budget_inr": tgt["budget_inr"],
            "budget_used_pct": div(spend, tgt["budget_inr"]),
            "cost_per_registration": div(spend, n_reg),
            "cost_per_verified_visitor": div(spend, n_vis) if n_vis else None,
            "registration_rate": div(n_reg, n_ident),
            "show_rate_of_registered": div(attended_reg, n_reg) if ph != "pre_event" else None,
            "show_rate_of_confirmed": div(attended_reg, status_counts.get("confirmed", 0)) if ph != "pre_event" else None,
        },
        "progress": {
            "identified_pct": div(n_ident, tgt["identified_goal"]),
            "registration_pct": div(n_reg, tgt["registration_goal"]),
            "visitors_pct": div(n_vis, tgt["visitors_goal"]),
            "time_elapsed_pct": elapsed,
            "registration_pacing_gap": (div(n_reg, tgt["registration_goal"]) or 0) - elapsed,
        },
        "projection": proj,
        "data_quality": {
            "excluded_non_external_people": excluded,
            "checkin_events_total": int(len(raw_checkins)),
            "checkin_events_not_admitted_verified": int(len(raw_checkins) - len(raw_checkins[(raw_checkins["result"] == "admitted") & (raw_checkins["verification"] == "verified")])),
            "repeat_admissions_same_person": int(len(s["verified"]) - s["verified"]["person_id"].nunique()),
            "import_report": db.get_meta("import_report"),
        },
        "definitions": {
            "verified_unique_external_visitors": "Distinct external person_id with at least one check-in where result=admitted and verification=verified, at or before the selected date.",
            "registered_external_people": "Distinct external person_id with a registration created at or before the selected date (any current status).",
            "identified_external_people": "Distinct external person_id first seen at or before the selected date.",
            "spend_inr": "Net posted marketing spend (debits less credits) with activity_date at or before the selected date.",
        },
    }
    return clean(out)


# --------------------------------------------------------------------------------------- campaigns
def campaign_table(as_of=None) -> list[dict]:
    d = load()
    s = state(as_of)
    eod = s["eod"]
    ph = phase(eod, d)
    g = d.guardrails
    W = 14
    rows = []
    daily, people, regs, visitors, inter = s["daily"], s["people"], s["regs"], s["visitors"], s["inter"]
    brochure = set(inter[inter["event_type"] == "brochure_download"]["person_id"])
    question = set(inter[inter["event_type"] == "event_question_submitted"]["person_id"])
    opted = set(inter[inter["event_type"] == "opted_out"]["person_id"])
    plan = d.plan.set_index("campaign_id")
    owners = dict(zip(d.owners["owner_id"], d.owners["owner_name"]))
    tot_spend = float(daily["marketing_spend_inr"].sum())
    tot_regs = int(regs["person_id"].nunique())
    blended_cpr = div(tot_spend, tot_regs)

    for _, c in d.campaigns.iterrows():
        cid = c["campaign_id"]
        dd = daily[daily["campaign_id"] == cid]
        pp = people[people["first_campaign_id"] == cid]
        rr = regs[regs["campaign_id"] == cid].drop_duplicates("registration_id")
        vv = visitors[visitors["attributed_campaign"] == cid]
        st = rr["status"].value_counts().to_dict()
        spend = float(dd["marketing_spend_inr"].sum())
        n_id, n_reg = int(pp["person_id"].nunique()), int(rr["person_id"].nunique())
        n_att = int(vv["person_id"].nunique())
        conf = int(st.get("confirmed", 0))
        imp, clk = float(dd["impressions"].sum()), float(dd["clicks"].sum())
        # recent windows
        w_start = eod.normalize() - pd.Timedelta(days=W - 1)
        p_start = w_start - pd.Timedelta(days=W)
        spend_w = float(dd[dd["activity_date"] >= w_start]["marketing_spend_inr"].sum())
        regs_w = int(rr[rr["registered_at"] >= w_start]["person_id"].nunique())
        spend_p = float(dd[(dd["activity_date"] >= p_start) & (dd["activity_date"] < w_start)]["marketing_spend_inr"].sum())
        regs_p = int(rr[(rr["registered_at"] >= p_start) & (rr["registered_at"] < w_start)]["person_id"].nunique())
        active_days = dd[dd["impressions"] > 0].sort_values("activity_date")
        launch = active_days.head(21)
        ctr_launch = div(launch["clicks"].sum(), launch["impressions"].sum())
        last7 = dd[dd["activity_date"] >= eod.normalize() - pd.Timedelta(days=6)]
        ctr_7d = div(last7["clicks"].sum(), last7["impressions"].sum())
        reg_people = set(rr["person_id"])
        matured = pp[pp["first_seen_at"] <= eod - pd.Timedelta(days=21)]
        reg_rate_matured = div(len(set(matured["person_id"]) & reg_people), matured["person_id"].nunique())
        planned = float(plan.loc[cid, "planned_budget_inr"]) if cid in plan.index and pd.notna(plan.loc[cid, "planned_budget_inr"]) else None
        mgmt = plan.loc[cid, "mgmt_status"] if cid in plan.index else "active"
        row = {
            "campaign_id": cid, "campaign_name": c["campaign_name"], "channel": c["channel"],
            "owner_id": c["owner_id"], "owner_name": owners.get(c["owner_id"], c["owner_name"]),
            "mgmt_status": mgmt, "planned_start": c["planned_start_at"], "planned_end": c["planned_end_at"],
            "planned_budget_inr": planned, "spend_inr": spend, "budget_used_pct": div(spend, planned),
            "impressions": imp, "clicks": clk, "reported_reach_summed": float(dd["reported_reach"].sum()),
            "landing_page_sessions": float(dd["landing_page_sessions"].sum()),
            "registration_starts_anonymous": float(dd["registration_starts"].sum()),
            "identified": n_id, "registered": n_reg, "confirmed": conf,
            "cancelled": int(st.get("cancelled", 0)), "waitlisted": int(st.get("waitlisted", 0)),
            "interested": int(st.get("interested", 0)), "attended": n_att,
            "ctr": div(clk, imp), "ctr_launch": ctr_launch, "ctr_7d": ctr_7d,
            "registration_rate": div(n_reg, n_id), "registration_rate_matured_21d": reg_rate_matured,
            "matured_identified_21d": int(matured["person_id"].nunique()), "confirm_rate": div(conf, n_reg),
            "cancel_rate": div(st.get("cancelled", 0), n_reg),
            "show_rate_registered": div(n_att, n_reg) if ph != "pre_event" else None,
            "show_rate_confirmed": div(n_att, conf) if ph != "pre_event" else None,
            "cost_per_identified": div(spend, n_id), "cost_per_registration": div(spend, n_reg),
            "cost_per_attendee": div(spend, n_att) if n_att else None,
            "brochure_share": div(len(reg_people & brochure), n_reg),
            "question_share": div(len(reg_people & question), n_reg),
            "opt_out_rate": div(len(set(pp["person_id"]) & opted), n_id),
            "spend_14d": spend_w, "registrations_14d": regs_w, "cpr_14d": div(spend_w, regs_w),
            "spend_prev_14d": spend_p, "registrations_prev_14d": regs_p, "cpr_prev_14d": div(spend_p, regs_p),
            "share_of_spend": div(spend, tot_spend), "share_of_registrations": div(n_reg, tot_regs),
        }
        row["decision"], row["reasons"] = _decide(row, g, ph, blended_cpr)
        row["bottleneck"] = None
        rows.append(row)
    _bottlenecks(rows)
    return clean(rows)


def _decide(r: dict, g: dict, ph: str, blended_cpr) -> tuple[str, list[str]]:
    """Scale / change / stop / hold with the evidence behind it. Thresholds live in the guardrails table."""
    reasons, flags = [], []
    if r["mgmt_status"] in ("stopped", "paused"):
        return r["mgmt_status"].upper(), [f"Campaign is {r['mgmt_status']} by the team."]
    if ph == "post_event":
        cpa = r["cost_per_attendee"]
        if cpa is not None and cpa > g.get("cpa_stop_min", 250):
            flags.append("stop"); reasons.append(f"Cost per verified attendee INR {cpa:,.0f} is above the INR {g.get('cpa_stop_min', 250):,.0f} stop line.")
        elif cpa is not None and cpa < g.get("cpa_scale_max", 100):
            flags.append("scale"); reasons.append(f"Cost per verified attendee INR {cpa:,.0f} is below the INR {g.get('cpa_scale_max', 100):,.0f} scale line.")
        if r["show_rate_confirmed"] is not None and r["show_rate_confirmed"] < g.get("show_rate_min", 0.65):
            flags.append("change"); reasons.append(f"Only {r['show_rate_confirmed']:.0%} of confirmed registrants attended (line: {g.get('show_rate_min', 0.65):.0%}).")
    else:
        cpr = r["cpr_14d"]
        if cpr is not None and cpr > g.get("cpr_stop_min", 250):
            flags.append("stop"); reasons.append(f"14-day cost per registration INR {cpr:,.0f} is above the INR {g.get('cpr_stop_min', 250):,.0f} stop line.")
        elif cpr is not None and cpr < g.get("cpr_scale_max", 90) and r["registrations_14d"] >= 20:
            flags.append("scale"); reasons.append(f"14-day cost per registration INR {cpr:,.0f} is below the INR {g.get('cpr_scale_max', 90):,.0f} scale line with {r['registrations_14d']} new registrations.")
        if r["spend_14d"] == 0 and r["registrations_14d"] > 0:
            reasons.append(f"{r['registrations_14d']} registrations in 14 days with no new spend posted (spend posts in lumps, so read with the 28-day view).")
    if r["ctr_launch"] and r["ctr_7d"] is not None and r["ctr_7d"] < g.get("ctr_fatigue_ratio", 0.65) * r["ctr_launch"]:
        flags.append("change"); reasons.append(f"7-day CTR {r['ctr_7d']:.2%} is {r['ctr_7d'] / r['ctr_launch']:.0%} of launch CTR {r['ctr_launch']:.2%}: creative fatigue.")
    rrm = r["registration_rate_matured_21d"]
    if rrm is not None and r["matured_identified_21d"] >= 30 and rrm < g.get("reg_rate_min", 0.7):
        flags.append("change"); reasons.append(f"Only {rrm:.0%} of people identified 21+ days ago have registered (line: {g.get('reg_rate_min', 0.7):.0%}).")
    if r["cancel_rate"] is not None and r["registered"] >= 30 and r["cancel_rate"] > g.get("cancel_rate_max", 0.08):
        flags.append("change"); reasons.append(f"{r['cancel_rate']:.0%} of registrations are cancelled (line: {g.get('cancel_rate_max', 0.08):.0%}).")
    if ph == "pre_event" and r["brochure_share"] is not None and r["registered"] >= 30 and r["brochure_share"] < g.get("engagement_depth_min", 0.45):
        flags.append("change"); reasons.append(f"Only {r['brochure_share']:.0%} of registrants downloaded the brochure, a leading indicator of no-shows.")
    if "stop" in flags:
        return "STOP", reasons
    if "change" in flags:
        return ("CHANGE" if "scale" not in flags else "SCALE WITH FIX"), reasons
    if "scale" in flags:
        return "SCALE", reasons
    return "HOLD", reasons or ["Within all guardrails."]


def _bottlenecks(rows: list[dict]) -> None:
    """For each campaign, the funnel step losing the most people versus the portfolio average rate."""
    steps = [("identified", "registered", "Identified to registered"),
             ("registered", "confirmed", "Registered to confirmed"),
             ("confirmed", "attended", "Confirmed to attended")]
    totals = {k: sum(r[k] or 0 for r in rows) for k in ["identified", "registered", "confirmed", "attended"]}
    for r in rows:
        worst, worst_loss = None, 0.0
        for a, b, label in steps:
            if b == "attended" and totals["attended"] == 0:
                continue
            avg = div(totals[b], totals[a])
            rate = div(r[b], r[a])
            if avg is None or rate is None:
                continue
            loss = (avg - rate) * r[a]
            if loss > worst_loss:
                worst, worst_loss = {"step": label, "rate": rate, "portfolio_rate": avg, "people_lost_vs_average": loss}, loss
        r["bottleneck"] = worst


# --------------------------------------------------------------------------------------- funnel & series
def funnel(as_of=None, campaign=None) -> dict:
    d = load()
    s = state(as_of)
    cid = resolve_campaign(campaign, d) if campaign else None
    daily, people, regs, visitors = s["daily"], s["people"], s["regs"], s["visitors"]
    if cid:
        daily = daily[daily["campaign_id"] == cid]
        people = people[people["first_campaign_id"] == cid]
        regs = regs[regs["campaign_id"] == cid]
        visitors = visitors[visitors["attributed_campaign"] == cid]
    regs = regs.drop_duplicates("registration_id")
    vals = {
        "impressions": float(daily["impressions"].sum()), "clicks": float(daily["clicks"].sum()),
        "landing_page_sessions": float(daily["landing_page_sessions"].sum()),
        "registration_starts": float(daily["registration_starts"].sum()),
        "identified": int(people["person_id"].nunique()), "registered": int(regs["person_id"].nunique()),
        "confirmed": int((regs["status"] == "confirmed").sum()),
        "attended": int(visitors[visitors["registered"]]["person_id"].nunique()),
    }
    stages, prev = [], None
    for k in STAGE_LABELS:
        stages.append({"key": k, "label": STAGE_LABELS[k], "value": vals[k],
                       "unit": "events" if k in ("impressions", "clicks", "landing_page_sessions", "registration_starts") else "people",
                       "conversion_from_previous": div(vals[k], prev) if prev else None})
        prev = vals[k]
    walkins = int((~visitors["registered"]).sum()) if not cid else 0
    return clean({"as_of": s["eod"].strftime("%Y-%m-%d"), "campaign_id": cid, "stages": stages,
                  "walk_in_visitors": walkins,
                  "note": "Stages up to registration starts are anonymous platform events, so conversion from sessions to identified people is approximate."})


def timeseries(as_of=None, campaign=None, freq="D") -> dict:
    d = load()
    s = state(as_of)
    eod = s["eod"]
    cid = resolve_campaign(campaign, d) if campaign else None
    start = d.event["history_start"].normalize()
    idx = pd.date_range(start, eod.normalize(), freq="D")
    daily, people, regs, visitors = s["daily"], s["people"], s["regs"].drop_duplicates("registration_id"), s["visitors"]
    hist = d.history[(d.history["effective_at"] <= eod) & (d.history["person_type"] == "external")]
    if cid:
        daily = daily[daily["campaign_id"] == cid]; people = people[people["first_campaign_id"] == cid]
        regs = regs[regs["campaign_id"] == cid]; visitors = visitors[visitors["attributed_campaign"] == cid]
        hist = hist[hist["campaign_id"] == cid]
    agg = daily.groupby("activity_date")[["impressions", "clicks", "landing_page_sessions", "registration_starts", "marketing_spend_inr"]].sum()
    df = agg.reindex(idx, fill_value=0)
    df["identified"] = people.groupby(people["first_seen_at"].dt.normalize())["person_id"].nunique().reindex(idx, fill_value=0)
    df["registrations"] = regs.groupby(regs["registered_at"].dt.normalize())["person_id"].nunique().reindex(idx, fill_value=0)
    canc = hist[hist["status"] == "cancelled"]
    df["cancellations"] = canc.groupby(canc["effective_at"].dt.normalize())["history_id"].nunique().reindex(idx, fill_value=0)
    df["visitors"] = visitors.groupby(visitors["occurred_at"].dt.normalize())["person_id"].nunique().reindex(idx, fill_value=0)
    if freq.upper().startswith("W"):
        df = df.resample("W-SUN").sum()
    df["ctr"] = df["clicks"] / df["impressions"].replace(0, np.nan)
    df["cost_per_registration"] = df["marketing_spend_inr"] / df["registrations"].replace(0, np.nan)
    df["cum_registrations"] = df["registrations"].cumsum()
    df["cum_spend"] = df["marketing_spend_inr"].cumsum()
    df["cum_identified"] = df["identified"].cumsum()
    df["cum_visitors"] = df["visitors"].cumsum()
    # linear pacing line toward the registration goal effective on each date (whole portfolio only)
    if not cid:
        ev = d.event["event_starts_at"].normalize()
        tg = d.targets.sort_values("effective_at")
        goals = [float(tg[tg["effective_at"] <= t + pd.Timedelta(hours=23, minutes=59)]["registration_goal"].iloc[-1]) if (tg["effective_at"] <= t + pd.Timedelta(hours=23, minutes=59)).any() else float(tg["registration_goal"].iloc[0]) for t in df.index]
        frac = np.clip((df.index - start) / (ev - start), 0, 1)
        df["registration_pacing_target"] = np.array(goals) * np.asarray(frac, dtype=float)
    out = df.reset_index().rename(columns={"index": "date"})
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    return clean({"as_of": eod.strftime("%Y-%m-%d"), "campaign_id": cid, "freq": "W" if freq.upper().startswith("W") else "D",
                  "rows": out.to_dict("records")})


# --------------------------------------------------------------------------------------- projection
def projection(as_of=None) -> dict:
    """Projected final verified unique external visitors. Uses only data visible at the date plus
    the editable assumptions table, so a replayed date never sees later outcomes."""
    d = load()
    s = state(as_of)
    eod = s["eod"]
    ph = phase(eod, d)
    A = d.assumptions
    tgt = target_at(eod, d)
    actual = int(s["visitors"]["person_id"].nunique())
    if ph == "post_event":
        return clean({"method": "actual", "projected_visitors": actual, "low": actual, "high": actual,
                      "goal": tgt["visitors_goal"], "gap_to_goal": actual - tgt["visitors_goal"],
                      "note": "Event is over. The projection equals the verified actual."})
    ev_start = d.event["event_starts_at"]
    close = ev_start.normalize() - pd.Timedelta(days=int(A.get("registration_close_days", 2)))
    days_left = max(0, (close - eod.normalize()).days)
    W = int(A.get("run_rate_window_days", 14))
    w_start = eod.normalize() - pd.Timedelta(days=W - 1)
    regs = s["regs"].drop_duplicates("registration_id")
    plan = d.plan.set_index("campaign_id")
    prior = float(A.get("show_rate_prior", 0.72))
    pend = float(A.get("pending_confirm_rate", 0.85))
    walk = float(A.get("walkin_share", 0.06))
    per = []
    base_total = 0.0
    for _, c in d.campaigns.iterrows():
        cid = c["campaign_id"]
        rr = regs[regs["campaign_id"] == cid]
        conf = int((rr["status"] == "confirmed").sum())
        intr = int((rr["status"] == "interested").sum())
        n = len(rr)
        confirm_share = div(conf + pend * intr, n) or 0.85
        mgmt = plan.loc[cid, "mgmt_status"] if cid in plan.index else "active"
        rate = rr[rr["registered_at"] >= w_start]["person_id"].nunique() / W
        active_days = days_left
        if pd.notna(c["planned_end_at"]):
            active_days = max(0, min(days_left, (c["planned_end_at"].normalize() - eod.normalize()).days))
        if mgmt in ("stopped", "paused"):
            active_days = 0
        new_regs = rate * active_days
        sr = plan.loc[cid, "show_rate_prior"] if cid in plan.index and pd.notna(plan.loc[cid, "show_rate_prior"]) else prior
        exp_att = (conf + pend * intr + new_regs * confirm_share) * float(sr)
        base_total += exp_att
        per.append({"campaign_id": cid, "campaign_name": c["campaign_name"], "confirmed_now": conf, "interested_now": intr,
                    "run_rate_per_day": rate, "projected_new_registrations": new_regs, "show_rate_used": float(sr),
                    "expected_registered_attendees": exp_att})
    projected = base_total / (1 - walk) if walk < 1 else base_total
    low = projected * (prior - 0.08) / prior * 0.95
    high = projected * (prior + 0.08) / prior * 1.05
    if ph == "event_live":
        projected, low, high = max(projected, actual), max(low, actual), max(high, actual)
    return clean({"method": "run-rate + show-rate prior", "projected_visitors": projected, "low": low, "high": high,
                  "goal": tgt["visitors_goal"], "gap_to_goal": projected - tgt["visitors_goal"],
                  "days_until_registration_close": days_left, "by_campaign": per,
                  "assumptions_used": {"show_rate_prior": prior, "pending_confirm_rate": pend, "walkin_share": walk,
                                       "run_rate_window_days": W},
                  "note": "Projection = (confirmed + likely confirmations + run-rate registrations) x show-rate prior, grossed up for walk-ins. Range varies show rate by 8 points and volume by 5%. All assumptions are editable."})


# --------------------------------------------------------------------------------------- show-up drivers
def showup_drivers(as_of=None) -> dict:
    """Which observable signals separate confirmed registrants who attended from those who did not.
    Only meaningful once the event is over (needs outcomes)."""
    d = load()
    s = state(as_of)
    if phase(s["eod"], d) == "pre_event":
        return {"available": False, "reason": "Attendance outcomes are not observable before the event. Use the leading indicators (brochure downloads, questions, cancellations) instead."}
    key = ("drivers", s["eod"])

    def build():
        regs = s["regs"].drop_duplicates("registration_id")
        conf = regs[regs["status"] == "confirmed"].copy()
        att = set(s["visitors"]["person_id"])
        conf["attended"] = conf["person_id"].isin(att)
        inter = s["inter"]
        ev_counts = inter.pivot_table(index="person_id", columns="event_type", values="interaction_id", aggfunc="count", fill_value=0)
        conf = conf.merge(ev_counts, left_on="person_id", right_index=True, how="left").fillna(0)
        hist_n = d.history[d.history["effective_at"] <= s["eod"]].groupby("registration_id").size()
        conf["reconfirmed"] = conf["registration_id"].map(hist_n).fillna(0) > 2
        conf["lead_days"] = (d.event["event_starts_at"].normalize() - conf["registered_at"].dt.normalize()).dt.days
        base = conf["attended"].mean()
        signals = []
        for col, label in [("brochure_download", "Downloaded the brochure"), ("event_question_submitted", "Asked an event question"),
                           ("nurture_email_opened", "Opened a nurture email"), ("nurture_email_clicked", "Clicked a nurture email"),
                           ("nurture_email_sent", "Received a nurture email"), ("opted_out", "Opted out of messages")]:
            if col not in conf:
                continue
            m = conf[col] > 0
            if m.sum() < 10 or (~m).sum() < 10:
                continue
            signals.append({"signal": label, "with_signal_rate": conf[m]["attended"].mean(), "without_signal_rate": conf[~m]["attended"].mean(),
                            "lift_points": conf[m]["attended"].mean() - conf[~m]["attended"].mean(), "n_with": int(m.sum()), "n_without": int((~m).sum())})
        lead = conf.groupby(pd.cut(conf["lead_days"], [-1, 14, 28, 42, 60, 400], labels=["0-14", "15-28", "29-42", "43-60", "60+"]), observed=True)["attended"].agg(["mean", "size"]).reset_index()
        by_c = conf.groupby("campaign_id")["attended"].agg(["mean", "size"]).reset_index()
        names = campaign_name_map(d)
        model = _fit_model(conf)
        return clean({"available": True, "baseline_show_rate_confirmed": base, "n_confirmed": len(conf), "signals": sorted(signals, key=lambda x: -abs(x["lift_points"])),
                      "by_lead_time_days": lead.rename(columns={"lead_days": "bucket", "mean": "show_rate", "size": "n"}).to_dict("records"),
                      "by_campaign": [{"campaign_id": r["campaign_id"], "campaign_name": names.get(r["campaign_id"]), "show_rate": r["mean"], "n": int(r["size"])} for _, r in by_c.iterrows()],
                      "model": model,
                      "caveat": "Associations, not causal effects. People who download a brochure may already be more committed."})

    return _memo(key, build)


def _fit_model(conf: pd.DataFrame) -> dict:
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.model_selection import StratifiedKFold, cross_val_score
    except Exception:  # pragma: no cover
        return {"available": False}
    X = pd.get_dummies(conf["campaign_id"], prefix="campaign", drop_first=False).astype(float)
    for col in ["brochure_download", "event_question_submitted", "nurture_email_opened", "opted_out"]:
        X[col] = (conf[col] > 0).astype(float) if col in conf else 0.0
    X["registered_43_plus_days_out"] = (conf["lead_days"] > 42).astype(float)
    y = conf["attended"].astype(int)
    if y.nunique() < 2 or len(y) < 50:
        return {"available": False}
    clf = LogisticRegression(max_iter=1000, C=1.0)
    auc = cross_val_score(clf, X, y, cv=StratifiedKFold(5, shuffle=True, random_state=7), scoring="roc_auc").mean()
    clf.fit(X, y)
    coefs = sorted([{"feature": f, "odds_ratio": float(np.exp(w))} for f, w in zip(X.columns, clf.coef_[0])], key=lambda r: -abs(math.log(r["odds_ratio"])))
    return {"available": True, "type": "logistic regression", "cv_auc": float(auc), "odds_ratios": coefs,
            "note": "Trained on this edition's outcomes. Use it to score next edition's registrants for reminder calls."}


# --------------------------------------------------------------------------------------- budget optimiser
def response_curves(as_of=None) -> list[dict]:
    """Per campaign: observed spend B0 and expected verified attendees A0, plus a diminishing-returns exponent.
    Pre-event, A0 = registrations x confirm share x show-rate prior. Post-event, A0 = verified attendees."""
    d = load()
    rows = campaign_table(as_of)
    ph = phase(resolve_as_of(as_of), d)
    prior = float(d.assumptions.get("show_rate_prior", 0.72))
    out = []
    for r in rows:
        if ph == "post_event":
            a0 = r["attended"]
        else:
            a0 = (r["confirmed"] + 0.85 * r["interested"]) * prior
        beta = float(d.assumptions.get(f"elasticity_{r['channel']}", DEFAULT_ELASTICITY.get(r["channel"], 0.6)))
        out.append({"campaign_id": r["campaign_id"], "campaign_name": r["campaign_name"], "channel": r["channel"],
                    "spend_inr": r["spend_inr"], "expected_attendees_now": a0, "elasticity": beta,
                    "cap_inr": DEFAULT_CAP_MULTIPLE * (r["spend_inr"] or 0), "mgmt_status": r["mgmt_status"]})
    return clean(out)


def _curve(a0, b0, beta, b):
    if b <= 0 or b0 <= 0 or a0 <= 0:
        return 0.0
    return a0 * (b / b0) ** beta


def optimise_budget(total_budget=None, as_of=None, step=1000, locked: dict | None = None) -> dict:
    """Greedy marginal allocation on power-law response curves (equalises marginal cost per attendee)."""
    d = load()
    curves = [c for c in response_curves(as_of) if c["mgmt_status"] not in ("stopped",)]
    if total_budget is None:
        total_budget = target_at(resolve_as_of(as_of), d)["budget_inr"]
    locked = locked or {}
    alloc = {c["campaign_id"]: float(locked.get(c["campaign_id"], min(2000.0, c["cap_inr"]))) for c in curves}
    cmap = {c["campaign_id"]: c for c in curves}
    while sum(alloc.values()) + step <= total_budget:
        best, gain = None, -1.0
        for cid, c in cmap.items():
            if cid in locked or alloc[cid] + step > c["cap_inr"]:
                continue
            g = _curve(c["expected_attendees_now"], c["spend_inr"], c["elasticity"], alloc[cid] + step) - _curve(c["expected_attendees_now"], c["spend_inr"], c["elasticity"], alloc[cid])
            if g > gain:
                best, gain = cid, g
        if best is None:
            break
        alloc[best] += step
    rows, tot_now, tot_new = [], 0.0, 0.0
    for cid, c in cmap.items():
        now = c["expected_attendees_now"]
        new = _curve(now, c["spend_inr"], c["elasticity"], alloc[cid])
        marg = _curve(now, c["spend_inr"], c["elasticity"], alloc[cid] + step) - new
        tot_now += now; tot_new += new
        rows.append({"campaign_id": cid, "campaign_name": c["campaign_name"], "current_spend_inr": c["spend_inr"],
                     "recommended_spend_inr": alloc[cid], "change_inr": alloc[cid] - c["spend_inr"],
                     "expected_attendees_current_mix": now, "expected_attendees_recommended": new,
                     "marginal_cost_per_attendee": div(step, marg) if marg > 0 else None, "elasticity": c["elasticity"]})
    return clean({"total_budget_inr": total_budget, "allocation": sorted(rows, key=lambda r: -r["recommended_spend_inr"]),
                  "expected_attendees_current_mix": tot_now, "expected_attendees_recommended": tot_new,
                  "uplift": tot_new - tot_now,
                  "method": "Each campaign follows attendees = A0 x (spend / observed spend) ^ elasticity, capped at 3x observed spend. Budget goes in INR 1,000 steps to the campaign with the highest marginal attendees.",
                  "assumption_flag": "Elasticities are planning assumptions (editable), not measured. Treat the output as a direction and size of bet, then validate with a holdout test."})


def simulate_reallocation(moves: list[dict], as_of=None) -> dict:
    curves = {c["campaign_id"]: c for c in response_curves(as_of)}
    d = load()
    spend = {k: v["spend_inr"] for k, v in curves.items()}
    for m in moves:
        f, t = resolve_campaign(m.get("from"), d), resolve_campaign(m.get("to"), d)
        amt = float(m.get("amount_inr", 0))
        if f:
            spend[f] = max(0.0, spend[f] - amt)
        if t:
            spend[t] = spend[t] + amt
    rows, delta = [], 0.0
    for cid, c in curves.items():
        now = c["expected_attendees_now"]
        new = _curve(now, c["spend_inr"], c["elasticity"], spend[cid]) if spend[cid] != c["spend_inr"] else now
        delta += new - now
        if spend[cid] != c["spend_inr"]:
            rows.append({"campaign_id": cid, "campaign_name": c["campaign_name"], "spend_before": c["spend_inr"], "spend_after": spend[cid],
                         "attendees_before": now, "attendees_after": new, "delta": new - now})
    return clean({"changes": rows, "net_attendee_change": delta,
                  "assumption_flag": "Uses the same response-curve assumptions as the optimiser."})


# --------------------------------------------------------------------------------------- alerts
def alerts(as_of=None) -> list[dict]:
    d = load()
    ov = overview(as_of)
    rows = campaign_table(as_of)
    out = []
    pr, tg = ov["projection"], ov["targets"]
    warn = d.guardrails.get("pacing_warn_ratio", 0.95)
    if pr.get("projected_visitors") is not None and tg["visitors_goal"] and pr["projected_visitors"] < warn * tg["visitors_goal"]:
        post = ov["phase"] == "post_event"
        out.append({"severity": "high", "type": "pacing", "title": "Visitor goal missed" if post else "Visitor goal at risk",
                    "detail": f"{'Final' if post else 'Projected'} {pr['projected_visitors']:,.0f} verified visitors vs goal {tg['visitors_goal']:,.0f} ({pr['projected_visitors'] / tg['visitors_goal']:.0%}).",
                    "campaign_id": None})
    if ov["kpis"]["budget_used_pct"] and ov["kpis"]["budget_used_pct"] > 1:
        out.append({"severity": "high", "type": "budget", "title": "Over budget",
                    "detail": f"Spend INR {ov['kpis']['spend_inr']:,.0f} exceeds the approved INR {tg['budget_inr']:,.0f}.", "campaign_id": None})
    gap = ov["progress"]["registration_pacing_gap"]
    if ov["phase"] == "pre_event" and gap < -0.05:
        out.append({"severity": "medium", "type": "pacing", "title": "Registrations behind linear pace",
                    "detail": f"{ov['progress']['registration_pct']:.0%} of the registration goal with {ov['progress']['time_elapsed_pct']:.0%} of the runway used.", "campaign_id": None})
    for r in rows:
        if r["decision"] in ("STOP", "CHANGE", "SCALE", "SCALE WITH FIX"):
            sev = "high" if r["decision"] == "STOP" else "medium" if "CHANGE" in r["decision"] or "FIX" in r["decision"] else "opportunity"
            out.append({"severity": sev, "type": "campaign", "title": f"{r['decision']}: {r['campaign_name']}",
                        "detail": " ".join(r["reasons"]), "campaign_id": r["campaign_id"]})
        if r["budget_used_pct"] and r["budget_used_pct"] > 1.0:
            out.append({"severity": "medium", "type": "budget", "title": f"{r['campaign_name']} over planned budget",
                        "detail": f"Spent INR {r['spend_inr']:,.0f} of INR {r['planned_budget_inr']:,.0f} planned ({r['budget_used_pct']:.0%}).", "campaign_id": r["campaign_id"]})
    tasks = d.tasks
    eod = resolve_as_of(as_of)
    overdue = tasks[(tasks["status"] != "done") & (pd.to_datetime(tasks["due_date"], errors="coerce") < eod.normalize())]
    if len(overdue):
        out.append({"severity": "medium", "type": "execution", "title": f"{len(overdue)} overdue task(s)",
                    "detail": "; ".join(overdue["title"].head(4).tolist()), "campaign_id": None})
    order = {"high": 0, "medium": 1, "opportunity": 2}
    return clean(sorted(out, key=lambda a: order.get(a["severity"], 3)))


# --------------------------------------------------------------------------------------- tasks
def task_list(status=None, owner=None, campaign=None, as_of=None) -> list[dict]:
    d = load()
    t = d.tasks.copy()
    eod = resolve_as_of(as_of)
    names = campaign_name_map(d)
    owners = dict(zip(d.owners["owner_id"], d.owners["owner_name"]))
    if status:
        t = t[t["status"] == status]
    if owner:
        o = str(owner).lower()
        t = t[t["owner_id"].fillna("").str.lower().eq(o) | t["owner_id"].map(owners).fillna("").str.lower().str.contains(o)]
    if campaign:
        cid = resolve_campaign(campaign, d)
        t = t[t["campaign_id"] == cid]
    t["campaign_name"] = t["campaign_id"].map(names)
    t["owner_name"] = t["owner_id"].map(owners)
    t["overdue"] = (t["status"] != "done") & (pd.to_datetime(t["due_date"], errors="coerce") < eod.normalize())
    return clean(t.sort_values(["status", "due_date"]).to_dict("records"))
