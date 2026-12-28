# Publicar en Vercel

La web (`web/`) y la API (`backend/`) se publican juntas en una sola dirección. Vercel arranca `index.py`.

## 1. Ajustes del proyecto
En **Settings > Build and Deployment**, deja **Root Directory** vacío.

## 2. Base de datos
En **Storage**, crea una base de datos **Neon** (PostgreSQL) y conéctala al proyecto. Si pide un **Connection Name**, escribe `STORAGE`. La dirección se añade sola y la app la reconoce con cualquier nombre (`DATABASE_URL`, `STORAGE_DATABASE_URL`...). Las tablas se crean solas.

## 3. Variables
En **Settings > Environment Variables**:

| Variable | Valor |
|---|---|
| `OWNER_PASSWORD` | Una contraseña larga, para sincronizar y editar |
| `STRAVA_CLIENT_ID` | El de tu aplicación en strava.com/settings/api |
| `STRAVA_CLIENT_SECRET` | El de tu aplicación en strava.com/settings/api |

`FRONTEND_URL` y `STRAVA_REDIRECT_URI` no hacen falta: en Vercel se calculan solas y se ignoran si existen. Tras cambiar variables hay que volver a desplegar.

## 4. Strava
En strava.com/settings/api, pon en **Authorization Callback Domain** el dominio de Vercel, sin `https://`.

## 5. Traer las carreras
Abre la web, entra en «Soy la dueña», pulsa «Conectar con Strava» y después «Sincronizar Strava».

## Probar en tu ordenador
```bash
pip install -r requirements.txt
uvicorn index:app --reload
```

## Si la web dice que la base de datos no está disponible
Abre `/api/v1/health` en tu web: indica qué variable usa la app y por qué falla, sin mostrar contraseñas. Si acabas de conectar la base de datos o cambiar una variable, vuelve a desplegar.
