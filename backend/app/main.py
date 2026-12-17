import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.api.routes import (
    agent,
    auth,
    bid_preparation,
    companies,
    conversations,
    documents,
    eligibility,
    executions,
    invitations,
    participation,
    pdf_tools,
    products,
    tenders,
    vault,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import engine

settings = get_settings()
configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.frontend_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
    expose_headers=[
        "X-PDF-Page-Count",
        "X-PDF-Page-Size",
        "X-PDF-Widgets",
        "X-PDF-Source-Count",
        "X-PDF-Warnings",
    ],
)
app.state.limiter = auth.limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exception_handler(
    request: Request, _: RateLimitExceeded
) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "error": {
                "code": "RATE_LIMITED",
                "message": "Too many requests. Please try again later.",
                "request_id": request.state.request_id,
            }
        },
    )


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    candidate = request.headers.get("x-request-id")
    try:
        request_id = str(uuid.UUID(candidate)) if candidate else str(uuid.uuid4())
    except ValueError:
        request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    codes = {
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        413: "PAYLOAD_TOO_LARGE",
        429: "RATE_LIMITED",
        422: "VALIDATION_ERROR",
        503: "SERVICE_UNAVAILABLE",
    }
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content={
            "error": {
                "code": codes.get(exc.status_code, "REQUEST_ERROR"),
                "message": str(exc.detail),
                "request_id": request.state.request_id,
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, _: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "The request did not match the required format.",
                "request_id": request.state.request_id,
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled request error",
        extra={"request_id": request.state.request_id},
        exc_info=exc,
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred.",
                "request_id": request.state.request_id,
            }
        },
    )


@app.get("/health/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def readiness() -> dict[str, str]:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


app.include_router(auth.router, prefix="/api/v1")
app.include_router(companies.router, prefix="/api/v1")
app.include_router(conversations.router, prefix="/api/v1")
app.include_router(invitations.router, prefix="/api/v1")
app.include_router(vault.router, prefix="/api/v1")
app.include_router(tenders.router, prefix="/api/v1")
app.include_router(products.router, prefix="/api/v1")
app.include_router(eligibility.router, prefix="/api/v1")
app.include_router(executions.router, prefix="/api/v1")
app.include_router(bid_preparation.router, prefix="/api/v1")
app.include_router(documents.router, prefix="/api/v1")
app.include_router(pdf_tools.router, prefix="/api/v1")
app.include_router(agent.router, prefix="/api/v1")
app.include_router(participation.router, prefix="/api/v1")
