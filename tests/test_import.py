"""Carga de carreras desde los archivos que se descargan de Strava."""
import csv
import gzip
import io
import struct
from datetime import datetime

import pytest

API = "/api/v1"
START = datetime(2026, 4, 3, 7, 15)
ENGLISH = {
    0: "Activity ID", 1: "Activity Date", 2: "Activity Name", 3: "Activity Type", 4: "Activity Description",
    5: "Elapsed Time", 6: "Distance", 7: "Max Heart Rate", 15: "Elapsed Time", 16: "Moving Time",
    17: "Distance", 18: "Max Speed", 19: "Average Speed", 20: "Elevation Gain", 30: "Max Heart Rate",
    31: "Average Heart Rate",
}
SPANISH = {
    0: "ID de actividad", 1: "Fecha de la actividad", 2: "Nombre de la actividad", 3: "Tipo de actividad",
    4: "Descripción de la actividad", 5: "Tiempo transcurrido", 6: "Distancia", 7: "Ritmo cardiaco máximo",
    15: "Tiempo transcurrido", 16: "Tiempo en movimiento", 17: "Distancia", 18: "Velocidad máxima",
    19: "Velocidad promedio", 20: "Desnivel positivo", 30: "Ritmo cardiaco máximo", 31: "Ritmo cardiaco promedio",
}
FRENCH = {0: "ID de l'activité", 1: "Date de l'activité", 6: "Distance", 17: "Distance"}


def strava_csv(titles, *rows):
    """Un activities.csv con las 101 columnas del de verdad."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([titles.get(i, f"Columna {i}") for i in range(101)])
    for strava_id, when, name, kind, km, meters in rows:
        row = [""] * 101
        row[:7] = [strava_id, when, name, kind, "Con dolor, ay", "1600", km]
        row[15:21] = ["1600.0", "1500.0", meters, "4.5", "3.3", "42.0"]
        row[30:32] = ["171.0", "150.0"]
        writer.writerow(row)
    return out.getvalue().encode()


def fit_file(start=START, distance=5000):
    """Un FIT mínimo: cabecera, definición y mensaje "session"."""
    fields = [(253, 4, 0x86), (2, 4, 0x86), (5, 1, 0x00), (8, 4, 0x86), (9, 4, 0x86), (16, 1, 0x02), (22, 2, 0x84)]
    seconds = int((start - datetime(1989, 12, 31)).total_seconds())
    data = struct.pack("<BBBHB", 0x40, 0, 0, 18, len(fields)) + b"".join(bytes(f) for f in fields)
    data += struct.pack("<BIIBIIBH", 0, seconds + 1500, seconds, 1, 1500 * 1000, distance * 100, 150, 42)

    def crc(content):
        value = 0
        for byte in content:
            value ^= byte
            for _ in range(8):
                value = (value >> 1) ^ (0xA001 if value & 1 else 0)
        return struct.pack("<H", value)

    header = struct.pack("<BBHI4s", 14, 0x20, 2132, len(data), b".FIT")
    content = header + crc(header) + data
    return content + crc(content)


def gpx_file():
    points = "".join(
        f'<trkpt lat="{40 + i * 0.0009:.4f}" lon="-3.7"><ele>{600 + i}</ele><time>2026-04-03T07:{15 + i // 2}:{i % 2 * 30:02}Z</time>'
        "<extensions><gpxtpx:TrackPointExtension><gpxtpx:hr>150</gpxtpx:hr></gpxtpx:TrackPointExtension></extensions></trkpt>"
        for i in range(21))
    return ('<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" xmlns:gpxtpx="http://www.garmin.com/x">'
            f"<trk><name>Tarde</name><type>running</type><trkseg>{points}</trkseg></trk></gpx>").encode()


def tcx_file():
    return (b'   <?xml version="1.0"?><TrainingCenterDatabase xmlns="http://www.garmin.com/tcx/v2"><Activities>'
            b'<Activity Sport="Running"><Id>2026-04-03T07:15:00.000Z</Id><Lap StartTime="2026-04-03T07:15:00Z">'
            b"<TotalTimeSeconds>1500</TotalTimeSeconds><DistanceMeters>5000</DistanceMeters></Lap></Activity>"
            b"</Activities></TrainingCenterDatabase>")


@pytest.fixture
def load(client, owner):
    def send(filename, content):
        return client.post(
            f"{API}/sync/import", content=gzip.compress(content), headers=owner,
            params={"username": "martavegas02", "filename": filename, "timezone": "Europe/Madrid"},
        )
    return send


@pytest.fixture
def empty(client):
    """La web recién publicada, sin atleta ni carreras."""
    from app.core.database import SessionLocal
    from app.models.database import Activity, User

    with SessionLocal() as db:
        db.query(Activity).delete()
        db.query(User).delete()
        db.commit()


@pytest.mark.parametrize("titles, when, run", [
    (ENGLISH, "Apr 3, 2026, 7:15:00 AM", "Run"),
    (SPANISH, "3 abr 2026, 7:15:00", "Carrera"),
    (FRENCH, "2026-04-03 07:15:00", "Run"),
])
def test_archive_creates_athlete_and_public_runs(client, empty, load, titles, when, run):
    content = strava_csv(titles, (111, when, "Mañana", run, "5,00", "5000.0"),
                         (112, when, "Bici", "Bicicleta", "20,00", "20000.0"))
    assert load("activities.csv", content).json() == {"runs": 1, "others": 1, "existing": 0, "failed": 0}
    assert load("activities.csv", content).json()["existing"] == 2

    athlete = client.post(f"{API}/auth/simple-login?username=martavegas02").json()["user"]
    activities = client.get(f"{API}/activities/user/{athlete['id']}").json()
    saved = next(a for a in activities if a["name"] == "Mañana")
    assert len(activities) == 2
    assert (saved["activity_type"], saved["distance"], saved["duration"]) == ("run", 5000, 1500)
    assert saved["start_date_local"] == "2026-04-03T09:15:00"
    assert saved["elevation_gain"] == 42
    # Ni salud ni descripción para los visitantes
    assert not {"average_heart_rate", "max_heart_rate", "description"} & set(saved)
    assert client.get(f"{API}/planning/predictions/{athlete['id']}").json()["5k"]["pace"] == "5:00"


@pytest.mark.parametrize("filename, content, name", [
    ("Carrera_de_mañana.fit", fit_file(), "Carrera de mañana"),
    ("Carrera.fit.gz", gzip.compress(fit_file()), "Carrera"),
    ("Tarde.gpx", gpx_file(), "Tarde"),
    ("Carrera.tcx", tcx_file(), "Carrera"),
])
def test_single_run_is_not_repeated_by_the_archive(client, owner, empty, load, filename, content, name):
    assert load(filename, content).json()["runs"] == 1
    saved = client.get(f"{API}/activities/", headers=owner).json()[0]
    assert saved["name"] == name
    assert saved["start_date"] == "2026-04-03T07:15:00"
    assert 1900 < saved["distance"] <= 5000
    assert saved["duration"] in (600, 1500)

    archive = strava_csv(SPANISH, (111, "3 abr 2026, 7:15:20", "Mi carrera", "Carrera", "5,00", "5000.0"))
    assert load("activities.csv", archive).json() == {"runs": 0, "others": 0, "existing": 1, "failed": 0}
    activities = client.get(f"{API}/activities/", headers=owner).json()
    assert [(a["strava_id"], a["name"]) for a in activities] == [(111, "Mi carrera")]
    assert load(filename, content).json()["existing"] == 1


@pytest.mark.parametrize("filename, content", [
    ("otra.csv", b"a,b\n1,2\n"), ("rota.gpx", b"<gpx><trk>"), ("rota.fit", fit_file()[:40]),
    ("vacia.gpx", b"<gpx></gpx>"), ("foto.jpg", b"\xff\xd8\xff"), ("activities.csv", b""),
])
def test_bad_files_are_explained(load, filename, content):
    response = load(filename, content)
    assert response.status_code == 400
    assert response.json()["detail"]


def test_unreadable_rows_are_reported(empty, load):
    content = strava_csv(SPANISH, (1, "3 abr 2026, 7:15:00", "Bien", "Carrera", "5,00", "5000.0"),
                         (2, "sin fecha", "Mal", "Carrera", "5,00", "5000.0"))
    assert load("activities.csv", content).json() == {"runs": 1, "others": 0, "existing": 0, "failed": 1}


@pytest.mark.parametrize("text, hour", [("Apr 3, 2026, 12:05:01 AM", 0), ("3 sept 2026, 1:05:01 p. m.", 13)])
def test_twelve_hour_dates(client, text, hour):
    from app.services.import_service import csv_date
    assert csv_date(text).hour == hour


def test_owner_can_hide_and_show_a_run(client, owner):
    def visible():
        return client.get(f"{API}/activities/user/1/stats").json()["activity_count"]

    run = client.get(f"{API}/activities/user/1").json()[0]["id"]
    before = visible()
    assert client.put(f"{API}/activities/{run}", json={"private": True}, headers=owner).json()["private"]
    assert visible() == before - 1
    client.put(f"{API}/activities/{run}", json={"private": False}, headers=owner)
    assert visible() == before


def test_connecting_strava_later_keeps_the_athlete(empty, load):
    from app.core.database import SessionLocal
    from app.models.database import User
    from app.services.auth_service import AuthService

    load("Carrera.fit", fit_file())
    with SessionLocal() as db:
        AuthService.create_or_update_user(db, {"id": 77, "username": "martavegas02"}, {"access_token": "x"})
        assert [u.strava_id for u in db.query(User)] == [77]
