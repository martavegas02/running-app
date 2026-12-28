"""
Auth Service - Manejo de autenticación OAuth con Strava
"""
import hashlib
import os
import secrets
import httpx
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from urllib.parse import urlencode
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from jose import JWTError, jwt

from app.core.database import DATABASE_URL, DATABASE_URL_IS_SET
from app.models.database import User
from app.schemas import UserCreate

# Configuración
STRAVA_CLIENT_ID = os.getenv("STRAVA_CLIENT_ID", "").strip()
STRAVA_CLIENT_SECRET = os.getenv("STRAVA_CLIENT_SECRET", "").strip()
STRAVA_API_URL = "https://www.strava.com/api/v3"
STRAVA_OAUTH_URL = "https://www.strava.com/oauth/authorize"
STRAVA_TOKEN_URL = "https://www.strava.com/oauth/token"

SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY or SECRET_KEY.startswith("your-"):
    # Sin clave propia (o con la de ejemplo, que es pública) cualquiera podría
    # falsificar un token. La derivamos de los otros secretos, para que todas las
    # copias del servidor (Vercel crea varias) usen la misma. Sin ellos, aleatoria.
    owner_password = os.getenv("OWNER_PASSWORD")
    if owner_password and DATABASE_URL_IS_SET:
        SECRET_KEY = hashlib.sha256(f"{owner_password}|{DATABASE_URL}".encode()).hexdigest()
    else:
        SECRET_KEY = secrets.token_urlsafe(48)
ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))


STRAVA_ERRORS = {
    "inactiva": "Strava tiene desactivada tu aplicación. Desde julio de 2026 exige una suscripción "
                "de Strava para usar su API. Revísalo en strava.com/settings/api.",
    "secreto": "Strava no reconoce STRAVA_CLIENT_ID o STRAVA_CLIENT_SECRET. Cópialos de nuevo de "
               "strava.com/settings/api a Vercel y vuelve a publicar.",
    "codigo": "La autorización de Strava ha caducado o ya se ha usado. Pulsa otra vez «Conectar con Strava».",
    "limite": "Tu aplicación de Strava ha llegado a su límite de peticiones o de atletas conectados.",
    "permisos": "Falta el permiso para ver tus actividades. Conecta otra vez y deja marcadas todas las casillas.",
    "cancelado": "Has cancelado la conexión con Strava.",
    "strava": "Strava no ha respondido bien. Inténtalo dentro de unos minutos.",
    "guardar": "Strava ha respondido, pero no se ha podido guardar la cuenta en la base de datos.",
}


class StravaError(ValueError):
    """Fallo al hablar con Strava. `code` es una clave de STRAVA_ERRORS."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(STRAVA_ERRORS[code])


def strava_error(response: httpx.Response) -> StravaError:
    """Traduce una respuesta de error de Strava. Lo que dice Strava queda en los registros."""
    print(f"ERROR de Strava ({response.status_code}): {response.text[:500]}")
    body = response.text.lower()
    if "inactive" in body:
        return StravaError("inactiva")
    if response.status_code == 429 or "limit" in body:
        return StravaError("limite")
    if "authorizationcode" in body:
        return StravaError("codigo")
    if "activity:read" in body:
        return StravaError("permisos")
    # Al pedir el token, un 401 o un fallo de "Application" es de las credenciales
    if response.request.url.path.endswith("/oauth/token") and response.status_code in (400, 401):
        return StravaError("secreto")
    return StravaError("strava")


class AuthService:
    """Servicio de autenticación OAuth con Strava"""

    @staticmethod
    def get_strava_oauth_url(redirect_uri: str, state: Optional[str] = None) -> str:
        """
        Obtiene la URL de autorización de Strava
        
        Args:
            redirect_uri: Dirección a la que vuelve Strava
            state: Token CSRF opcional para validación
            
        Returns:
            URL de autorización de Strava
        """
        params = {
            "client_id": STRAVA_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "read,activity:read_all",
            "approval_prompt": "auto",
        }
        
        if state:
            params["state"] = state
            
        return f"{STRAVA_OAUTH_URL}?{urlencode(params)}"

    @staticmethod
    async def exchange_code_for_token(code: str) -> Dict[str, Any]:
        """
        Intercambia el código de autorización por tokens
        
        Args:
            code: Código de autorización de Strava
            
        Returns:
            Dict con access_token, refresh_token, athlete info
            
        Raises:
            ValueError: Si el intercambio falla
        """
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                STRAVA_TOKEN_URL,
                data={
                    "client_id": STRAVA_CLIENT_ID,
                    "client_secret": STRAVA_CLIENT_SECRET,
                    "code": code,
                    "grant_type": "authorization_code",
                },
            )
            
            if response.status_code != 200:
                raise strava_error(response)
            
            return response.json()

    @staticmethod
    async def get_athlete_data(access_token: str) -> Dict[str, Any]:
        """
        Obtiene datos del atleta desde Strava
        
        Args:
            access_token: Token de acceso de Strava
            
        Returns:
            Dict con datos del atleta
            
        Raises:
            ValueError: Si la solicitud falla
        """
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{STRAVA_API_URL}/athlete",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            
            if response.status_code != 200:
                raise strava_error(response)
            
            return response.json()

    @staticmethod
    def create_or_update_user(
        db: Session, strava_data: Dict[str, Any], tokens: Dict[str, str]
    ) -> User:
        """
        Crea o actualiza un usuario basado en datos de Strava
        
        Args:
            db: Sesión de base de datos
            strava_data: Datos del atleta de Strava
            tokens: Tokens de acceso y refresco
            
        Returns:
            Objeto User creado o actualizado
            
        Raises:
            ValueError: Si hay error en la creación
        """
        strava_id = strava_data.get("id")
        username = strava_data.get("username") or f"strava_{strava_id}"
        email = strava_data.get("email")
        first_name = strava_data.get("firstname", "")
        last_name = strava_data.get("lastname", "")
        
        # Buscar usuario existente
        existing_user = (
            db.query(User).filter_by(strava_id=strava_id).first()
            # Atleta creado al cargar carreras desde un archivo
            or db.query(User).filter_by(strava_id=0).first()
        )
        
        if existing_user:
            # Actualizar tokens
            existing_user.strava_id = strava_id
            existing_user.strava_access_token = tokens.get("access_token")
            existing_user.strava_refresh_token = tokens.get("refresh_token")
            existing_user.strava_token_expires_at = datetime.utcnow() + timedelta(
                seconds=tokens.get("expires_in", 21600)
            )
            existing_user.strava_scope = tokens.get("scope", "read,activity:read_all")
            existing_user.last_sync = datetime.utcnow()
            
            db.commit()
            db.refresh(existing_user)
            return existing_user
        
        # Crear nuevo usuario
        try:
            db_user = User(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                strava_id=strava_id,
                strava_access_token=tokens.get("access_token"),
                strava_refresh_token=tokens.get("refresh_token"),
                strava_token_expires_at=datetime.utcnow()
                + timedelta(seconds=tokens.get("expires_in", 21600)),
                strava_scope=tokens.get("scope", "read,activity:read_all"),
            )
            
            db.add(db_user)
            db.commit()
            db.refresh(db_user)
            return db_user
            
        except IntegrityError as e:
            db.rollback()
            raise ValueError(f"Error al crear usuario: {str(e)}")

    @staticmethod
    def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
        """
        Crea un JWT access token
        
        Args:
            data: Datos a incluir en el token
            expires_delta: Tiempo de expiración opcional
            
        Returns:
            JWT token
        """
        to_encode = data.copy()
        
        if expires_delta:
            expire = datetime.utcnow() + expires_delta
        else:
            expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        
        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return encoded_jwt

    @staticmethod
    def verify_token(token: str) -> Optional[Dict[str, Any]]:
        """
        Verifica y decodifica un JWT token
        
        Args:
            token: JWT token a verificar
            
        Returns:
            Dict con datos del token o None si es inválido
        """
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            return payload
        except JWTError:
            return None

    @staticmethod
    async def refresh_strava_token(db: Session, user_id: int, force: bool = False) -> Optional[str]:
        """
        Refresca el token de Strava si ha expirado
        
        Args:
            db: Sesión de base de datos
            user_id: ID del usuario
            force: Refrescar aunque el token no haya caducado
            
        Returns:
            Nuevo access token o None si falla
        """
        user = db.query(User).filter_by(id=user_id).first()
        if not user or not user.strava_refresh_token:
            return None
        
        # Verificar si el token ha expirado
        if not force and user.strava_token_expires_at and user.strava_token_expires_at > datetime.utcnow():
            return user.strava_access_token
        
        # Refrescar token
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.post(
                    STRAVA_TOKEN_URL,
                    data={
                        "client_id": STRAVA_CLIENT_ID,
                        "client_secret": STRAVA_CLIENT_SECRET,
                        "grant_type": "refresh_token",
                        "refresh_token": user.strava_refresh_token,
                    },
                )
                
                if response.status_code != 200:
                    return None
                
                tokens = response.json()
                user.strava_access_token = tokens.get("access_token")
                user.strava_refresh_token = tokens.get("refresh_token")
                user.strava_token_expires_at = datetime.utcnow() + timedelta(
                    seconds=tokens.get("expires_in", 21600)
                )
                
                db.commit()
                return user.strava_access_token
                
        except Exception:
            return None
