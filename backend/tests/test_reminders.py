from __future__ import annotations

import concurrent.futures
import logging
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.config import load_settings
from app.email_sender import BrevoEmailSender, EmailSendError
from app.main import create_app
from app.models import Application, Base, Drive, LoginCode, Reminder, User
from tests.conftest import make_test_env

REMINDER_SECRET = "super-secret-reminder-key"


class FakeEmailSender:
    def __init__(
        self,
        *,
        fail_emails: set[str] | None = None,
        delay_seconds: float = 0.0,
        on_send=None,
    ):
        self.login_codes: list[tuple[str, str, int]] = []
        self.reminders: list[dict] = []
        self.fail_emails = set(fail_emails or set())
        self.delay_seconds = delay_seconds
        self.on_send = on_send

    def send_login_code(self, to_email: str, code: str, ttl_minutes: int) -> None:
        self.login_codes.append((to_email, code, ttl_minutes))

    def send_drive_reminder(
        self,
        to_email: str,
        *,
        company: str,
        role_title: str,
        deadline_ist: str,
        eligibility_status: str,
        reasons: list[str],
    ) -> None:
        if self.delay_seconds > 0:
            time.sleep(self.delay_seconds)
        if self.on_send is not None:
            self.on_send(to_email)
        if to_email in self.fail_emails:
            raise EmailSendError(f"Simulated failure for {to_email}")
        self.reminders.append(
            {
                "to_email": to_email,
                "company": company,
                "role_title": role_title,
                "deadline_ist": deadline_ist,
                "eligibility_status": eligibility_status,
                "reasons": list(reasons),
            }
        )


def _make_app(tmp_path: Path, *, sender: FakeEmailSender | None = None, **env_overrides: str):
    db_file = tmp_path / "reminders_test.db"
    merged_overrides = {"REMINDER_SECRET": REMINDER_SECRET, **env_overrides}
    env = make_test_env(
        DATABASE_URL=f"sqlite:///{db_file}",
        **merged_overrides,
    )
    settings = load_settings(env, load_dotenv_files=False)
    fake_sender = sender if sender is not None else FakeEmailSender()
    app = create_app(settings, email_sender=fake_sender)
    Base.metadata.create_all(app.state.engine)
    return app, fake_sender


def _seed_user(
    db,
    email: str,
    *,
    cgpa: str | None = None,
    active_backlogs: int | None = None,
) -> User:
    user = User(
        email=email,
        cgpa=Decimal(cgpa) if cgpa is not None else None,
        active_backlogs=active_backlogs,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _seed_drive(
    db,
    creator_id: int,
    *,
    company: str = "Acme Corp",
    role_title: str = "SDE",
    hours_from_now: float = 12,
    min_cgpa: str | None = "7.5",
    cancelled: bool = False,
) -> Drive:
    now = datetime.now(timezone.utc)
    drive = Drive(
        company=company,
        role_title=role_title,
        deadline_at=now + timedelta(hours=hours_from_now),
        min_cgpa=Decimal(min_cgpa) if min_cgpa is not None else None,
        cancelled_at=now if cancelled else None,
        created_by=creator_id,
        updated_by=creator_id,
        updated_at=now,
    )
    db.add(drive)
    db.commit()
    db.refresh(drive)
    return drive


def test_secret_header_missing_wrong_or_unconfigured_returns_401(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post("/reminders/send").status_code == 401
        assert (
            client.post("/reminders/send", headers={"X-Reminder-Secret": "wrong"}).status_code
            == 401
        )
        assert (
            client.post(
                "/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET + "x"}
            ).status_code
            == 401
        )

    # Unconfigured REMINDER_SECRET also rejects with 401.
    app_no_secret, _ = _make_app(tmp_path, REMINDER_SECRET="")
    with TestClient(app_no_secret, base_url="https://testserver") as client:
        assert client.post("/reminders/send").status_code == 401
        assert (
            client.post("/reminders/send", headers={"X-Reminder-Secret": ""}).status_code == 401
        )
    assert sender.reminders == []


def test_eligible_and_incomplete_profile_emailed_once_skipping_applied_ineligible_and_disallowed(
    tmp_path: Path,
):
    app, sender = _make_app(tmp_path)
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        admin = _seed_user(db, "admin@dau.ac.in")
        eligible_u = _seed_user(db, "202512001@dau.ac.in", cgpa="8.2")
        incomplete_u = _seed_user(db, "202512002@dau.ac.in", cgpa=None)
        ineligible_u = _seed_user(db, "202512003@dau.ac.in", cgpa="6.5")
        applied_u = _seed_user(db, "202512004@dau.ac.in", cgpa="9.0")
        disallowed_u = _seed_user(db, "outsider@gmail.com", cgpa="9.5")

        due_drive = _seed_drive(db, spc.id, company="DueCo", hours_from_now=12, min_cgpa="7.5")
        _seed_drive(db, spc.id, company="LaterCo", hours_from_now=30, min_cgpa=None)
        _seed_drive(db, spc.id, company="ClosedCo", hours_from_now=-2, min_cgpa=None)
        _seed_drive(db, spc.id, company="CancelledCo", hours_from_now=6, cancelled=True)

        db.add(Application(user_id=applied_u.id, drive_id=due_drive.id))
        db.commit()

        assert admin.id and ineligible_u.id and disallowed_u.id

    with TestClient(app, base_url="https://testserver") as client:
        r1 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r1.status_code == 200
        body = r1.json()
        # Only eligible_u and incomplete_u receive reminders (spc & admin are management-only).
        assert body["sent"] == 2
        assert body["failed"] == 0

        sent_emails = [item["to_email"] for item in sender.reminders]
        assert set(sent_emails) == {
            eligible_u.email,
            incomplete_u.email,
        }
        assert all(item["company"] == "DueCo" for item in sender.reminders)
        assert all(item["deadline_ist"].endswith("IST") for item in sender.reminders)

        # Calling a second time sends 0 more emails.
        r2 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r2.status_code == 200
        assert r2.json()["sent"] == 0
        assert len(sender.reminders) == 2


def test_overlapping_runs_and_insert_before_send(tmp_path: Path):
    observed_pending: list[str] = []

    def check_row_exists(to_email: str) -> None:
        with app.state.session_factory() as check_db:
            row = check_db.execute(
                select(Reminder)
                .join(User, Reminder.user_id == User.id)
                .where(User.email == to_email)
            ).scalar_one_or_none()
            if row is not None:
                observed_pending.append(row.status)

    sender = FakeEmailSender(delay_seconds=0.1, on_send=check_row_exists)
    app, _ = _make_app(tmp_path, sender=sender)
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        _seed_drive(db, spc.id, company="ConcurrentCo", hours_from_now=8, min_cgpa="7.0")

    def call_endpoint(_):
        with TestClient(app, base_url="https://testserver") as client:
            return client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(call_endpoint, range(2)))

    assert all(r.status_code == 200 for r in responses)
    assert sum(r.json()["sent"] for r in responses) == 1
    assert len(sender.reminders) == 1
    assert observed_pending == ["pending"]


def test_bad_address_does_not_stop_others_and_retries_up_to_3_attempts(tmp_path: Path):
    sender = FakeEmailSender(fail_emails={"202512001@dau.ac.in"})
    app, _ = _make_app(tmp_path, sender=sender, REMINDER_MAX_ATTEMPTS="3")
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        bad_user = _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        good_user = _seed_user(db, "202512002@dau.ac.in", cgpa="8.5")
        _seed_drive(db, spc.id, company="RetryCo", hours_from_now=10, min_cgpa="7.0")

    with TestClient(app, base_url="https://testserver") as client:
        # Attempt 1: bad_user fails (attempts=1), good_user succeeds (spc is skipped).
        r1 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r1.status_code == 200
        assert r1.json()["sent"] == 1
        assert r1.json()["failed"] == 1
        assert {m["to_email"] for m in sender.reminders} == {good_user.email}

        # Attempt 2 & 3: bad_user retried and fails (attempts -> 2 -> 3).
        r2 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r2.json()["failed"] == 1
        r3 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r3.json()["failed"] == 1

        # Attempt 4: max attempts (3) reached -> stopped, no longer retried.
        r4 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r4.json()["failed"] == 0
        assert r4.json()["sent"] == 0

    with app.state.session_factory() as db:
        row = db.execute(select(Reminder).where(Reminder.user_id == bad_user.id)).scalar_one()
        assert row.status == "failed"
        assert row.attempts == 3


def test_recover_stuck_pending_and_skip_fresh_pending(tmp_path: Path):
    app, sender = _make_app(tmp_path, REMINDER_PENDING_STALE_MINUTES="15")
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        stale_u = _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        fresh_u = _seed_user(db, "202512002@dau.ac.in", cgpa="8.5")
        drive = _seed_drive(db, spc.id, company="RecoverCo", hours_from_now=10, min_cgpa="7.0")

        now = datetime.now(timezone.utc)
        db.add(
            Reminder(
                user_id=stale_u.id,
                drive_id=drive.id,
                deadline_at=drive.deadline_at,
                status="pending",
                attempts=0,
                claimed_at=now - timedelta(minutes=20),
            )
        )
        db.add(
            Reminder(
                user_id=fresh_u.id,
                drive_id=drive.id,
                deadline_at=drive.deadline_at,
                status="pending",
                attempts=0,
                claimed_at=now - timedelta(minutes=2),
            )
        )
        db.commit()

    with TestClient(app, base_url="https://testserver") as client:
        res = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert res.status_code == 200
        # stale_u (recovered) = 1; fresh_u and spc skipped
        assert res.json()["sent"] == 1
        assert {m["to_email"] for m in sender.reminders} == {stale_u.email}


def test_changed_deadline_creates_new_reminder(tmp_path: Path):
    app, sender = _make_app(tmp_path)
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        student = _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        drive = _seed_drive(db, spc.id, company="ShiftCo", hours_from_now=10, min_cgpa="7.0")

    with TestClient(app, base_url="https://testserver") as client:
        r1 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r1.json()["sent"] == 1

        # Update drive deadline by +4 hours.
        with app.state.session_factory() as db:
            db.execute(
                update(Drive)
                .where(Drive.id == drive.id)
                .values(deadline_at=drive.deadline_at + timedelta(hours=4))
            )
            db.commit()

        r2 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r2.json()["sent"] == 1

    with app.state.session_factory() as db:
        rows = db.execute(
            select(Reminder).where(Reminder.user_id == student.id, Reminder.drive_id == drive.id)
        ).scalars().all()
        assert len(rows) == 2
        assert len(sender.reminders) == 2


def test_daily_email_cap_stops_logs_and_leaves_rest_for_retry(tmp_path: Path, monkeypatch):
    from app import routes_reminders

    warnings_logged: list[str] = []
    orig_warning = routes_reminders.logger.warning

    def capture_warning(msg, *args, **kwargs):
        warnings_logged.append(msg % args if args else str(msg))
        return orig_warning(msg, *args, **kwargs)

    monkeypatch.setattr(routes_reminders.logger, "warning", capture_warning)

    app, sender = _make_app(tmp_path, GLOBAL_DAILY_EMAIL_CAP="3", LOGIN_DAILY_RESERVE="0")
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        _seed_user(db, "202512002@dau.ac.in", cgpa="8.5")
        _seed_user(db, "202512003@dau.ac.in", cgpa="8.5")
        # 1 login code email already sent today -> 2 slots left in daily cap of 3.
        db.add(
            LoginCode(
                email="202512001@dau.ac.in",
                code_hash="hash",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                created_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
        _seed_drive(db, spc.id, company="CapCo", hours_from_now=10, min_cgpa="7.0")

    with TestClient(app, base_url="https://testserver") as client:
        res = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})

    assert res.status_code == 200
    body = res.json()
    assert body["sent"] == 2
    assert body["stopped_due_to_daily_cap"] is True
    assert len(sender.reminders) == 2
    assert any("Daily email cap" in msg for msg in warnings_logged)

    # Backdate earlier emails to yesterday -> remaining 1 student gets sent on next run (spc is skipped).
    with app.state.session_factory() as db:
        yesterday = datetime.now(timezone.utc) - timedelta(days=1)
        db.execute(update(LoginCode).values(created_at=yesterday))
        db.execute(update(Reminder).values(sent_at=yesterday))
        db.commit()

    with TestClient(app, base_url="https://testserver") as client:
        res2 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
    assert res2.status_code == 200
    assert res2.json()["sent"] == 1
    assert res2.json()["stopped_due_to_daily_cap"] is False
    assert len(sender.reminders) == 3


def test_brevo_send_drive_reminder_single_recipient_and_error_handling():
    settings = load_settings(
        make_test_env(
            BREVO_API_KEY="test-key-never-logged",
            BREVO_SENDER_EMAIL="sender@dau.ac.in",
        ),
        load_dotenv_files=False,
    )
    captured: dict = {}

    def ok_handler(request: httpx.Request):
        captured["body"] = request.read().decode("utf-8")
        return httpx.Response(201, json={"messageId": "m1"})

    sender = BrevoEmailSender(settings, transport=httpx.MockTransport(ok_handler))
    sender.send_drive_reminder(
        "202512001@dau.ac.in",
        company="Acme",
        role_title="SDE",
        deadline_ist="31 Dec 2026, 06:00 PM IST",
        eligibility_status="eligible",
        reasons=[],
    )
    assert '"to":[{"email":"202512001@dau.ac.in"}]' in captured["body"]
    assert "Verify with the official notice" in captured["body"]

    def fail_handler(_request: httpx.Request):
        return httpx.Response(500, json={"message": "error"})

    bad_sender = BrevoEmailSender(settings, transport=httpx.MockTransport(fail_handler))
    with pytest.raises(EmailSendError):
        bad_sender.send_drive_reminder(
            "202512001@dau.ac.in",
            company="Acme",
            role_title="SDE",
            deadline_ist="31 Dec 2026, 06:00 PM IST",
            eligibility_status="incomplete_profile",
            reasons=["CGPA is missing — complete your profile"],
        )


def test_login_reserve_protects_login_quota_when_reminders_hit_cap(tmp_path: Path):
    app, sender = _make_app(
        tmp_path,
        GLOBAL_DAILY_EMAIL_CAP="4",
        LOGIN_DAILY_RESERVE="2",
    )
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        _seed_user(db, "202512002@dau.ac.in", cgpa="8.5")
        _seed_user(db, "202512003@dau.ac.in", cgpa="8.5")
        _seed_drive(db, spc.id, company="ReserveCo", hours_from_now=10, min_cgpa="7.0")

    with TestClient(app, base_url="https://testserver") as client:
        # Reminders stop at 4 - 2 = 2 emails; has_more is False so workflow doesn't spin.
        r_rem = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET})
        assert r_rem.status_code == 200
        assert r_rem.json()["sent"] == 2
        assert r_rem.json()["stopped_due_to_daily_cap"] is True
        assert r_rem.json()["has_more"] is False

        # Students can still use the 2 reserved login slots!
        for email in ("202512001@dau.ac.in", "202512002@dau.ac.in"):
            r_login = client.post(
                "/auth/request-code",
                json={"email": email},
                headers={"Origin": "http://localhost:5173"},
            )
            assert r_login.status_code == 200
        assert len(sender.login_codes) == 2

        # 3rd login hits the shared daily cap of 4.
        client.post(
            "/auth/request-code",
            json={"email": "202512003@dau.ac.in"},
            headers={"Origin": "http://localhost:5173"},
        )
        assert len(sender.login_codes) == 2


def test_batch_limit_prioritizes_nearest_deadline_and_avoids_endless_loop_on_failures(
    tmp_path: Path,
):
    sender = FakeEmailSender(fail_emails={"202512001@dau.ac.in"})
    app, _ = _make_app(
        tmp_path,
        sender=sender,
        REMINDER_BATCH_SIZE="2",
        REMINDER_MAX_ATTEMPTS="3",
    )
    with app.state.session_factory() as db:
        spc = _seed_user(db, "spc@dau.ac.in")
        _seed_user(db, "202512001@dau.ac.in", cgpa="8.5")
        _seed_user(db, "202512002@dau.ac.in", cgpa="8.5")
        # Near-deadline drive (10 minutes left) and later drive (12 hours left).
        _seed_drive(db, spc.id, company="LaterCo", hours_from_now=12, min_cgpa="7.0")
        _seed_drive(db, spc.id, company="UrgentCo", hours_from_now=10 / 60, min_cgpa="7.0")

    with TestClient(app, base_url="https://testserver") as client:
        # Batch 1: sends 2 attempts for UrgentCo first (001 fails, 002 succeeds), has_more=True.
        b1 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET}).json()
        assert b1["sent"] == 1
        assert b1["failed"] == 1
        assert b1["has_more"] is True
        assert [m["company"] for m in sender.reminders] == ["UrgentCo"]

        # Batch 2: retries 001 on UrgentCo (fails, attempts=2) + fails 001 on LaterCo? No, 001 is on UrgentCo then LaterCo:
        # 001 UrgentCo (fail, attempts=2) + spc skipped + 001 LaterCo (fail, attempts=1), has_more=True.
        b2 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET}).json()
        assert b2["sent"] == 0
        assert b2["failed"] == 2
        assert b2["has_more"] is True

        # Batch 3: 001 UrgentCo (fail, attempts=3 -> maxed out) + 001 LaterCo (fail, attempts=2), has_more=True.
        b3 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET}).json()
        assert b3["sent"] == 0
        assert b3["failed"] == 2
        assert b3["has_more"] is True

        # Batch 4: 001 LaterCo (fail, attempts=3 -> maxed out) + 002 LaterCo (sent), has_more=False!
        b4 = client.post("/reminders/send", headers={"X-Reminder-Secret": REMINDER_SECRET}).json()
        assert b4["sent"] == 1
        assert b4["failed"] == 1
        assert b4["has_more"] is False
