"""Authentication, session revocation, profile & user-isolation tests (Task 8)."""

from __future__ import annotations

import secrets

import httpx
import pytest


def test_signup_login_logout_and_revocation(server_url: str):
    email = f"{secrets.token_hex(6)}@example.org"
    pw = secrets.token_hex(12)
    profile = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}

    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        # Signup succeeds & returns token (no password hash leaked)
        r = c.post("/api/signup", json={"email": email, "password": pw, "profile": profile})
        assert r.status_code == 200
        tok1 = r.json()["token"]
        assert "password" not in r.text.lower()

        # Duplicate signup rejected
        dup = c.post("/api/signup", json={"email": email, "password": pw, "profile": profile})
        assert dup.status_code == 409

        # Wrong password rejected
        bad = c.post("/api/login", json={"email": email, "password": "wrongpassword123"})
        assert bad.status_code == 401

        # Valid login works
        tok2 = c.post("/api/login", json={"email": email, "password": pw}).raise_for_status().json()["token"]
        assert tok2 != tok1

        # Logout revokes tok2 (and SSE rejects revoked token)
        h2 = {"Authorization": f"Bearer {tok2}"}
        assert c.get("/api/profile", headers=h2).status_code == 200
        assert c.post("/api/logout", headers=h2).status_code == 200
        assert c.get("/api/profile", headers=h2).status_code == 401
        assert c.get("/api/events", headers=h2).status_code == 401


def test_invalid_bearer_and_health_no_secrets(server_url: str):
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        assert c.get("/api/profile").status_code == 401
        assert c.get("/api/profile", headers={"Authorization": "Bearer bogus"}).status_code == 401
        assert c.post("/mcp", json={}).status_code == 401
        assert c.get("/api/events").status_code == 401

        h = c.get("/health").raise_for_status().json()
        assert h["status"] == "ok" and h["ok"] is True
        assert h["restaurants"] == 120 and h["dishes"] == 3000
        raw = str(h).lower()
        for forbidden in ("password", "api_key", "secret", "database_url", "token"):
            assert forbidden not in raw


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_supports_all_four_diets(make_client, diet: str):
    c = make_client({"diet": diet, "allergens": ["peanut"], "city": "Hyderabad", "budget": 500})
    p = c.get("/api/profile").raise_for_status().json()
    assert p["diet"] == diet
    assert p["city"] == "Hyderabad"
    assert p["allergens"] == ["peanut"]
    assert p["budget"] == 500


def test_cross_user_cart_confirmation_and_order_isolation(make_client):
    a = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    b = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})

    a.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    assert len(b.post("/api/view_cart/invoke", json={}).json()["items"]) == 0

    pv = a.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    assert b.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400

    order = a.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()["order"]
    assert b.post("/api/track_order/invoke", json={"order_id": order["order_id"]}).status_code == 400
    assert b.post("/api/cancel_order/invoke", json={"order_id": order["order_id"]}).status_code == 400


def test_profile_update_resets_cart_and_preview(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()

    c.put("/api/profile", json={"diet": "jain", "allergens": ["dairy"], "city": "Bengaluru", "budget": 500}).raise_for_status()
    assert len(c.post("/api/view_cart/invoke", json={}).json()["items"]) == 0
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400


def test_email_normalization_unknown_account_and_validation(server_url: str):
    raw_email = f"  MixedCase.{secrets.token_hex(4)}@Example.ORG  "
    norm_email = raw_email.strip().lower()
    pw = "SecurePass99!"
    prof = {"city": "Hyderabad", "diet": "veg", "allergens": [], "budget": 500}
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        # Invalid email & short/blank password rejected
        assert c.post("/api/signup", json={"email": "not-an-email", "password": pw, "profile": prof}).status_code == 422
        assert c.post("/api/signup", json={"email": norm_email, "password": "short", "profile": prof}).status_code == 422
        assert c.post("/api/signup", json={"email": norm_email, "password": "        ", "profile": prof}).status_code == 422

        # Unknown login returns consistent 401
        unk = c.post("/api/login", json={"email": f"nobody.{secrets.token_hex(4)}@example.org", "password": pw})
        assert unk.status_code == 401

        # Email normalized on signup & duplicate case-insensitive rejected
        r1 = c.post("/api/signup", json={"email": raw_email, "password": pw, "profile": prof, "display_name": "Bharath"})
        assert r1.status_code == 200
        assert c.post("/api/signup", json={"email": norm_email, "password": pw, "profile": prof}).status_code == 409
        assert c.post("/api/login", json={"email": raw_email, "password": pw}).status_code == 200


def test_concurrent_duplicate_signup_allows_exactly_one(server_url: str):
    import concurrent.futures

    email = f"race.{secrets.token_hex(5)}@example.org"
    payload = {
        "email": email,
        "password": "RacePassword123!",
        "profile": {"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500},
    }

    def attempt(_):
        with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
            return c.post("/api/signup", json=payload).status_code

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        statuses = list(pool.map(attempt, range(4)))
    assert statuses.count(200) == 1
    assert statuses.count(409) == 3
