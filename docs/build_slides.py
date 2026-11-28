"""Builds the 3-slide strategy PDF from the same engine the product uses, so every number matches.

    python docs/build_slides.py      ->  docs/Growth_Strategy_3_Slides.pdf (+ .html)
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("DB_PATH", str(HERE / "_slides.db"))

from backend import analytics as A, config, db, planning  # noqa: E402

db.import_workbook(config.SOURCE_XLSX)
ov = A.overview()
rows = {r["channel"]: r for r in A.campaign_table()}
base, stretch = planning.scenario("base"), planning.scenario("stretch")
mid = A.overview("2025-03-15")
mid_rows = {r["channel"]: r for r in A.campaign_table("2025-03-15")}
drv = A.showup_drivers()

k = ov["kpis"]
n = lambda v: f"{round(v):,}"
inr = lambda v: f"₹{round(v):,}"
pct = lambda v, d=0: f"{v * 100:.{d}f}%"
r50 = lambda v: f"{int(round(v / 50.0) * 50):,}"


def delta(scn, step):
    return next(w["delta"] for w in scn["waterfall"] if w["step"] == step)


BETS = [  # name, base, stretch, budget, effort weeks, confidence
    ("Pay for turnout, not registrations", delta(base, "Pay for turnout, not registrations"), delta(stretch, "Pay for turnout, not registrations"), "₹0 new", 2.0, 0.9),
    ("Squad Pass", delta(base, "Squad Pass"), delta(stretch, "Squad Pass"), "₹20k", 2.5, 0.6),
    ("Live Capacity Release", delta(base, "Live Capacity Release"), delta(stretch, "Live Capacity Release"), "₹20k", 2.0, 0.5),
    ("Turnout Engine", delta(base, "Turnout Engine"), delta(stretch, "Turnout Engine"), "₹15k", 3.0, 0.6),
    ("Sponsor Reach", delta(base, "Sponsor Reach"), delta(stretch, "Sponsor Reach"), "₹0 cash", 3.0, 0.4),
]
SCORES = {b[0]: b[1] * b[5] / b[4] for b in BETS}
assert [b[0] for b in sorted(BETS, key=lambda b: -SCORES[b[0]])] == [b[0] for b in BETS], "rank order changed, update copy"

seg = {r["channel"]: r for r in base["by_segment"]}
paid_creator_spend = (rows["paid_social"]["spend_inr"] + rows["creators"]["spend_inr"]) / k["spend_inr"]
paid_creator_att = (rows["paid_social"]["attended"] + rows["creators"]["attended"]) / k["visitors_registered"]
others = [r for c, r in rows.items() if c not in ("paid_social", "creators")]
others_turnout = sum(r["attended"] for r in others) / sum(r["registered"] for r in others)
pc_turnout = (rows["paid_social"]["attended"] + rows["creators"]["attended"]) / (rows["paid_social"]["registered"] + rows["creators"]["registered"])
no_show = k["registered_external_people"] - k["visitors_registered"]
sig = {s["signal"]: s for s in drv["signals"]}
broch = sig["Downloaded the brochure"]
email = sig["Opened a nurture email"]
late_moves = [{"from": "C02", "to": "C04", "amount_inr": 25800}, {"from": "C03", "to": "C05", "amount_inr": 16300}]
backtest = A.simulate_reallocation(late_moves)
bc, sc_ = base["capacity"], stretch["capacity"]


def bars_svg(items, w=300, h=150, unit=""):
    mx = max(v for _, v, _ in items)
    bw = (w - 20) / len(items)
    out = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">']
    for i, (label, v, color) in enumerate(items):
        bh = (h - 42) * v / mx
        x = 10 + i * bw + bw * 0.18
        y = h - 22 - bh
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw * 0.64:.1f}" height="{bh:.1f}" rx="4" fill="{color}"/>')
        out.append(f'<text x="{x + bw * 0.32:.1f}" y="{y - 5:.1f}" text-anchor="middle" font-size="13" font-weight="700" fill="#0f172a">{label[1]}</text>')
        out.append(f'<text x="{x + bw * 0.32:.1f}" y="{h - 6}" text-anchor="middle" font-size="11" fill="#475569">{label[0]}</text>')
    out.append("</svg>")
    return "".join(out)


def spark_svg(values, w=260, h=72, color="#e03131"):
    vals = [v for v in values if v is not None]
    mx, mn = max(vals), 0
    pts = []
    for i, v in enumerate(values):
        if v is None:
            continue
        x = 6 + i * (w - 12) / (len(values) - 1)
        y = h - 8 - (h - 16) * (v - mn) / (mx - mn)
        pts.append(f"{x:.1f},{y:.1f}")
    return (f'<svg width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg"><polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="2.4"/>'
            + "".join(f'<circle cx="{p.split(",")[0]}" cy="{p.split(",")[1]}" r="2.4" fill="{color}"/>' for p in pts) + "</svg>")


ctr_weeks = [r["ctr"] for r in A.timeseries(campaign="C02", freq="W")["rows"] if r["ctr"]]

CSS = """
@page { size: 13.333in 7.5in; margin: 0; }
* { box-sizing: border-box; }
body { margin: 0; font-family: Inter, 'Segoe UI', Arial, sans-serif; color: #0f172a; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.slide { width: 1280px; height: 720px; padding: 30px 40px 24px; position: relative; page-break-after: always; overflow: hidden; background: #fff; }
.slide:last-child { page-break-after: auto; }
.top { display: flex; justify-content: space-between; font-size: 11.5px; color: #64748b; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; }
.top .q { color: #3451d1; }
h1 { font-size: 24px; line-height: 1.22; margin: 8px 0 4px; letter-spacing: -.015em; max-width: 1120px; }
.sub { font-size: 13.5px; color: #475569; margin-bottom: 14px; }
.grid { display: grid; gap: 16px; }
.panel { background: #f6f8fc; border: 1px solid #e3e8f2; border-radius: 10px; padding: 12px 14px; }
.panel h3 { margin: 0 0 7px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; color: #3451d1; }
ul { margin: 0; padding-left: 16px; } li { font-size: 12.6px; line-height: 1.42; margin-bottom: 3px; }
table { width: 100%; border-collapse: collapse; font-size: 11.8px; }
th { text-align: left; font-size: 10.2px; text-transform: uppercase; letter-spacing: .04em; color: #64748b; padding: 5px 6px; border-bottom: 1.5px solid #cbd5e1; font-weight: 650; }
td { padding: 5px 6px; border-bottom: 1px solid #e8ecf3; vertical-align: top; line-height: 1.34; }
td.n, th.n { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.b { font-weight: 700; } .g { color: #0b7a55; } .r { color: #c92a2a; } .m { color: #64748b; }
.tag { display: inline-block; font-size: 9.5px; font-weight: 700; padding: 1px 5px; border-radius: 4px; vertical-align: 1px; }
.E { background: #e6fcf5; color: #0b7a55; } .B { background: #e7f0fd; color: #1b5fb4; } .A { background: #f1ecff; color: #6741d9; }
.foot { position: absolute; left: 40px; right: 40px; bottom: 14px; font-size: 9.6px; color: #94a3b8; display: flex; justify-content: space-between; gap: 20px; }
.big { font-size: 30px; font-weight: 800; letter-spacing: -.02em; }
.pill { display: inline-block; padding: 2px 8px; border-radius: 20px; font-size: 11px; font-weight: 700; }
.hi { background: #e6fcf5; color: #0b7a55; } .md { background: #fff4e6; color: #b35c00; } .lo { background: #fdecec; color: #c92a2a; }
.rank { font-size: 18px; font-weight: 800; color: #3451d1; }
table.bets td { font-size: 11.5px; padding: 6px 6px; } table.bets td.rank { font-size: 18px; }
.callout { border-left: 4px solid #3451d1; background: #f6f8fc; padding: 10px 13px; border-radius: 0 8px 8px 0; font-size: 12.6px; line-height: 1.45; }
"""

name = "Aadit Jha"
lakh = lambda v: f"{v / 100000:.1f}L"
k_reach = lakh(sum(r["reported_reach_summed"] for r in rows.values()))
slide1 = f"""
<section class="slide">
  <div class="top"><span class="q">1 / 3 · How high can we aim?</span><span>{name} · CampusFest, Bengaluru · Challenge A: Attendee Growth</span></div>
  <h1>Target {r50(base['target_verified_visitors'])} verified visitors, stretch {r50(stretch['target_verified_visitors'])}, on the same ₹3 lakh budget. 2025 delivered {n(k['verified_unique_external_visitors'])}.</h1>
  <div class="sub">The gain comes from where we spend and how many registrants actually arrive, not from more money. Cost per verified visitor falls from {inr(k['cost_per_verified_visitor'])} to {inr(base['cost_per_verified_visitor'])} (base) and {inr(stretch['cost_per_verified_visitor'])} (stretch).</div>
  <div class="grid" style="grid-template-columns: 290px 1fr 400px; height: 522px;">
    <div class="grid" style="gap:12px">
      <div class="panel"><h3>Why Bengaluru</h3><ul>
        <li><b>1,148 colleges</b>, the most of any district in India <span class="tag B">AISHE 2023-24</span></li>
        <li><b>About 7 lakh</b> students in higher education <span class="tag A">derived</span></li>
        <li>City fests already draw <b>2,400 to 10,000</b> people, so demand is proven <span class="tag B">press</span></li>
        <li>Year round fest weather and dense college clusters within metro reach</li>
        <li>Stretch needs only <b>0.6%</b> of the city's students to walk in, so the ceiling is conversion and capacity, not audience</li></ul></div>
      <div class="panel"><h3>What 2025 taught us <span class="tag E">data</span></h3><ul>
        <li><b>{n(k['verified_unique_external_visitors'])}</b> verified visitors vs {n(ov['targets']['visitors_goal'])} goal ({pct(ov['progress']['visitors_pct'])})</li>
        <li><b>{n(no_show)} of {n(k['registered_external_people'])}</b> registrants ({pct(no_show / k['registered_external_people'])}) never arrived; 88 sat on a waitlist that never cleared</li>
        <li>Paid Social and Creators took <b>{pct(paid_creator_spend)}</b> of spend for <b>{pct(paid_creator_att)}</b> of registered visitors</li>
        <li>Their registrants turned out at <b>{pct(pc_turnout)}</b> vs <b>{pct(others_turnout)}</b> for the other five channels</li></ul></div>
    </div>
    <div class="panel"><h3>Who we target, in priority order</h3>
      <table><thead><tr><th>Segment</th><th class="n">Reachable <span class="tag A">A</span></th><th class="n">2025 ₹ per visitor</th><th class="n">2025 turnout</th></tr></thead><tbody>
      <tr><td><b>1. College clubs</b> at partner colleges</td><td class="n">~90,000</td><td class="n g b">{inr(rows['college_partners']['cost_per_attendee'])}</td><td class="n g b">{pct(rows['college_partners']['show_rate_registered'])}</td></tr>
      <tr><td><b>2. Friends of registrants</b></td><td class="n">~20,000</td><td class="n g b">{inr(rows['referrals']['cost_per_attendee'])}</td><td class="n">{pct(rows['referrals']['show_rate_registered'])}</td></tr>
      <tr><td><b>3. Peers of campus ambassadors</b></td><td class="n">~60,000</td><td class="n">{inr(rows['ambassadors']['cost_per_attendee'])}</td><td class="n">{pct(rows['ambassadors']['show_rate_registered'])}</td></tr>
      <tr><td><b>4. Student interest communities</b></td><td class="n">~25,000</td><td class="n">{inr(rows['community']['cost_per_attendee'])}</td><td class="n">{pct(rows['community']['show_rate_registered'])}</td></tr>
      <tr><td><b>5. Active searchers</b> (organic)</td><td class="n">demand led</td><td class="n g">{inr(rows['organic']['cost_per_attendee'])}</td><td class="n">{pct(rows['organic']['show_rate_registered'])}</td></tr>
      <tr><td class="m"><b>6. Cold social, creator followers</b> (retarget only)</td><td class="n m">lakhs</td><td class="n r b">{inr(rows['paid_social']['cost_per_attendee'])} to {inr(rows['creators']['cost_per_attendee'])}</td><td class="n r b">{pct(rows['paid_social']['show_rate_registered'])}</td></tr>
      </tbody></table>
      <div style="margin-top:12px;font-size:11.8px;color:#475569;line-height:1.45">Why this order: groups and friends commit each other, so they cost the least <b>per person who actually arrives</b>. Cold audiences are cheap to reach but half never show.</div>
      <div style="display:flex;gap:16px;align-items:flex-end;margin-top:10px">
        <div style="flex:0 0 300px">{bars_svg([(("2025 actual", n(k['verified_unique_external_visitors'])), k['verified_unique_external_visitors'], "#94a3b8"), (("Repeat 2025", n(base['baseline'])), base['baseline'], "#cbd5e1"), (("Base", r50(base['target_verified_visitors'])), base['target_verified_visitors'], "#3451d1"), (("Stretch", r50(stretch['target_verified_visitors'])), stretch['target_verified_visitors'], "#0ca678")], w=300, h=150)}</div>
        <div style="font-size:11.8px;color:#475569;line-height:1.45;padding-bottom:8px">Repeating the 2025 mix with ₹3 lakh gives only <b>{n(base['baseline'])}</b>. Every visitor above that is tied to a priced bet on Slide 2.</div>
      </div>
    </div>
    <div class="panel"><h3>Funnel model: reach to verified visitors</h3>
      <table><thead><tr><th></th><th class="n">2025 <span class="tag E">data</span></th><th class="n">Base</th><th class="n">Stretch</th></tr></thead><tbody>
        <tr><td>Marketing budget</td><td class="n">₹2.74L</td><td class="n">₹3.0L</td><td class="n">₹3.0L</td></tr>
        <tr><td>Platform reach (summed, not unique)</td><td class="n">{k_reach}</td><td class="n">{lakh(base['funnel']['reach_summed'])}</td><td class="n">{lakh(stretch['funnel']['reach_summed'])}</td></tr>
        <tr><td>Leads identified by campaigns</td><td class="n">3,500</td><td class="n">{n(base['funnel']['identified'])}</td><td class="n">{n(stretch['funnel']['identified'])}</td></tr>
        <tr><td>Registrations (incl. squads, sponsor codes)</td><td class="n">{n(k['registered_external_people'])}</td><td class="n">{n(base['funnel']['registered'])}</td><td class="n">{n(stretch['funnel']['registered'])}</td></tr>
        <tr><td>Turnout of registrants</td><td class="n">{pct(k['show_rate_of_registered'])}</td><td class="n">{pct(base['funnel']['show_rate_registered'])}</td><td class="n">{pct(stretch['funnel']['show_rate_registered'])}</td></tr>
        <tr><td>Registered visitors</td><td class="n">{n(k['visitors_registered'])}</td><td class="n">{n(base['funnel']['attended_registered'])}</td><td class="n">{n(stretch['funnel']['attended_registered'])}</td></tr>
        <tr><td>Waitlist released and unregistered visitors</td><td class="n">{n(k['visitors_walk_in'])}</td><td class="n">{n(base['funnel']['walkins_and_waitlist'])}</td><td class="n">{n(stretch['funnel']['walkins_and_waitlist'])}</td></tr>
        <tr><td class="b">Verified unique visitors</td><td class="n b">{n(k['verified_unique_external_visitors'])}</td><td class="n b" style="color:#3451d1">{n(base['target_verified_visitors'])}</td><td class="n b g">{n(stretch['target_verified_visitors'])}</td></tr>
        <tr><td>Cost per verified visitor</td><td class="n">{inr(k['cost_per_verified_visitor'])}</td><td class="n">{inr(base['cost_per_verified_visitor'])}</td><td class="n">{inr(stretch['cost_per_verified_visitor'])}</td></tr>
      </tbody></table>
      <div style="margin-top:7px;font-size:11.8px;line-height:1.45;color:#475569">Reach drops about 10% because we cut cold audiences, while registrations and turnout rise.</div>
      <div style="margin-top:7px;font-size:11.8px;line-height:1.45"><b>Capacity check</b> <span class="tag A">venue 3,500 entries a day</span><br>
      Stretch means {n(sc_['total_visits'])} entries over two days ({pct(sc_['both_days_share'])} come both days), {pct(sc_['utilisation'])} of venue capacity. Peak hour of {n(sc_['peak_hour_admissions'])} entries needs 3 scanner lanes (2025 peak: 400). Above about 4,650 visitors (90% of capacity) we need a bigger ground or a third day.</div>
    </div>
  </div>
  <div class="foot"><span><span class="tag E">data</span> CampusFest 2025 dataset, deduplicated, verified external entries only &nbsp; <span class="tag B">benchmark</span> external source &nbsp; <span class="tag A">assumption</span> editable in the product</span><span>Sources: AISHE 2023-24; PheedLoop Event Data Lab; Deccan Herald; README section 3</span></div>
</section>"""

bet_rows = [
    ("Pay for turnout, not registrations",
     f"Cut Paid Social to {inr(seg['paid_social']['spend_inr'])} (retargeting) and Creators to {inr(seg['creators']['spend_inr'])}, paid per verified entry. Move ₹1.33 lakh into partner clubs, referrals and ambassadors: {inr(rows['referrals']['cost_per_attendee'])} to {inr(rows['ambassadors']['cost_per_attendee'])} per visitor vs {inr(rows['paid_social']['cost_per_attendee'])} to {inr(rows['creators']['cost_per_attendee'])}.",
     "₹0 new money", "2 team weeks, weeks 1 to 2", "Hold out 10 partner colleges for 2 weeks", "Cost per registration, turnout by channel", "hi", "High"),
    ("Squad Pass",
     f"Every registrant gets a squad link; squads of 4 get fast lane entry and a sponsor food combo. Referrals already turn out at {pct(rows['referrals']['show_rate_registered'])}, and friends hold each other to the plan.",
     "₹20k perks", "2.5 team weeks, live week 3", "A/B the squad prompt at confirmation", "Invites accepted per registrant", "md", "Medium"),
    ("Live Capacity Release",
     f"Treat no shows as unsold seats: auto release the waitlist, overbook by forecast no shows, and run a day of sign up drive at nearby colleges and metro exits. In 2025, 88 waited while {n(no_show)} never came.",
     "₹20k gate team", "2 team weeks, final 3 weeks", "Daily release batches", "Waitlist to entry rate, gate sign ups", "md", "Medium"),
    ("Turnout Engine",
     f"Swap nurture emails (no lift: {pct(email['with_signal_rate'], 1)} vs {pct(email['without_signal_rate'], 1)}) for a build your schedule step (brochure users turn out {pct(broch['with_signal_rate'])} vs {pct(broch['without_signal_rate'])}), a ₹99 deposit returned as food credit, WhatsApp reminders and calls to the lowest scored 20%.",
     "₹15k messaging", "3 team weeks, weeks 2 to 4", "Randomise the deposit for half", "Commitment rate, cancellations", "md", "Medium"),
    ("Sponsor Reach",
     "The mobility or food delivery sponsor pushes the fest in app with a free first ride or combo code. Zero cash, and it fixes the last mile.",
     "₹0 cash", "3 team weeks, needs sponsor team", "Unique code per push", "Registrations per 1,000 pushes", "lo", "Low"),
]
slide2_rows = "".join(
    f"""<tr><td class="rank">{i + 1}</td><td style="width:500px"><b>{b[0]}</b><div style="margin-top:1px">{b[1]}</div></td>
    <td class="n"><b>+{n(BETS[i][1])}</b><div class="m">+{n(BETS[i][2])}</div></td><td>{b[2]}<div class="m">{b[3]}</div></td><td>{b[4]}<div class="m">{b[5]}</div></td>
    <td><span class="pill {b[6]}">{b[7]}</span></td><td class="n b">{SCORES[b[0]]:.0f}</td></tr>"""
    for i, b in enumerate(bet_rows))

slide2 = f"""
<section class="slide">
  <div class="top"><span class="q">2 / 3 · Where will we place our bets?</span><span>{name} · CampusFest, Bengaluru</span></div>
  <h1>Five bets ranked by risk adjusted visitors per team week. We double down on the top two.</h1>
  <div class="sub">Score = base case visitors × confidence ÷ team weeks. Confidence: 0.9 if our 2025 data proves it, 0.5 to 0.6 if it leans on benchmarks, 0.4 if assumed. All five fit inside ₹3 lakh.</div>
  <table class="bets">
    <thead><tr><th>#</th><th>Bet and why it works</th><th class="n">Visitors<div>base · stretch</div></th><th>Budget and effort</th><th>Test and KPI</th><th>Confidence</th><th class="n">Score</th></tr></thead>
    <tbody>{slide2_rows}</tbody>
  </table>
  <div class="grid" style="grid-template-columns: 1fr 1fr 1.3fr; margin-top:12px; gap:14px">
    <div class="panel"><h3>Double down</h3><ul>
      <li><b>Bets 1 and 2:</b> {pct((BETS[0][1] + BETS[1][1]) / sum(b[1] for b in BETS))} of the base uplift, proven in our own data, cheap to run</li>
      <li>They compound: more partner registrants, more squads</li></ul></div>
    <div class="panel"><h3>Deprioritise</h3><ul>
      <li><b>Sponsor Reach</b> stays a zero cash two week test; it joins the plan only above 3 registrations per 1,000 pushes</li>
      <li>Bets 3 and 4 both target no shows, so we count them once</li></ul></div>
    <div class="panel"><h3>Reject</h3><ul>
      <li><b>Scaling Paid Social:</b> CTR fell from 2.7% to 1.2% after week 5; cost per registration rose from ₹110 to ₹200</li>
      <li><b>More nurture email</b> (zero lift), a <b>celebrity headliner</b> (fee far above ₹3 lakh) and <b>broad creator posts</b> ({inr(rows['creators']['cost_per_attendee'])} per visitor)</li></ul></div>
  </div>
  <div class="foot"><span>Visitors add up: {n(base['baseline'])} from repeating 2025 + {n(sum(b[1] for b in BETS))} = {n(base['target_verified_visitors'])} base; {n(stretch['baseline'])} + {n(sum(b[2] for b in BETS))} = {n(stretch['target_verified_visitors'])} stretch. Channel spend capped at 2.5x (base) and 3x (stretch) of 2025.</span><span>Live model: Plan and Allocate page</span></div>
</section>"""

slide3 = f"""
<section class="slide">
  <div class="top"><span class="q">3 / 3 · How will we know what is working?</span><span>{name} · CampusFest, Bengaluru</span></div>
  <h1>Every bet has a signal we can read within 14 days and a hard line to scale, change or stop. The Growth Center checks them daily.</h1>
  <table style="margin-top:8px">
    <thead><tr><th>Bet</th><th>Critical variable and biggest risk</th><th>Early signal</th><th>Scale when</th><th>Change when</th><th>Stop when</th><th>Action</th></tr></thead>
    <tbody>
      <tr><td class="b">1. Pay for turnout</td><td>Partner club activation; clubs tire beyond 2.5x spend</td><td>14 day cost per registration by channel</td><td class="g">Below ₹90 and volume rising</td><td>₹90 to ₹250</td><td class="r">Above ₹250 for 14 days</td><td>Optimiser moves budget to the next best marginal channel</td></tr>
      <tr><td class="b">2. Squad Pass</td><td>Invites accepted per registrant; perk cost</td><td>Squad starts per 100 registrations, week 1</td><td class="g">0.10 or more</td><td>0.05 to 0.10: bigger perk</td><td class="r">Below 0.05 after 2 weeks</td><td>Fold the link into referrals</td></tr>
      <tr><td class="b">3. Capacity Release</td><td>No show forecast accuracy; overcrowding</td><td>Waitlist acceptance, forecast peak load</td><td class="g">60%+ accept and peak under 90%</td><td>Peak 90% to 95%: slow releases</td><td class="r">Forecast peak above 95%</td><td>Freeze releases, open the third lane</td></tr>
      <tr><td class="b">4. Turnout Engine</td><td>Commitment rate; deposit may cut sign ups</td><td>Share with schedule or deposit, cancellations</td><td class="g">55%+ committed, sign ups down under 5%</td><td>Sign ups down 10%+: make deposit optional</td><td class="r">No turnout gain after 3 weeks</td><td>Shift budget to ambassador calls</td></tr>
      <tr><td class="b">5. Sponsor Reach</td><td>Registrations per 1,000 pushes; sponsor delays</td><td>Code registrations 72 hours after first push</td><td class="g">3 or more</td><td>1 to 3: new offer</td><td class="r">Below 1</td><td>End the test, keep the code for gate entry</td></tr>
    </tbody>
  </table>
  <div class="grid" style="grid-template-columns: 1.15fr 1fr; margin-top:14px; gap:16px">
    <div class="callout"><b>Proof: we replayed 2025 in the Growth Center.</b> On 15 March, 28 days out, it already showed:<ul style="margin-top:5px">
      <li>Visitor goal at risk: <b>{n(mid['projection']['projected_visitors'])}</b> projected vs {n(mid['targets']['visitors_goal'])}, registrations at {pct(mid['progress']['registration_pct'])} of goal with {pct(mid['progress']['time_elapsed_pct'])} of time gone</li>
      <li>Paid Social creative fatigue: CTR <b>{pct(mid_rows['paid_social']['ctr_7d'], 2)}</b> vs {pct(mid_rows['paid_social']['ctr_launch'], 2)} at launch; only <b>{pct(mid_rows['paid_social']['brochure_share'])}</b> of its registrants opened the brochure vs {pct(mid_rows['college_partners']['brochure_share'])} for partner clubs</li>
      <li>Creators past the stop line at <b>{inr(mid_rows['creators']['cpr_14d'])}</b> per registration</li></ul>
      <div style="display:flex;gap:12px;align-items:center;margin-top:6px"><div>{spark_svg(ctr_weeks)}<div class="m" style="font-size:10px">Paid Social weekly CTR, Feb to Apr</div></div>
      <div>The <b>₹42,100</b> those two spent after 15 March bought <b>150</b> visitors, exactly the final gap. Moved to partner clubs and referrals, the model returns about <b>{r50(backtest['net_attendee_change'] + 150)}</b> <span class="tag A">model</span>, enough to finish near {n(round((k['verified_unique_external_visitors'] + backtest['net_attendee_change']) / 50) * 50)} and beat the 2,200 goal.</div></div></div>
    <div class="panel"><h3>How the dashboard and AI drive these calls</h3><ul>
      <li><b>Guardrail engine:</b> each campaign gets Scale, Change, Stop or Hold with its evidence, recalculated on every data edit. Thresholds above are editable settings</li>
      <li><b>Time travel:</b> replay any date with no future data leaking in; projection with range vs goal</li>
      <li><b>AI Growth Analyst:</b> 14 tools on the same engine plus read only SQL. Tags every claim as data, derived or assumption, and says plainly when the data cannot answer (for example gender split)</li>
      <li><b>Insight to action:</b> it drafts tasks, budget or status changes; nothing runs until a person clicks Confirm. Every change lands in the activity log</li>
      <li><b>Rhythm:</b> Monday guardrail review, owners and deadlines set in the tracker, Thursday recheck</li></ul></div>
  </div>
  <div class="foot"><span>Turnout signals from {n(drv['n_confirmed'])} confirmed 2025 registrants; associations, not proven causes, which is why bets 2 and 4 launch as A/B tests.</span><span style="color:#475569">Live product: <a style="color:#3451d1" href="https://campusfest-growth-center-61wf.onrender.com">campusfest-growth-center-61wf.onrender.com</a> · Code: <a style="color:#3451d1" href="https://github.com/aadit18j/campusfest-growth-center">github.com/aadit18j/campusfest-growth-center</a></span></div>
</section>"""

html = f"<!doctype html><html><head><meta charset='utf-8'><title>CampusFest Growth Strategy</title><link href='https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap' rel='stylesheet'><style>{CSS}</style></head><body>{slide1}{slide2}{slide3}</body></html>"
out_html = HERE / "Growth_Strategy_3_Slides.html"
out_html.write_text(html, encoding="utf-8")

from playwright.sync_api import sync_playwright  # noqa: E402

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1280, "height": 720})
    pg.goto(out_html.as_uri())
    pg.wait_for_timeout(1500)
    pg.pdf(path=str(HERE / "Growth_Strategy_3_Slides.pdf"), width="13.333in", height="7.5in", print_background=True, margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
    for i in range(3):
        pg.locator(".slide").nth(i).screenshot(path=str(HERE / f"_preview_slide{i + 1}.png"))
    b.close()
Path(os.environ["DB_PATH"]).unlink(missing_ok=True)
print("written", HERE / "Growth_Strategy_3_Slides.pdf")
