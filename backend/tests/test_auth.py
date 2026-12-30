from __future__ import annotations

import concurrent.futures
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.auth import AuthenticatedUser, SESSION_COOKIE_NAME, require_roles
from app.config import ConfigError, load_settings
from app.email_sender import BrevoEmailSender, EmailSendError
from app.main import create_app
from app.models import Base, LoginCode, User
from app.routes_auth import GENERIC_REQUEST_CODE_MESSAGE
from app.security import create_session_token, derive_role, verify_session_token
from tests.conftest import make_test_env

ORIGIN = "http://localhost:5173"
ORIGIN_HEADERS = {"Origin": ORIGIN}


class FakeEmailSender:
    def __init__(self, *, fail_with: Exception | None = None, delay_seconds: float = 0.0):
        self.sent: list[tuple[str, str, int]] = []
        self.fail_with = fail_with
        self.delay_seconds = delay_seconds

    def send_login_code(self, to_email: str, code: str, ttl_minutes: int) -> None:
        if self.delay_seconds > 0:
            time.sleep(self.delay_seconds)
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append((to_email, code, ttl_minutes))


def _make_auth_app(tmp_path: Path, *, sender: FakeEmailSender | None = None, **env_overrides: str):
    db_file = tmp_path / "auth_test.db"
    env = make_test_env(
        DATABASE_URL=f"sqlite:///{db_file}",
        CORS_ORIGINS=ORIGIN,
        **env_overrides,
    )
    settings = load_settings(env, load_dotenv_files=False)
    fake_sender = sender if sender is not None else FakeEmailSender()
    app = create_app(settings, email_sender=fake_sender)
    Base.metadata.create_all(app.state.engine)

    # Test-only protected routes to verify reusable role dependencies.
    @app.get("/test/spc-only")
    def spc_only(current: AuthenticatedUser = Depends(require_roles("spc", "admin"))):
        return {"ok": True, "role": current.role}

    @app.get("/test/admin-only")
    def admin_only(current: AuthenticatedUser = Depends(require_roles("admin"))):
        return {"ok": True, "role": current.role}

    return app, fake_sender, settings


def _login(client: TestClient, sender: FakeEmailSender, email: str) -> str:
    req = client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
    assert req.status_code == 200
    _, code, _ = sender.sent[-1]
    verify = client.post(
        "/auth/verify-code",
        json={"email": email, "code": code},
        headers=ORIGIN_HEADERS,
    )
    assert verify.status_code == 200
    return code


def test_dau_regex_rejects_outside_lookalike_and_extra_text(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    bad_emails = [
        "student@gmail.com",
        "202512001@dau.ac.in.evil.com",
        "202512001@mydau.ac.in",
        "202512001@dauXacXin",
        "202512001@dau.ac.in.org",
        "20251201@dau.ac.in",
        "2025120001@dau.ac.in",
        "hello 202512001@dau.ac.in",
        "202512001@dau.ac.in please",
        "<202512001@dau.ac.in>",
        "202512001 @dau.ac.in",
        "202512001@dau.ac.in\n",
        "202512001@dau.ac.in\r\n",
    ]
    with TestClient(app, base_url="https://testserver") as client:
        for bad in bad_emails:
            resp = client.post("/auth/request-code", json={"email": bad}, headers=ORIGIN_HEADERS)
            assert resp.status_code == 200
            assert resp.json() == {"message": GENERIC_REQUEST_CODE_MESSAGE}
    assert sender.sent == []


def test_generic_reply_identical_for_allowed_and_refused_and_normalizes_caps_spaces(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        refused = client.post(
            "/auth/request-code",
            json={"email": "outsider@gmail.com"},
            headers=ORIGIN_HEADERS,
        )
        allowed = client.post(
            "/auth/request-code",
            json={"email": "  202512001@DAU.AC.IN  "},
            headers=ORIGIN_HEADERS,
        )
    assert refused.status_code == 200
    assert allowed.status_code == 200
    assert refused.json() == allowed.json() == {"message": GENERIC_REQUEST_CODE_MESSAGE}
    assert len(sender.sent) == 1
    assert sender.sent[0][0] == "202512001@dau.ac.in"
    assert len(sender.sent[0][1]) == 6 and sender.sent[0][1].isdigit()


def test_open_testing_regex_allows_any_valid_email_but_rejects_extra_text(tmp_path: Path):
    app, sender, _ = _make_auth_app(
        tmp_path,
        STUDENT_EMAIL_REGEX=r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$",
    )
    with TestClient(app, base_url="https://testserver") as client:
        ok = client.post(
            "/auth/request-code",
            json={"email": "  Test.User+1@Gmail.com "},
            headers=ORIGIN_HEADERS,
        )
        bad = client.post(
            "/auth/request-code",
            json={"email": "hi test@gmail.com"},
            headers=ORIGIN_HEADERS,
        )
        assert ok.status_code == 200
        assert bad.status_code == 200
        assert len(sender.sent) == 1
        assert sender.sent[0][0] == "test.user+1@gmail.com"
        _, code, _ = sender.sent[0]
        verify = client.post(
            "/auth/verify-code",
            json={"email": "TEST.USER+1@gmail.com", "code": code},
            headers=ORIGIN_HEADERS,
        )
        assert verify.status_code == 200
        assert verify.json()["email"] == "test.user+1@gmail.com"
        assert verify.json()["role"] == "student"


def test_rejects_unknown_fields_on_request_and_verify(tmp_path: Path):
    app, _, _ = _make_auth_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        r1 = client.post(
            "/auth/request-code",
            json={"email": "202512001@dau.ac.in", "role": "admin"},
            headers=ORIGIN_HEADERS,
        )
        r2 = client.post(
            "/auth/verify-code",
            json={"email": "202512001@dau.ac.in", "code": "123456", "is_admin": True},
            headers=ORIGIN_HEADERS,
        )
        r3 = client.post(
            "/auth/verify-code",
            json={"email": "202512001@dau.ac.in", "code": "12ab56"},
            headers=ORIGIN_HEADERS,
        )
    assert r1.status_code == 422
    assert r2.status_code == 422
    assert r3.status_code == 422


def test_code_is_hashed_single_use_and_expires_after_10_minutes(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
        _, code, ttl = sender.sent[0]
        assert ttl == 10

        with app.state.session_factory() as db:
            row = db.execute(select(LoginCode).where(LoginCode.email == email)).scalar_one()
            assert row.code_hash != code
            assert code not in row.code_hash
            # Simulate expired code
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()

        expired = client.post(
            "/auth/verify-code", json={"email": email, "code": code}, headers=ORIGIN_HEADERS
        )
        assert expired.status_code == 401

        # Make it valid again and verify single-use
        with app.state.session_factory() as db:
            row = db.execute(select(LoginCode).where(LoginCode.email == email)).scalar_one()
            row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
            db.commit()

        first = client.post(
            "/auth/verify-code", json={"email": email, "code": code}, headers=ORIGIN_HEADERS
        )
        assert first.status_code == 200
        second = client.post(
            "/auth/verify-code", json={"email": email, "code": code}, headers=ORIGIN_HEADERS
        )
        assert second.status_code == 401


def test_new_code_cancels_old_code(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path, LOGIN_CODE_COOLDOWN_SECONDS="1")
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
        old_code = sender.sent[0][1]

        # Backdate first code so cooldown passes
        with app.state.session_factory() as db:
            db.execute(
                update(LoginCode)
                .where(LoginCode.email == email)
                .values(created_at=datetime.now(timezone.utc) - timedelta(minutes=2))
            )
            db.commit()

        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
        new_code = sender.sent[1][1]

        # Old code must fail even if new code is valid
        r_old = client.post(
            "/auth/verify-code", json={"email": email, "code": old_code}, headers=ORIGIN_HEADERS
        )
        if old_code != new_code:
            assert r_old.status_code == 401

        r_new = client.post(
            "/auth/verify-code", json={"email": email, "code": new_code}, headers=ORIGIN_HEADERS
        )
        assert r_new.status_code == 200


def test_five_wrong_tries_locks_code(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
        real_code = sender.sent[0][1]
        wrong_code = "000000" if real_code != "000000" else "999999"

        for _ in range(5):
            resp = client.post(
                "/auth/verify-code",
                json={"email": email, "code": wrong_code},
                headers=ORIGIN_HEADERS,
            )
            assert resp.status_code == 401

        # 6th attempt with the real code must still fail because code is locked
        locked = client.post(
            "/auth/verify-code",
            json={"email": email, "code": real_code},
            headers=ORIGIN_HEADERS,
        )
        assert locked.status_code == 401


def test_cooldown_daily_per_email_limit_and_global_daily_cap(tmp_path: Path):
    app, sender, _ = _make_auth_app(
        tmp_path,
        LOGIN_CODE_COOLDOWN_SECONDS="60",
        LOGIN_CODE_DAILY_LIMIT_PER_EMAIL="2",
        GLOBAL_DAILY_EMAIL_CAP="3",
    )
    with TestClient(app, base_url="https://testserver") as client:
        # 1st send succeeds
        r1 = client.post(
            "/auth/request-code", json={"email": "202512001@dau.ac.in"}, headers=ORIGIN_HEADERS
        )
        assert r1.status_code == 200
        assert len(sender.sent) == 1

        # Immediate 2nd send blocked by 1-minute cooldown, same generic reply
        r2 = client.post(
            "/auth/request-code", json={"email": "202512001@dau.ac.in"}, headers=ORIGIN_HEADERS
        )
        assert r2.status_code == 200
        assert r2.json() == r1.json()
        assert len(sender.sent) == 1

        # Backdate so cooldown passes; 2nd daily send succeeds
        with app.state.session_factory() as db:
            db.execute(
                update(LoginCode).values(
                    created_at=datetime.now(timezone.utc) - timedelta(minutes=2)
                )
            )
            db.commit()
        client.post(
            "/auth/request-code", json={"email": "202512001@dau.ac.in"}, headers=ORIGIN_HEADERS
        )
        assert len(sender.sent) == 2

        # Backdate again; 3rd send for same email blocked by per-email daily limit (2)
        with app.state.session_factory() as db:
            db.execute(
                update(LoginCode).values(
                    created_at=datetime.now(timezone.utc) - timedelta(minutes=4)
                )
            )
            db.commit()
        client.post(
            "/auth/request-code", json={"email": "202512001@dau.ac.in"}, headers=ORIGIN_HEADERS
        )
        assert len(sender.sent) == 2

        # Different email hits global cap of 3 on its 2nd attempt
        client.post(
            "/auth/request-code", json={"email": "202512002@dau.ac.in"}, headers=ORIGIN_HEADERS
        )
        assert len(sender.sent) == 3

        client.post(
            "/auth/request-code", json={"email": "202512003@dau.ac.in"}, headers=ORIGIN_HEADERS
        )
        assert len(sender.sent) == 3


def test_simultaneous_request_code_sends_only_one_email(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path, LOGIN_CODE_COOLDOWN_SECONDS="60")
    email = "202512001@dau.ac.in"

    def call_request():
        with TestClient(app, base_url="https://testserver") as client:
            return client.post(
                "/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call_request(), range(2)))

    assert all(r.status_code == 200 for r in results)
    assert len(sender.sent) == 1


def test_simultaneous_verify_code_allows_only_one_success(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
    code = sender.sent[0][1]

    def call_verify():
        with TestClient(app, base_url="https://testserver") as client:
            return client.post(
                "/auth/verify-code",
                json={"email": email, "code": code},
                headers=ORIGIN_HEADERS,
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call_verify(), range(2)))

    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 401]


def test_simultaneous_wrong_guesses_cannot_bypass_lock(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
    real_code = sender.sent[0][1]
    wrong_code = "000000" if real_code != "000000" else "999999"

    def try_wrong():
        with TestClient(app, base_url="https://testserver") as client:
            return client.post(
                "/auth/verify-code",
                json={"email": email, "code": wrong_code},
                headers=ORIGIN_HEADERS,
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: try_wrong(), range(5)))

    assert all(r.status_code == 401 for r in results)
    with app.state.session_factory() as db:
        row = db.execute(select(LoginCode).where(LoginCode.email == email)).scalar_one()
        assert row.attempts == 5

    with TestClient(app, base_url="https://testserver") as client:
        final = client.post(
            "/auth/verify-code",
            json={"email": email, "code": real_code},
            headers=ORIGIN_HEADERS,
        )
    assert final.status_code == 401


def test_brevo_failure_returns_503_and_invalidates_unsent_code(tmp_path: Path):
    failing_sender = FakeEmailSender(fail_with=EmailSendError("timeout"))
    app, _, _ = _make_auth_app(tmp_path, sender=failing_sender)
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        resp = client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
    assert resp.status_code == 503
    assert "try again" in resp.json()["detail"].lower()
    with app.state.session_factory() as db:
        row = db.execute(select(LoginCode).where(LoginCode.email == email)).scalar_one()
        assert row.used_at is not None


def test_brevo_http_client_handles_timeout_and_non_2xx():
    settings = load_settings(
        make_test_env(
            BREVO_API_KEY="test-key-never-logged",
            BREVO_SENDER_EMAIL="sender@dau.ac.in",
        ),
        load_dotenv_files=False,
    )

    def timeout_handler(_request: httpx.Request):
        raise httpx.ReadTimeout("timed out")

    sender_timeout = BrevoEmailSender(settings, transport=httpx.MockTransport(timeout_handler))
    with pytest.raises(EmailSendError):
        sender_timeout.send_login_code("202512001@dau.ac.in", "123456", 10)

    def error_handler(_request: httpx.Request):
        return httpx.Response(500, json={"message": "down"})

    sender_error = BrevoEmailSender(settings, transport=httpx.MockTransport(error_handler))
    with pytest.raises(EmailSendError):
        sender_error.send_login_code("202512001@dau.ac.in", "123456", 10)

    captured: dict = {}

    def ok_handler(request: httpx.Request):
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("api-key")
        return httpx.Response(201, json={"messageId": "abc"})

    sender_ok = BrevoEmailSender(settings, transport=httpx.MockTransport(ok_handler))
    sender_ok.send_login_code("202512001@dau.ac.in", "123456", 10)
    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["api_key"] == "test-key-never-logged"


def test_cookie_flags_origin_checks_and_logout(tmp_path: Path):
    app, sender, _ = _make_auth_app(tmp_path)
    email = "202512001@dau.ac.in"
    with TestClient(app, base_url="https://testserver") as client:
        # Missing or wrong Origin rejected with 403 on write endpoints
        no_origin = client.post("/auth/request-code", json={"email": email})
        bad_origin = client.post(
            "/auth/request-code",
            json={"email": email},
            headers={"Origin": "https://evil.example.com"},
        )
        assert no_origin.status_code == 403
        assert bad_origin.status_code == 403

        client.post("/auth/request-code", json={"email": email}, headers=ORIGIN_HEADERS)
        code = sender.sent[0][1]
        verify = client.post(
            "/auth/verify-code",
            json={"email": email, "code": code},
            headers=ORIGIN_HEADERS,
        )
        assert verify.status_code == 200
        set_cookie = verify.headers["set-cookie"].lower()
        assert "httponly" in set_cookie
        assert "secure" in set_cookie
        assert "samesite=lax" in set_cookie

        me = client.get("/auth/me")
        assert me.status_code == 200
        assert me.json()["email"] == email

        # Logout requires valid Origin too
        bad_logout = client.post("/auth/logout", headers={"Origin": "https://evil.example.com"})
        assert bad_logout.status_code == 403

        good_logout = client.post("/auth/logout", headers=ORIGIN_HEADERS)
        assert good_logout.status_code == 200
        assert client.get("/auth/me").status_code == 401


def test_missing_expired_and_tampered_session_return_401(tmp_path: Path):
    app, sender, settings = _make_auth_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/auth/me").status_code == 401

        _login(client, sender, "202512001@dau.ac.in")
        with app.state.session_factory() as db:
            uid = db.execute(select(User.id)).scalar_one()

        expired_token = create_session_token(
            settings.session_secret, uid, ttl_seconds=60, now=int(time.time()) - 120
        )
        assert verify_session_token(settings.session_secret, expired_token) is None

        client.cookies.set(SESSION_COOKIE_NAME, expired_token)
        assert client.get("/auth/me").status_code == 401

        tampered = expired_token[:-1] + ("A" if expired_token[-1] != "A" else "B")
        client.cookies.set(SESSION_COOKIE_NAME, tampered)
        assert client.get("/auth/me").status_code == 401


def test_role_checks_and_immediate_spc_revocation(tmp_path: Path):
    app, sender, _ = _make_auth_app(
        tmp_path,
        SPC_EMAILS="spc@dau.ac.in,202512005@dau.ac.in",
        ADMIN_EMAILS="admin@dau.ac.in",
    )
    with TestClient(app, base_url="https://testserver") as client:
        # Student cannot access SPC or admin endpoints
        _login(client, sender, "202512001@dau.ac.in")
        assert client.get("/auth/me").json()["role"] == "student"
        assert client.get("/test/spc-only").status_code == 403
        assert client.get("/test/admin-only").status_code == 403

        # Student who is also SPC can access SPC endpoint, not admin
        _login(client, sender, "202512005@dau.ac.in")
        assert client.get("/auth/me").json()["role"] == "spc"
        assert client.get("/test/spc-only").status_code == 200
        assert client.get("/test/admin-only").status_code == 403

        # Removing student from SPC_EMAILS revokes SPC access immediately
        updated_settings = load_settings(
            make_test_env(
                DATABASE_URL=app.state.settings.database_url,
                CORS_ORIGINS=ORIGIN,
                SPC_EMAILS="spc@dau.ac.in",
                ADMIN_EMAILS="admin@dau.ac.in",
            ),
            load_dotenv_files=False,
        )
        app.state.settings = updated_settings
        assert client.get("/auth/me").json()["role"] == "student"
        assert client.get("/test/spc-only").status_code == 403

        # Non-student SPC loses access completely (401) once removed from SPC_EMAILS
        _login(client, sender, "spc@dau.ac.in")
        assert client.get("/test/spc-only").status_code == 200
        app.state.settings = load_settings(
            make_test_env(
                DATABASE_URL=app.state.settings.database_url,
                CORS_ORIGINS=ORIGIN,
                SPC_EMAILS="",
                ADMIN_EMAILS="admin@dau.ac.in",
            ),
            load_dotenv_files=False,
        )
        assert client.get("/auth/me").status_code == 401
        assert client.get("/test/spc-only").status_code == 401

        # Admin has admin role
        _login(client, sender, "admin@dau.ac.in")
        assert client.get("/test/spc-only").status_code == 200
        assert client.get("/test/admin-only").status_code == 200


def test_derive_role_priority():
    settings = load_settings(
        make_test_env(SPC_EMAILS="both@dau.ac.in", ADMIN_EMAILS="both@dau.ac.in"),
        load_dotenv_files=False,
    )
    assert derive_role("both@dau.ac.in", settings) == "admin"


def test_invalid_cookie_secure_env_fails():
    with pytest.raises(ConfigError):
        load_settings(make_test_env(COOKIE_SECURE="maybe"), load_dotenv_files=False)
