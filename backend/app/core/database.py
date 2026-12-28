from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL_IS_SET = bool(os.getenv("DATABASE_URL"))
DATABASE_URL = os.getenv("DATABASE_URL") or (
    "postgresql://strava_user:strava_secure_pass_2025@localhost:5432/running_analytics"
)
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
