from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from app.core.rate_limit import limiter, rate_limit_exceeded_handler
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.settings import settings
from app.api.websockets.manager import websocket_router
from app.api.routes import projects, runs, auth
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
from app.db.database import engine
from sqlalchemy import text
import os
import logging

logger = logging.getLogger("kurukshetra.app")

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        print("\n" + "="*50)
        print("[SUCCESS] DATABASE CONNECTED SUCCESSFULLY!")
        print("="*50 + "\n")
    except Exception as e:
        print("\n" + "="*50)
        print(f"[ERROR] DATABASE CONNECTION FAILED: {e}")
        print("="*50 + "\n")
    yield
    await engine.dispose()

app = FastAPI(title="Kurukshetra AI Backend", version="1.0.0", lifespan=lifespan)

# Attach slowapi limiter
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

# Add Security Headers Middleware
app.add_middleware(SecurityHeadersMiddleware)

# Secure CORS configuration
raw_cors = settings.cors_origins or os.getenv(
    "CORS_ORIGINS",
    "http://localhost:3000,http://localhost:8000,http://127.0.0.1:3000,http://127.0.0.1:8000",
)
cors_origins = [origin.strip() for origin in raw_cors.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=r"https://.*\.vercel\.app" if settings.environment != "test" else None,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept", "Origin", "X-Requested-With"],
)

# Global Safe Exception Handler (Prevents stack-trace / credential leakage)
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception on {request.method} {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred. Please contact support if the problem persists."}
    )

app.include_router(auth.router, prefix="/auth", tags=["Auth"])
app.include_router(projects.router, prefix="/api/v1/projects", tags=["Projects"])
app.include_router(runs.router, prefix="/api/v1/runs", tags=["Runs"])
app.include_router(websocket_router, prefix="/ws/v1", tags=["WebSockets"])

outputs_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "outputs")
os.makedirs(outputs_dir, exist_ok=True)
app.mount("/outputs", StaticFiles(directory=outputs_dir, html=False), name="outputs")


@app.get("/")
async def root():
    return {
        "name": "Kurukshetra AI Backend",
        "status": "running",
        "health": "/health",
        "docs": "/docs",
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


@app.get("/debug/chroma-status")
async def debug_chroma_status():
    """Temporary read-only diagnostic endpoint to verify ChromaDB restoration."""
    import chromadb
    from urllib.parse import urlparse

    mode = (settings.chroma_mode or "local").strip().lower()
    raw_dir = settings.chroma_persist_directory
    backend_root = os.path.dirname(os.path.dirname(__file__))
    persist_dir = raw_dir if os.path.isabs(raw_dir) else os.path.abspath(os.path.join(backend_root, raw_dir))
    dir_exists = os.path.isdir(persist_dir)

    collection_name = "kurukshetra_knowledge"
    collection_exists = False
    document_count = 0
    embedding_dimension = None
    error = None

    try:
        client = None
        if mode == "local":
            if dir_exists:
                client = chromadb.PersistentClient(path=persist_dir)
        elif mode == "server" and settings.chroma_server_url:
            parsed = urlparse(settings.chroma_server_url)
            host = parsed.hostname or settings.chroma_server_url
            ssl = parsed.scheme == "https"
            port = parsed.port or (443 if ssl else 8000)
            headers = (
                {"Authorization": f"Bearer {settings.chroma_server_auth_token}"}
                if settings.chroma_server_auth_token
                else None
            )
            client = chromadb.HttpClient(host=host, port=port, ssl=ssl, headers=headers)
        elif mode == "cloud_readonly" and settings.chroma_host and settings.chroma_api_key:
            client = chromadb.HttpClient(
                host=settings.chroma_host,
                ssl=True,
                headers={"x-chroma-token": settings.chroma_api_key},
                tenant=settings.chroma_tenant or chromadb.config.DEFAULT_TENANT,
                database=settings.chroma_database or chromadb.config.DEFAULT_DATABASE,
            )

        if client is not None:
            try:
                collection = client.get_collection(name=collection_name)
                collection_exists = True
                document_count = collection.count()
                if document_count > 0:
                    sample = collection.get(limit=1, include=["embeddings"])
                    embs = sample.get("embeddings")
                    if embs is not None and len(embs) > 0 and embs[0] is not None:
                        embedding_dimension = len(embs[0])
            except Exception:
                collection_exists = False
    except Exception as exc:
        error = type(exc).__name__

    result = {
        "chroma_mode": mode,
        "persist_directory": raw_dir,
        "directory_exists": dir_exists,
        "collection_name": collection_name,
        "collection_exists": collection_exists,
        "document_count": document_count,
        "embedding_dimension": embedding_dimension,
    }
    if error:
        result["error"] = error
    return result

