"""Abre cada pantalla de Streamlit contra el servidor real (sin red)."""
import pytest
import requests
from streamlit.testing.v1 import AppTest

from conftest import OWNER_PASSWORD, ROOT


@pytest.fixture
def app(client, monkeypatch):
    import streamlit as st

    def request(method, url, timeout=None, **kwargs):
        response = client.request(method, url, **kwargs)
        response.ok = response.is_success
        return response

    monkeypatch.setattr(requests, "request", request)
    st.cache_data.clear()
    return AppTest.from_file(str(ROOT / "frontend" / "app.py"), default_timeout=30).run()


def click(app, label):
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception
    assert not app.error, app.error[0].value
    return app


def text(app):
    return " ".join(m.value for m in app.main.markdown[1:])


def enter_as_owner(app):
    app.text_input[0].input(OWNER_PASSWORD)
    return click(app, "Entrar")


def test_visitor_can_open_every_section(app):
    assert not app.exception
    assert "Total carreras" in text(app) and "Carrera 7 &lt;b&gt;" in text(app)
    assert "Media maratón" in text(click(app, "🔮 Predicciones"))
    assert "Todavía no hay ningún plan" in click(app, "📅 Plan de Entrenamiento").info[0].value
    assert "Desnivel" in text(click(app, "📋 Actividades"))
    assert "Todavía no hay zapatillas" in click(app, "💪 Equipo").info[0].value
    assert not {"🔄 Sincronizar Strava", "Guardar"} & {b.label for b in app.button}


def test_owner_creates_plan_and_shoes(app):
    enter_as_owner(app)
    click(app, "📅 Plan de Entrenamiento")
    click(app, "✨ Generar plan para la próxima semana")
    assert "Nivel Intermedio" in text(app)
    click(app, "✅ Completada")
    assert any("✅ Completada" in e.label for e in app.expander)

    click(app, "💪 Equipo")
    fields = {field.label: field for field in app.text_input}
    fields["Marca"].input("Asics")
    fields["Modelo"].input("Cumulus 26")
    click(app, "Guardar")
    click(app, "+10 km")
    assert "Asics Cumulus 26" in text(app) and "<strong>10</strong> de 800 km" in text(app)
    click(app, "Retirar")
    assert "Retiradas" in text(app)


def test_server_down_shows_message_instead_of_looping(monkeypatch, test_environment):
    def down(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "request", down)
    app = AppTest.from_file(str(ROOT / "frontend" / "app.py"), default_timeout=30).run()
    assert "No se puede conectar" in app.error[0].value
    assert "Reintentar" in [b.label for b in app.button]
