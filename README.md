# CampusFest Growth Center

**RISA Labs Growth APM assignment · Challenge A: Attendee Growth · Bengaluru**
Author: Aadit Jha

A growth strategy (3 slides) and a working command center: analytics dashboard, campaign and task management tool, and an embedded AI Growth Analyst that answers from live data and turns decisions into tracked tasks after human confirmation.

| Deliverable | Where |
|---|---|
| 3-slide strategy PDF | `docs/Growth_Strategy_3_Slides.pdf` (built from the same engine as the app by `docs/build_slides.py`) |
| Working product (live) | **https://campusfest-growth-center-61wf.onrender.com** (free hosting: the first visit after 15 minutes idle takes about a minute to wake) |
| Source code | https://github.com/aadit18j/campusfest-growth-center · or run locally with `python run.py` and open http://127.0.0.1:8000 |
| This README | research, assumptions, calculations, sources, framework, setup, tools, limitations |

---

## 1. Headline

| | 2025 actual | Base case | Stretch |
|---|---:|---:|---:|
| Marketing budget | ₹2,74,000 | ₹3,00,000 | ₹3,00,000 |
| Verified unique visitors | **2,050** | **2,857** (+39%) | **4,051** (about 2x) |
| Cost per verified visitor | ₹134 | ₹105 | ₹74 |

The lift comes from where the money goes and how many registrants actually arrive, not from more money. Repeating the 2025 channel mix with ₹3 lakh would produce only about 2,151.

---

## 2. Decisions and why

### Challenge A over Challenge B
I looked at both datasets before choosing.

* **The attendee data goes all the way to the outcome.** It is person level from first touch to a verified gate scan (3,685 people, 11,650 interactions, 2,840 registrations, 5,911 status versions, 3,390 check-in events). Every lever can be measured against the result that matters.
* **The sponsor data stops before cash.** It has 58 opportunities and confirmed values but no payment or collection records, so "cash collected" would rest mostly on assumptions. Its targets are counts of brands, not rupees.
* **Attendance is what sponsors buy.** Footfall is the upstream lever for sponsorship too. The plan still uses sponsors as a distribution channel (bet 5), and the sponsor dataset already links three sponsors to attendee campaigns.
* **It is the harder analytics problem.** Duplicates, staff and test records, repeat scans, denied and pending scans, status history and point-in-time rules all have to be handled correctly for the chatbot to be trustworthy on changed data.

### Bengaluru
| Fact | Value | Type |
|---|---|---|
| Colleges in Bengaluru Urban | 1,148, the most of any district in India (Jaipur 742, Pune 517, Hyderabad 465) | Sourced, AISHE 2023-24 |
| Karnataka colleges | 4,529 (third highest state), 69 per lakh people aged 18 to 23 | Sourced, AISHE 2023-24 |
| Karnataka higher education enrolment | 27.6 lakh (2023-24) | Sourced, Rajya Sabha reply reported in press |
| Bengaluru students | about 7 lakh = 27.6 lakh × (1,148 / 4,529) | Derived |
| Existing fest demand | IIIT Bangalore Synergy 2,400+ footfall; Mount Carmel Cul-Ah 10,000 | Sourced, press |

The stretch target needs 0.6% of the city's students to attend, so the ceiling is conversion and capacity, not audience size.

---

## 3. Sources

* AISHE 2023-24 district and state college counts: [Free Press Journal](https://www.freepressjournal.in/analysis/the-aishe-report-institutional-network-of-higher-education), [Deccan Herald](https://www.deccanherald.com/education/karnataka-continues-to-record-highest-college-density-in-india-past-5-years-aishe-report-4067791)
* AISHE 2021-22 Karnataka 4,430 colleges (earlier round, for context): [The South First / PTI](https://thesouthfirst.com/pti/karnataka-has-3rd-highest-number-of-colleges-in-india-aishe-report/)
* Bengaluru fest footfall: [IIIT Bangalore Synergy](https://smestreet.in/education/iiit-bangalores-annual-techno-cultural-fest-synergy-shined-with-innovation-and-collaboration-10648517), [Mount Carmel Cul-Ah](https://www.inkl.com/news/bengaluru-campuses-abuzz-as-college-festivals-return-in-offline-mode-after-2-years)
* Event no-show benchmark (free events median no-show about 28% across 1,070+ events): [PheedLoop Event Data Lab #05](https://pheedloop.com/blog/event-data-lab-report-5)
* Deposits and reminders reduce no-shows (directional, vendor reported, restaurant context): [GCN on deposits](https://gcn.com/restaurants-deposits-no-show-reservations/22729), [Tock](https://exploretock.com/join/resources/deposit-for-restaurant-reservation-booking/)
* CampusFest 2025 attendee dataset (supplied, synthetic). Everything marked "data" comes from it.

---

## 4. What the 2025 data says

### Metric definitions (also used by the AI)
* **Verified visitor:** distinct `person_id` of type `external` with at least one check-in where `result = admitted` and `verification = verified`. Denied (50), pending or unverified (30), internal (20), staff (10) and test (10) records never count. Repeat scans of one person count once (3,250 external admitted events, 2,050 people).
* **Registered:** distinct external people with a registration created on or before the date. Status is the latest `registration_history` version on or before the date.
* **Identified:** distinct external people first seen on or before the date.
* **Spend:** net ledger (debits less credits, credits are negative rows) with `activity_date` on or before the date.
* **Point in time:** a selected date means end of that day in IST; nothing later is visible (targets, statuses, scans, credits).
* **Duplicates:** exact repeated rows with the same stable ID are import retries and are kept once: 2 daily marketing rows, 4 history rows, 20 check-in rows.
* Daily marketing numbers are anonymous events, not people, and summed reach is not unique reach.

### Results (end of data, 20 April 2025)
| Metric | Value |
|---|---:|
| Identified external people | 3,625 (goal 3,600) |
| Registered external people | 2,800 (goal 3,200, 88%) |
| Final status | 2,500 confirmed, 183 cancelled, 88 waitlisted, 29 interested |
| Verified unique visitors | **2,050** (goal 2,200, 93%), of which 125 never registered |
| Turnout | 69% of registered, 77% of confirmed |
| Spend | ₹2,74,000 of ₹3,00,000 (₹2,76,500 before two post-event credits) |

### By channel
| Campaign | Spend | Identified | Registered | Visitors | ₹ per visitor | Turnout of registered |
|---|---:|---:|---:|---:|---:|---:|
| Student Referrals | 19,000 | 410 | 350 | 275 | **69** | 79% |
| Organic Search | 14,000 | 290 | 250 | 195 | 72 | 78% |
| College Partnerships | 31,000 | 500 | 450 | 385 | 81 | **86%** |
| Community Groups | 16,000 | 250 | 200 | 165 | 97 | 83% |
| Campus Ambassadors | 42,000 | 600 | 520 | 390 | 108 | 75% |
| Paid Social | 93,000 | 960 | 680 | 340 | 274 | 50% |
| Creator Partners | 59,000 | 490 | 350 | 175 | **337** | 50% |

Paid Social and Creators took 55% of spend for 27% of registered visitors.

### Diagnostics that shaped the plan
* **Creative fatigue.** Paid Social CTR fell from about 2.7% to 1.2% after the first week of March while spend held. Cost per registration went from ₹110 (February, ₹52,800 for 479 registrations) to ₹200 (March onwards, ₹40,200 for 201).
* **Turnout signals** among 2,500 confirmed registrants: brochure download 82% vs 71%; asked a question 86% vs 76%; nurture email received or opened 77.2% vs 77.0% (no lift). Registering 43 to 60 days out: 71% vs 80% for the last four weeks. A logistic regression on these signals plus campaign has cross-validated AUC 0.69.
* **Wasted capacity.** 88 people sat on the waitlist all the way through while 575 confirmed registrants never came.
* **Backtest.** Replaying 15 March (28 days out) the engine already flagged: projected 1,596 vs 2,200; Paid Social CTR 1.35% vs 2.65% at launch and only 25% of its registrants with a brochure download (partner clubs 81%); Creators at ₹265 per registration, above the ₹250 stop line. The ₹42,100 those two spent after 15 March bought 297 registrations and 150 visitors, exactly the final gap. Moving it to College Partnerships and Referrals on the response curves below returns about 480 visitors, enough to finish near 2,400.

---

## 5. Target model: assumptions and calculations

Code: `backend/planning.py`. Live view: Plan and Allocate page. Every value marked assumption is in one place and easy to change.

### Step 0. Baseline
2025 channel mix scaled to ₹3,00,000. Each channel follows the response curve below. Result: 2,151 (base curves) and 2,173 (stretch curves), including 125 unregistered visitors.

### Step 1. Response curves and allocation (bet 1)
For channel *c* with 2025 spend *B0* and identified leads *I0*:

```
identified_c(B) = I0_c × (B / B0_c) ^ β_c          capped at 2.5x (base) or 3x (stretch) of B0
registered_c    = identified_c × registration rate_c (2025)
visitors_c      = registered_c × turnout_c (2025)
```

| β (assumption) | Referrals | College partners | Ambassadors | Community | Organic | Paid social | Creators |
|---|---|---|---|---|---|---|---|
| Base | 0.65 | 0.65 | 0.60 | 0.55 | 0.40 | 0.50 | 0.50 |
| Stretch | 0.80 | 0.80 | 0.75 | 0.70 | 0.50 | 0.55 | 0.55 |

β below 1 means diminishing returns. Paid channels get the lowest β because the data shows fatigue; partner clubs and referrals get the highest because Bengaluru has 1,148 colleges and 2025 used a small slice of them.

Budget goes in ₹1,000 steps to whichever channel adds the most visitors next (greedy marginal allocation, which equalises marginal cost). The four other bets cost ₹55,000 (Squad perks ₹20k, Turnout Engine ₹15k, Capacity Release ₹20k, Sponsor Reach ₹0), so channels get ₹2,45,000.

Base allocation: Ambassadors ₹61k, College Partnerships ₹77k, Referrals ₹47k, Community ₹23k, Organic ₹18k, Paid Social ₹13k, Creators ₹6k.

### Step 2. Turnout Engine (bet 4)
`turnout' = 1 − (1 − turnout) × (1 − r)`, with r = 15% (base) and 35% (stretch) of no-shows converted. Benchmarks for the mechanism: reminders and deposits cut no-shows meaningfully in other industries; our own data shows engaged registrants turn out 12 points higher.

### Step 3. Squad Pass (bet 2)
`extra registrations = registrations × k`, k = 0.06 (base) and 0.15 (stretch), at the referral turnout after step 2.

### Step 4. Sponsor Reach (bet 5)
`students reached × registration rate × turnout` = 30,000 × 0.6% × 60% = 108 (base); 80,000 × 0.8% × 65% = 416 (stretch).

### Step 5. Live Capacity Release (bet 3)
`88 waitlisted × recovery (50% / 90%) + extra unregistered visitors from a day of drive (175 / 350 total vs 125 in 2025)`.

### Result
| Step | Base | Stretch |
|---|---:|---:|
| 2025 playbook, same budget | 2,151 | 2,173 |
| 1. Pay for turnout, not registrations | +252 | +496 |
| 2. Squad Pass | +146 | +418 |
| 3. Live Capacity Release | +94 | +304 |
| 4. Turnout Engine | +105 | +243 |
| 5. Sponsor Reach | +108 | +416 |
| **Target** | **2,857** | **4,051** |

Funnel: platform reach (summed) 6.7 lakh → 6.0 lakh (base) / 6.3 lakh (stretch); leads 3,500 → 3,534 / 3,786; registrations 2,800 → 3,339 / 4,364; turnout of registrants 69% → 79% / 83%. Reach falls because cold audiences are cut; quality rises.

### Capacity check
* 35.4% of 2025 visitors came on both days; the peak hour carried 20.6% of a day's entries (400 entries, 18:00 on day 1).
* Stretch: 4,051 × 1.354 = 5,483 entries, 2,742 a day, 78% of an assumed venue limit of 3,500 entries a day. Peak hour ≈ 564 entries, so 3 scanner lanes at about 250 scans an hour each.
* Above about 4,650 visitors (90% of capacity) the plan needs a bigger ground or a third day.

### Audience sizing (assumptions)
| Segment | Reachable | Basis |
|---|---|---|
| College clubs at partner colleges | ~90,000 | 60 partner colleges × ~1,500 students |
| Friends of registrants | ~20,000 | ~3,900 registrants × 5 close friends |
| Peers of campus ambassadors | ~60,000 | 40 ambassadors × ~1,500 peers |
| Student interest communities | ~25,000 | members of music, dance, gaming and tech groups |
| Active searchers | demand led | ~3,000 fest searches |
| Cold social and creator audiences | several lakh | lowest intent, retargeting only |

---

## 6. Prioritisation framework

**Score = base case visitors × confidence ÷ team weeks.**
Confidence is 0.9 when our own 2025 data proves the mechanism, 0.5 to 0.6 when it leans on external benchmarks, 0.4 when it rests on assumption. Team weeks capture the real constraint for a small festival team; cash is shown separately and all five fit inside ₹3 lakh.

| Rank | Bet | Base visitors | Confidence | Team weeks | Score |
|---|---|---:|---:|---:|---:|
| 1 | Pay for turnout, not registrations | 252 | 0.9 | 2.0 | 114 |
| 2 | Squad Pass | 146 | 0.6 | 2.5 | 35 |
| 3 | Live Capacity Release | 94 | 0.5 | 2.0 | 24 |
| 4 | Turnout Engine | 105 | 0.6 | 3.0 | 21 |
| 5 | Sponsor Reach | 108 | 0.4 | 3.0 | 14 |

* **Double down:** bets 1 and 2 (56% of the base uplift, proven in our own data, compounding).
* **Deprioritise:** Sponsor Reach runs as a zero cash two week test and joins the plan only above 3 registrations per 1,000 pushes. Bets 3 and 4 both act on no-shows, so the model applies them in sequence and never counts the same person twice.
* **Reject:** scaling Paid Social (fatigue), more nurture email (zero lift), a celebrity headliner (fee far above the budget, one point of failure), broad creator posts (₹337 per visitor).

---

## 7. Experiments and thresholds

| Bet | Early signal | Scale | Change | Stop |
|---|---|---|---|---|
| 1. Pay for turnout | 14 day cost per registration by channel | below ₹90, volume rising | ₹90 to ₹250 | above ₹250 for 14 days |
| 2. Squad Pass | squad starts per 100 registrations, week 1 | k of 0.10 or more | 0.05 to 0.10 | below 0.05 after 2 weeks |
| 3. Capacity Release | waitlist acceptance, forecast peak load | 60%+ accept, peak under 90% | peak 90% to 95% | forecast peak above 95% |
| 4. Turnout Engine | share with schedule or deposit; cancellations | 55%+ committed, sign ups down under 5% | sign ups down 10%+ | no turnout gain after 3 weeks |
| 5. Sponsor Reach | code registrations 72 hours after first push | 3+ per 1,000 | 1 to 3 | below 1 |

The product encodes the campaign-level lines as editable guardrails (cost per registration, CTR fatigue ratio, matured registration rate, cancellation rate, brochure share, post-event cost per visitor and turnout, pacing).

---

## 8. The product

FastAPI backend + SQLite + a no-build HTML/JS frontend. One analytics engine (`backend/analytics.py`) feeds the dashboard, the slides and the AI, so the three can never disagree.

| Brief requirement | Where it lives |
|---|---|
| Measure: funnel, campaign KPIs, targets vs actuals, conversion, budgets, projections | **Command Center**: KPI cards vs the target version in effect, registrations vs pace, full funnel, projection with range. **Campaigns**: scorecard with spend vs plan, cost per registration and per visitor, turnout, CTR at launch vs last 7 days |
| Diagnose: winners, laggards, bottlenecks, drivers | **Diagnose**: efficiency map, bottleneck heatmap (each campaign vs average at each funnel step), creative fatigue monitor, turnout drivers and attendance model |
| Support decisions | Guardrail engine assigns **Scale / Change / Stop / Hold** with evidence. **Plan and Allocate**: budget optimiser with "apply as planned budgets", what-if budget moves, next edition model (base and stretch), editable assumptions and guardrails |
| Manage execution | **Execution**: drag and drop task board with owners, deadlines, priority, overdue flags, filters; AI proposals queue; full activity log. Campaign status and planned budget controls feed straight back into analytics and projections |
| Changes update analytics | **Data**: quick records (spend, status change, check-in, new target version), a full table editor for every source table, workbook import, reset to the original data. All edits are validated, logged and reflected everywhere at once |
| Time | A replay bar sets the as-of date for every view and for the AI (with week by week playback). Nothing after the date is visible |

### Embedded AI Growth Analyst
* **Grounded:** every question carries a compact snapshot computed by the engine for the selected date (KPIs, campaign scorecard, alerts, open tasks), so most answers need a single model call. For anything deeper it has 14 tools over the same engine: overview, campaign scorecard, funnel, trends, alerts, projection, turnout drivers, budget optimiser, what-if, next edition plan, tasks, **read only SQL** for unfamiliar questions, a calculator for every number it reports, and `propose_actions`.
* **Honest:** the system prompt carries the metric rules; answers tag claims as [data], [derived] or [assumption]; it states when the data cannot answer (age, gender, college of a person, venue capacity, reasons for not attending, causal lift) and offers the closest proxy.
* **Connected to execution:** it can only propose create/update task, pause/scale a campaign, change a planned budget, assumption or guardrail. Each proposal appears as a card with Confirm / Reject; nothing changes until a person confirms, and every change is logged.
* **Follow-ups:** conversations persist; earlier turns and the outcome of each proposal are passed back as context.
* **Transparent:** every answer shows which tools ran with which inputs.
* **Safe:** SQL is read only (single SELECT/WITH, read-only connection, 5 second limit, 200 rows); the calculator is an AST whitelist, not `eval`.
* **Providers:** Claude (`claude-opus-5-5`, adaptive thinking, effort `medium`, prompt caching, server-side refusal fallback enabled) or Gemini (`gemini-3.5-flash`, free tier, with automatic fallback to lighter Gemini models when a model's quota is used up) chosen by whichever key is present. The hosted demo runs on Gemini.

### Suggested demo workflow (about 3 minutes)
1. Set the date to **15 March 2025**. Ask: *"Are we on track to hit the visitor goal?"*
2. Follow up: *"Which campaign is the biggest problem and what is the evidence?"*
3. *"Where should we move budget for more attendees?"* (optimiser and what-if, flagged as assumption)
4. *"Create tasks for the top 3 fixes with owners and due dates."* Confirm the cards, then open Execution: the tasks are there and the activity log shows who confirmed.
5. *"What is the venue capacity?"* and *"What share of attendees were women?"*: it explains that the data has no such field and what would be needed.
6. Change data (for example add ₹20,000 spend to Paid Social on the Data page, or cancel a registration) and ask again: the numbers move.

---

## 9. Setup

### Run locally (Windows, macOS, Linux)
Requires Python 3.10+.

```bash
pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:8000. On Windows you can double click `start_windows.bat`.

The database (`data/growth.db`) is built automatically from `data/source/Attendee Dataset.xlsx` on first run. Use **Data → Reset to original data** at any time.

### Connect the AI
Set one key before starting (or paste it in **Settings**, which keeps it in memory only):

```bash
# Claude
set ANTHROPIC_API_KEY=sk-ant-...        # Windows (use export on macOS/Linux)
# or free Gemini key from Google AI Studio
set GEMINI_API_KEY=...
```

Optional: `CLAUDE_MODEL`, `CLAUDE_EFFORT`, `GEMINI_MODEL`, `LLM_PROVIDER` (`anthropic` or `gemini`).

### Deploy
* **Render** (free web service): New → Blueprint → pick this repo. `render.yaml` sets everything and asks only for `GEMINI_API_KEY`. Free services sleep after 15 minutes idle and take about a minute to wake.
* **Any Docker host** (Railway, Koyeb, or Hugging Face Spaces on a paid plan): `Dockerfile` is included and listens on `$PORT` (default 7860).
* On free tiers the disk is ephemeral: a restart rebuilds the database from the original workbook, which also keeps the original data available for testing.

### Tests
```bash
python -m pytest -q tests
```
14 tests: headline numbers against an independent pandas calculation, duplicate handling, point-in-time isolation, data edits flowing into every metric (including denied and staff scans not counting), guardrail and target edits, task CRUD and audit, SQL and calculator guards, actions requiring confirmation, model consistency, and the full AI tool loop against local mock Claude and Gemini endpoints.

### Rebuild the slides
```bash
python docs/build_slides.py
```

---

## 10. Tools used

| Tool | Use | Plan |
|---|---|---|
| Python 3.11, FastAPI, Uvicorn, SQLite, pandas, NumPy, scikit-learn | backend, analytics, attendance model | open source |
| Chart.js 4.4, marked, DOMPurify (cdnjs) | charts, safe markdown in chat | open source |
| Anthropic Claude API or Google Gemini API | AI Growth Analyst | pay as you go / Gemini free tier |
| Playwright (Chromium) | renders the slides to PDF | open source |
| Claude Code (Anthropic) | AI coding assistant used to build and test the product | paid |

**Reused:** standard library patterns and the official Anthropic SDK; no templates. **Modified:** none of the supplied data (all cleaning happens on import and is reported). **Verified:** every headline metric against an independent calculation, the AI request and response flow against mock servers, and the UI in a browser at multiple dates.

---

## 11. Known limitations

* **Assumptions drive the forward model.** Elasticities, squad k-factor, sponsor reach, venue capacity and segment sizes are judgement calls, labelled and editable. The bets are designed as tests so the first two weeks replace assumptions with data.
* **Turnout drivers are associations.** Brochure downloaders may simply be more committed people; that is why the Turnout Engine and Squad Pass launch as A/B tests.
* **Projection is run rate based.** On 15 March it projected 1,596 against an actual 2,050 because registrations accelerated in late March. Its job is to flag risk early, and it did; it is not a forecast of late surges.
* **Attribution is first touch** as recorded on the registration. It is not incremental impact; the plan uses holdouts to measure that.
* **No demographics, college, location or venue data** exist in the dataset; the AI says so instead of guessing.
* **Spend posts in lumps**, so weekly cost per registration is noisy; decisions use 14 day windows.
* **Single user, no login**, and free hosting resets data on restart. Production would add auth, Postgres and per user audit.
* **AI answers cost money** on the Claude API. The hosted demo uses Gemini's free tier, whose quota Google does not publish; heavy use can hit it. The app then waits and retries, falls back to a lighter model, and finally shows a clear "quota used up, try again shortly" message. The chat is also capped at 60 questions per visitor per hour. Without any key the copilot explains how to connect and everything else still works.
