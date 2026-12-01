"""Testes unitários e de integração do módulo Agent (calibragem, MAPE-K e serviço pedagógico)."""

import ast
import base64
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.adapters.interfaces import (
    AIAdapterBundle,
    LLMGenerationRequest,
    LLMGenerationResult,
    TModel,
)
from app.adapters.mock_adapter import MockLLMAdapter, MockSTTAdapter, MockTTSAdapter
from app.adapters.whisper_adapter import resolve_audio_suffix
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.agent.router import get_ai_adapters
from app.modules.agent.schemas import (
    FrontendActionType,
    LLMActionParams,
    LLMFrontendAction,
    StructuredLLMOutput,
)


def _sample_ui_context() -> dict[str, object]:
    return {
        "current_screen": "question_view",
        "question_id": "q_04",
        "question_prompt": "Quanto é 15 + 17?",
        "available_options": [
            {"id": "opt_a", "label": "A", "text": "28"},
            {"id": "opt_b", "label": "B", "text": "32"},
            {"id": "opt_c", "label": "C", "text": "35"},
        ],
        "available_actions": [
            "SELECT_OPTION",
            "SUBMIT_ANSWER",
            "NEXT_QUESTION",
            "PREVIOUS_QUESTION",
            "REPEAT_AUDIO",
            "REQUEST_HINT",
            "TOGGLE_MIC",
        ],
    }


@pytest_asyncio.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """Cria app FastAPI isolado com SQLite em memória e adapters Mock determinísticos."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    mock_bundle = AIAdapterBundle(
        llm=MockLLMAdapter(),
        tts=MockTTSAdapter(default_voice_id="test-layla"),
        stt=MockSTTAdapter(),
        is_mock=True,
    )

    app = create_app()

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_ai_adapters] = lambda: mock_bundle

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await engine.dispose()


@pytest.mark.asyncio
async def test_health_endpoint(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "adapters" in data


@pytest.mark.asyncio
async def test_calibration_traditional_vs_voice_first_and_profile(
    client: httpx.AsyncClient,
) -> None:
    # 1. Estudante tradicional (nível 0 - sem atrito)
    resp_trad = await client.post(
        "/api/v1/agent/calibrate",
        json={
            "student_id": "aluno-trad-1",
            "literacy_level": "intermediario",
            "preferred_modality": "tradicional",
            "learning_goal": "Matemática básica do cotidiano",
        },
    )
    assert resp_trad.status_code == 200
    trad_data = resp_trad.json()
    assert trad_data["calibration_completed"] is True
    assert trad_data["ui_adaptations"]["scaffolding_level"] == 0
    assert trad_data["ui_adaptations"]["interaction_mode"] == "tradicional"
    assert trad_data["ui_adaptations"]["auto_read_aloud"] is False
    assert trad_data["speech"]["should_speak"] is False
    assert trad_data["speech"]["audio_base64"] is None

    # 2. Estudante voz-primeiro (nível 3 - hands-free + áudio inline)
    resp_voice = await client.post(
        "/api/v1/agent/calibrate",
        json={
            "student_id": "aluno-voz-1",
            "literacy_level": "iniciante",
            "preferred_modality": "voz_primeiro",
            "include_audio": True,
        },
    )
    assert resp_voice.status_code == 200
    voice_data = resp_voice.json()
    assert voice_data["ui_adaptations"]["scaffolding_level"] == 3
    assert voice_data["ui_adaptations"]["interaction_mode"] == "voz_primeiro"
    assert voice_data["ui_adaptations"]["auto_read_aloud"] is True
    assert voice_data["ui_adaptations"]["auto_listen_after_speech"] is True
    assert voice_data["speech"]["should_speak"] is True
    assert voice_data["speech"]["audio_base64"] is not None
    raw_wav = base64.b64decode(voice_data["speech"]["audio_base64"])
    assert raw_wav[:4] == b"RIFF"

    # 3. Consulta de perfil persistido e 404 para inexistente
    profile_resp = await client.get("/api/v1/agent/profile/aluno-voz-1")
    assert profile_resp.status_code == 200
    assert profile_resp.json()["student_id"] == "aluno-voz-1"
    assert profile_resp.json()["ui_adaptations"]["scaffolding_level"] == 3

    missing_resp = await client.get("/api/v1/agent/profile/nao-existe")
    assert missing_resp.status_code == 404


@pytest.mark.asyncio
async def test_mapek_misclicks_escalate_ui_and_suggest_voice(
    client: httpx.AsyncClient,
) -> None:
    await client.post(
        "/api/v1/agent/calibrate",
        json={
            "student_id": "aluno-click-1",
            "literacy_level": "intermediario",
            "preferred_modality": "tradicional",
        },
    )

    resp = await client.post(
        "/api/v1/agent/telemetry",
        json={
            "student_id": "aluno-click-1",
            "events": [
                {"event_type": "MISCLICK", "click_error_count": 3, "screen": "question_view"}
            ],
            "include_audio": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["adapted"] is True
    assert "motor_or_ui_friction" in data["detected_symptoms"]
    assert data["ui_adaptations"]["font_scale"] >= 1.2
    assert data["ui_adaptations"]["simplified_layout"] is True
    assert data["ui_adaptations"]["high_contrast"] is True
    assert data["ui_adaptations"]["interaction_mode"] == "hibrido"
    assert data["ui_adaptations"]["highlight_element_id"] == "voice_input_button"
    assert data["proactive_intervention"] is not None
    assert data["proactive_intervention"]["speech"]["audio_base64"] is not None


@pytest.mark.asyncio
async def test_mapek_audio_replays_and_slow_response_enable_read_aloud(
    client: httpx.AsyncClient,
) -> None:
    await client.post(
        "/api/v1/agent/calibrate",
        json={
            "student_id": "aluno-leitura-1",
            "literacy_level": "intermediario",
            "preferred_modality": "tradicional",
        },
    )

    resp = await client.post(
        "/api/v1/agent/telemetry",
        json={
            "student_id": "aluno-leitura-1",
            "events": [
                {"event_type": "AUDIO_REPLAY", "replay_count": 2},
                {
                    "event_type": "QUESTION_ANSWERED",
                    "is_correct": False,
                    "response_time_ms": 42000,
                },
            ],
            "include_audio": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["adapted"] is True
    assert "reading_difficulty" in data["detected_symptoms"]
    assert data["ui_adaptations"]["auto_read_aloud"] is True
    assert data["ui_adaptations"]["speech_rate"] < 1.0
    assert data["ui_adaptations"]["text_complexity"] in ("simples", "muito_simples")


@pytest.mark.asyncio
async def test_mapek_errors_and_inactivity_escalate_to_hands_free_and_then_autonomy(
    client: httpx.AsyncClient,
) -> None:
    await client.post(
        "/api/v1/agent/calibrate",
        json={
            "student_id": "aluno-0-ao-1",
            "literacy_level": "intermediario",
            "preferred_modality": "tradicional",
        },
    )

    # 2 erros seguidos -> sobe suporte e muda estratégia
    resp1 = await client.post(
        "/api/v1/agent/telemetry",
        json={
            "student_id": "aluno-0-ao-1",
            "events": [
                {"event_type": "QUESTION_ANSWERED", "is_correct": False, "response_time_ms": 35000},
                {"event_type": "QUESTION_ANSWERED", "is_correct": False, "response_time_ms": 38000},
            ],
            "include_audio": False,
        },
    )
    assert resp1.status_code == 200
    assert resp1.json()["ui_adaptations"]["scaffolding_level"] >= 2

    # Inatividade prolongada -> escala para nível 3 (voz-primeiro hands-free)
    resp2 = await client.post(
        "/api/v1/agent/telemetry",
        json={
            "student_id": "aluno-0-ao-1",
            "events": [{"event_type": "INACTIVITY_TIMEOUT", "idle_time_ms": 25000}],
            "include_audio": False,
        },
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["ui_adaptations"]["scaffolding_level"] == 3
    assert data2["ui_adaptations"]["interaction_mode"] == "voz_primeiro"
    assert data2["ui_adaptations"]["auto_listen_after_speech"] is True
    action_types = [a["type"] for a in data2["proactive_intervention"]["frontend_actions"]]
    assert "TOGGLE_MIC" in action_types

    # 3 acertos rápidos consecutivos -> promove autonomia reduzindo suporte de 3 para 2
    resp3 = await client.post(
        "/api/v1/agent/telemetry",
        json={
            "student_id": "aluno-0-ao-1",
            "events": [
                {"event_type": "QUESTION_ANSWERED", "is_correct": True, "response_time_ms": 8000},
                {"event_type": "QUESTION_ANSWERED", "is_correct": True, "response_time_ms": 7500},
                {"event_type": "QUESTION_ANSWERED", "is_correct": True, "response_time_ms": 7000},
            ],
            "include_audio": False,
        },
    )
    assert resp3.status_code == 200
    data3 = resp3.json()
    assert "high_mastery" in data3["detected_symptoms"]
    assert data3["ui_adaptations"]["scaffolding_level"] == 2


@pytest.mark.asyncio
async def test_interact_text_selects_option_and_reuses_session(
    client: httpx.AsyncClient,
) -> None:
    turn1 = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-chat-1",
            "message": "eu acho que é a letra B",
            "ui_context": _sample_ui_context(),
            "include_audio": True,
        },
    )
    assert turn1.status_code == 200
    d1 = turn1.json()
    assert d1["session_id"]
    assert d1["input_modality"] == "text"
    actions_by_type = {a["type"]: a for a in d1["frontend_actions"]}
    assert "SELECT_OPTION" in actions_by_type
    assert actions_by_type["SELECT_OPTION"]["target_id"] == "opt_b"
    assert actions_by_type["SELECT_OPTION"]["requires_confirmation"] is False
    assert actions_by_type["SUBMIT_ANSWER"]["requires_confirmation"] is True

    # Segundo turno confirmando na mesma sessão
    turn2 = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-chat-1",
            "session_id": d1["session_id"],
            "message": "sim, pode confirmar",
            "ui_context": _sample_ui_context(),
            "include_audio": False,
        },
    )
    assert turn2.status_code == 200
    d2 = turn2.json()
    assert d2["session_id"] == d1["session_id"]
    actions_t2 = {a["type"]: a for a in d2["frontend_actions"]}
    assert actions_t2["SUBMIT_ANSWER"]["requires_confirmation"] is False


@pytest.mark.asyncio
async def test_interact_voice_transcribes_and_dispatches_actions(
    client: httpx.AsyncClient,
) -> None:
    payload = {
        "student_id": "aluno-voz-2",
        "ui_context": _sample_ui_context(),
        "language": "pt",
        "include_audio": True,
    }
    resp = await client.post(
        "/api/v1/agent/interact/voice",
        files={
            "audio": (
                "comando.webm",
                b"MOCK_TRANSCRIPT:marca a letra B e confirma",
                "audio/webm",
            )
        },
        data={"payload": json.dumps(payload)},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["input_modality"] == "voice"
    assert data["transcript"] == "marca a letra B e confirma"
    assert data["speech"]["should_speak"] is True
    assert data["speech"]["audio_base64"] is not None
    actions_by_type = {a["type"]: a for a in data["frontend_actions"]}
    assert actions_by_type["SELECT_OPTION"]["target_id"] == "opt_b"
    assert actions_by_type["SUBMIT_ANSWER"]["requires_confirmation"] is False

    # Áudio vazio / inaudível devolve pedido gentil + TOGGLE_MIC sem falhar
    empty_resp = await client.post(
        "/api/v1/agent/interact/voice",
        files={"audio": ("silencio.webm", b"", "audio/webm")},
        data={"payload": json.dumps(payload)},
    )
    assert empty_resp.status_code == 200
    empty_data = empty_resp.json()
    assert empty_data["transcript"] == ""
    assert any(a["type"] == "TOGGLE_MIC" for a in empty_data["frontend_actions"])


@pytest.mark.asyncio
async def test_speak_endpoint_streams_audio_securely(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/agent/speak",
        json={"text": "Vamos ler a atividade juntos com calma.", "speech_rate": 0.9},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("audio/wav")
    assert resp.content[:4] == b"RIFF"


@pytest.mark.asyncio
async def test_react_native_audio_url_delivery_and_m4a_voice_upload(
    client: httpx.AsyncClient,
) -> None:
    # React Native envia .m4a (audio/mp4) e pede JSON leve sem base64 inline (usa audio_url)
    payload = {
        "student_id": "aluno-rn-1",
        "ui_context": _sample_ui_context(),
        "language": "pt",
        "include_audio": True,
        "inline_audio_base64": False,
    }
    resp = await client.post(
        "/api/v1/agent/interact/voice",
        files={
            "audio": (
                "gravacao.m4a",
                b"MOCK_TRANSCRIPT:marca a letra A",
                "audio/mp4",
            )
        },
        data={"payload": json.dumps(payload)},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["transcript"] == "marca a letra A"
    assert data["speech"]["should_speak"] is True
    assert data["speech"]["audio_base64"] is None
    audio_url = data["speech"]["audio_url"]
    assert audio_url is not None
    assert audio_url.startswith("/api/v1/agent/audio/")

    # ExoPlayer/AVPlayer baixa direto via GET /api/v1/agent/audio/{audio_id}
    audio_resp = await client.get(audio_url)
    assert audio_resp.status_code == 200
    assert audio_resp.headers["content-type"].startswith("audio/wav")
    assert audio_resp.headers.get("accept-ranges") == "bytes"
    assert audio_resp.content[:4] == b"RIFF"

    # ID inexistente ou expirado retorna 404
    missing_audio = await client.get("/api/v1/agent/audio/inexistente-123")
    assert missing_audio.status_code == 404


def test_whisper_resolves_react_native_audio_suffixes() -> None:
    assert resolve_audio_suffix("gravacao.m4a", "audio/mp4") == ".m4a"
    assert resolve_audio_suffix("blob", "audio/mp4") == ".m4a"
    assert resolve_audio_suffix("blob", "audio/x-m4a; codecs=mp4a.40.2") == ".m4a"
    assert resolve_audio_suffix("blob", "audio/aac") == ".aac"
    assert resolve_audio_suffix("blob", "audio/3gpp") == ".3gp"
    assert resolve_audio_suffix("blob", "audio/wav") == ".wav"
    assert resolve_audio_suffix("blob", None) == ".m4a"


@pytest.mark.asyncio
async def test_action_sanitization_blocks_disallowed_and_hallucinated_targets() -> None:
    class HallucinatingLLMAdapter:
        async def generate_structured(
            self,
            request: LLMGenerationRequest[TModel],
        ) -> LLMGenerationResult[TModel]:
            output = StructuredLLMOutput(
                assistant_message="Testando validação de segurança.",
                speech_text="Testando validação de segurança.",
                should_speak=False,
                frontend_actions=[
                    LLMFrontendAction(
                        type=FrontendActionType.SELECT_OPTION,
                        target_id="opt_inexistente",
                        confidence=0.99,
                    ),
                    LLMFrontendAction(
                        type=FrontendActionType.EXIT_ACTIVITY,
                        target_id=None,
                        confidence=0.99,
                    ),
                    LLMFrontendAction(
                        type=FrontendActionType.SELECT_OPTION,
                        target_id="opt_b",
                        params=LLMActionParams(label="B"),
                        confidence=0.95,
                    ),
                    LLMFrontendAction(
                        type=FrontendActionType.SUBMIT_ANSWER,
                        target_id="q_04",
                        requires_confirmation=False,
                        confidence=0.60,
                    ),
                ],
            )
            parsed = request.response_schema.model_validate(output.model_dump())
            return LLMGenerationResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                interaction_id="fake-int-1",
                provider="fake:llm",
            )

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ai_adapters] = lambda: AIAdapterBundle(
        llm=HallucinatingLLMAdapter(),
        tts=MockTTSAdapter(),
        stt=MockSTTAdapter(),
        is_mock=True,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        resp = await ac.post(
            "/api/v1/agent/interact",
            json={
                "student_id": "aluno-sec-1",
                "message": "marca a B",
                "ui_context": _sample_ui_context(),
                "include_audio": False,
            },
        )
    await engine.dispose()

    assert resp.status_code == 200
    actions = resp.json()["frontend_actions"]
    # EXIT_ACTIVITY (fora de available_actions) e opt_inexistente (fora de options) são filtrados
    assert len(actions) == 2
    assert actions[0]["type"] == "SELECT_OPTION"
    assert actions[0]["target_id"] == "opt_b"
    assert actions[1]["type"] == "SUBMIT_ANSWER"
    # Confiança 0.60 < 0.90 obriga confirmação por segurança
    assert actions[1]["requires_confirmation"] is True


def test_architectural_boundaries_no_concrete_ai_sdk_in_agent_domain() -> None:
    """Garante fronteiras do Monólito Modular: agent não importa SDKs nem access."""
    project_root = Path(__file__).resolve().parents[1]
    agent_dir = project_root / "app" / "modules" / "agent"
    access_dir = project_root / "app" / "modules" / "access"

    forbidden_in_agent = ("google", "elevenlabs", "faster_whisper", "app.modules.access")
    for py_file in agent_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_in_agent), (
                        f"Import proibido '{alias.name}' em {py_file.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_in_agent), (
                    f"Import proibido '{node.module}' em {py_file.name}"
                )

    forbidden_in_access = ("app.modules.agent", "app.adapters")
    for py_file in access_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_in_access), (
                    f"Acoplamento indevido '{node.module}' em {py_file.name}"
                )


@pytest.mark.asyncio
async def test_speak_prepare_returns_cached_audio_url(client: httpx.AsyncClient) -> None:
    payload = {"text": "Olá! O seu número de hoje é catorze.", "speech_rate": 0.9}

    first = await client.post("/api/v1/agent/speak/prepare", json=payload)
    assert first.status_code == 200
    first_data = first.json()
    assert first_data["should_speak"] is True
    assert first_data["audio_base64"] is None
    assert first_data["audio_url"].startswith("/api/v1/agent/audio/")

    # Segunda chamada com o mesmo texto reutiliza o cache (mesma URL)
    second = await client.post("/api/v1/agent/speak/prepare", json=payload)
    assert second.status_code == 200
    assert second.json()["audio_url"] == first_data["audio_url"]

    # Player nativo busca o áudio diretamente por GET
    audio_resp = await client.get(first_data["audio_url"])
    assert audio_resp.status_code == 200
    assert len(audio_resp.content) > 0


def test_hybrid_tts_enables_layla_when_elevenlabs_key_present() -> None:
    from app.adapters import (
        ElevenLabsTTSAdapter,
        GeminiLLMAdapter,
        MockLLMAdapter,
        MockSTTAdapter,
        WhisperSTTAdapter,
        build_ai_adapters,
    )
    from app.core.config import Settings

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        use_mock_ai=True,
        gemini_api_key="",
        elevenlabs_api_key="sk_test_dummy_key",
        elevenlabs_voice_id="IDtcuDsxYTOIGN7AjCvp",
        elevenlabs_model_id="eleven_v4_turbo",
    )
    bundle = build_ai_adapters(settings)
    assert isinstance(bundle.llm, MockLLMAdapter)
    assert isinstance(bundle.tts, ElevenLabsTTSAdapter)
    assert isinstance(bundle.stt, WhisperSTTAdapter)
    assert bundle.is_mock is False

    # Quando GEMINI_API_KEY está presente, ativa GeminiLLMAdapter automaticamente
    full_hybrid = build_ai_adapters(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            use_mock_ai=True,
            gemini_api_key="AQ.test_dummy_key",
            elevenlabs_api_key="sk_test_dummy_key",
        )
    )
    assert isinstance(full_hybrid.llm, GeminiLLMAdapter)

    # Override explícito permite forçar mocks quando desejado
    forced_mock = build_ai_adapters(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            use_mock_ai=True,
            use_mock_llm=True,
            use_mock_tts=True,
            use_mock_stt=True,
        )
    )
    assert isinstance(forced_mock.llm, MockLLMAdapter)
    assert isinstance(forced_mock.stt, MockSTTAdapter)
    assert forced_mock.is_mock is True


@pytest.mark.asyncio
async def test_interact_voice_student_screen_navigation_and_theme(
    client: httpx.AsyncClient,
) -> None:
    payload = {
        "student_id": "aluno-voz-nav",
        "ui_context": {
            "current_screen": "student_session",
            "available_options": [
                {"id": "experiencia", "label": "experiência", "text": "Experiência ClarIA"},
                {"id": "leitura", "label": "leitura", "text": "Leitura e Compreensão"},
            ],
            "available_actions": [
                "SELECT_OPTION",
                "NAVIGATE",
                "HIGHLIGHT_ELEMENT",
                "REPEAT_AUDIO",
                "REQUEST_HINT",
                "EXIT_ACTIVITY",
                "TOGGLE_MIC",
            ],
            "extra": {"student_name": "Seu José", "is_calibrated": True},
        },
        "language": "pt",
        "include_audio": True,
        "inline_audio_base64": False,
    }

    resp_nav = await client.post(
        "/api/v1/agent/interact/voice",
        files={"audio": ("voz.m4a", b"MOCK_TRANSCRIPT:abrir ajustes", "audio/mp4")},
        data={"payload": json.dumps(payload)},
    )
    assert resp_nav.status_code == 200
    nav_data = resp_nav.json()
    assert nav_data["frontend_actions"][0]["type"] == "NAVIGATE"
    assert nav_data["frontend_actions"][0]["params"]["route"] == "/student/calibration"

    resp_theme = await client.post(
        "/api/v1/agent/interact/voice",
        files={"audio": ("voz.m4a", b"MOCK_TRANSCRIPT:coloca no tema claro", "audio/mp4")},
        data={"payload": json.dumps(payload)},
    )
    assert resp_theme.status_code == 200
    theme_data = resp_theme.json()
    assert theme_data["frontend_actions"][0]["target_id"] == "theme-light"


def test_whisper_pyav_decoder_handles_wav_without_metadata_errors(tmp_path: Path) -> None:
    import wave

    from app.adapters.whisper_adapter import decode_audio_to_float32_16k

    wav_path = tmp_path / "sample.wav"
    with wave.open(str(wav_path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(44100)
        wav_file.writeframes(b"\x00\x00" * 4410)

    audio, duration = decode_audio_to_float32_16k(str(wav_path))
    assert audio.ndim == 1
    assert str(audio.dtype) == "float32"
    assert duration == pytest.approx(0.1, abs=0.02)


def test_fast_ptbr_transcript_correction_and_artifact_filter() -> None:
    from app.adapters.whisper_adapter import correct_fast_ptbr_transcript

    assert correct_fast_ptbr_transcript("oi clareia abrir ajustis") == "oi ClarIA abrir ajustes"
    assert correct_fast_ptbr_transcript("esperiência e tema claru") == "experiência e tema claro"
    assert correct_fast_ptbr_transcript("Legendas pela comunidade Amara.org") == ""


@pytest.mark.asyncio
async def test_interact_voice_returns_evaluated_corrected_transcript() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    class _CorrectingLLM:
        async def generate_structured(
            self, request: LLMGenerationRequest[TModel]
        ) -> LLMGenerationResult[TModel]:
            out = StructuredLLMOutput(
                corrected_transcript="Oi, ClarIA! Abre os ajustes para mim.",
                assistant_message="Claro! Vou abrir os ajustes agora.",
                speech_text="Claro! Vou abrir os ajustes agora.",
                should_speak=True,
                frontend_actions=[
                    LLMFrontendAction(
                        type=FrontendActionType.NAVIGATE,
                        target_id="adjust",
                        params=LLMActionParams(route="/student/calibration"),
                        confidence=0.98,
                    )
                ],
            )
            return LLMGenerationResult(
                parsed=request.response_schema.model_validate(out.model_dump()),
                raw_text=out.model_dump_json(),
                interaction_id="int-corr-1",
                provider="test:correcting-llm",
            )

    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with sf() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ai_adapters] = lambda: AIAdapterBundle(
        llm=_CorrectingLLM(),
        tts=MockTTSAdapter(),
        stt=MockSTTAdapter(),
        is_mock=False,
    )

    payload = {
        "student_id": "aluno-corr-1",
        "ui_context": {
            "current_screen": "student_session",
            "available_actions": ["NAVIGATE", "TOGGLE_MIC"],
        },
        "include_audio": False,
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as ac:
        audio_bytes = b"MOCK_TRANSCRIPT:oi clareia abre os ajustis"
        resp = await ac.post(
            "/api/v1/agent/interact/voice",
            files={"audio": ("voz.m4a", audio_bytes, "audio/mp4")},
            data={"payload": json.dumps(payload)},
        )
    await engine.dispose()

    assert resp.status_code == 200
    data = resp.json()
    assert data["raw_transcript"] == "oi clareia abre os ajustis"
    assert data["corrected_transcript"] == "Oi, ClarIA! Abre os ajustes para mim."
    assert data["transcript"] == "Oi, ClarIA! Abre os ajustes para mim."


@pytest.mark.asyncio
async def test_calibration_respects_explicit_auto_read_aloud_false_and_set_preference(
    client: httpx.AsyncClient,
) -> None:
    cal = await client.post(
        "/api/v1/agent/calibrate",
        json={
            "student_id": "aluno-silencio-1",
            "literacy_level": "intermediario",
            "preferred_modality": "voz_primeiro",
            "auto_read_aloud": False,
            "include_audio": False,
        },
    )
    assert cal.status_code == 200
    cal_data = cal.json()
    assert cal_data["ui_adaptations"]["auto_read_aloud"] is False
    assert cal_data["speech"]["should_speak"] is False

    payload = {
        "student_id": "aluno-silencio-1",
        "ui_context": {
            "current_screen": "student_session",
            "available_actions": ["NAVIGATE", "SET_PREFERENCE", "TOGGLE_MIC"],
            "extra": {"student_name": "Seu José", "active_preferences": ["ouvir", "falar"]},
        },
        "include_audio": False,
    }
    resp = await client.post(
        "/api/v1/agent/interact/voice",
        files={
            "audio": (
                "voz.m4a",
                b"MOCK_TRANSCRIPT:desativa o ouvir e aumenta a letra",
                "audio/mp4",
            )
        },
        data={"payload": json.dumps(payload)},
    )
    assert resp.status_code == 200
    actions = resp.json()["frontend_actions"]
    prefs = {
        (a["target_id"], a["params"].get("enabled"))
        for a in actions
        if a["type"] == "SET_PREFERENCE"
    }
    assert ("ouvir", False) in prefs
    assert ("ler-maior", True) in prefs


@pytest.mark.asyncio
async def test_elevenlabs_adapter_v4_turbo_cascade_and_disk_cache(tmp_path: Path) -> None:
    from app.adapters.elevenlabs_adapter import ElevenLabsTTSAdapter

    calls: list[dict[str, object]] = []

    class _FakeTextToSpeech:
        def convert(self, **kwargs: object):
            calls.append(dict(kwargs))
            model_id = kwargs["model_id"]

            async def _gen():
                if model_id == "eleven_v4_turbo":
                    raise RuntimeError("HTTP 422 model unavailable")
                yield b"ID3-fake-mp3-chunk-1"
                yield b"-chunk-2"

            return _gen()

    class _FakeClient:
        text_to_speech = _FakeTextToSpeech()

    cache_dir = tmp_path / ".cache" / "audio"
    adapter = ElevenLabsTTSAdapter(
        api_key="sk_test_fake",
        cache_dir=cache_dir,
    )
    adapter._client = _FakeClient()  # type: ignore[assignment]

    # 1ª chamada: tenta eleven_v4_turbo (falha), cai em cascata para eleven_flash_v2_5 e grava MP3
    first = await adapter.synthesize("  Olá,   Dona Maria! Bem-vinda à ClarIA da EJA.")
    assert first.audio_bytes == b"ID3-fake-mp3-chunk-1-chunk-2"
    assert first.voice_id == "IDtcuDsxYTOIGN7AjCvp"
    assert first.provider == "elevenlabs:eleven_flash_v2_5"
    assert [c["model_id"] for c in calls] == ["eleven_v4_turbo", "eleven_flash_v2_5"]
    assert calls[0]["text"] == "Olá, Dona Maria! Bem-vinda à Claríia da Éja."
    assert calls[0]["language_code"] == "pt"
    assert calls[0]["apply_text_normalization"] == "on"
    assert isinstance(calls[0]["previous_text"], str)
    assert calls[0]["voice_settings"].speed == pytest.approx(0.96)  # type: ignore[union-attr]
    assert len(list(cache_dir.glob("*.mp3"))) == 1

    # 2ª chamada (mesmo texto normalizado em nova instância): lê direto do disco sem chamar API
    fresh_adapter = ElevenLabsTTSAdapter(
        api_key="sk_test_fake",
        cache_dir=cache_dir,
    )
    fresh_adapter._client = _FakeClient()  # type: ignore[assignment]
    second = await fresh_adapter.synthesize("olá, dona maria! bem-vinda à claria da eja.")
    assert second.audio_bytes == first.audio_bytes
    assert second.provider == "elevenlabs:eleven_flash_v2_5:disk-cache"
    assert len(calls) == 2  # nenhuma nova chamada HTTP à ElevenLabs


@pytest.mark.asyncio
async def test_alphabet_validation_allows_safe_words_and_blocks_illicit_or_obfuscated_terms(
    client: httpx.AsyncClient,
) -> None:
    # 1. Letra isolada com fonética PT-BR (incluindo ç)
    letter_resp = await client.post("/api/v1/agent/alphabet/validate", json={"text": "ç"})
    assert letter_resp.status_code == 200
    letter_data = letter_resp.json()
    assert letter_data["allowed"] is True
    assert letter_data["kind"] == "letter"
    assert letter_data["display_text"] == "Ç"
    assert letter_data["phonetic_letter"] == "cê cedilha"

    # 2. Palavras cotidianas e palavras com falsos positivos clássicos (Scunthorpe)
    for safe_word in ("casa", "Abacaxi", "computador", "educação", "óculos", "sexta", "faca"):
        resp = await client.post("/api/v1/agent/alphabet/validate", json={"text": safe_word})
        assert resp.status_code == 200
        body = resp.json()
        assert body["allowed"] is True, f"Palavra segura bloqueada indevidamente: {safe_word}"
        assert body["kind"] == "word"
        assert len(body["spelling"]) == len(body["display_text"])

    # 3. Palavrões, drogas ilícitas, violência e tentativas de ofuscação (leetspeak/separadores)
    blocked_terms = (
        "porra",
        "p0rr4",
        "p.o.r.r.a",
        "pooooorra",
        "c@r@lho",
        "maconha",
        "c0c41n4",
        "traficante",
        "suicídio",
        "foda-se",
        "fdp",
    )
    for bad_term in blocked_terms:
        resp = await client.post("/api/v1/agent/alphabet/validate", json={"text": bad_term})
        assert resp.status_code == 200
        body = resp.json()
        assert body["allowed"] is False, f"Termo ilícito deveria ser bloqueado: {bad_term}"
        assert body["reason_code"] == "blocked_content"
        assert body["display_text"] == ""
        assert body["spelling"] == []

    # 4. Formato inválido (URL ou números)
    invalid_resp = await client.post(
        "/api/v1/agent/alphabet/validate", json={"text": "https://site.com"}
    )
    assert invalid_resp.status_code == 200
    assert invalid_resp.json()["allowed"] is False
    assert invalid_resp.json()["reason_code"] == "invalid_format"


@pytest.mark.asyncio
async def test_alphabet_screen_agent_actions_stay_in_context_and_moderate_voice_words(
    client: httpx.AsyncClient,
) -> None:
    alphabet_context = {
        "current_screen": "student_alphabet",
        "available_options": [
            {"id": "vowels", "label": "vogais", "text": "As cinco vogais"},
            {"id": "custom-input", "label": "palavra", "text": "Digitar letra ou palavra"},
        ],
        "available_actions": [
            "ACTIVITY_ACTION",
            "SELECT_OPTION",
            "NAVIGATE",
            "SET_PREFERENCE",
            "REPEAT_AUDIO",
            "TOGGLE_MIC",
        ],
        "extra": {
            "student_name": "Dona Maria",
            "subview": "letters",
            "selected_letter": "A",
            "active_word": "",
        },
    }

    # 1. "Me ensina as vogais" deve emitir ACTIVITY_ACTION(teach_vowels), NUNCA SET_PREFERENCE
    vowels_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-alfabeto-1",
            "message": "me ensina as vogais",
            "ui_context": alphabet_context,
            "include_audio": False,
        },
    )
    assert vowels_resp.status_code == 200
    vowels_actions = vowels_resp.json()["frontend_actions"]
    assert not any(a["type"] == "SET_PREFERENCE" for a in vowels_actions)
    assert any(
        a["type"] == "ACTIVITY_ACTION" and a["params"].get("command") == "teach_vowels"
        for a in vowels_actions
    )

    # 2. "Quero conhecer a letra M" abre a letra M diretamente
    letter_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-alfabeto-1",
            "message": "quero conhecer a letra M",
            "ui_context": alphabet_context,
            "include_audio": False,
        },
    )
    assert letter_resp.status_code == 200
    letter_actions = letter_resp.json()["frontend_actions"]
    assert any(
        a["type"] == "ACTIVITY_ACTION"
        and a["params"].get("command") == "open_letter"
        and a["params"].get("letter") == "M"
        for a in letter_actions
    )

    # 3. "Quero conhecer a palavra escola" emite spell_word com Escola
    word_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-alfabeto-1",
            "message": "quero conhecer a palavra escola",
            "ui_context": alphabet_context,
            "include_audio": False,
        },
    )
    assert word_resp.status_code == 200
    word_actions = word_resp.json()["frontend_actions"]
    assert any(
        a["type"] == "ACTIVITY_ACTION"
        and a["params"].get("command") == "spell_word"
        and a["params"].get("word") == "Escola"
        for a in word_actions
    )

    # 4. Palavra ilícita via comando de voz é bloqueada no servidor (nenhuma ACTIVITY_ACTION)
    blocked_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-alfabeto-1",
            "message": "soletra porra",
            "ui_context": alphabet_context,
            "include_audio": False,
        },
    )
    assert blocked_resp.status_code == 200
    blocked_body = blocked_resp.json()
    assert not any(a["type"] == "ACTIVITY_ACTION" for a in blocked_body["frontend_actions"])
    assert "não pode ser usada" in blocked_body["assistant_message"].lower()


@pytest.mark.asyncio
async def test_elevenlabs_isolated_vowel_uses_crisp_neutral_profile(tmp_path: Path) -> None:
    """Garante que vogais isoladas nunca saem como interjeições arrastadas ('ah'/'oh')."""
    from app.adapters.elevenlabs_adapter import ElevenLabsTTSAdapter

    calls: list[dict[str, object]] = []

    class _FakeTTS:
        def convert(self, **kwargs: object):
            calls.append(dict(kwargs))

            async def _gen():
                yield b"ID3-crisp-letter"

            return _gen()

    class _FakeClient:
        text_to_speech = _FakeTTS()

    adapter = ElevenLabsTTSAdapter(
        api_key="sk_test_fake",
        cache_dir=tmp_path / ".cache" / "audio",
    )
    adapter._client = _FakeClient()  # type: ignore[assignment]

    await adapter.synthesize("ah", speech_rate=0.82)
    await adapter.synthesize("ó.", speech_rate=0.82)

    assert calls[0]["text"] == "Á."
    assert calls[0]["voice_settings"].stability == pytest.approx(0.92)  # type: ignore[union-attr]
    assert calls[0]["voice_settings"].style == pytest.approx(0.0)  # type: ignore[union-attr]
    assert calls[0]["voice_settings"].speed == pytest.approx(1.0)  # type: ignore[union-attr]
    assert isinstance(calls[0]["next_text"], str)

    assert calls[1]["text"] == "Ó."
    assert calls[1]["voice_settings"].stability == pytest.approx(0.92)  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_reading_screen_agent_actions_stay_in_context(
    client: httpx.AsyncClient,
) -> None:
    reading_context = {
        "current_screen": "student_reading",
        "question_id": "reading_1",
        "question_prompt": "O que o morador precisa levar para participar da campanha no sábado?",
        "available_options": [
            {"id": "opt_A", "label": "A", "text": "Comprovante de residência e título de eleitor."},
            {"id": "opt_B", "label": "B", "text": "Documento com foto e cartão do SUS."},
            {"id": "opt_C", "label": "C", "text": "Carteira de trabalho e certidão de nascimento."},
            {"id": "opt_D", "label": "D", "text": "Apenas o cartão de vacinação antigo."},
        ],
        "available_actions": [
            "ACTIVITY_ACTION",
            "SELECT_OPTION",
            "SUBMIT_ANSWER",
            "NEXT_QUESTION",
            "PREVIOUS_QUESTION",
            "REQUEST_HINT",
            "REPEAT_AUDIO",
            "NAVIGATE",
            "SET_PREFERENCE",
            "TOGGLE_MIC",
        ],
        "extra": {
            "student_name": "Seu José",
            "question_number": 1,
            "total_questions": 5,
            "simplified_mode": False,
            "chunk_mode": False,
            "focus_mode": False,
        },
    }

    # 1. "Lê o texto pra mim" emite ACTIVITY_ACTION(read_text), NUNCA SET_PREFERENCE
    read_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-leitura-1",
            "message": "lê o texto pra mim",
            "ui_context": reading_context,
            "include_audio": False,
        },
    )
    assert read_resp.status_code == 200
    read_actions = read_resp.json()["frontend_actions"]
    assert not any(a["type"] == "SET_PREFERENCE" for a in read_actions)
    assert any(
        a["type"] == "ACTIVITY_ACTION" and a["params"].get("command") == "read_text"
        for a in read_actions
    )

    # 2. "Simplifica o texto" emite toggle_simplified=True
    simp_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-leitura-1",
            "message": "simplifica o texto",
            "ui_context": reading_context,
            "include_audio": False,
        },
    )
    assert simp_resp.status_code == 200
    assert any(
        a["type"] == "ACTIVITY_ACTION"
        and a["params"].get("command") == "toggle_simplified"
        and a["params"].get("enabled") is True
        for a in simp_resp.json()["frontend_actions"]
    )

    # 3. "Marca a letra B e confirma" emite SELECT_OPTION(opt_B) + SUBMIT_ANSWER
    ans_resp = await client.post(
        "/api/v1/agent/interact",
        json={
            "student_id": "aluno-leitura-1",
            "message": "marca a letra B e confirma",
            "ui_context": reading_context,
            "include_audio": False,
        },
    )
    assert ans_resp.status_code == 200
    ans_actions = ans_resp.json()["frontend_actions"]
    assert any(
        a["type"] == "SELECT_OPTION" and a["target_id"] == "opt_B" for a in ans_actions
    )
    assert any(a["type"] == "SUBMIT_ANSWER" for a in ans_actions)


def test_prompt_adapts_to_fundamental_eja_and_accessibility_signals() -> None:
    """Prompt v1.3.0 adapta tom para Ensino Fundamental vs EJA e necessidades de acessibilidade."""
    from app.core.config import Settings
    from app.modules.agent.prompts import build_system_instruction
    from app.modules.agent.schemas import (
        InputModality,
        InteractionMode,
        LiteracyLevel,
        PedagogicStrategy,
        TextComplexity,
        UIAdaptations,
    )

    adaptations = UIAdaptations(
        interaction_mode=InteractionMode.HIBRIDO,
        scaffolding_level=2,
        font_scale=1.15,
        high_contrast=False,
        simplified_layout=True,
        auto_read_aloud=True,
        auto_listen_after_speech=True,
        speech_rate=0.95,
        text_complexity=TextComplexity.SIMPLES,
    )
    fund_prompt = build_system_instruction(
        adaptations=adaptations,
        strategy=PedagogicStrategy.STEP_BY_STEP,
        literacy_level=LiteracyLevel.INICIANTE,
        learning_goal="Aprender sílabas e leitura",
        input_modality=InputModality.VOICE,
        audience_profile="fundamental",
        age_group="6–10",
        difficulties=["TEA (Autismo)", "TDAH", "Baixa visão"],
    )
    assert "Ensino Fundamental" in fund_prompt
    assert "TEA/Autismo" in fund_prompt
    assert "TDAH" in fund_prompt
    assert "Baixa visão" in fund_prompt

    eja_prompt = build_system_instruction(
        adaptations=adaptations,
        strategy=PedagogicStrategy.DIRECT,
        literacy_level=LiteracyLevel.INTERMEDIARIO,
        learning_goal=None,
        input_modality=InputModality.TEXT,
        audience_profile="eja",
        age_group="30–59",
        difficulties=["Dificuldade motora"],
    )
    assert "Educação de Jovens e Adultos (EJA)" in eja_prompt
    assert "NUNCA use tom infantilizado" in eja_prompt
    assert "Dificuldade motora" in eja_prompt

    prod_settings = Settings(app_env="production")
    assert prod_settings.should_seed_demo_data is False
    assert prod_settings.should_expose_docs is False
