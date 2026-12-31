from __future__ import annotations

import concurrent.futures
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.config import load_settings
from app.main import create_app
from app.models import Application, Base, Drive, User
from tests.conftest import make_test_env

ORIGIN = "http://localhost:5173"
ORIGIN_HEADERS = {"Origin": ORIGIN}

STUDENT_A = "202512001@dau.ac.in"
STUDENT_B = "202512002@dau.ac.in"
SPC_EMAIL = "spc@dau.ac.in"
ADMIN_EMAIL = "admin@dau.ac.in"


class FakeEmailSender:
    def __init__(self):
        self.sent: list[tuple[str, str, int]] = []

    def send_login_code(self, to_email: str, code: str, ttl_minutes: int) -> None:
        self.sent.append((to_email, code, ttl_minutes))


def _make_app(tmp_path: Path):
    db_file = tmp_path / "drives_test.db"
    env = make_test_env(
        DATABASE_URL=f"sqlite:///{db_file}",
        CORS_ORIGINS=ORIGIN,
        SPC_EMAILS=SPC_EMAIL,
        ADMIN_EMAILS=ADMIN_EMAIL,
    )
    settings = load_settings(env, load_dotenv_files=False)
    sender = FakeEmailSender()
    app = create_app(settings, email_sender=sender)
    Base.metadata.create_all(app.state.engine)
    return app, sender


def _login_client(app, sender: FakeEmailSender, email: str) -> TestClient:
    client = TestClient(app, base_url="https://testserver")
    req = client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
    assert req.status_code == 200
    _, code, _ = sender.sent[-1]
    verify = client.post(
        "/auth/verify-code",
        json={"email": email, "code": code},
        headers=ORIGIN_HEADERS,
    )
    assert verify.status_code == 200
    return client


def _future_iso(days: int = 7) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _create_drive(client: TestClient, **overrides) -> dict:
    payload = {
        "company": "Acme Corp",
        "role_title": "Software Engineer",
        "description": "Backend role\nHybrid in Ahmedabad",
        "apply_link": "https://careers.acme.example/apply",
        "deadline_at": _future_iso(7),
        "min_cgpa": "7.5",
        "max_backlogs": 0,
        "min_tenth_pct": "60",
        "min_twelfth_pct": "60",
        "min_grad_pct": "65",
    }
    payload.update(overrides)
    resp = client.post("/drives", json=payload, headers=ORIGIN_HEADERS)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_unauthenticated_requests_return_401(tmp_path: Path):
    app, _ = _make_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/profile").status_code == 401
        assert client.patch("/profile", json={"name": "A"}, headers=ORIGIN_HEADERS).status_code == 401
        assert client.get("/drives").status_code == 401
        assert client.get("/drives/1").status_code == 401
        assert (
            client.post(
                "/drives",
                json={"company": "A", "role_title": "B", "deadline_at": _future_iso()},
                headers=ORIGIN_HEADERS,
            ).status_code
            == 401
        )
        assert (
            client.patch(
                "/drives/1",
                json={"expected_version": 1, "company": "B"},
                headers=ORIGIN_HEADERS,
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/drives/1/cancel",
                json={"expected_version": 1},
                headers=ORIGIN_HEADERS,
            ).status_code
            == 401
        )
        assert client.post("/drives/1/apply", headers=ORIGIN_HEADERS).status_code == 401
        assert client.delete("/drives/1/apply", headers=ORIGIN_HEADERS).status_code == 401
        assert client.get("/applications").status_code == 401


def test_student_calling_spc_endpoints_gets_403_and_admin_allowed(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    student = _login_client(app, sender, STUDENT_A)
    spc = _login_client(app, sender, SPC_EMAIL)
    admin = _login_client(app, sender, ADMIN_EMAIL)

    drive = _create_drive(spc)

    # Student gets 403 on all SPC write endpoints.
    assert (
        student.post(
            "/drives",
            json={"company": "Nope", "role_title": "Hack", "deadline_at": _future_iso()},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 403
    )
    assert (
        student.patch(
            f"/drives/{drive['id']}",
            json={"expected_version": 1, "company": "Hacked"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 403
    )
    assert (
        student.post(
            f"/drives/{drive['id']}/cancel",
            json={"expected_version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 403
    )

    # Admin can create, update, and cancel drives.
    admin_drive = _create_drive(admin, company="Admin Corp")
    upd = admin.patch(
        f"/drives/{admin_drive['id']}",
        json={"expected_version": 1, "company": "Admin Corp Updated"},
        headers=ORIGIN_HEADERS,
    )
    assert upd.status_code == 200
    assert upd.json()["version"] == 2
    cancel = admin.post(
        f"/drives/{admin_drive['id']}/cancel",
        json={"expected_version": 2},
        headers=ORIGIN_HEADERS,
    )
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"


def test_origin_check_enforced_on_all_write_endpoints(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    student = _login_client(app, sender, STUDENT_A)
    drive = _create_drive(spc)
    bad = {"Origin": "https://evil.example.com"}

    for headers in ({}, bad):
        assert student.patch("/profile", json={"name": "Test"}, headers=headers).status_code == 403
        assert (
            spc.post(
                "/drives",
                json={"company": "X", "role_title": "Y", "deadline_at": _future_iso()},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            spc.patch(
                f"/drives/{drive['id']}",
                json={"expected_version": 1, "company": "Z"},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            spc.post(
                f"/drives/{drive['id']}/cancel",
                json={"expected_version": 1},
                headers=headers,
            ).status_code
            == 403
        )
        assert student.post(f"/drives/{drive['id']}/apply", headers=headers).status_code == 403
        assert student.delete(f"/drives/{drive['id']}/apply", headers=headers).status_code == 403


def test_profile_and_application_isolation_between_students(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    student_a = _login_client(app, sender, STUDENT_A)
    student_b = _login_client(app, sender, STUDENT_B)

    drive = _create_drive(spc)

    # Updating own profile never affects the other student.
    r_a = student_a.patch(
        "/profile",
        json={"name": "Alice", "cgpa": "8.40", "active_backlogs": 0},
        headers=ORIGIN_HEADERS,
    )
    assert r_a.status_code == 200
    assert student_b.get("/profile").json()["name"] is None
    assert student_b.get("/profile").json()["cgpa"] is None

    # No route exists to read/modify another student by ID.
    student_b_id = student_b.get("/profile").json()["id"]
    assert student_a.get(f"/profile/{student_b_id}").status_code in (404, 405)
    assert student_a.get(f"/users/{student_b_id}").status_code in (404, 405)
    assert student_a.get(f"/users/{student_b_id}/applications").status_code in (404, 405)

    # Student A applies; Student B sees applied=False and empty /applications.
    assert student_a.post(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS).status_code == 200
    assert student_a.get(f"/drives/{drive['id']}").json()["applied"] is True
    assert student_b.get(f"/drives/{drive['id']}").json()["applied"] is False
    assert len(student_a.get("/applications").json()) == 1
    assert student_b.get("/applications").json() == []

    # Student B unmarking does NOT remove Student A's application.
    assert (
        student_b.delete(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS).status_code == 200
    )
    assert student_a.get(f"/drives/{drive['id']}").json()["applied"] is True
    assert len(student_a.get("/applications").json()) == 1


def test_extra_protected_fields_are_forbidden(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    student = _login_client(app, sender, STUDENT_A)
    drive = _create_drive(spc)

    for forbidden in (
        {"role": "admin"},
        {"email": "admin@dau.ac.in"},
        {"created_by": 999},
        {"version": 99},
        {"id": 999},
    ):
        assert (
            student.patch("/profile", json={"name": "Alice", **forbidden}, headers=ORIGIN_HEADERS).status_code
            == 422
        )
        assert (
            spc.post(
                "/drives",
                json={
                    "company": "Test",
                    "role_title": "Dev",
                    "deadline_at": _future_iso(),
                    **forbidden,
                },
                headers=ORIGIN_HEADERS,
            ).status_code
            == 422
        )
        assert (
            spc.patch(
                f"/drives/{drive['id']}",
                json={"expected_version": 1, "company": "Test 2", **forbidden},
                headers=ORIGIN_HEADERS,
            ).status_code
            == 422
        )
        assert (
            spc.post(
                f"/drives/{drive['id']}/cancel",
                json={"expected_version": 1, **forbidden},
                headers=ORIGIN_HEADERS,
            ).status_code
            == 422
        )

    # Verify nothing changed.
    profile = student.get("/profile").json()
    assert profile["role"] == "student"
    assert profile["email"] == STUDENT_A
    fetched = spc.get(f"/drives/{drive['id']}").json()
    assert fetched["company"] == "Acme Corp"
    assert fetched["version"] == 1
    assert fetched["status"] == "open"


def test_profile_partial_update_clear_and_validation(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    student = _login_client(app, sender, STUDENT_A)

    # Set initial fields including exact boundaries (0 and 10 / 100).
    res = student.patch(
        "/profile",
        json={
            "name": "  Krupal  ",
            "cgpa": "10.00",
            "active_backlogs": 0,
            "tenth_pct": "0",
            "twelfth_pct": "100",
            "grad_pct": "75.25",
        },
        headers=ORIGIN_HEADERS,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "Krupal"
    assert Decimal(str(data["cgpa"])) == Decimal("10")
    assert data["active_backlogs"] == 0
    assert Decimal(str(data["tenth_pct"])) == Decimal("0")
    assert Decimal(str(data["twelfth_pct"])) == Decimal("100")
    assert Decimal(str(data["grad_pct"])) == Decimal("75.25")

    # Partial update preserves untouched fields; explicit null clears a field.
    res2 = student.patch(
        "/profile",
        json={"cgpa": "7.5", "twelfth_pct": None},
        headers=ORIGIN_HEADERS,
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["name"] == "Krupal"
    assert Decimal(str(data2["cgpa"])) == Decimal("7.5")
    assert data2["twelfth_pct"] is None
    assert Decimal(str(data2["grad_pct"])) == Decimal("75.25")

    # Invalid values rejected with 422.
    bad_payloads = [
        {"name": ""},
        {"name": "   "},
        {"name": "a" * 121},
        {"name": "Bad\nName"},
        {"cgpa": -0.01},
        {"cgpa": 10.01},
        {"cgpa": 7.123},
        {"cgpa": True},
        {"cgpa": "NaN"},
        {"active_backlogs": -1},
        {"active_backlogs": 101},
        {"active_backlogs": True},
        {"tenth_pct": -0.1},
        {"tenth_pct": 100.01},
        {"twelfth_pct": 150},
        {"grad_pct": -5},
        {"grad_pct": 70.555},
    ]
    for bad in bad_payloads:
        resp = student.patch("/profile", json=bad, headers=ORIGIN_HEADERS)
        assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}: {resp.text}"


def test_eligibility_rules_empty_exact_missing_and_failing(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    student = _login_client(app, sender, STUDENT_A)

    # 1. Empty rules -> eligible even with completely empty profile.
    open_drive = _create_drive(
        spc,
        company="OpenCo",
        min_cgpa=None,
        max_backlogs=None,
        min_tenth_pct=None,
        min_twelfth_pct=None,
        min_grad_pct=None,
    )
    fetched = student.get(f"/drives/{open_drive['id']}").json()
    assert fetched["eligibility"] == {"eligible": True, "status": "eligible", "reasons": []}

    # 2. Strict drive with empty student profile -> 'complete your profile' for every active rule.
    strict_drive = _create_drive(
        spc,
        company="StrictCo",
        min_cgpa="7.5",
        max_backlogs=1,
        min_tenth_pct="80",
        min_twelfth_pct="75",
        min_grad_pct="70",
    )
    elig_missing = student.get(f"/drives/{strict_drive['id']}").json()["eligibility"]
    assert elig_missing["eligible"] is False
    assert elig_missing["status"] == "incomplete_profile"
    assert len(elig_missing["reasons"]) == 5
    assert all("complete your profile" in r for r in elig_missing["reasons"])

    # 3. Values EXACTLY at every limit -> eligible!
    student.patch(
        "/profile",
        json={
            "cgpa": "7.50",
            "active_backlogs": 1,
            "tenth_pct": "80.00",
            "twelfth_pct": "75",
            "grad_pct": "70",
        },
        headers=ORIGIN_HEADERS,
    )
    elig_exact = student.get(f"/drives/{strict_drive['id']}").json()["eligibility"]
    assert elig_exact == {"eligible": True, "status": "eligible", "reasons": []}

    # 4. Mix of failure + missing profile data -> ineligible with both reasons.
    student.patch(
        "/profile",
        json={"cgpa": "7.49", "active_backlogs": 2, "tenth_pct": None},
        headers=ORIGIN_HEADERS,
    )
    elig_mixed = student.get(f"/drives/{strict_drive['id']}").json()["eligibility"]
    assert elig_mixed["eligible"] is False
    assert elig_mixed["status"] == "ineligible"
    joined = " | ".join(elig_mixed["reasons"])
    assert "CGPA 7.49 is below minimum 7.5" in joined
    assert "Active backlogs 2 exceeds maximum 1" in joined
    assert "10th percentage is missing — complete your profile" in joined
    assert len(elig_mixed["reasons"]) == 3


def test_drive_validation_deadlines_text_numbers_and_links(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)

    base = {
        "company": "Acme Corp",
        "role_title": "Analyst",
        "deadline_at": _future_iso(5),
    }

    # Non-UTC timezone-aware deadline is accepted and normalized to UTC.
    ist_deadline = (
        datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(days=3)
    ).isoformat()
    created = _create_drive(spc, deadline_at=ist_deadline)
    assert created["deadline_at"].endswith("Z") or created["deadline_at"].endswith("+00:00")

    bad_overrides = [
        # Past / naive / non-ISO deadlines
        {"deadline_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()},
        {"deadline_at": "2028-05-01T10:00:00"},
        {"deadline_at": "2028-05-01"},
        {"deadline_at": 1893456000},
        # Blank, control-char, and overly long text
        {"company": ""},
        {"company": "   "},
        {"company": "A" * 151},
        {"company": "Bad\nCo"},
        {"role_title": ""},
        {"role_title": "   "},
        {"role_title": "R" * 151},
        {"description": "   "},
        {"description": "D" * 5001},
        {"description": "bad\x00desc"},
        # Out-of-range numbers
        {"min_cgpa": -0.1},
        {"min_cgpa": 10.1},
        {"min_cgpa": 8.123},
        {"min_cgpa": True},
        {"max_backlogs": -1},
        {"max_backlogs": 101},
        {"max_backlogs": False},
        {"min_tenth_pct": -1},
        {"min_tenth_pct": 100.5},
        {"min_twelfth_pct": 101},
        {"min_grad_pct": -0.01},
        # Bad apply links (non-http/https, blank, spaces, creds, missing host, overlong)
        {"apply_link": ""},
        {"apply_link": "   "},
        {"apply_link": "javascript:alert(1)"},
        {"apply_link": "data:text/html,<script>alert(1)</script>"},
        {"apply_link": "file:///etc/passwd"},
        {"apply_link": "ftp://example.com/form"},
        {"apply_link": "mailto:jobs@example.com"},
        {"apply_link": "example.com/apply"},
        {"apply_link": "/relative/apply"},
        {"apply_link": "https://"},
        {"apply_link": "https://example.com/a b"},
        {"apply_link": "https://user:pass@example.com/apply"},
        {"apply_link": "https://example.com/" + "a" * 1000},
    ]

    for override in bad_overrides:
        resp = spc.post("/drives", json={**base, **override}, headers=ORIGIN_HEADERS)
        assert resp.status_code == 422, (
            f"Expected 422 for {override}, got {resp.status_code}: {resp.text}"
        )

    # Valid http:// link is accepted.
    http_drive = _create_drive(spc, apply_link="http://legacy.example.com/apply")
    assert http_drive["apply_link"] == "http://legacy.example.com/apply"

    # PATCH rejects null for non-nullable fields, past deadline, and empty updates.
    assert (
        spc.patch(
            f"/drives/{created['id']}",
            json={"expected_version": 1, "company": None},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )
    assert (
        spc.patch(
            f"/drives/{created['id']}",
            json={"expected_version": 1, "role_title": None},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )
    assert (
        spc.patch(
            f"/drives/{created['id']}",
            json={"expected_version": 1, "deadline_at": None},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )
    assert (
        spc.patch(
            f"/drives/{created['id']}",
            json={
                "expected_version": 1,
                "deadline_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            },
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )
    assert (
        spc.patch(
            f"/drives/{created['id']}",
            json={"expected_version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 422
    )


def test_cancel_instead_of_delete_and_status_labels(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    student = _login_client(app, sender, STUDENT_A)

    open_drive = _create_drive(spc, company="OpenCo")
    closed_drive = _create_drive(spc, company="ClosedCo")
    cancelled_drive = _create_drive(spc, company="CancelCo")

    # Force closed_drive deadline into the past directly in DB.
    with app.state.session_factory() as db:
        db.execute(
            update(Drive)
            .where(Drive.id == closed_drive["id"])
            .values(deadline_at=datetime.now(timezone.utc) - timedelta(hours=2))
        )
        db.commit()

    # No DELETE endpoint for drives.
    assert spc.delete(f"/drives/{cancelled_drive['id']}", headers=ORIGIN_HEADERS).status_code == 405

    # Cancel keeps row in DB and labels it cancelled.
    cancel_resp = spc.post(
        f"/drives/{cancelled_drive['id']}/cancel",
        json={"expected_version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"
    assert cancel_resp.json()["cancelled_at"] is not None
    assert cancel_resp.json()["version"] == 2

    with app.state.session_factory() as db:
        assert db.get(Drive, cancelled_drive["id"]) is not None

    # Drive list labels all three states accurately.
    by_id = {d["id"]: d for d in student.get("/drives").json()}
    assert by_id[open_drive["id"]]["status"] == "open"
    assert by_id[closed_drive["id"]]["status"] == "closed"
    assert by_id[cancelled_drive["id"]]["status"] == "cancelled"

    # Cancelled drives cannot be edited, cancelled again, or newly applied to.
    assert (
        spc.patch(
            f"/drives/{cancelled_drive['id']}",
            json={"expected_version": 2, "company": "Revived"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 409
    )
    assert (
        spc.post(
            f"/drives/{cancelled_drive['id']}/cancel",
            json={"expected_version": 2},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 409
    )
    assert (
        student.post(
            f"/drives/{cancelled_drive['id']}/apply",
            headers=ORIGIN_HEADERS,
        ).status_code
        == 409
    )


def test_stale_edit_or_cancel_returns_409_including_concurrent_requests(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    drive = _create_drive(spc, company="V1 Co")

    # First edit succeeds: version 1 -> 2.
    first = spc.patch(
        f"/drives/{drive['id']}",
        json={"expected_version": 1, "company": "V2 Co"},
        headers=ORIGIN_HEADERS,
    )
    assert first.status_code == 200
    assert first.json()["version"] == 2

    # Stale edit and stale cancel using version 1 return 409.
    stale_edit = spc.patch(
        f"/drives/{drive['id']}",
        json={"expected_version": 1, "company": "Stale Co"},
        headers=ORIGIN_HEADERS,
    )
    assert stale_edit.status_code == 409
    stale_cancel = spc.post(
        f"/drives/{drive['id']}/cancel",
        json={"expected_version": 1},
        headers=ORIGIN_HEADERS,
    )
    assert stale_cancel.status_code == 409

    # Verify V2 data intact and still open.
    current = spc.get(f"/drives/{drive['id']}").json()
    assert current["company"] == "V2 Co"
    assert current["status"] == "open"
    assert current["version"] == 2

    # Concurrent edit + cancel with same expected_version=2 -> exactly one 200 and one 409.
    def do_edit():
        return spc.patch(
            f"/drives/{drive['id']}",
            json={"expected_version": 2, "company": "Concurrent Edit"},
            headers=ORIGIN_HEADERS,
        ).status_code

    def do_cancel():
        return spc.post(
            f"/drives/{drive['id']}/cancel",
            json={"expected_version": 2},
            headers=ORIGIN_HEADERS,
        ).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(list(pool.map(lambda fn: fn(), [do_edit, do_cancel])))

    assert statuses == [200, 409]
    assert spc.get(f"/drives/{drive['id']}").json()["version"] == 3


def test_double_click_mark_applied_creates_one_row_and_unknown_drive_404(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    student = _login_client(app, sender, STUDENT_A)
    drive = _create_drive(spc)

    # Sequential double click returns 200 both times with same applied_at.
    r1 = student.post(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS)
    r2 = student.post(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["applied"] is True
    assert r1.json()["applied_at"] == r2.json()["applied_at"]

    # Unmark removes row; unmarking again is idempotent.
    u1 = student.delete(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS)
    u2 = student.delete(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS)
    assert u1.status_code == 200 and u1.json() == {"drive_id": drive["id"], "applied": False, "applied_at": None}
    assert u2.status_code == 200 and u2.json() == {"drive_id": drive["id"], "applied": False, "applied_at": None}

    # Concurrent double click creates exactly ONE row in applications.
    def click_apply(_):
        return student.post(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(click_apply, range(4)))

    assert all(c == 200 for c in codes)
    with app.state.session_factory() as db:
        count = db.execute(
            select(func.count(Application.id)).where(Application.drive_id == drive["id"])
        ).scalar_one()
    assert count == 1

    # Unknown drive ID returns 404 everywhere.
    unknown = 999999
    assert student.get(f"/drives/{unknown}").status_code == 404
    assert (
        spc.patch(
            f"/drives/{unknown}",
            json={"expected_version": 1, "company": "Ghost"},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 404
    )
    assert (
        spc.post(
            f"/drives/{unknown}/cancel",
            json={"expected_version": 1},
            headers=ORIGIN_HEADERS,
        ).status_code
        == 404
    )
    assert student.post(f"/drives/{unknown}/apply", headers=ORIGIN_HEADERS).status_code == 404
    assert student.delete(f"/drives/{unknown}/apply", headers=ORIGIN_HEADERS).status_code == 404


def test_spc_and_admin_are_management_only_and_blocked_from_student_endpoints(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    spc = _login_client(app, sender, SPC_EMAIL)
    admin = _login_client(app, sender, ADMIN_EMAIL)
    student = _login_client(app, sender, STUDENT_A)

    drive = _create_drive(spc, company="MgmtCo")

    for mgr in (spc, admin):
        assert mgr.get("/profile").status_code == 403
        assert mgr.patch("/profile", json={"name": "Nope"}, headers=ORIGIN_HEADERS).status_code == 403
        assert mgr.post(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS).status_code == 403
        assert mgr.delete(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS).status_code == 403
        assert mgr.get("/applications").status_code == 403

        # Drive list/detail omit student eligibility & applied status for managers.
        listed = mgr.get("/drives").json()[0]
        assert listed["eligibility"] is None
        assert listed["applied"] is None
        assert listed["applied_at"] is None
        detail = mgr.get(f"/drives/{drive['id']}").json()
        assert detail["eligibility"] is None
        assert detail["applied"] is None

    # Student still gets eligibility/applied, and gets 403 on overview.
    s_detail = student.get(f"/drives/{drive['id']}").json()
    assert s_detail["eligibility"] is not None
    assert s_detail["applied"] is False
    assert student.get("/drives/overview").status_code == 403


def test_spc_overview_counts_approved_including_never_logged_in_and_never_shows_marks(
    tmp_path: Path,
):
    db_file = tmp_path / "overview_test.db"
    approved = "202512001@dau.ac.in,202512002@dau.ac.in,202512003@dau.ac.in,202512004@dau.ac.in"
    env = make_test_env(
        DATABASE_URL=f"sqlite:///{db_file}",
        CORS_ORIGINS=ORIGIN,
        SPC_EMAILS=SPC_EMAIL,
        ADMIN_EMAILS=ADMIN_EMAIL,
        APPROVED_STUDENT_EMAILS=approved,
    )
    settings = load_settings(env, load_dotenv_files=False)
    sender = FakeEmailSender()
    app = create_app(settings, email_sender=sender)
    Base.metadata.create_all(app.state.engine)

    spc = _login_client(app, sender, SPC_EMAIL)
    admin = _login_client(app, sender, ADMIN_EMAIL)
    s1 = _login_client(app, sender, "202512001@dau.ac.in")
    s2 = _login_client(app, sender, "202512002@dau.ac.in")
    s3 = _login_client(app, sender, "202512003@dau.ac.in")
    # 202512004@dau.ac.in NEVER logs in!

    # Seed an unapproved user row in DB to ensure it is NOT counted.
    with app.state.session_factory() as db:
        db.add(User(email="outsider@gmail.com", name="Outsider", cgpa=Decimal("9.9")))
        db.commit()

    # s1: eligible + applied; s2: ineligible + not applied; s3: incomplete profile + not applied; s4: never logged in.
    s1.patch(
        "/profile",
        json={
            "name": "Alice",
            "cgpa": "8.50",
            "active_backlogs": 0,
            "tenth_pct": "85",
            "twelfth_pct": "85",
            "grad_pct": "80",
        },
        headers=ORIGIN_HEADERS,
    )
    s2.patch(
        "/profile",
        json={"name": "Bob", "cgpa": "6.00"},
        headers=ORIGIN_HEADERS,
    )
    s3.patch(
        "/profile",
        json={"name": "Charlie"},
        headers=ORIGIN_HEADERS,
    )

    drive = _create_drive(spc, company="OverviewCo", min_cgpa="7.5")
    s1.post(f"/drives/{drive['id']}/apply", headers=ORIGIN_HEADERS)

    for mgr in (spc, admin):
        resp = mgr.get("/drives/overview")
        assert resp.status_code == 200
        payload = resp.json()
        assert len(payload["items"]) == 1
        item = payload["items"][0]

        assert item["total_approved_students"] == 4
        assert item["eligible_count"] == 1
        assert item["ineligible_count"] == 1
        assert item["incomplete_profile_count"] == 2  # s3 + never-logged-in s4
        assert item["applied_count"] == 1
        assert item["not_applied_count"] == 3

        assert item["eligible_students"] == [{"name": "Alice", "email": "202512001@dau.ac.in"}]
        assert item["applied_students"] == [{"name": "Alice", "email": "202512001@dau.ac.in"}]
        assert [s["email"] for s in item["not_applied_students"]] == [
            "202512002@dau.ac.in",
            "202512003@dau.ac.in",
            "202512004@dau.ac.in",
        ]
        assert [s["email"] for s in item["incomplete_profile_students"]] == [
            "202512003@dau.ac.in",
            "202512004@dau.ac.in",
        ]

        # Ensure marks are never present anywhere in the serialized overview response.
        raw_text = resp.text
        for forbidden_key in ("cgpa", "active_backlogs", "tenth_pct", "twelfth_pct", "grad_pct"):
            assert forbidden_key not in raw_text
