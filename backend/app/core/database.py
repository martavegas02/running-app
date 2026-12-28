from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
import os
from dotenv import load_dotenv

load_dotenv()



def find_database_url(env) -> tuple[str, str]:
    """
    Busca la dirección de la base de datos. Devuelve el nombre de la variable y su valor.

    Vercel antepone el nombre de la conexión, por ejemplo STORAGE_DATABASE_URL, cuando
    ya existe una DATABASE_URL. Allí manda la base de datos conectada desde Storage,
    porque la otra es de una configuración anterior.
    """
    found = [
        name for name in sorted(env)
        if name.endswith("_URL") and env[name].startswith(("postgres://", "postgresql://"))
    ]
    prefixed = [
        name for ending in ("_DATABASE_URL", "_POSTGRES_URL")
        for name in found if name.endswith(ending)
    ]
    plain = [name for name in ("DATABASE_URL", "POSTGRES_URL") if env.get(name)]
    names = (prefixed + plain if env.get("VERCEL") else plain + prefixed) + found
    return (names[0], env[names[0]]) if names else ("", "")


DATABASE_VARIABLE, DATABASE_URL = find_database_url(os.environ)
DATABASE_URL_IS_SET = bool(DATABASE_URL)
if not DATABASE_URL_IS_SET:
    DATABASE_URL = "postgresql://strava_user:strava_secure_pass_2025@localhost:5432/running_analytics"
# Aceptar cualquier prefijo de PostgreSQL y usar siempre el conector instalado (psycopg2)
for prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(prefix):
        DATABASE_URL = DATABASE_URL.replace(prefix, "postgresql+psycopg2://", 1)

# Crear el motor de base de datos
engine = create_engine(
    DATABASE_URL,
    echo=False,  # Cambiar a True para ver las queries SQL en la consola
    pool_pre_ping=True,  # Verificar la conexión antes de usarla
    pool_size=5,
    max_overflow=5,
    connect_args={"connect_timeout": 10} if DATABASE_URL.startswith("postgresql") else {},
)

# Session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Si la base de datos no responde al arrancar, se vuelve a intentar en cada petición
_tables_ready = False


def get_db():
    """
    Dependency para obtener una sesión de base de datos en FastAPI.
    Uso: def my_route(db: Session = Depends(get_db)):
    """
    if not _tables_ready:
        init_db()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def database_status() -> dict:
    """Estado de la conexión, sin mostrar la dirección ni ningún secreto."""
    if not DATABASE_URL_IS_SET:
        return {"database": "sin configurar"}
    status = {"variable": DATABASE_VARIABLE}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"database": "ok", **status}
    except SQLAlchemyError as error:
        print(f"ERROR de base de datos: {error}")
        message = str(error).lower()
        reasons = {
            "password": "usuario o contraseña incorrectos",
            "translate host name": "el servidor de la dirección no existe",
            "refused": "el servidor rechaza la conexión",
            "timeout": "el servidor no contesta",
        }
        reason = next((r for key, r in reasons.items() if key in message), "otro error")
        return {"database": "no disponible", "reason": reason, **status}


def init_db():
    """
    Inicializar la base de datos creando todas las tablas.
    """
    global _tables_ready
    from app.models.database import Base
    Base.metadata.create_all(bind=engine)
    _add_missing_gear_columns()
    _tables_ready = True


def _add_missing_gear_columns():
    """
    Añadir a la tabla gear las columnas nuevas si la base de datos ya existía.
    create_all solo crea tablas, no modifica las que ya están creadas.
    """
    existing = {column["name"] for column in inspect(engine).get_columns("gear")}
    new_columns = {"limit_km": "FLOAT DEFAULT 800", "image_url": "VARCHAR(1000)"}

    with engine.begin() as connection:
        for name, definition in new_columns.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE gear ADD COLUMN {name} {definition}"))
