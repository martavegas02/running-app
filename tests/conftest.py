import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
OWNER_PASSWORD = "clave-de-prueba"


@pytest.fixture(scope="session", autouse=True)
def test_environment(tmp_path_factory):
    db = tmp_path_factory.mktemp("db") / "test.db"
    os.environ.update({
        "DATABASE_URL": f"sqlite:///{db}",
        "OWNER_PASSWORD": OWNER_PASSWORD,
        "STRAVA_CLIENT_ID": "1",
        "STRAVA_REDIRECT_URI": "http://testserver/api/v1/auth/strava/callback",
        "FRONTEND_URL": "http://front",
        "API_BASE_URL": "http://testserver/api/v1",
        "AUTO_LOGIN_USERNAME": "demo",
    })


@pytest.fixture
def client(test_environment):
    """Servidor con una atleta, ocho carreras, una bici y una carrera privada."""
    from fastapi.testclient import TestClient

    from app.core.database import SessionLocal, engine
    from app.main import app
    from app.models.database import Activity, Base, User

    Base.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        with SessionLocal() as db:
            db.add(User(id=1, strava_id=1, username="demo", first_name="Demo", email="demo@example.com"))
            db.commit()

            def add(strava_id, name, **fields):
                start = datetime(2026, 3, 1, 9) + timedelta(days=strava_id)
                values = {
                    "activity_type": "run", "distance": 5000 + strava_id * 500,
                    "duration": 1600 + strava_id * 170, "average_speed": 3.0,
                    "average_heart_rate": 150, "raw_data": {}, **fields,
                }
                db.add(Activity(user_id=1, strava_id=strava_id, name=name,
                                start_date=start, start_date_local=start, **values))

            for i in range(1, 9):
                add(i, f"Carrera {i} <b>", average_speed=None if i == 8 else 3.0)
            add(20, "Bici", activity_type="ride", distance=30000, duration=3600, average_speed=8.3)
            add(21, "Secreta", average_speed=5.0, raw_data={"private": True})
            db.commit()
        yield test_client


@pytest.fixture
def owner(client):
    response = client.post("/api/v1/auth/owner-login", json={"password": OWNER_PASSWORD})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
