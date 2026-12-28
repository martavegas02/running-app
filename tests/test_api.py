import os
import subprocess
import sys
from urllib.parse import parse_qs, urlparse

import pytest

from conftest import ROOT

API = "/api/v1"
PUBLIC = {
    ("GET", f"{API}/health"),
    ("POST", f"{API}/auth/simple-login"), ("POST", f"{API}/auth/owner-login"),
    ("GET", f"{API}/auth/strava/callback"), ("GET", f"{API}/auth/strava/errors"),
    ("GET", f"{API}/activities/user/{{user_id}}"), ("GET", f"{API}/activities/user/{{user_id}}/stats"),
    ("GET", f"{API}/planning/current-plan/{{user_id}}"), ("GET", f"{API}/planning/predictions/{{user_id}}"),
    ("GET", f"{API}/gear/{{gear_id}}"), ("GET", f"{API}/gear/{{gear_id}}/usage"),
    ("GET", f"{API}/gear/user/{{user_id}}"), ("GET", f"{API}/gear/user/{{user_id}}/primary"),
}


def test_everything_else_needs_the_owner(client):
    checked = 0
    for path, methods in client.app.openapi()["paths"].items():
        assert "/api/v1/api/v1" not in path
        for method in methods:
            if (method.upper(), path) in PUBLIC:
                continue
            url = path.replace("{", "").replace("}", "")
            for name in ("user_id", "activity_id", "gear_id", "session_id", "strava_id"):
                url = url.replace(name, "1")
            assert client.request(method, url).status_code == 401, (method, path)
            checked += 1
    assert checked > 20


def test_visitor_sees_activities_but_not_private_data(client):
    activities = client.get(f"{API}/activities/user/1").json()
    assert len(activities) == 9
    assert "Secreta" not in [a["name"] for a in activities]
    assert "average_heart_rate" not in activities[0]
    profile = client.post(f"{API}/auth/simple-login?username=demo").json()
    assert set(profile) == {"user"}
    assert "email" not in profile["user"]


def test_predictions_ignore_rides_and_private_runs(client):
    predictions = client.get(f"{API}/planning/predictions/1").json()
    assert predictions["based_on_activity"]["pace"] == "5:33"
    assert predictions["5k"]["time"]


def test_wrong_or_missing_owner_password(client, monkeypatch):
    assert client.post(f"{API}/auth/owner-login", json={"password": "no"}).status_code == 401
    monkeypatch.setenv("OWNER_PASSWORD", "")
    assert client.post(f"{API}/auth/owner-login", json={"password": ""}).status_code == 503


def test_sync_reports_failure(client, owner):
    response = client.post(f"{API}/sync/activities?user_id=1", headers=owner)
    assert response.status_code == 409
    assert "Strava" in response.json()["detail"]


def test_sync_saves_new_activities_once(client, owner, monkeypatch):
    from app.services.sync_service import SyncService

    async def fake(db, user_id, per_page=30, page=1, after=None):
        return {"activities": [{
            "id": 99, "name": "Nueva", "type": "Run", "distance": 5000, "moving_time": 1500,
            "average_speed": 3.3, "start_date": "2026-04-01T08:00:00Z", "start_date_local": "2026-04-01T10:00:00Z",
        }]}

    monkeypatch.setattr(SyncService, "get_strava_activities", staticmethod(fake))
    first = client.post(f"{API}/sync/activities?user_id=1", headers=owner).json()
    second = client.post(f"{API}/sync/activities?user_id=1", headers=owner).json()
    assert (first["status"], first["new"], second["new"], second["existing"]) == ("success", 1, 0, 1)


def test_plan_lifecycle(client, owner):
    assert client.get(f"{API}/planning/current-plan/1").status_code == 404
    assert client.post(f"{API}/planning/generate-plan/1", headers=owner).status_code == 200
    sessions = client.get(f"{API}/planning/current-plan/1").json()["sessions"]
    assert len(sessions) == 3
    client.post(f"{API}/planning/complete-session/{sessions[0]['id']}", headers=owner)
    client.post(f"{API}/planning/skip-day/{sessions[1]['id']}", headers=owner)
    after = client.get(f"{API}/planning/current-plan/1").json()["sessions"]
    assert [s["status"] for s in after] == ["completed", "skipped", "pending"]
    assert after[2]["planned_distance"] > sessions[2]["planned_distance"]


def test_gear_primary_and_counts(client, owner):
    shoe = {"user_id": 1, "name": "Asics", "gear_type": "shoes", "limit_km": 700}
    ids = [client.post(f"{API}/gear/", json=shoe, headers=owner).json()["id"] for _ in range(2)]
    for gear_id in ids:
        assert client.put(f"{API}/gear/{gear_id}", json={"is_primary": True}, headers=owner).status_code == 200
    assert client.get(f"{API}/gear/user/1/primary").json()["id"] == ids[1]
    assert client.get(f"{API}/gear/stats/count", headers=owner).json() == {"total_gear": 2}
    assert client.get(f"{API}/activities/stats/count", headers=owner).json() == {"total_activities": 10}


@pytest.mark.parametrize("fails", [False, True])
def test_strava_connection_returns_to_the_app(client, owner, monkeypatch, fails):
    from app.services.auth_service import AuthService

    async def exchange(code):
        if fails:
            raise ValueError("rechazado")
        return {"access_token": "a", "refresh_token": "r"}

    async def athlete(token):
        return {"id": 1, "username": "demo"}

    monkeypatch.setattr(AuthService, "exchange_code_for_token", staticmethod(exchange))
    monkeypatch.setattr(AuthService, "get_athlete_data", staticmethod(athlete))
    url = client.get(f"{API}/auth/strava/login", headers=owner).json()["oauth_url"]
    query = parse_qs(urlparse(url).query)
    assert query["redirect_uri"] == ["http://testserver/api/v1/auth/strava/callback"]
    state = query["state"][0]
    response = client.get(f"{API}/auth/strava/callback", params={"code": "x", "state": state}, follow_redirects=False)
    assert response.headers["location"] == f"/?strava={'guardar' if fails else 'ok'}"
    assert client.get(f"{API}/auth/strava/callback?code=x&state=falso").status_code == 400
    # El estado de Strava no sirve como permiso de dueña
    assert client.get(f"{API}/users/", headers={"Authorization": f"Bearer {state}"}).status_code == 401


def test_existing_database_gets_new_gear_columns(client):
    from sqlalchemy import inspect, text

    from app.core.database import engine, init_db

    with engine.begin() as connection:
        connection.execute(text("DROP TABLE gear"))
        connection.execute(text("CREATE TABLE gear (id INTEGER PRIMARY KEY, name TEXT)"))
    init_db()
    init_db()
    assert {"limit_km", "image_url"} <= {c["name"] for c in inspect(engine).get_columns("gear")}


def test_vercel_entrypoint_serves_web_and_api():
    """Arranca index.py como Vercel, sin base de datos: la web abre y la API avisa."""
    code = """
from fastapi.testclient import TestClient
from index import app
with TestClient(app) as client:
    assert "Running Analytics" in client.get("/").text
    assert "javascript" in client.get("/app.js").headers["content-type"]
    health = client.get("/api/v1/health")
    assert health.json() == {
        "status": "healthy", "database": "no disponible",
        "reason": "el servidor rechaza la conexión", "variable": "DATABASE_URL",
    }
    assert "nadie" not in health.text
    response = client.get("/api/v1/activities/user/1")
    assert response.status_code == 503 and "base de datos" in response.json()["detail"]
"""
    env = {**os.environ, "DATABASE_URL": "postgres://nadie:nada@127.0.0.1:1/nada"}
    result = subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_sessions_are_shared_between_server_copies():
    """Vercel ejecuta varias copias: un token de una debe servir en las demás."""
    code = "from app.services.auth_service import SECRET_KEY; print(SECRET_KEY)"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend"), "SECRET_KEY": ""}
    keys = {subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout for _ in range(2)}
    assert len(keys) == 1 and keys != {"\n"}


@pytest.mark.parametrize("name", ["DATABASE_URL", "STORAGE_DATABASE_URL", "STORAGE_POSTGRES_URL", "STORAGE_URL"])
def test_finds_database_with_vercel_prefix(name):
    from app.core.database import find_database_url

    env = {"API_URL": "https://ejemplo.com", "STORAGE_URL_UNPOOLED": "postgres://directa", name: "postgres://buena"}
    assert find_database_url(env) == (name, "postgres://buena")
    assert find_database_url({"API_URL": "https://ejemplo.com"}) == ("", "")


def test_vercel_storage_wins_over_an_old_address():
    from app.core.database import find_database_url

    env = {"DATABASE_URL": "postgresql://antigua", "STORAGE_DATABASE_URL": "postgresql://neon"}
    assert find_database_url({**env, "VERCEL": "1"})[0] == "STORAGE_DATABASE_URL"
    assert find_database_url(env)[0] == "DATABASE_URL"
    neon = {"DATABASE_URL": "postgresql://neon", "POSTGRES_PRISMA_URL": "postgresql://prisma", "VERCEL": "1"}
    assert find_database_url(neon)[0] == "DATABASE_URL"


def test_health_reports_database(client):
    assert client.get(f"{API}/health").json()["database"] == "ok"


def test_vercel_ignores_old_addresses(client, owner, monkeypatch):
    monkeypatch.setenv("STRAVA_REDIRECT_URI", "http://localhost:8000/auth/strava/callback")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:8501")

    def addresses():
        headers = {**owner, "host": "mi-web.vercel.app", "x-forwarded-proto": "https"}
        url = client.get(f"{API}/auth/strava/login", headers=headers).json()["oauth_url"]
        query = parse_qs(urlparse(url).query)
        back = client.get(f"{API}/auth/strava/callback", params={"state": query["state"][0]}, follow_redirects=False)
        return query["redirect_uri"][0], back.headers["location"]

    assert addresses() == ("http://localhost:8000/auth/strava/callback", "http://localhost:8501/?strava=cancelado")
    monkeypatch.setenv("VERCEL", "1")
    assert addresses() == ("https://mi-web.vercel.app/api/v1/auth/strava/callback", "/?strava=cancelado")


@pytest.mark.parametrize("status, body, code", [
    (403, '{"message":"Forbidden","errors":[{"resource":"Application","field":"Status","code":"Inactive"}]}', "inactiva"),
    (400, '{"message":"Bad Request","errors":[{"resource":"AuthorizationCode","field":"code","code":"invalid"}]}', "codigo"),
    (400, '{"message":"Bad Request","errors":[{"resource":"Application","field":"client_id","code":"invalid"}]}', "secreto"),
    (401, '{"message":"Authorization Error","errors":[]}', "secreto"),
    (403, "Limit of connected athletes exceeded", "limite"),
    (500, "", "strava"),
])
def test_strava_failure_is_explained(client, owner, monkeypatch, status, body, code):
    import httpx

    from app.services import auth_service

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(status, text=body))
    monkeypatch.setattr(auth_service.httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport))
    url = client.get(f"{API}/auth/strava/login", headers=owner).json()["oauth_url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    params = {"code": "x", "state": state, "scope": "read,activity:read_all"}
    response = client.get(f"{API}/auth/strava/callback", params=params, follow_redirects=False)
    assert response.headers["location"] == f"/?strava={code}"
    assert client.get(f"{API}/auth/strava/errors").json()[code]
    params["scope"] = "read"
    response = client.get(f"{API}/auth/strava/callback", params=params, follow_redirects=False)
    assert response.headers["location"] == "/?strava=permisos"
