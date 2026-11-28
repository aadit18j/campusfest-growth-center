"""Next-edition target model (Slide 1 and Slide 2 numbers come from here).

Anchored on CampusFest 2025 final outcomes (the evidence) and a small set of explicit,
editable assumptions. Produces a funnel per audience segment and a bet-by-bet waterfall
for a base case and a stretch case, plus a capacity check.
"""
from __future__ import annotations

import copy

from . import analytics as A

SCENARIOS = {
    "base": {
        "budget_inr": 300000,
        "elasticity": {"referrals": 0.65, "college_partners": 0.65, "ambassadors": 0.60, "community": 0.55,
                       "organic": 0.40, "paid_social": 0.50, "creators": 0.50},
        "cap_multiple": 2.5,
        "noshow_reduction": 0.15,        # show-up engine: share of no-shows converted to attendance
        "squad_k": 0.06,                 # extra registrations per registration from Squad Pass
        "sponsor_reach": 30000,          # students reached by sponsor in-app pushes (assumption)
        "sponsor_reg_rate": 0.006,
        "sponsor_show_rate": 0.60,
        "waitlist_recovery": 0.50,       # share of waitlisted people admitted via live release
        "walkins": 175,
        "venue_visits_per_day": 3500,
        "bet_costs": {"squad": 20000, "turnout": 15000, "capacity": 20000, "sponsor": 0},
    },
    "stretch": {
        "budget_inr": 300000,
        "elasticity": {"referrals": 0.80, "college_partners": 0.80, "ambassadors": 0.75, "community": 0.70,
                       "organic": 0.50, "paid_social": 0.55, "creators": 0.55},
        "cap_multiple": 3.0,
        "noshow_reduction": 0.35,
        "squad_k": 0.15,
        "sponsor_reach": 80000,
        "sponsor_reg_rate": 0.008,
        "sponsor_show_rate": 0.65,
        "waitlist_recovery": 0.90,
        "walkins": 350,
        "venue_visits_per_day": 3500,
        "bet_costs": {"squad": 20000, "turnout": 15000, "capacity": 20000, "sponsor": 0},
    },
}

SEGMENTS = {  # channel -> audience segment description and sizing (assumptions labelled in README)
    "college_partners": ("College clubs at partner colleges", "60 partner colleges x ~1,500 students = ~90,000"),
    "referrals": ("Friends of registrants", "~3,900 registrants x 5 close friends = ~20,000"),
    "ambassadors": ("Peers of campus ambassadors", "40 ambassadors x ~1,500 reachable peers = ~60,000"),
    "community": ("Student interest communities", "~25,000 members of music, dance, gaming and tech groups"),
    "organic": ("Active searchers", "demand limited, ~3,000 fest searches"),
    "paid_social": ("Cold social audiences (18 to 24, Bengaluru)", "several lakh, but lowest intent"),
    "creators": ("Followers of student creators", "large reach, low intent"),
}


def evidence() -> dict:
    """2025 final outcomes per channel (verified, from the analytics engine)."""
    rows = A.campaign_table()  # default as_of = end of data
    ov = A.overview()
    out = {}
    for r in rows:
        out[r["channel"]] = {k: r[k] for k in ["campaign_name", "spend_inr", "identified", "registered", "confirmed",
                                               "attended", "waitlisted", "cost_per_attendee"]}
        out[r["channel"]]["reg_rate"] = A.div(r["registered"], r["identified"])
        out[r["channel"]]["reach_per_lead"] = A.div(r["reported_reach_summed"], r["identified"])
        out[r["channel"]]["show_rate"] = A.div(r["attended"], r["registered"])
    return {"channels": out, "walkins": ov["kpis"]["visitors_walk_in"], "visitors": ov["kpis"]["verified_unique_external_visitors"],
            "spend": ov["kpis"]["spend_inr"], "both_days_share": _both_days_share(), "peak_hour_share": _peak_hour_share()}


def _both_days_share() -> float:
    s = A.state()
    v = s["verified"]
    days = v.groupby("person_id")["occurred_at"].apply(lambda x: x.dt.normalize().nunique())
    return float((days > 1).mean()) if len(days) else 0.35


def _peak_hour_share() -> float:
    s = A.state()
    adm = s["checkins"][s["checkins"]["result"] == "admitted"]
    if adm.empty:
        return 0.2
    by_day = adm.groupby(adm["occurred_at"].dt.normalize()).size()
    by_hour = adm.groupby(adm["occurred_at"].dt.floor("h")).size()
    peak = by_hour.idxmax()
    return float(by_hour.max() / by_day.loc[peak.normalize()])


def _allocate(ev: dict, p: dict) -> dict:
    """Greedy marginal allocation of the budget on identified-people response curves,
    valued by each channel's downstream attendance (identified x reg rate x show rate)."""
    ch = ev["channels"]
    value = {c: (v["reg_rate"] or 0) * (v["show_rate"] or 0) for c, v in ch.items()}
    alloc = {c: 2000.0 for c in ch}
    step = 1000.0

    def ident(c, b):
        v = ch[c]
        return v["identified"] * (b / v["spend_inr"]) ** p["elasticity"][c] if b > 0 else 0.0

    channel_budget = p["budget_inr"] - sum(p.get("bet_costs", {}).values())
    while sum(alloc.values()) + step <= channel_budget:
        best, gain = None, -1.0
        for c in ch:
            if alloc[c] + step > p["cap_multiple"] * ch[c]["spend_inr"]:
                continue
            g = (ident(c, alloc[c] + step) - ident(c, alloc[c])) * value[c]
            if g > gain:
                best, gain = c, g
        if best is None:
            break
        alloc[best] += step
    return {c: {"spend": alloc[c], "identified": ident(c, alloc[c])} for c in ch}


def _baseline_alloc(ev: dict, p: dict) -> dict:
    """Repeat the 2025 channel mix, scaled to the new budget."""
    ch = ev["channels"]
    scale = p["budget_inr"] / ev["spend"]
    out = {}
    for c, v in ch.items():
        b = v["spend_inr"] * scale
        out[c] = {"spend": b, "identified": v["identified"] * scale ** p["elasticity"][c]}
    return out


def scenario(name: str = "base", overrides: dict | None = None) -> dict:
    p = copy.deepcopy(SCENARIOS[name])
    for k, v in (overrides or {}).items():
        if k in p and not isinstance(p[k], dict):
            p[k] = float(v)
    ev = evidence()
    ch = ev["channels"]

    def funnel(alloc, show_boost=0.0):
        rows, att = [], 0.0
        for c, a in alloc.items():
            reg = a["identified"] * (ch[c]["reg_rate"] or 0)
            base_show = ch[c]["show_rate"] or 0
            show = 1 - (1 - base_show) * (1 - show_boost)
            at = reg * show
            att += at
            rows.append({"channel": c, "segment": SEGMENTS.get(c, (c, ""))[0], "segment_size": SEGMENTS.get(c, ("", ""))[1],
                         "spend_inr": a["spend"], "reach": a["identified"] * (ch[c]["reach_per_lead"] or 0),
                         "identified": a["identified"], "registered": reg, "show_rate": show,
                         "attendees": at, "cost_per_attendee": A.div(a["spend"], at)})
        return rows, att

    # 0. Baseline: 2025 playbook with the new budget
    base_alloc = _baseline_alloc(ev, p)
    _, baseline_att = funnel(base_alloc)
    baseline = baseline_att + ev["walkins"]
    steps = [{"step": "2025 playbook, same budget", "value": baseline, "delta": None}]
    costs = p.get("bet_costs", {})

    # 1. Reallocate to attendance-efficient channels
    alloc = _allocate(ev, p)
    rows1, att1 = funnel(alloc)
    d1 = att1 - baseline_att
    # 2. Turnout Engine (commitment step, refundable deposit, WhatsApp reminders, risk-based calls)
    rows2, att2 = funnel(alloc, p["noshow_reduction"])
    d2 = att2 - att1
    regs_total = sum(r["registered"] for r in rows2)
    avg_show = A.div(att2, regs_total) or 0.7
    # 3. Squad Pass: extra registrations ride on the referral show rate (boosted by the engine)
    ref_show = 1 - (1 - (ch["referrals"]["show_rate"] or 0.75)) * (1 - p["noshow_reduction"])
    squad_regs = regs_total * p["squad_k"]
    d3 = squad_regs * ref_show
    # 4. Sponsor-powered distribution
    spon_regs = p["sponsor_reach"] * p["sponsor_reg_rate"]
    d4 = spon_regs * p["sponsor_show_rate"]
    # 5. Live yield management: waitlist release + walk-in drive
    waitlisted_2025 = sum(v["waitlisted"] for v in ch.values())
    d5 = waitlisted_2025 * p["waitlist_recovery"] + (p["walkins"] - ev["walkins"])
    total = baseline + d1 + d2 + d3 + d4 + d5
    for label, dv in [("Pay for turnout, not registrations", d1), ("Turnout Engine", d2),
                      ("Squad Pass", d3), ("Sponsor Reach", d4), ("Live Capacity Release", d5)]:
        steps.append({"step": label, "value": None, "delta": dv})
    steps.append({"step": "Target", "value": total, "delta": None})

    registrations = regs_total + squad_regs + spon_regs
    visits = total * (1 + ev["both_days_share"])
    per_day = visits / 2
    peak_hour = per_day * ev["peak_hour_share"]
    return A.clean({
        "scenario": name, "params": p,
        "target_verified_visitors": total, "baseline": baseline, "waterfall": steps,
        "funnel": {"reach_summed": sum(r["reach"] for r in rows2), "identified": sum(r["identified"] for r in rows2), "registered": registrations,
                   "attended_registered": att2 + d3 + d4, "walkins_and_waitlist": d5 + ev["walkins"],
                   "show_rate_registered": A.div(att2 + d3 + d4, registrations)},
        "by_segment": rows2,
        "cost_per_verified_visitor": A.div(p["budget_inr"], total),
        "channel_budget_inr": sum(a["spend"] for a in alloc.values()), "bet_costs_inr": costs,
        "capacity": {"unique_visitors": total, "both_days_share": ev["both_days_share"], "total_visits": visits,
                     "avg_visits_per_day": per_day, "peak_hour_share": ev["peak_hour_share"], "peak_hour_admissions": peak_hour,
                     "venue_visits_per_day": p["venue_visits_per_day"], "utilisation": A.div(per_day, p["venue_visits_per_day"]),
                     "scanner_lanes_needed_at_250_per_hour": peak_hour / 250},
        "evidence_2025": ev,
    })


def summary() -> dict:
    return {"base": scenario("base"), "stretch": scenario("stretch")}
