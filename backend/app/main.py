"""FastAPI entry point.  Run with:  uvicorn app.main:app --reload --port 8010"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.agent import AgentError
from app.api import documents, quizzes
from app.api.deps import get_llm_provider
from app.api.jobs import fail_interrupted_documents
from app.config import get_settings
from app.db import init_db
from app.llm import LLMError
from app.services.document_parser import DocumentParseError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    fail_interrupted_documents()
    provider = get_llm_provider()
    logging.getLogger("app").info("LLM provider: %s (%s)", provider.name, provider.model)
    yield


app = FastAPI(title="Adaptive Learning AI Agent", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(documents.router)
app.include_router(quizzes.router)


@app.exception_handler(DocumentParseError)
@app.exception_handler(AgentError)
async def _bad_request(_request: Request, exc: Exception):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(LLMError)
async def _llm_failed(_request: Request, exc: LLMError):
    logging.getLogger("app").error("LLM error: %s", exc)
    return JSONResponse(status_code=502, content={"detail": f"The language model request failed: {exc}"})


@app.get("/api/health")
def health():
    provider = get_llm_provider()
    return {"status": "ok", "llm_provider": provider.name, "llm_model": provider.model,
            "llm_fallback_model": getattr(provider, "fallback_model", "")}
