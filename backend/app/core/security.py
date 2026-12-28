"""
Permisos: cualquiera puede mirar, solo la dueña puede cambiar datos.
"""
import os
import secrets
from typing import Optional

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.services.auth_service import AuthService

OWNER_SCOPE = "owner"

bearer = HTTPBearer(auto_error=False)


def check_owner_password(password: str) -> bool:
    """Comprueba la contraseña contra la variable de entorno OWNER_PASSWORD."""
    expected = os.getenv("OWNER_PASSWORD", "")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Falta configurar OWNER_PASSWORD en el servidor",
        )
    return secrets.compare_digest(password.encode(), expected.encode())


def require_owner(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
) -> None:
    """Dependencia para las rutas que solo puede usar la dueña."""
    payload = AuthService.verify_token(credentials.credentials) if credentials else None
    if not payload or payload.get("scope") != OWNER_SCOPE:
        raise HTTPException(status_code=401, detail="Necesitas entrar como dueña de la app")
