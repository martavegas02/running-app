import base64
import os
from datetime import datetime, timedelta
from html import escape

import pandas as pd
import requests
import streamlit as st

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(
    page_title="Running Analytics - Marta Vegas",
    page_icon="🏃",
    layout="wide",
    initial_sidebar_state="auto",  # Abierta en ordenador, plegada en móvil
)


def get_setting(name: str, default: str) -> str:
    """Lee un ajuste de las variables de entorno (Docker) o de los Secrets de Streamlit."""
    if os.getenv(name):
        return os.environ[name]
    try:
        return st.secrets.get(name, default)
    except FileNotFoundError:
        return default


API_BASE_URL = get_setting("API_BASE_URL", "http://localhost:8000/api/v1").rstrip("/")
AUTO_LOGIN_USERNAME = get_setting("AUTO_LOGIN_USERNAME", "martavegas02")

SECTIONS = ["🏠 Dashboard", "🔮 Predicciones", "📅 Plan de Entrenamiento", "📋 Actividades", "💪 Equipo"]
DAYS = {
    "Monday": "Lunes", "Tuesday": "Martes", "Wednesday": "Miércoles", "Thursday": "Jueves",
    "Friday": "Viernes", "Saturday": "Sábado", "Sunday": "Domingo",
}
LEVELS = {"beginner": "Principiante", "intermediate": "Intermedio", "advanced": "Avanzado"}
INTENSITY_ICONS = {"easy": "🟢", "long_easy": "🔵"}
SESSION_STATUS = {"completed": "✅ Completada", "skipped": "⏭️ Saltada"}

for key, value in {
    "athlete": None,
    "owner_token": None,
    "current_section": SECTIONS[0],
    "flash": None,
}.items():
    st.session_state.setdefault(key, value)

# --- CSS PERSONALIZADO ---
st.markdown("""
    <style>
        header[data-testid="stHeader"] { background: transparent !important; }
        .block-container { padding-top: 3rem !important; }
        [data-testid="stSidebar"] { background: linear-gradient(180deg, #1a1a2e 0%, #16213e 100%); border-right: 2px solid #FF6B35; }
        .metric-card { background: linear-gradient(135deg, #1a1a2e 0%, #0f1419 100%); border-radius: 14px; padding: 20px; border-top: 4px solid #FF6B35; text-align: center; margin-bottom: 20px; }
        .metric-card h3 { font-size: 1rem; padding: 0; color: #d0d0d8; }
        .metric-card .value { font-size: 1.9rem; font-weight: 800; color: #FF6B35; }
        .metric-card .note { font-size: 0.85rem; color: #4db8a8; }
        .panel { background: linear-gradient(120deg, #1a1a2e 0%, #16213e 100%); border-radius: 16px; padding: 22px; border-left: 6px solid #FF6B35; margin-bottom: 20px; color: #e0e0e8; }
        .panel .title { font-size: 1.3rem; font-weight: 700; color: #f5f5ff; }
        .panel .date { color: #4db8a8; margin-bottom: 10px; }
        .shoe { background: linear-gradient(135deg, #1a1a2e 0%, #0f1419 100%); padding: 20px; border-radius: 12px; border: 1px solid #3d3d5c; margin-bottom: 12px; color: #d0d0d8; }
        .shoe img { width: 100%; height: 140px; object-fit: contain; background: #0f0f1e; border-radius: 8px; margin-bottom: 10px; }
        .shoe .name { font-size: 1.1rem; font-weight: 700; color: #f5f5ff; }
        .shoe .track { background: #2d2d4a; height: 8px; border-radius: 4px; margin-top: 6px; }
        .shoe .fill { height: 8px; border-radius: 4px; }
        .table-scroll { overflow-x: auto; }
        .styled-table { width: 100%; border-collapse: separate; border-spacing: 0; border-radius: 12px; overflow: hidden; border: 1px solid #3d3d5c; }
        .styled-table thead tr { background: #C2410C; text-align: left; }
        .styled-table th { padding: 12px 15px; color: #ffffff; }
        .styled-table td { padding: 12px 15px; color: #e0e0e8; border-bottom: 1px solid #2d2d4a; }
        .styled-table tbody tr { background-color: #1a1a2e; }
        .st-key-mobile_nav { display: none; }
        @media (max-width: 768px) {
            .st-key-mobile_nav { display: flex; }
            .st-key-desktop_nav { display: none; }
            .metric-card { padding: 12px; margin-bottom: 0; }
        }
        .footer { text-align: center; color: #9a9ab0; padding: 20px; }
    </style>
""", unsafe_allow_html=True)


# --- LLAMADAS AL SERVIDOR ---
class ApiError(Exception):
    """El servidor no ha podido atender la petición. El mensaje se puede mostrar."""


def call_api(method: str, endpoint: str, timeout: int = 90, **kwargs):
    """Llama al servidor. Devuelve None si lo que se pide no existe (404)."""
    headers = {}
    if st.session_state.owner_token and method != "GET":
        headers["Authorization"] = f"Bearer {st.session_state.owner_token}"
    return _request(method, endpoint, headers, timeout, **kwargs)


def _request(method: str, endpoint: str, headers: dict, timeout: int, **kwargs):
    try:
        response = requests.request(
            method, f"{API_BASE_URL}{endpoint}", headers=headers, timeout=timeout, **kwargs
        )
    except requests.RequestException as error:
        raise ApiError("No se puede conectar con el servidor. Inténtalo en un minuto.") from error

    if response.status_code == 404:
        return None
    if response.ok:
        return response.json() if response.content else {}
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    raise ApiError(detail if isinstance(detail, str) else f"Error del servidor ({response.status_code})")


@st.cache_data(ttl=300, show_spinner="Cargando datos...")
def fetch(endpoint: str):
    """Lectura pública con caché. Los errores no se guardan, así se reintenta."""
    return _request("GET", endpoint, {}, 90)


def owner_action(method: str, endpoint: str, success: str, **kwargs):
    """Ejecuta un cambio, refresca los datos y deja el aviso para la siguiente recarga."""
    try:
        result = call_api(method, endpoint, **kwargs)
        if result is None:
            raise ApiError("Ese elemento ya no existe. Recarga la página.")
    except ApiError as error:
        st.session_state.flash = ("error", str(error))
    else:
        message = result.get("message") if result.get("status") == "partial" else success
        st.session_state.flash = ("warning" if message != success else "success", message)
    st.cache_data.clear()
    st.rerun()


# --- FORMATO ---
def format_pace(speed_ms) -> str:
    if not speed_ms or pd.isna(speed_ms):
        return "-"
    minutes, seconds = divmod(round(1000 / speed_ms), 60)
    return f"{minutes}:{seconds:02d} /km"


def format_duration(seconds) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def metric_card(container, title: str, value: str, note: str = ""):
    note_html = f'<div class="note">{escape(note)}</div>' if note else ""
    container.markdown(
        f'<div class="metric-card"><h3>{escape(title)}</h3>'
        f'<div class="value">{escape(value)}</div>{note_html}</div>',
        unsafe_allow_html=True,
    )


def activities_table(df: pd.DataFrame):
    rows = "".join(
        f"<tr><td>{a.start_date_local:%d/%m/%Y}</td><td>{escape(a.name)}</td>"
        f"<td>{a.distance / 1000:.2f} km</td><td>{format_duration(a.duration)}</td>"
        f"<td>{format_pace(a.average_speed)}</td></tr>"
        for a in df.itertuples(index=False)
    )
    st.markdown(
        '<div class="table-scroll"><table class="styled-table"><thead><tr><th>Fecha</th><th>Nombre</th>'
        f"<th>Distancia</th><th>Tiempo</th><th>Ritmo</th></tr></thead><tbody>{rows}</tbody></table></div>",
        unsafe_allow_html=True,
    )


@st.cache_data
def default_shoe_image() -> str:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "imagen zapatos.webp")
    try:
        with open(path, "rb") as image:
            return "data:image/webp;base64," + base64.b64encode(image.read()).decode()
    except OSError:
        return ""


def load_activities(user_id: int) -> pd.DataFrame:
    df = pd.DataFrame(fetch(f"/activities/user/{user_id}?limit=1000") or [])
    if not df.empty:
        df["start_date_local"] = pd.to_datetime(df["start_date_local"], format="ISO8601")
    return df


# --- NAVEGACIÓN ---
def show_navigation(place: str, width: str):
    """En móvil el menú va arriba, porque la barra lateral taparía el contenido."""
    for name in SECTIONS:
        active = st.session_state.current_section == name
        if st.button(name, key=f"{place}_{name}", width=width, type="primary" if active else "secondary"):
            st.session_state.current_section = name
            st.rerun()


# --- ACCESO DE LA DUEÑA ---
def show_owner_panel(athlete):
    if not st.session_state.owner_token:
        with st.expander("🔑 Soy la dueña"):
            with st.form("owner_login"):
                password = st.text_input("Contraseña", type="password")
                if st.form_submit_button("Entrar", width="stretch"):
                    try:
                        login = call_api("POST", "/auth/owner-login", json={"password": password})
                        if login is None:
                            raise ApiError("El servidor aún no tiene esta función. Actualízalo.")
                        st.session_state.owner_token = login["access_token"]
                    except ApiError as error:
                        st.error(str(error))
                    else:
                        st.rerun()
        return

    if athlete and st.button("🔄 Sincronizar Strava", width="stretch"):
        with st.spinner("Buscando nuevas carreras..."):
            owner_action("POST", "/sync/activities", "¡Datos actualizados!",
                         params={"user_id": athlete["id"]}, timeout=180)
    if st.button("🔗 Conectar con Strava", width="stretch"):
        try:
            login = _request("GET", "/auth/strava/login",
                             {"Authorization": f"Bearer {st.session_state.owner_token}"}, 90)
            if login:
                st.link_button("Continuar en Strava", login["oauth_url"], width="stretch")
        except ApiError as error:
            st.error(str(error))
    if st.button("🚪 Salir", width="stretch"):
        st.session_state.owner_token = None
        st.rerun()


# --- SECCIONES ---
def show_dashboard(user_id: int):
    st.markdown("## 📈 Estadísticas generales")
    df = load_activities(user_id)
    runs = df[df["activity_type"].str.lower() == "run"] if not df.empty else df
    if runs.empty:
        st.info("Todavía no hay carreras para mostrar.")
        return

    distance, duration = runs["distance"].sum(), runs["duration"].sum()
    cols = st.columns(4)
    metric_card(cols[0], "Total carreras", str(len(runs)))
    metric_card(cols[1], "Distancia", f"{distance / 1000:.1f} km")
    metric_card(cols[2], "Tiempo", f"{duration / 3600:.1f} h")
    metric_card(cols[3], "Ritmo medio", format_pace(distance / duration if duration else 0))

    st.markdown("### 📊 Kilómetros por semana")
    weekly = runs.set_index("start_date_local")["distance"].resample("W-MON", label="left", closed="left").sum() / 1000
    st.bar_chart(weekly.rename("km").rename_axis("Semana"), y_label="km", color="#FF6B35")

    st.markdown("### 🏁 Últimas carreras")
    activities_table(runs.head(10))


def show_predictions(user_id: int):
    st.markdown("## 🔮 Estimación de tiempos")
    predictions = fetch(f"/planning/predictions/{user_id}")
    if not predictions:
        st.info("Hace falta al menos una carrera de más de 1 km para estimar tiempos.")
        return

    distances = [("5K", "5k"), ("10K", "10k"), ("Media maratón", "half_marathon"), ("Maratón", "marathon")]
    for col, (name, key) in zip(st.columns(4), distances):
        metric_card(col, name, predictions[key]["time"], f"{predictions[key]['pace']} /km")

    base = predictions["based_on_activity"]
    st.caption(
        f"Calculado a partir de la carrera más rápida: {base['distance'] / 1000:.2f} km "
        f"a {base['pace']} /km, el {datetime.fromisoformat(base['date']):%d/%m/%Y}."
    )


def show_plan(user_id: int):
    st.markdown("## 📅 Plan de entrenamiento")
    is_owner = bool(st.session_state.owner_token)
    if is_owner and st.button("✨ Generar plan para la próxima semana", type="primary"):
        owner_action("POST", f"/planning/generate-plan/{user_id}", "¡Plan creado!",
                     params={"intensity_level": "auto"})

    plan = fetch(f"/planning/current-plan/{user_id}")
    if not plan:
        st.info("Todavía no hay ningún plan creado.")
        return

    start = datetime.fromisoformat(plan["week_start"])
    st.markdown(
        f'<div class="panel"><div class="title">🚀 Nivel {LEVELS.get(plan["intensity_level"], plan["intensity_level"])}'
        f' · {plan["total_planned_km"] or 0:.1f} km</div>'
        f'<div class="date">Del {start:%d/%m/%Y} al {start + timedelta(days=6):%d/%m/%Y}</div>'
        f'<div>🎯 {escape(plan["goals"] or "Constancia")}</div></div>',
        unsafe_allow_html=True,
    )

    for i, session in enumerate(plan["sessions"]):
        icon = INTENSITY_ICONS.get(session["intensity"], "🔴")
        day = DAYS.get(session["day"], session["day"])
        status = SESSION_STATUS.get(session["status"])
        title = f"{icon} {day} · {session['planned_distance'] or 0:.1f} km" + (f" · {status}" if status else "")
        with st.expander(title, expanded=i == 0):
            st.markdown(f"**{session['description']}**")
            cols = st.columns(3)
            cols[0].metric("Distancia", f"{session['planned_distance'] or 0:.1f} km")
            cols[1].metric("Tiempo", f"{session['planned_duration']} min")
            cols[2].metric("Ritmo", session["planned_pace"])
            st.markdown(
                f"- **Calentamiento:** {session['warm_up']}\n"
                f"- **Principal:** {session['main_workout']}\n"
                f"- **Vuelta a la calma:** {session['cool_down']}"
            )
            if is_owner and session["status"] == "pending":
                done, skip = st.columns(2)
                if done.button("✅ Completada", key=f"done{session['id']}", width="stretch"):
                    owner_action("POST", f"/planning/complete-session/{session['id']}", "¡Sesión completada!")
                if skip.button("⏭️ Saltar", key=f"skip{session['id']}", width="stretch"):
                    owner_action("POST", f"/planning/skip-day/{session['id']}", "Plan reajustado.")


def show_activities(user_id: int):
    st.markdown("## 📋 Historial de actividades")
    df = load_activities(user_id)
    if df.empty:
        st.info("Todavía no hay actividades para mostrar.")
        return

    selected = st.selectbox(
        "🔎 Selecciona una actividad",
        range(len(df)),
        format_func=lambda i: f"{df.iloc[i]['start_date_local']:%d/%m/%Y} | {df.iloc[i]['name']}",
    )
    activity = df.iloc[selected]
    st.markdown(
        f'<div class="panel"><div class="title">{escape(activity["name"])}</div>'
        f'<div class="date">{activity["start_date_local"]:%d/%m/%Y}</div></div>',
        unsafe_allow_html=True,
    )
    is_run = activity["activity_type"].lower() == "run"
    speed = activity["average_speed"]
    speed = 0 if pd.isna(speed) else speed
    elevation = activity["elevation_gain"]
    cols = st.columns(4)
    metric_card(cols[0], "Distancia", f"{activity['distance'] / 1000:.2f} km")
    metric_card(cols[1], "Tiempo", format_duration(activity["duration"]))
    metric_card(cols[2], "Ritmo" if is_run else "Velocidad", format_pace(speed) if is_run else f"{speed * 3.6:.1f} km/h")
    metric_card(cols[3], "Desnivel", "-" if pd.isna(elevation) else f"{elevation:.0f} m")

    st.markdown("### 📚 Todas")
    activities_table(df)


def show_gear(user_id: int):
    st.markdown("## 💪 Zapatillas")
    is_owner = bool(st.session_state.owner_token)
    if is_owner:
        with st.expander("➕ Añadir zapatillas"), st.form("new_shoe", clear_on_submit=True):
            left, right = st.columns(2)
            brand = left.text_input("Marca")
            model = right.text_input("Modelo")
            km = left.number_input("Km que ya tienen", min_value=0.0, value=0.0, step=10.0)
            limit = right.number_input("Límite de km", min_value=100.0, value=800.0, step=50.0)
            color = left.text_input("Color (opcional)")
            image = right.text_input("Dirección de la foto (opcional)")
            if st.form_submit_button("Guardar"):
                if not brand.strip() or not model.strip():
                    st.error("Escribe la marca y el modelo.")
                elif image and not image.startswith("https://"):
                    st.error("La dirección de la foto debe empezar por https://")
                else:
                    owner_action("POST", "/gear/", "¡Zapatillas añadidas!", json={
                        "user_id": user_id, "name": f"{brand.strip()} {model.strip()}", "gear_type": "shoes",
                        "brand": brand.strip(), "model": model.strip(), "description": color.strip() or None,
                        "distance": km * 1000, "limit_km": limit, "image_url": image or None,
                    })

    shoes = [g for g in fetch(f"/gear/user/{user_id}") or [] if g["gear_type"] == "shoes"]
    if not shoes:
        st.info("Todavía no hay zapatillas registradas.")
        return

    for title, retired in (("🟢 En uso", False), ("📦 Retiradas", True)):
        group = [s for s in shoes if s["retired"] == retired]
        if not group:
            continue
        st.markdown(f"### {title}")
        cols = st.columns(3)
        for i, shoe in enumerate(group):
            with cols[i % 3]:
                show_shoe(shoe, is_owner)


def show_shoe(shoe: dict, is_owner: bool):
    km, limit = shoe["distance"] / 1000, shoe["limit_km"] or 800
    used = min(km / limit, 1.0)
    bar_color = "#22c55e" if used < 0.5 else "#f97316" if used < 0.8 else "#ef4444"
    image = shoe["image_url"] or default_shoe_image()
    image_html = f'<img src="{escape(image)}" alt="">' if image else ""
    color = f"<div>{escape(shoe['description'])}</div>" if shoe["description"] else ""
    st.markdown(
        f'<div class="shoe">{image_html}<div class="name">{escape(shoe["name"])}</div>{color}'
        f"<div><strong>{km:.0f}</strong> de {limit:.0f} km</div>"
        f'<div class="track"><div class="fill" style="width:{used * 100:.0f}%; background:{bar_color}"></div></div></div>',
        unsafe_allow_html=True,
    )
    if is_owner and not shoe["retired"]:
        add, retire = st.columns(2)
        if add.button("+10 km", key=f"add{shoe['id']}", width="stretch"):
            owner_action("PUT", f"/gear/{shoe['id']}", "Kilómetros actualizados.",
                         json={"distance": shoe["distance"] + 10000})
        if retire.button("Retirar", key=f"retire{shoe['id']}", width="stretch"):
            owner_action("POST", f"/gear/{shoe['id']}/retire", "Zapatillas retiradas.")


# --- CARGAR EL PERFIL ---
strava_result = st.query_params.get("strava")
if strava_result:
    st.session_state.flash = (
        ("success", "Strava conectado. Entra como dueña y pulsa «Sincronizar Strava».") if strava_result == "ok"
        else ("error", "No se pudo conectar con Strava. Inténtalo de nuevo.")
    )
    st.query_params.clear()

connection_error = None
if not st.session_state.athlete:
    with st.spinner("Despertando el servidor. La primera vez puede tardar un minuto..."):
        try:
            profile = call_api("POST", "/auth/simple-login", params={"username": AUTO_LOGIN_USERNAME})
            st.session_state.athlete = profile["user"] if profile else None
        except ApiError as error:
            connection_error = str(error)
athlete = st.session_state.athlete

# --- BARRA LATERAL ---
with st.sidebar:
    if athlete:
        st.markdown(f"👤 Atleta: **{athlete['first_name'] or athlete['username']}**")
        with st.container(key="desktop_nav"):
            show_navigation("desktop", width="stretch")
        st.divider()
    show_owner_panel(athlete)

# --- CONTENIDO ---
if athlete:
    with st.container(key="mobile_nav", horizontal=True, gap="small"):
        show_navigation("mobile", width="content")

if st.session_state.flash:
    kind, message = st.session_state.flash
    st.session_state.flash = None
    getattr(st, kind)(message)

if connection_error:
    st.error(connection_error)
    if st.button("Reintentar"):
        st.rerun()
elif not athlete:
    st.info("Todavía no hay ningún atleta. Si la app es tuya, entra desde la barra lateral y conecta tu cuenta de Strava.")
else:
    pages = dict(zip(SECTIONS, [show_dashboard, show_predictions, show_plan, show_activities, show_gear]))
    try:
        pages[st.session_state.current_section](athlete["id"])
    except ApiError as error:
        st.error(str(error))
        if st.button("Reintentar"):
            st.rerun()

st.markdown('<div class="footer">Running Analytics Hub</div>', unsafe_allow_html=True)
