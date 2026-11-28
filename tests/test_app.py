"""End-to-end checks for the Growth Center.  Run:  python -m pytest -q tests

Uses a throwaway database, so it never touches data/growth.db.
The AI loop is tested against local mock Claude and Gemini endpoints (no real key needed).
"""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = str(Path(_tmp) / "test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import agent, analytics as A, config, db, planning  # noqa: E402
from backend.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    db.import_workbook(config.SOURCE_XLSX)
    yield


# ---------------------------------------------------------------------- source truth
def test_headline_metrics_match_independent_calculation():
    k = A.overview()["kpis"]
    assert k["identified_external_people"] == 3625
    assert k["registered_external_people"] == 2800
    assert k["verified_unique_external_visitors"] == 2050
    assert k["visitors_walk_in"] == 125
    assert k["spend_inr"] == 274000
    assert k["status_counts"] == {"confirmed": 2500, "cancelled": 183, "waitlisted": 88, "interested": 29}


def test_duplicates_removed_on_import():
    rep = db.get_meta("import_report")["tables"]
    assert rep["campaign_daily"]["exact_duplicates_removed"] == 2
    assert rep["registration_history"]["exact_duplicates_removed"] == 4
    assert rep["checkins"]["exact_duplicates_removed"] == 20


def test_snapshot_never_sees_the_future():
    o = A.overview("2025-03-15")
    assert o["phase"] == "pre_event"
    assert o["kpis"]["verified_unique_external_visitors"] == 0
    assert o["targets"]["target_version"] == "Attendee revised plan"
    assert A.overview("2025-03-14")["targets"]["target_version"] == "Attendee launch plan"
    # post-event credits (16 and 18 April) are excluded before they post
    assert A.overview("2025-04-13")["kpis"]["spend_inr"] == 276500


def test_campaign_attendance_adds_up():
    rows = A.campaign_table()
    assert sum(r["attended"] for r in rows) == 1925
    paid = next(r for r in rows if r["campaign_id"] == "C02")
    assert round(paid["cost_per_attendee"]) == 274 and paid["decision"] == "STOP"


def test_fatigue_flag_fires_four_weeks_out():
    paid = next(r for r in A.campaign_table("2025-03-15") if r["campaign_id"] == "C02")
    assert any("creative fatigue" in x for x in paid["reasons"])


# ---------------------------------------------------------------------- changed data flows through
def test_data_changes_update_analytics():
    c = TestClient(app)
    before = A.overview()["kpis"]
    c.post("/api/quick/spend", json={"campaign_id": "C02", "activity_date": "2025-04-01", "marketing_spend_inr": 10000})
    assert A.overview()["kpis"]["spend_inr"] == before["spend_inr"] + 10000
    # a confirmed registrant who did not attend now checks in -> +1 visitor
    d = A.load()
    att = set(A.state()["visitors"]["person_id"])
    no_show = A.state()["regs"].query("status == 'confirmed'")
    pid = next(p for p in no_show["person_id"] if p not in att)
    c.post("/api/quick/checkin", json={"person_id": pid, "occurred_at": "2025-04-12 13:00:00"})
    assert A.overview()["kpis"]["verified_unique_external_visitors"] == 2051
    # denied and staff check-ins never count
    pid2 = next(p for p in no_show["person_id"] if p not in att and p != pid)
    c.post("/api/quick/checkin", json={"person_id": pid2, "occurred_at": "2025-04-12 13:00:00", "result": "denied"})
    staff = d.people.query("person_type == 'staff'")["person_id"].iloc[0]
    c.post("/api/quick/checkin", json={"person_id": staff, "occurred_at": "2025-04-12 13:00:00"})
    assert A.overview()["kpis"]["verified_unique_external_visitors"] == 2051
    # status change appends a history version
    c.post("/api/quick/status", json={"registration_id": "R0001", "status": "cancelled", "effective_at": "2025-04-15 10:00:00"})
    assert A.overview()["kpis"]["status_counts"]["cancelled"] == 184


def test_target_and_guardrail_edits():
    c = TestClient(app)
    c.post("/api/quick/target", json={"target_version": "Stretch", "effective_at": "2025-04-01 09:00:00", "identified_external_people_goal": 4000,
                                       "registration_goal": 3500, "unique_external_visitors_goal": 2500, "marketing_budget_inr": 320000})
    assert A.overview()["targets"]["visitors_goal"] == 2500
    c.patch("/api/kv/guardrails/cpa_stop_min", json={"value": 400})
    paid = next(r for r in A.campaign_table() if r["campaign_id"] == "C02")
    assert paid["decision"] == "CHANGE"  # no longer above the stop line, still flagged for 59% show rate


def test_task_crud_and_audit():
    c = TestClient(app)
    tid = c.post("/api/tasks", json={"title": "Test task", "owner_id": "T04", "campaign_id": "C02", "due_date": "2025-04-01"}).json()["task_id"]
    assert c.patch(f"/api/tasks/{tid}", json={"status": "done"}).status_code == 200
    assert any(t["task_id"] == tid and t["status"] == "done" for t in c.get("/api/tasks").json())
    assert c.patch(f"/api/tasks/{tid}", json={"status": "nonsense"}).status_code == 400
    assert c.delete(f"/api/tasks/{tid}").status_code == 200
    assert any(a["entity"] == "task" for a in c.get("/api/audit").json())


# ---------------------------------------------------------------------- copilot tools
def test_tools_and_guards():
    ctx = {"session_id": "t", "as_of": "2025-04-20"}
    assert agent.execute_tool("calculate", {"expression": "274000/2050"}, ctx)["result"] == pytest.approx(133.658537)
    assert "error" in agent.execute_tool("calculate", {"expression": "__import__('os')"}, ctx)
    assert "error" in agent.execute_tool("query_database", {"sql": "DELETE FROM tasks"}, ctx)
    assert "error" in agent.execute_tool("query_database", {"sql": "select 1; drop table tasks"}, ctx)
    r = agent.execute_tool("query_database", {"sql": "SELECT COUNT(DISTINCT person_id) FROM checkins c JOIN people p USING(person_id) WHERE p.person_type='external' AND c.result='admitted' AND c.verification='verified'"}, ctx)
    assert r["rows"][0][0] == 2050
    assert "error" in agent.execute_tool("get_campaign_performance", {"campaign": "tiktok"}, ctx)
    assert agent.execute_tool("get_showup_drivers", {"as_of": "2025-03-01"}, ctx)["available"] is False


def test_actions_need_confirmation():
    ctx = {"session_id": "t", "as_of": "2025-04-20"}
    out = agent.execute_tool("propose_actions", {"rationale": "x", "actions": [
        {"type": "create_task", "title": "Cap paid social", "campaign": "Paid Social", "priority": "high"},
        {"type": "set_campaign_status", "campaign": "Creator Partners", "status": "paused"}]}, ctx)
    assert out["status"] == "awaiting_user_confirmation" and len(out["proposed"]) == 2
    assert next(r for r in A.campaign_table() if r["campaign_id"] == "C03")["mgmt_status"] == "active"  # nothing changed yet
    for p in out["proposed"]:
        agent.execute_action(p["action_id"])
    assert next(r for r in A.campaign_table() if r["campaign_id"] == "C03")["mgmt_status"] == "paused"
    assert any(t["title"] == "Cap paid social" and t["owner_id"] == "T04" for t in A.task_list())


def test_planning_model_is_consistent():
    base, stretch = planning.scenario("base"), planning.scenario("stretch")
    assert 2600 < base["target_verified_visitors"] < 3100
    assert 3800 < stretch["target_verified_visitors"] < 4400
    assert base["channel_budget_inr"] + sum(base["bet_costs_inr"].values()) <= base["params"]["budget_inr"]
    w = base["waterfall"]
    assert abs(w[0]["value"] + sum(x["delta"] for x in w[1:-1]) - w[-1]["value"]) < 0.01


# ---------------------------------------------------------------------- AI loop against mock providers
class _Mock(BaseHTTPRequestHandler):
    calls: list = []
    script: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Mock.calls.append({"path": self.path, "body": body})
        resp = _Mock.script[len(_Mock.calls) - 1]
        data = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def _serve(script):
    _Mock.calls, _Mock.script = [], script
    srv = HTTPServer(("127.0.0.1", 0), _Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_claude_tool_loop_with_mock():
    msg = lambda content, stop: {"id": "msg_x", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": content,
                                 "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
    srv = _serve([
        msg([{"type": "tool_use", "id": "toolu_1", "name": "get_overview", "input": {}}], "tool_use"),
        msg([{"type": "text", "text": "We reached 2,050 verified visitors [data]."}], "end_turn"),
    ])
    os.environ.update(ANTHROPIC_API_KEY="test", CLAUDE_API_BASE_URL=f"http://127.0.0.1:{srv.server_port}", LLM_PROVIDER="")
    try:
        sid = agent.new_session()
        out = agent.chat(sid, "How many people attended?", "2025-04-20")
        assert "2,050" in out["content"] and out["trace"][0]["tool"] == "get_overview"
        first, second = _Mock.calls[0]["body"], _Mock.calls[1]["body"]
        assert first["system"][0]["cache_control"] == {"type": "ephemeral"} and first["output_config"]["effort"]
        assert any(t["name"] == "propose_actions" for t in first["tools"])
        assert second["messages"][-1]["content"][0]["type"] == "tool_result"
        assert '"verified_unique_external_visitors": 2050' in second["messages"][-1]["content"][0]["content"]
        # follow-up carries prior turn as plain text
        _Mock.calls.clear(); _Mock.script = [msg([{"type": "text", "text": "Follow-up ok."}], "end_turn")]
        agent.chat(sid, "And the walk-ins?", "2025-04-20")
        assert [m["role"] for m in _Mock.calls[0]["body"]["messages"]] == ["user", "assistant", "user"]
    finally:
        srv.shutdown()
        os.environ.pop("ANTHROPIC_API_KEY", None)


def test_gemini_tool_loop_with_mock():
    srv = _serve([
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "calculate", "args": {"expression": "2050/2200"}}, "thoughtSignature": "sig"}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "93% of the goal [derived]."}]}}]},
    ])
    os.environ.pop("ANTHROPIC_API_KEY", None)
    os.environ.update(GEMINI_API_KEY="test", GEMINI_API_BASE=f"http://127.0.0.1:{srv.server_port}")
    try:
        out = agent.chat(agent.new_session(), "What share of the goal did we hit?", "2025-04-20")
        assert "93%" in out["content"]
        second = _Mock.calls[1]["body"]
        assert second["contents"][-2]["parts"][0]["thoughtSignature"] == "sig"  # signature replayed
        assert second["contents"][-1]["parts"][0]["functionResponse"]["response"]["result"] == pytest.approx(0.931818, rel=1e-4)
        assert second["tools"][0]["functionDeclarations"][0]["parameters"]["type"] == "OBJECT"
    finally:
        srv.shutdown()
        os.environ.pop("GEMINI_API_KEY", None)


def test_api_smoke():
    c = TestClient(app)
    for path in ["/api/meta", "/api/overview?as_of=2025-03-15", "/api/campaigns", "/api/funnel?campaign=C04", "/api/timeseries?freq=W",
                 "/api/alerts", "/api/drivers", "/api/optimise", "/api/plan?scenario=stretch", "/api/tasks", "/api/tables",
                 "/api/table/checkins?q=denied", "/api/assumptions", "/api/guardrails", "/", "/static/app.js"]:
        assert c.get(path).status_code == 200, path


def test_public_deployment_safeguards():
    from types import SimpleNamespace
    from fastapi import HTTPException
    import backend.main as M
    c = TestClient(app)
    os.environ["GEMINI_API_KEY"] = "server-key"
    try:
        assert c.post("/api/settings/key", json={"provider": "gemini", "key": "visitor-key"}).status_code == 403
        assert agent.provider_status()["key_managed_by_server"] is True
    finally:
        os.environ.pop("GEMINI_API_KEY", None)
    assert c.post("/api/chat/x", json={"message": "a" * 2001}).status_code == 400
    old = M.CHAT_PER_HOUR
    M.CHAT_PER_HOUR, M._chat_hits = 2, M.defaultdict(M.deque)
    req = SimpleNamespace(headers={"x-forwarded-for": "9.9.9.9"}, client=None)
    try:
        M._check_rate(req); M._check_rate(req)
        with pytest.raises(HTTPException) as e:
            M._check_rate(req)
        assert e.value.status_code == 429
        M._check_rate(SimpleNamespace(headers={"x-forwarded-for": "8.8.8.8"}, client=None))  # other visitors unaffected
    finally:
        M.CHAT_PER_HOUR = old


def test_gemini_quota_fallback_with_mock():
    class _Mock429(_Mock):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            _Mock.calls.append({"path": self.path, "body": body})
            code, resp = _Mock.script[len(_Mock.calls) - 1]
            data = json.dumps(resp).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    _Mock.calls = []
    _Mock.script = [
        (429, {"error": {"code": 429, "message": "quota", "details": []}}),
        (200, {"candidates": [{"content": {"role": "model", "parts": [{"text": "Answer from the snapshot [data]."}]}}]}),
    ]
    srv = HTTPServer(("127.0.0.1", 0), _Mock429)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ.update(GEMINI_API_KEY="test", GEMINI_API_BASE=f"http://127.0.0.1:{srv.server_port}", GEMINI_FALLBACK_MODELS="lite-model")
    agent._gemini_state["model"] = None
    try:
        out = agent.chat(agent.new_session(), "How many visitors?", "2025-04-20")
        assert "snapshot" in out["content"] and out["provider"]["model"] == "lite-model"
        assert "lite-model" in _Mock.calls[1]["path"]
        assert "<data_snapshot>" in _Mock.calls[0]["body"]["contents"][-1]["parts"][0]["text"]
        # all models exhausted -> friendly quota message, not a stack trace
        _Mock.calls = []
        _Mock.script = [(429, {"error": {"code": 429, "message": "quota"}})] * 2
        out = agent.chat(agent.new_session(), "Again?", "2025-04-20")
        assert out["error"] == "provider_quota" and "quota" in out["content"].lower()
    finally:
        srv.shutdown()
        for k in ("GEMINI_API_KEY", "GEMINI_FALLBACK_MODELS", "GEMINI_API_BASE"):
            os.environ.pop(k, None)
        agent._gemini_state["model"] = None
