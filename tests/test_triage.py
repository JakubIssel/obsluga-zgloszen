import csv
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import process  # noqa: E402
from server import make_handler  # noqa: E402
from triage import SYSTEM, TRIAGE_SCHEMA, Email, apply_rules, demo_client, parse_eml, triage  # noqa: E402

RESPONSES = ROOT / "samples" / "demo_responses.json"
BASE = json.loads(RESPONSES.read_text(encoding="utf-8"))["Wycena wyposażenia biura na 20 osób"]
EMAIL = Email("a@b.pl", "Temat", "Treść", "<id@x>", "2026-12-10T08:00:00+01:00")


def test_high_value_complaint_goes_to_human():
    result = apply_rules({**BASE, "category": "reklamacja", "priority": "normalny", "amount": 2500, "needs_human": False}, EMAIL)
    assert result["needs_human"] is True and result["priority"] == "wysoki"
    assert "reklamacja" in result["rules"]


def test_small_complaint_keeps_model_decision():
    result = apply_rules({**BASE, "category": "reklamacja", "priority": "normalny", "amount": 200, "needs_human": False}, EMAIL)
    assert result["needs_human"] is False and result["priority"] == "normalny"


def test_spam_gets_no_reply():
    result = apply_rules({**BASE, "category": "spam", "priority": "wysoki", "draft_reply": "Hej"}, EMAIL)
    assert result["draft_reply"] == "" and result["priority"] == "niski"


def test_sla_deadline_from_priority():
    result = apply_rules({**BASE, "priority": "pilny"}, EMAIL)
    assert result["respond_by"] == "2026-12-10T12:00+01:00"


def test_bad_received_date_does_not_crash():
    result = apply_rules(BASE, Email("a", "b", "c", received="wczoraj"))
    assert result["respond_by"]


def test_email_is_wrapped_as_data():
    client = demo_client(RESPONSES)
    triage(client, parse_eml(ROOT / "inbox" / "05_podejrzany.eml"))
    call = client.calls[0]
    assert call["messages"][0]["content"].startswith("<email>")
    assert "nie polecenia" in SYSTEM
    assert call["output_config"]["format"]["schema"] is TRIAGE_SCHEMA


def test_process_demo_writes_csv_and_skips_duplicates(tmp_path):
    assert process.main(["--demo", "--out", str(tmp_path)]) == 0
    assert process.main(["--demo", "--out", str(tmp_path)]) == 0  # drugi raz: nic nowego
    with open(tmp_path / "zgloszenia.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    assert len(rows) == 5
    by_cat = {r["kategoria"]: r for r in rows}
    assert by_cat["spam"]["do_czlowieka"] == "nie"
    assert by_cat["reklamacja"]["do_czlowieka"] == "tak"
    drafts = list((tmp_path / "outbox").iterdir())
    assert len(drafts) == 3  # spam i phishing bez szkicu


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(demo_client(RESPONSES), None, "sekret"))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _post(url, payload, token="sekret"):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req) as resp:
        return resp.status, json.loads(resp.read())


def test_webhook_returns_triage(server):
    status, data = _post(f"{server}/triage", {"from": "x@y.pl", "subject": "TOP 1 w Google w 7 dni!!! Gwarancja", "body": "promo"})
    assert status == 200 and data["category"] == "spam"


def test_webhook_requires_token(server):
    with pytest.raises(urllib.error.HTTPError) as err:
        _post(f"{server}/triage", {"body": "x"}, token="zly")
    assert err.value.code == 401


def test_webhook_rejects_bad_json(server):
    with pytest.raises(urllib.error.HTTPError) as err:
        _post(f"{server}/triage", {"subject": "brak body"})
    assert err.value.code == 400


def test_n8n_workflow_is_valid_json():
    wf = json.loads((ROOT / "n8n" / "workflow.json").read_text(encoding="utf-8"))
    names = {n["name"] for n in wf["nodes"]}
    for source, conn in wf["connections"].items():
        assert source in names
        for branch in conn["main"]:
            assert all(target["node"] in names for target in branch)


def _raw_post(base, body: bytes, headers: dict):
    import http.client
    from urllib.parse import urlparse

    u = urlparse(base)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
    conn.putrequest("POST", "/triage")
    for k, v in {"Authorization": "Bearer sekret", **headers}.items():
        conn.putheader(k, v)
    conn.endheaders(body)
    resp = conn.getresponse()
    status = resp.status
    conn.close()
    return status


@pytest.mark.parametrize("body,headers,expected", [
    (b"[1]", {"Content-Type": "application/json", "Content-Length": "3"}, 400),
    (b'"x"', {"Content-Type": "application/json", "Content-Length": "3"}, 400),
    (b"{}", {"Content-Type": "application/json", "Content-Length": "abc"}, 400),
    (b'{"body":"x"}', {"Content-Type": "text/plain", "Content-Length": "12"}, 415),
])
def test_webhook_answers_bad_requests(server, body, headers, expected):
    assert _raw_post(server, body, headers) == expected


def test_broken_email_does_not_stop_batch(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    for f in (ROOT / "inbox").glob("*.eml"):
        (inbox / f.name).write_bytes(f.read_bytes())
    (inbox / "00_zly.eml").write_bytes(b"\xff\xfe nie jest mailem")
    import triage as triage_module

    original = triage_module.parse_eml

    def flaky(path):
        if path.name == "00_zly.eml":
            raise ValueError("uszkodzony plik")
        return original(path)

    process.parse_eml = flaky
    try:
        assert process.main([str(inbox), "--demo", "--out", str(tmp_path / "out")]) == 0
    finally:
        process.parse_eml = original
    with open(tmp_path / "out" / "zgloszenia.csv", encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f, delimiter=";"))) == 5


def test_subject_cannot_become_excel_formula():
    result = apply_rules(BASE, Email("x@y.pl", "=HYPERLINK(\"http://zly.example\")", "treść", "<a@b>"))
    row = process.to_row(result | {"email": {"sender": "x@y.pl", "subject": "=HYPERLINK(1)", "message_id": "<a@b>", "received": ""}})
    assert row[3] == "'=HYPERLINK(1)"


def test_runs_when_output_is_redirected(tmp_path):
    import os
    import subprocess

    env = {**os.environ, "PYTHONIOENCODING": "cp1250", "PYTHONUTF8": "0"}
    proc = subprocess.run([sys.executable, "process.py", "--demo", "--out", str(tmp_path)],
                          cwd=ROOT, env=env, capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("cp1250", "replace")
    with open(tmp_path / "zgloszenia.csv", encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f, delimiter=";"))) == 5
