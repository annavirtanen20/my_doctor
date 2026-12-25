from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth_routes import router as auth_router
from app.api.routes import router as api_router
from app.core.config import allowed_cors_origins, is_local_dev, settings
from app.db.database import init_db
from app.services import speech
from app.services.ocr import OcrBusy
from app.services.pii_ner import PiiServiceUnavailable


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



@app.exception_handler(OcrBusy)
async def _ocr_busy(_request: Request, _exc: OcrBusy) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "Сейчас распознаётся много документов. Попробуйте ещё раз через минуту, переснимать не нужно."},
    )


@app.exception_handler(PiiServiceUnavailable)
async def _pii_unavailable(_request: Request, _exc: PiiServiceUnavailable) -> JSONResponse:
    # Модель поиска ПДн не ответила: текст никуда не отправляем и не сохраняем
    return JSONResponse(
        status_code=503,
        content={"detail": "Защита персональных данных сейчас перезапускается. Попробуйте через минуту."},
    )


app.include_router(api_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
