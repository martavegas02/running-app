# Guía de Deployment en Streamlit Cloud

## Pasos para subir tu app a Streamlit Cloud

### 1. Conecta tu repositorio
1. Ve a [streamlit.io](https://streamlit.io/)
2. Haz clic en "Deploy" → "New app"
3. Selecciona tu repositorio de GitHub
4. Selecciona la rama `main` (o la que uses)
5. Establece la ruta: `frontend/app.py`

### 2. Configura los Secrets (IMPORTANTE ⚠️)
En tu dashboard de Streamlit Cloud, ve a:
- `App settings` (arriba a la derecha)
- `Secrets` 
- Agrega la siguiente configuración:

```toml
API_BASE_URL = "https://tu-backend-url.com/api/v1"
```

**Ejemplo para diferentes entornos:**
- **Local (Docker):** `http://running_analytics_backend:8000/api/v1`
- **Producción:** `https://tu-dominio.com/api/v1`

### 3. Problemas comunes

#### ❌ Página en blanco
- Verifica que `API_BASE_URL` esté configurado en Secrets
- Comprueba que tu backend sea accesible desde Internet
- Usa `st.write()` para debuguear

#### ❌ "No se pudo conectar al servidor"
- Confirma que la URL del backend sea correcta
- Verifica que CORS esté habilitado en tu backend
- Revisa los logs de tu backend

#### ❌ "No hay usuarios registrados"
- Primero debes iniciar sesión con Strava en tu backend
- El usuario se crea automáticamente al autenticar con Strava

### 4. Variables de entorno en Streamlit Cloud
Se configuran en **App settings > Secrets**. No subas un `.streamlit/secrets.toml` al repositorio.
```

### 5. Variables del backend (Render)
- `OWNER_PASSWORD`: tu contraseña para sincronizar y editar. Usa una larga. Sin ella, la app solo se puede mirar.
- `SECRET_KEY`: una clave larga y aleatoria. Si falta, tu sesión caduca cada vez que el servidor se reinicia.
- `FRONTEND_URL`: la dirección de tu app de Streamlit, para volver a ella tras conectar Strava.
- `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` y `STRAVA_REDIRECT_URI` (`https://tu-backend.onrender.com/api/v1/auth/strava/callback`).
- `DATABASE_URL`: la conexión a tu base de datos.

### 6. Pruebas
```bash
pip install -r tests/requirements.txt
pytest tests
```
