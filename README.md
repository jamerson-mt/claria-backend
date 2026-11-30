# ClarIA Backend (`claria-backend`)

Backend da plataforma educacional adaptativa **ClarIA**, estruturado em **Python 3.12+**, **FastAPI**, **SQLAlchemy assíncrono (SQLite WAL)** e padrão de **Monólito Modular** com **Padrão Adapter** para IA híbrida (**Gemini**, **ElevenLabs** e **Faster-Whisper**).

---

## Como Rodar Rapidamente

### Opção 1 — Junto com o App via Docker Compose (recomendado para a equipe)

Com as pastas `claria-backend/` e `claria-app/` lado a lado e o **Docker Desktop** aberto:

```bash
cd ../claria-app
docker compose up --build
```

- **App ClarIA:** `http://localhost:8080`
- **Healthcheck / Adapters ativos:** `http://localhost:8000/health`
- **Swagger (Docs):** `http://localhost:8000/docs`

> Para instruções completas de teste (contas demo, roteiro Aluno + Professor + Voz e troubleshooting), consulte o guia principal em `../claria-app/README.md`.

### Opção 2 — Apenas o Backend no Docker

```bash
docker build -t claria-backend .
docker run --rm -p 8000:8000 --env-file .env claria-backend
```

### Opção 3 — Desenvolvimento Local com `uv`

1. Copie `.env.example` para `.env` (opcional — sem chaves de API, roda em modo demonstração/híbrido):
   ```bash
   cp .env.example .env
   ```
2. Instale dependências e suba o servidor:
   ```bash
   uv sync
   uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

---

## Variáveis de Ambiente (`.env`)

| Variável | Obrigatória? | Descrição |
| --- | --- | --- |
| `APP_ENV` | Não | Ambiente (`development`, `staging`, `production`) |
| `DATABASE_URL` | Não | Padrão local `sqlite+aiosqlite:///./claria.db` (no Docker: `/app/data/claria.db`) |
| `USE_MOCK_AI` | Não | Fallback offline quando chaves de IA não estão definidas |
| `GEMINI_API_KEY` | Opcional | Ativa o agente LLM real (`gemini-3.5-flash-lite` via Interactions API) |
| `ELEVENLABS_API_KEY` | Opcional | Ativa síntese neural da voz **Layla** (`eleven_v4_turbo`) com cache em disco |
| `WHISPER_MODEL` | Não | Modelo STT local via `faster-whisper` (padrão `base`, CPU `int8`) |

---

## Estrutura de Pastas e Arquitetura

```text
claria-backend/
├── pyproject.toml
├── uv.lock
├── .env.example
├── .dockerignore
├── Dockerfile
├── app/
│   ├── main.py               # FastAPI + lifespan (init_db + seed demo) + /health
│   ├── core/
│   │   ├── config.py         # Settings tipadas (pydantic-settings)
│   │   └── database.py       # Engine assíncrona SQLite WAL + busy_timeout
│   ├── modules/
│   │   ├── access/           # Gestão escolar, turmas, matrículas e pareamento (isolado da IA)
│   │   └── agent/            # Calibragem, ciclo MAPE-K, comandos de voz e TTS/STT
│   └── adapters/             # Interfaces + Mock, Gemini, ElevenLabs e Faster-Whisper
└── tests/
    ├── test_access.py
    └── test_agent.py
```

### Fronteiras Arquiteturais (verificadas por teste)
- **`app/modules/access/`:** 100% isolado de `agent` e `adapters` — garante que chamada e pareamento funcionem mesmo offline ou sem IA.
- **`app/modules/agent/`:** depende apenas dos contratos em `app/adapters/interfaces.py`, nunca diretamente dos SDKs de IA.

---

## Testes e Qualidade

```bash
uv run pytest
uv run ruff check app tests
```
