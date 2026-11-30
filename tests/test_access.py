"""Testes unitários e de integração do módulo Access (pareamento, turmas, alunos e presença)."""

import ast
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.access.models  # noqa: F401
from app.core.database import Base, get_db
from app.main import create_app
from app.modules.access.service import seed_default_data


@pytest_asyncio.fixture
async def access_client() -> AsyncIterator[httpx.AsyncClient]:
    """Cria instância FastAPI isolada em SQLite em memória já populada com seed inicial."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with session_factory() as seed_session:
        await seed_default_data(seed_session)

    app = create_app()

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    await engine.dispose()


async def _login_headers(
    client: httpx.AsyncClient, email: str, password: str = "claria123"
) -> dict[str, str]:
    response = await client.post(
        "/api/v1/access/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_access_architectural_boundary_no_agent_or_adapters_imports() -> None:
    """Garante que o módulo Access permanece 100% isolado de Agent e Adapters de IA."""
    access_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "access"
    forbidden_prefixes = ("app.modules.agent", "app.adapters")

    for py_file in access_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (
                        f"Import proibido '{alias.name}' em {py_file.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), (
                    f"Import proibido '{node.module}' em {py_file.name}"
                )


@pytest.mark.asyncio
async def test_auth_login_me_role_guard_and_logout(access_client: httpx.AsyncClient) -> None:
    # Login inválido
    bad = await access_client.post(
        "/api/v1/access/auth/login",
        json={"email": "professora@claria.edu.br", "password": "errada"},
    )
    assert bad.status_code == 401

    # Professora tentando entrar com expected_role=admin
    forbidden = await access_client.post(
        "/api/v1/access/auth/login",
        json={
            "email": "professora@claria.edu.br",
            "password": "claria123",
            "expected_role": "admin",
        },
    )
    assert forbidden.status_code == 403

    # Login válido da professora
    headers = await _login_headers(access_client, "professora@claria.edu.br")
    me = await access_client.get("/api/v1/access/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "teacher"

    # Professora não acessa overview de admin
    admin_attempt = await access_client.get("/api/v1/access/admin/overview", headers=headers)
    assert admin_attempt.status_code == 403

    # Logout invalida o token
    logout = await access_client.post("/api/v1/access/auth/logout", headers=headers)
    assert logout.status_code == 204
    after_logout = await access_client.get("/api/v1/access/auth/me", headers=headers)
    assert after_logout.status_code == 401


@pytest.mark.asyncio
async def test_teacher_sees_only_assigned_classrooms(access_client: httpx.AsyncClient) -> None:
    mariana_headers = await _login_headers(access_client, "professora@claria.edu.br")
    rafael_headers = await _login_headers(access_client, "professor@claria.edu.br")

    mariana_classes = await access_client.get(
        "/api/v1/access/teacher/classrooms", headers=mariana_headers
    )
    assert mariana_classes.status_code == 200
    assert len(mariana_classes.json()) == 2

    rafael_classes = await access_client.get(
        "/api/v1/access/teacher/classrooms", headers=rafael_headers
    )
    assert rafael_classes.status_code == 200
    assert [c["id"] for c in rafael_classes.json()] == ["turma-eja-b"]

    # Rafael não tem acesso à Turma A
    denied = await access_client.get(
        "/api/v1/access/classrooms/turma-eja-a/live", headers=rafael_headers
    )
    assert denied.status_code == 403


@pytest.mark.asyncio
async def test_full_realtime_pairing_calibration_and_unpair_code_rotation(
    access_client: httpx.AsyncClient,
) -> None:
    # 1. Tablet descobre turmas públicas e se registra na Turma A
    pub = await access_client.get("/api/v1/access/public/classrooms")
    assert pub.status_code == 200
    assert any(c["id"] == "turma-eja-a" for c in pub.json())

    reg = await access_client.post(
        "/api/v1/access/tablets/register",
        json={"device_id": "tablet-sala-01", "classroom_id": "turma-eja-a"},
    )
    assert reg.status_code == 200
    tablet = reg.json()
    assert tablet["status"] == "waiting"
    assert tablet["code"] == "14"
    first_pairing_id = tablet["pairing_id"]

    # Re-registro do mesmo device na mesma turma preserva o código 14
    reg_again = await access_client.post(
        "/api/v1/access/tablets/register",
        json={"device_id": "tablet-sala-01", "classroom_id": "turma-eja-a"},
    )
    assert reg_again.json()["code"] == "14"
    assert reg_again.json()["pairing_id"] == first_pairing_id

    # 2. Professora vê tablet 14 aguardando e libera para Dona Maria
    prof_headers = await _login_headers(access_client, "professora@claria.edu.br")
    live = await access_client.get(
        "/api/v1/access/classrooms/turma-eja-a/live", headers=prof_headers
    )
    assert live.status_code == 200
    live_data = live.json()
    assert live_data["present_count"] == 0
    assert [t["code"] for t in live_data["waiting_tablets"]] == ["14"]

    paired = await access_client.post(
        "/api/v1/access/classrooms/turma-eja-a/pair",
        headers=prof_headers,
        json={"pairing_id": first_pairing_id, "student_id": "dona-maria"},
    )
    assert paired.status_code == 200
    paired_data = paired.json()
    assert paired_data["present_count"] == 1
    assert paired_data["waiting_tablets"] == []

    # 3. Tablet consulta status e descobre que foi liberado para Dona Maria
    status_resp = await access_client.get(f"/api/v1/access/tablets/{first_pairing_id}/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["status"] == "paired"
    assert status_data["student"]["preferred_name"] == "Dona Maria"
    assert status_data["student"]["calibrated"] is False

    # 4. Dona Maria conclui calibragem inicial no tablet
    cal_sync = await access_client.post(
        "/api/v1/access/students/dona-maria/calibration",
        json={"preferences": ["ouvir", "ler-maior"], "calibrated": True},
    )
    assert cal_sync.status_code == 200
    assert cal_sync.json()["calibrated"] is True
    assert cal_sync.json()["preferences"] == ["ouvir", "ler-maior"]

    # 5. Professora adiciona/edita dificuldades da Dona Maria
    diff_resp = await access_client.patch(
        "/api/v1/access/classrooms/turma-eja-a/students/dona-maria/difficulties",
        headers=prof_headers,
        json={"difficulties": ["Baixa visão", "Prefere áudio", "Ritmo pausado"]},
    )
    assert diff_resp.status_code == 200
    assert diff_resp.json()["difficulties"] == ["Baixa visão", "Prefere áudio", "Ritmo pausado"]

    # 6. Professora desvincula Dona Maria -> tablet recebe novo código automaticamente
    unpaired = await access_client.post(
        "/api/v1/access/classrooms/turma-eja-a/unpair",
        headers=prof_headers,
        json={"student_id": "dona-maria"},
    )
    assert unpaired.status_code == 200
    unpaired_data = unpaired.json()
    assert unpaired_data["present_count"] == 0
    assert len(unpaired_data["waiting_tablets"]) == 1
    new_code = unpaired_data["waiting_tablets"][0]["code"]
    assert new_code != "14"

    # Tablet consultando pelo pairing_id antigo recebe automaticamente o novo código
    rotated = await access_client.get(f"/api/v1/access/tablets/{first_pairing_id}/status")
    assert rotated.status_code == 200
    assert rotated.json()["status"] == "waiting"
    assert rotated.json()["code"] == new_code
    assert rotated.json()["student"] is None


@pytest.mark.asyncio
async def test_student_self_release_ends_number_and_rotates_on_next_register(
    access_client: httpx.AsyncClient,
) -> None:
    prof_headers = await _login_headers(access_client, "professora@claria.edu.br")

    reg = await access_client.post(
        "/api/v1/access/tablets/register",
        json={"device_id": "tablet-self-unlink", "classroom_id": "turma-eja-a"},
    )
    assert reg.status_code == 200
    pairing_id = reg.json()["pairing_id"]
    first_code = reg.json()["code"]

    paired = await access_client.post(
        "/api/v1/access/classrooms/turma-eja-a/pair",
        headers=prof_headers,
        json={"pairing_id": pairing_id, "student_id": "ana-lucia"},
    )
    assert paired.status_code == 200
    assert paired.json()["present_count"] == 1

    # Própria aluna desvincula a conta encerrando o número
    release = await access_client.post(f"/api/v1/access/tablets/{pairing_id}/release")
    assert release.status_code == 204

    # Professora já vê a aluna fora da presença e o número encerrado
    live = await access_client.get(
        "/api/v1/access/classrooms/turma-eja-a/live", headers=prof_headers
    )
    assert live.status_code == 200
    assert live.json()["present_count"] == 0
    assert live.json()["waiting_tablets"] == []

    # Próximo registro do mesmo tablet recebe um número novo diferente do encerrado
    reg_next = await access_client.post(
        "/api/v1/access/tablets/register",
        json={"device_id": "tablet-self-unlink", "classroom_id": "turma-eja-a"},
    )
    assert reg_next.status_code == 200
    assert reg_next.json()["status"] == "waiting"
    assert reg_next.json()["code"] != first_code


@pytest.mark.asyncio
async def test_admin_mvp_creates_teacher_classroom_and_enrolls_student(
    access_client: httpx.AsyncClient,
) -> None:
    admin_headers = await _login_headers(access_client, "gestor@claria.edu.br")

    overview = await access_client.get("/api/v1/access/admin/overview", headers=admin_headers)
    assert overview.status_code == 200
    assert overview.json()["total_classrooms"] == 2
    assert overview.json()["total_students"] == 6

    # Cadastrar nova professora
    new_teacher = await access_client.post(
        "/api/v1/access/admin/teachers",
        headers=admin_headers,
        json={
            "name": "Prof. Helena Souza",
            "email": "helena@claria.edu.br",
            "password": "senha123",
        },
    )
    assert new_teacher.status_code == 201
    helena_id = new_teacher.json()["id"]

    # Criar nova turma já vinculada à nova professora
    new_class = await access_client.post(
        "/api/v1/access/admin/classrooms",
        headers=admin_headers,
        json={
            "name": "EJA — Turma C (Manhã)",
            "shift": "manha",
            "code": "EJA-C",
            "teacher_ids": [helena_id],
        },
    )
    assert new_class.status_code == 201
    class_id = new_class.json()["id"]

    # Matricular aluno na nova turma
    enrolled = await access_client.post(
        f"/api/v1/access/admin/classrooms/{class_id}/students",
        headers=admin_headers,
        json={
            "preferred_name": "Dona Tereza",
            "full_name": "Tereza Cristina Nogueira",
            "age_group": "60+",
            "difficulties": ["Baixa visão", "Não alfabetizado"],
        },
    )
    assert enrolled.status_code == 201
    assert enrolled.json()["preferred_name"] == "Dona Tereza"

    # Nova professora faz login e vê apenas a turma recém-criada com Dona Tereza matriculada
    helena_headers = await _login_headers(access_client, "helena@claria.edu.br", "senha123")
    helena_classes = await access_client.get(
        "/api/v1/access/teacher/classrooms", headers=helena_headers
    )
    assert helena_classes.status_code == 200
    assert len(helena_classes.json()) == 1
    assert helena_classes.json()[0]["id"] == class_id

    live = await access_client.get(
        f"/api/v1/access/classrooms/{class_id}/live", headers=helena_headers
    )
    assert live.status_code == 200
    assert [s["preferred_name"] for s in live.json()["students"]] == ["Dona Tereza"]
