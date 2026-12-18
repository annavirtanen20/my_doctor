from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth_routes import router as auth_router
from app.api.routes import router as api_router
from app.core.config import allowed_cors_origins, is_local_dev, settings
from app.db.database import init_db
from app.services import speech


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    speech.warm_up_in_background()
    yield


app = FastAPI(
    title=f"{settings.app_name} API",
    description="Zero-PII умная медкарта и мультимодельный ИИ-консилиум",
    version="0.1.0",
    lifespan=lifespan,
    # Swagger только на своём компьютере: в интернете он раскрывает всю схему API
    docs_url="/docs" if is_local_dev() else None,
    redoc_url="/redoc" if is_local_dev() else None,
    openapi_url="/openapi.json" if is_local_dev() else None,
)

app.add_middleware(
    CORSMiddleware,
    # Только свой фронтенд (CORS_ORIGINS + PUBLIC_APP_URL). Вход идёт по заголовку Authorization,
    # cookie не нужны, поэтому credentials выключены.
    allow_origins=allowed_cors_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
