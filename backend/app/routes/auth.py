"""
Routes - Autenticación
- Visitantes: /auth/simple-login devuelve el perfil público del atleta.
- Dueña: /auth/owner-login da un token para sincronizar y editar.
- Strava: /auth/strava/login y /auth/strava/callback vinculan la cuenta.
"""
import asyncio
import os
from datetime import datetime, timedelta
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import OWNER_SCOPE, check_owner_password, require_owner
from app.models.database import User
from app.schemas import PublicUserResponse, UserResponse
from app.services.auth_service import STRAVA_ERRORS, AuthService, StravaError

router = APIRouter(prefix="/auth", tags=["Authentication"])

OWNER_SESSION = timedelta(hours=12)
STRAVA_STATE_SCOPE = "strava-state"


def configured_address(name: str) -> str:
    """
    Dirección puesta a mano en las variables de entorno.
    En Vercel la web y la API comparten dirección, así que se ignora: las que quedan
    allí son de configuraciones anteriores (localhost, Streamlit...).
    """
    return "" if os.getenv("VERCEL") else os.getenv(name, "")


def callback_url(request: Request) -> str:
    """Dirección a la que vuelve Strava: la configurada o la de esta misma web."""
    configured = configured_address("STRAVA_REDIRECT_URI")
    if configured:
        return configured
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    return f"{scheme}://{request.url.netloc}{request.url_for('strava_callback').path}"


class OwnerLogin(BaseModel):
    password: str


@router.post("/simple-login")
async def simple_login(
    username: str = Query(..., description="Nombre de usuario"),
    db: Session = Depends(get_db),
):
    """
    Devuelve el perfil público del atleta. No da permiso para cambiar nada.

    Si el nombre no existe pero solo hay un atleta registrado, devuelve ese.
    """
    user = db.query(User).filter_by(username=username).first()

    if not user:
        users = db.query(User).limit(2).all()
        if len(users) != 1:
            raise HTTPException(status_code=404, detail="Atleta no encontrado")
        user = users[0]

    return {"user": PublicUserResponse.model_validate(user)}


@router.post("/owner-login")
async def owner_login(login: OwnerLogin):
    """Cambia la contraseña de la dueña por un token válido durante 12 horas."""
    if not check_owner_password(login.password):
        await asyncio.sleep(1)  # Frena los intentos de adivinarla
        raise HTTPException(status_code=401, detail="Contraseña incorrecta")

    return {
        "access_token": AuthService.create_access_token(
            {"scope": OWNER_SCOPE}, expires_delta=OWNER_SESSION
        ),
        "token_type": "bearer",
    }


@router.get("/strava/login", dependencies=[Depends(require_owner)])
async def strava_login(request: Request):
    """Devuelve la dirección de Strava para vincular la cuenta de la dueña."""
    if not os.getenv("STRAVA_CLIENT_ID") or not os.getenv("STRAVA_CLIENT_SECRET"):
        raise HTTPException(status_code=503, detail="Falta configurar Strava en el servidor")

    # El estado va firmado, así sigue siendo válido aunque el servidor se reinicie
    state = AuthService.create_access_token(
        {"scope": STRAVA_STATE_SCOPE}, expires_delta=timedelta(minutes=10)
    )
    return {"oauth_url": AuthService.get_strava_oauth_url(callback_url(request), state)}


@router.get("/strava/errors")
async def strava_errors():
    """Explicación de cada código que puede devolver /strava/callback."""
    return STRAVA_ERRORS


@router.get("/strava/callback")
async def strava_callback(
    state: str = Query(..., description="Estado firmado por /strava/login"),
    code: Optional[str] = Query(None, description="Código de autorización de Strava"),
    scope: Optional[str] = Query(None, description="Permisos concedidos en Strava"),
    db: Session = Depends(get_db),
):
    """Strava vuelve aquí tras la autorización; guarda la cuenta y regresa a la app."""
    payload = AuthService.verify_token(state)
    if not payload or payload.get("scope") != STRAVA_STATE_SCOPE:
        raise HTTPException(status_code=400, detail="El enlace de Strava ha caducado")

    result = "ok"
    try:
        if not code:
            raise StravaError("cancelado")
        if scope is not None and "activity:read" not in scope:
            raise StravaError("permisos")
        tokens = await AuthService.exchange_code_for_token(code)
        athlete = await AuthService.get_athlete_data(tokens["access_token"])
        AuthService.create_or_update_user(db, athlete, tokens)
    except StravaError as error:
        result = error.code
    except httpx.HTTPError as error:
        print(f"ERROR de conexión con Strava: {type(error).__name__}")
        result = "strava"
    except (SQLAlchemyError, ValueError) as error:
        print(f"ERROR guardando la cuenta de Strava: {error}")
        result = "guardar"

    # Sin FRONTEND_URL, la pantalla está en esta misma dirección
    frontend_url = configured_address("FRONTEND_URL").rstrip("/")
    return RedirectResponse(f"{frontend_url}/?strava={result}")


@router.get("/me", response_model=UserResponse, dependencies=[Depends(require_owner)])
async def get_current_user(user_id: int = Query(...), db: Session = Depends(get_db)):
    """Datos completos del atleta."""
    user = db.query(User).filter_by(id=user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    return user


@router.get("/strava/token-status", dependencies=[Depends(require_owner)])
async def check_strava_token_status(user_id: int = Query(...), db: Session = Depends(get_db)):
    """Estado de la conexión con Strava."""
    user = db.query(User).filter_by(id=user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if not user.strava_access_token:
        return {"status": "no_token", "message": "No hay token de Strava vinculado"}

    expires_at = user.strava_token_expires_at
    return {
        "status": "expired" if expires_at and expires_at <= datetime.utcnow() else "valid",
        "expires_at": expires_at,
        "scope": user.strava_scope,
        "has_refresh_token": bool(user.strava_refresh_token),
    }
