import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.ai.api import router as ai_router
from app.ai_reading.api import router as ai_reading_router
from app.api import router
from app.config import get_settings
from app.documents.api import router as documents_router
from app.documents.storage import StorageError
from app.platform import router as platform_router
from app.reader.api import router as reader_router
from app.research.api import router as research_router
from app.search.api import router as search_router
from app.taxonomy.api import router as taxonomy_router
from app.tips.api import router as tips_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.site_name,
        version="0.1.0",
        docs_url="/api/docs" if settings.environment != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.include_router(ai_router)
    app.include_router(ai_reading_router)
    app.include_router(research_router)
    app.include_router(tips_router)
    app.include_router(platform_router)

    @app.middleware("http")
    async def security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.request_id = str(uuid.uuid4())
        signed_webhook = (
            request.method == "POST" and request.url.path == "/api/v1/payments/webhooks/sandbox"
        )
        if (
            not signed_webhook
            and request.method not in {"GET", "HEAD", "OPTIONS"}
            and (request.headers.get("origin") != settings.public_origin)
        ):
            response: Response = JSONResponse({"detail": "请求来源不受信任"}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Pydantic's default error body may echo passwords / other supplied credentials.
        errors = [{"loc": list(error["loc"]), "type": error["type"]} for error in exc.errors()]
        return JSONResponse({"detail": "输入格式不正确", "errors": errors}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(
            {"detail": "数据服务暂时不可用", "request_id": request.state.request_id},
            status_code=503,
        )

    @app.exception_handler(StorageError)
    async def storage_error(request: Request, exc: StorageError) -> JSONResponse:
        return JSONResponse(
            {"detail": "文件存储暂时不可用", "request_id": request.state.request_id},
            status_code=503,
        )

    app.include_router(router)
    app.include_router(taxonomy_router)
    app.include_router(search_router)
    app.include_router(reader_router)
    app.include_router(documents_router)
    return app


app = create_app()
