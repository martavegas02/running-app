"""
Carga de carreras desde los archivos que se descargan gratis de Strava:
- activities.csv, dentro del ZIP de "Descargar tu cuenta" (en español o en inglés).
- Archivos de una sola carrera: FIT, GPX y TCX, también comprimidos con gzip.
"""
import csv
import io
import math
import re
import unicodedata
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import PurePath
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import fitdecode
from sqlalchemy.orm import Session

from app.models.database import Activity, User

MAX_BYTES = 60 * 1024 * 1024
SAME_START = timedelta(minutes=2)
MANUAL_ATHLETE_ID = 0  # Atleta creado sin conectar con Strava

# Títulos de cada columna y, para otros idiomas, el lugar que ocupa en el archivo
COLUMNS = {
    "id": (("activity id", "id de actividad", "id de la actividad"), 0),
    "date": (("activity date", "fecha de la actividad", "fecha de actividad"), 1),
    "name": (("activity name", "nombre de la actividad", "nombre de actividad"), 2),
    "type": (("activity type", "tipo de actividad", "tipo de la actividad"), 3),
    "description": (("activity description", "descripcion de la actividad", "descripcion de actividad"), 4),
    "elapsed": (("elapsed time", "tiempo transcurrido"), 15),
    "moving": (("moving time", "tiempo en movimiento"), 16),
    "distance": (("distance", "distancia"), 17),
    "max_speed": (("max speed", "velocidad maxima", "velocidad max."), 18),
    "elevation": (("elevation gain", "desnivel positivo"), 20),
    "max_hr": (("max heart rate", "ritmo cardiaco maximo", "frecuencia cardiaca maxima"), 30),
    "average_hr": (
        ("average heart rate", "ritmo cardiaco promedio", "frecuencia cardiaca media", "frecuencia cardiaca promedio"),
        31,
    ),
}
DISTANCE_KM_COLUMN = 6

MONTHS = {
    "ene": 1, "jan": 1, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "may": 5, "jun": 6, "jul": 7,
    "ago": 8, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12, "dec": 12,
}
TYPES = [
    ("ride", ("ride", "bici", "cycling", "biking", "ciclismo")),
    ("wheelchair", ("wheelchair", "silla de ruedas")),
    ("run", ("run", "carrera", "correr")),
    ("walk", ("walk", "camina", "andar", "paseo")),
    ("hike", ("hik", "senderismo", "excursion")),
    ("swim", ("swim", "natacion")),
]


def plain(text: str) -> str:
    """Minúsculas, sin acentos ni espacios de más."""
    text = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).lower().split())


def activity_type(text: str) -> str:
    text = plain(text)
    for name, words in TYPES:
        if any(word in text for word in words):
            return name
    return text[:50] or "workout"


def number(text: Any) -> Optional[float]:
    """Lee 1234.5, 1234,5, 1.234,5 y 1,234.5."""
    text = re.sub(r"\s", "", str(text if text is not None else ""))
    if "," in text and "." in text:
        thousands = "," if text.rfind(".") > text.rfind(",") else "."
        text = text.replace(thousands, "")
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def csv_date(text: str) -> datetime:
    """Lee 'Apr 3, 2026, 7:15:00 AM' y '3 abr 2026, 7:15:00'. Strava las escribe en UTC."""
    text = plain(text)
    month = next((MONTHS[w[:3]] for w in re.findall(r"[a-z]+", text) if w[:3] in MONTHS), None)
    year = re.search(r"\b\d{4}\b", text)
    clock = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap])?", text)
    if not year or not clock:
        raise ValueError(f"fecha desconocida: {text}")
    before_clock = text[:clock.start()].replace(year.group(), " ", 1)
    numbers = [int(n) for n in re.findall(r"\d+", before_clock)]
    if month is None:
        # Fecha solo con números: 2026-04-03 o 3/4/2026
        day, month = numbers[:2] if year.start() else numbers[1::-1]
    else:
        day = numbers[0]
    hour = int(clock[1])
    if clock[4]:
        hour = hour % 12 + (12 if clock[4] == "p" else 0)
    return datetime(int(year.group()), month, day, hour, int(clock[2]), int(clock[3] or 0))


def read_csv(content: bytes) -> List[Dict[str, Any]]:
    rows = csv.reader(io.StringIO(content.decode("utf-8-sig", errors="replace")))
    header = [plain(title) for title in next(rows, [])]
    known = any(title in header for title in COLUMNS["id"][0] + COLUMNS["date"][0])
    # Si un título no se reconoce (otro idioma), vale su lugar: el orden es siempre el mismo
    complete = len(header) >= 80
    if not known and not complete:
        raise ValueError("Este CSV no es el de Strava. Elige el archivo activities.csv.")

    positions = {}
    for field, (titles, position) in COLUMNS.items():
        # Algunas columnas salen dos veces: la última trae las unidades exactas
        found = [i for i, title in enumerate(header) if title in titles]
        positions[field] = found[-1] if found else (position if complete else None)
    distances = [i for i, title in enumerate(header) if title in COLUMNS["distance"][0]]
    distance_km = distances[0] if distances else (DISTANCE_KM_COLUMN if complete else None)
    if len(distances) == 1:
        positions["distance"] = None

    activities, failed = [], 0
    for row in rows:
        if not any(row):
            continue

        def cell(position):
            return row[position] if position is not None and position < len(row) else ""

        value = {field: cell(position) for field, position in positions.items()}
        try:
            meters = number(value["distance"])
            if meters is None:
                meters = (number(cell(distance_km)) or 0) * 1000
            activities.append({
                "strava_id": int(value["id"]),
                "name": value["name"],
                "activity_type": activity_type(value["type"]),
                "description": value["description"][:2000] or None,
                "start_date": csv_date(value["date"]),
                "distance": meters,
                "duration": number(value["moving"]) or number(value["elapsed"]) or 0,
                "elevation_gain": number(value["elevation"]),
                "max_speed": number(value["max_speed"]),
                "average_heart_rate": number(value["average_hr"]),
                "max_heart_rate": number(value["max_hr"]),
            })
        except (ValueError, IndexError):
            failed += 1
    if failed and not activities:
        raise ValueError("No se ha podido leer ninguna actividad de activities.csv.")
    return activities + [None] * failed


def utc(value: datetime) -> datetime:
    """La base de datos guarda las fechas en UTC y sin zona."""
    if value.tzinfo:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.replace(microsecond=0)


def iso_date(text: str) -> datetime:
    return utc(datetime.fromisoformat(re.sub(r"\.\d+", "", text.strip()).replace("Z", "+00:00")))


def read_fit(content: bytes) -> List[Dict[str, Any]]:
    activities = []
    with fitdecode.FitReader(io.BytesIO(content)) as reader:
        for frame in reader:
            if frame.frame_type != fitdecode.FIT_FRAME_DATA or frame.name != "session":
                continue

            def get(*names):
                values = (frame.get_value(name, fallback=None) for name in names)
                return next((v for v in values if v is not None), None)

            start = get("start_time")
            if not isinstance(start, datetime):
                continue
            activities.append({
                "activity_type": activity_type(str(get("sport") or "")),
                "start_date": utc(start),
                "distance": number(get("total_distance")) or 0,
                "duration": number(get("total_timer_time", "total_elapsed_time")) or 0,
                "elevation_gain": number(get("total_ascent")),
                "max_speed": number(get("enhanced_max_speed", "max_speed")),
                "average_heart_rate": number(get("avg_heart_rate")),
                "max_heart_rate": number(get("max_heart_rate")),
            })
    return activities


def meters_between(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(h))


def climb(heights: List[float]) -> Optional[float]:
    """Desnivel positivo, sin contar las oscilaciones de menos de 3 metros."""
    if not heights:
        return None
    total, base = 0.0, heights[0]
    for height in heights:
        if height - base >= 3:
            total += height - base
            base = height
        elif height < base:
            base = height
    return total


def read_xml(content: bytes) -> List[Dict[str, Any]]:
    root = ElementTree.fromstring(content.strip())
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    return read_gpx(root) if root.tag == "gpx" else read_tcx(root)


def heart_rates(values: List[Optional[float]]) -> Dict[str, Optional[float]]:
    values = [v for v in values if v]
    return {
        "average_heart_rate": round(sum(values) / len(values), 1) if values else None,
        "max_heart_rate": max(values, default=None),
    }


def read_gpx(root) -> List[Dict[str, Any]]:
    activities = []
    for track in root.iter("trk"):
        points = [p for p in track.iter("trkpt") if p.findtext("time")]
        if not points:
            continue
        times = [iso_date(p.findtext("time")) for p in points]
        places = [(float(p.get("lat")), float(p.get("lon"))) for p in points]
        distance = moving = 0.0
        for i in range(1, len(points)):
            step = meters_between(places[i - 1], places[i])
            seconds = (times[i] - times[i - 1]).total_seconds()
            distance += step
            # Los ratos sin avanzar son paradas
            if seconds > 0 and step / seconds > 0.5:
                moving += seconds
        heights = [number(p.findtext("ele")) for p in points]
        kind = track.findtext("type") or ""
        activities.append({
            "name": track.findtext("name") or "",
            # Strava ponía antes un número: 9 es correr y 1 es bici
            "activity_type": activity_type({"9": "run", "1": "ride"}.get(kind, kind or "run")),
            "start_date": times[0],
            "distance": distance,
            "duration": moving or (times[-1] - times[0]).total_seconds(),
            "elevation_gain": climb([v for v in heights if v is not None]),
            **heart_rates([number(e.text) for e in track.iter("hr")]),
        })
    return activities


def read_tcx(root) -> List[Dict[str, Any]]:
    activities = []
    for activity in root.iter("Activity"):
        laps = activity.findall("Lap")
        if not laps:
            continue
        heights = [number(e.text) for e in activity.iter("AltitudeMeters")]
        activities.append({
            "activity_type": activity_type(activity.get("Sport", "")),
            "start_date": iso_date(activity.findtext("Id") or laps[0].get("StartTime")),
            "distance": sum(number(lap.findtext("DistanceMeters")) or 0 for lap in laps),
            "duration": sum(number(lap.findtext("TotalTimeSeconds")) or 0 for lap in laps),
            "elevation_gain": climb([v for v in heights if v is not None]),
            **heart_rates([number(e.findtext("HeartRateBpm/Value")) for e in activity.iter("Trackpoint")]),
        })
    return activities


def gunzip(content: bytes) -> bytes:
    """Descomprime gzip, también si está comprimido dos veces, con un tamaño máximo."""
    while content[:2] == b"\x1f\x8b":
        stream = zlib.decompressobj(wbits=31)
        content = stream.decompress(content, MAX_BYTES)
        if stream.unconsumed_tail:
            raise ValueError("El archivo es demasiado grande.")
    return content


def read_file(filename: str, content: bytes) -> List[Optional[Dict[str, Any]]]:
    """Actividades de un archivo. Las que no se han podido leer salen como None."""
    try:
        content = gunzip(content)
        name = filename.lower().removesuffix(".gz")
        if name.endswith(".csv"):
            return read_csv(content)
        if content[8:12] == b".FIT":
            activities = read_fit(content)
        elif name.endswith((".gpx", ".tcx")):
            activities = read_xml(content)
        else:
            raise ValueError("Tipo de archivo no admitido. Usa el ZIP de Strava, activities.csv, FIT, GPX o TCX.")
    except (zlib.error, ElementTree.ParseError, fitdecode.FitError, csv.Error, TypeError) as error:
        print(f"ERROR leyendo un archivo de carreras: {type(error).__name__}: {error}")
        raise ValueError("El archivo está dañado o incompleto. Descárgalo otra vez.")
    if not activities:
        raise ValueError("El archivo no contiene ninguna actividad con fecha y hora.")

    title = re.sub(r"[_\s]+", " ", PurePath(filename.removesuffix(".gz")).stem).strip()
    for activity in activities:
        activity["name"] = activity.get("name") or title
        # Estos archivos no traen el número de Strava: se usa uno negativo según la hora
        activity["strava_id"] = -int(activity["start_date"].replace(tzinfo=timezone.utc).timestamp())
    return activities


def get_or_create_athlete(db: Session, username: str) -> User:
    user = db.query(User).filter_by(username=username).first() or db.query(User).first()
    if not user:
        user = User(strava_id=MANUAL_ATHLETE_ID, username=username)
        db.add(user)
        db.flush()
    return user


def import_file(db: Session, username: str, filename: str, content: bytes, zone: str) -> Dict[str, int]:
    """Guarda las actividades nuevas de un archivo. Repetir la carga no duplica nada."""
    activities = read_file(filename, content)
    try:
        local_zone = ZoneInfo(zone)
    except (KeyError, ValueError, OSError):
        local_zone = ZoneInfo("Europe/Madrid")

    user = get_or_create_athlete(db, username)
    saved = db.query(Activity).filter_by(user_id=user.id).all()
    by_id = {a.strava_id: a for a in saved}
    result = {"runs": 0, "others": 0, "existing": 0, "failed": activities.count(None)}

    for data in filter(None, activities):
        existing = by_id.get(data["strava_id"])
        if not existing:
            # La misma carrera puede llegar suelta y dentro del archivo completo
            existing = next((
                a for a in saved
                if min(a.strava_id, data["strava_id"]) < 0
                and abs(a.start_date - data["start_date"]) <= SAME_START
            ), None)
            if existing and data["strava_id"] > 0 > existing.strava_id:
                existing.strava_id = data["strava_id"]
                existing.name = data["name"][:500] or existing.name
                existing.activity_type = data["activity_type"]
                by_id[existing.strava_id] = existing
        if existing:
            result["existing"] += 1
            continue

        duration = round(data["duration"])
        activity = Activity(**{
            **data,
            "user_id": user.id,
            "name": data["name"][:500] or "Actividad sin nombre",
            "duration": duration,
            "average_speed": data["distance"] / duration if duration else None,
            "start_date_local": data["start_date"].replace(tzinfo=timezone.utc)
            .astimezone(local_zone).replace(tzinfo=None),
            "timezone": local_zone.key,
            "raw_data": {"source": "file"},
        })
        db.add(activity)
        saved.append(activity)
        by_id[activity.strava_id] = activity
        result["runs" if activity.activity_type == "run" else "others"] += 1

    user.last_sync = datetime.utcnow()
    db.commit()
    return result
