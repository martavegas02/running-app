from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.core.database import DATABASE_URL_IS_SET, database_status, init_db
from app.routes import activities, auth, gear, planning, sync, users

WEB_DIR = Path(__file__).resolve().parents[2] / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
    except (OperationalError, ProgrammingError) as error:
        # La web se abre igualmente y avisa de que faltan los datos
        print(f"ERROR preparando la base de datos: {type(error).__name__}")
    yield


app = FastAPI(title="Running Analytics API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(OperationalError)
@app.exception_handler(ProgrammingError)
async def database_unavailable(request: Request, error: Exception):
    print(f"ERROR de base de datos: {error}")
    detail = (
        "La base de datos no está disponible. Inténtalo más tarde."
        if DATABASE_URL_IS_SET
        else "La app todavía no tiene una base de datos conectada."
    )
    return JSONResponse({"detail": detail}, status_code=503)


# Rutas con prefijo
for module in (auth, users, activities, gear, sync, planning):
    app.include_router(module.router, prefix="/api/v1")


@app.get("/api/v1/health")
def health_check():
    return {"status": "healthy", **database_status()}


# La web va al final para que las rutas de la API tengan prioridad
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
else:
    @app.get("/")
    async def root():
        return {"status": "online", "message": "API Running Analytics"}
