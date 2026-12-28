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
| `OWNER_PASSWORD` | Una contraseña larga, para añadir carreras y editar |

`FRONTEND_URL` y `STRAVA_REDIRECT_URI` no hacen falta: en Vercel se calculan solas y se ignoran si existen. Tras cambiar variables hay que volver a desplegar.

## 4. Traer las carreras (gratis)
1. En strava.com, abre **Settings > My Account > Download your account > Get Started** y pulsa **Request download** (solo el paso de descarga, no el de borrar la cuenta). Strava envía un ZIP por correo en unas horas.
2. En tu web, entra en «Soy la dueña», abre «Añadir carreras» y elige ese ZIP. Solo se sube la lista de actividades, no las fotos ni los mapas.
3. Para las carreras nuevas, abre cada una en strava.com, pulsa **··· > Export Original** o **Export GPX** y añádela igual. Repetir un archivo no duplica nada.

El archivo de Strava no dice qué carreras son «Solo tú», así que se verán en la web. Para ocultar una, ábrela en «Actividades» y pulsa «Ocultar a los visitantes».

## 5. Conexión directa con Strava (opcional, de pago)
Strava solo permite conectar aplicaciones propias con una suscripción activa. Si la tienes, añade las variables `STRAVA_CLIENT_ID` y `STRAVA_CLIENT_SECRET` de strava.com/settings/api, y pon en **Authorization Callback Domain** el dominio de Vercel, sin `https://`. Después usa los botones de «Conexión directa».

## Probar en tu ordenador
```bash
pip install -r requirements.txt
uvicorn index:app --reload
```

## Si la web dice que la base de datos no está disponible
Abre `/api/v1/health` en tu web: indica qué variable usa la app y por qué falla, sin mostrar contraseñas. Si acabas de conectar la base de datos o cambiar una variable, vuelve a desplegar.
