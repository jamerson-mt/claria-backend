"""Ponto de entrada da aplicação FastAPI e composição dos módulos do monólito."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.database import dispose_db, get_session_factory, init_db
from app.modules.access.router import router as access_router
from app.modules.access.service import seed_default_data
from app.modules.agent.router import router as agent_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Gerencia o ciclo de vida de inicialização e encerramento do backend."""
    await init_db()
    session_factory = get_session_factory()
    async with session_factory() as session:
        await seed_default_data(session)
    try:
        yield
    finally:
        await dispose_db()


def create_app() -> FastAPI:
    """Constrói e configura a aplicação FastAPI da ClarIA."""
    settings = get_settings()

    application = FastAPI(
        title="ClarIA Backend",
        description=(
            "Backend em Monólito Modular da plataforma educacional adaptativa ClarIA "
            "(EJA, MAPE-K e IA híbrida)."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    allow_all = settings.cors_origins_list == ["*"]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["Health"])
    async def health_check() -> dict[str, object]:
        """Verifica saúde da API e informa os adapters de IA ativos."""
        current = get_settings()
        return {
            "status": "ok",
            "app_env": current.app_env,
            "use_mock_ai": current.use_mock_ai,
            "adapters": {
                "llm": (
                    f"gemini:{current.gemini_model}"
                    if current.should_use_real_llm
                    else "mock"
                ),
                "tts": (
                    f"elevenlabs:{current.elevenlabs_model_id}"
                    if current.should_use_real_tts
                    else "mock"
                ),
                "tts_voice_id": current.elevenlabs_voice_id,
                "stt": (
                    f"faster-whisper:{current.whisper_model}"
                    if current.should_use_real_stt
                    else "mock"
                ),
            },
        }

    application.include_router(access_router, prefix="/api/v1/access", tags=["Access"])
    application.include_router(agent_router, prefix="/api/v1/agent", tags=["Agent"])

    return application


app = create_app()
