"""Configurações globais e carregamento tipado de variáveis de ambiente via Pydantic Settings."""

import importlib.util
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configurações tipadas da aplicação ClarIA Backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "staging", "production", "test"] = "development"
    database_url: str = "sqlite+aiosqlite:///./claria.db"
    cors_origins: str = "*"

    # Provisionamento inicial: dados demo ficam desativados por padrão em produção
    seed_demo_data: bool | None = None
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_name: str = "Gestão Escolar"
    bootstrap_school_name: str = "Escola ClarIA"

    # Proteção operacional das rotas de IA em produção
    agent_rate_limit_per_minute: int = 60
    max_voice_upload_mb: int = 10

    # Expiração de sessões de login e pareamento de tablets compartilhados
    auth_session_ttl_minutes: int = 120
    tablet_waiting_ttl_minutes: int = 10
    tablet_waiting_idle_seconds: int = 90
    tablet_paired_ttl_minutes: int = 180
    tablet_code_cooldown_minutes: int = 60

    use_mock_ai: bool = True
    use_mock_llm: bool | None = None
    use_mock_tts: bool | None = None
    use_mock_stt: bool | None = None

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_thinking_level: str | None = None

    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "IDtcuDsxYTOIGN7AjCvp"
    elevenlabs_model_id: str = "eleven_v4_turbo"
    elevenlabs_speech_rate: float = 0.96
    tts_cache_dir: str = ".cache/audio"

    whisper_model: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"

    @property
    def should_use_real_llm(self) -> bool:
        """Usa Gemini quando USE_MOCK_AI=false ou quando GEMINI_API_KEY estiver preenchida."""
        if self.use_mock_llm is True:
            return False
        if self.use_mock_llm is False:
            return True
        if not self.use_mock_ai:
            return True
        return bool(self.gemini_api_key.strip())

    @property
    def should_use_real_tts(self) -> bool:
        """Usa ElevenLabs (Layla) sempre que houver chave configurada, salvo override explícito."""
        if self.use_mock_tts is True:
            return False
        if self.use_mock_tts is False:
            return True
        if not self.use_mock_ai:
            return True
        return bool(self.elevenlabs_api_key.strip())

    @property
    def should_use_real_stt(self) -> bool:
        """Usa Whisper local (faster-whisper) quando instalado, salvo override explícito."""
        if self.use_mock_stt is True:
            return False
        if self.use_mock_stt is False:
            return True
        if not self.use_mock_ai:
            return True
        return importlib.util.find_spec("faster_whisper") is not None

    @property
    def should_seed_demo_data(self) -> bool:
        """Habilita seed demonstrativo fora de produção, salvo override explícito."""
        if self.seed_demo_data is not None:
            return self.seed_demo_data
        return self.app_env != "production"

    @property
    def should_expose_docs(self) -> bool:
        """Oculta Swagger/ReDoc automaticamente em ambiente de produção."""
        return self.app_env != "production"

    @property
    def cors_origins_list(self) -> list[str]:
        """Retorna lista de origens permitidas no CORS."""
        raw = self.cors_origins.strip()
        if not raw or raw == "*":
            return ["*"]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Retorna instância singleton cacheada de Settings."""
    return Settings()
