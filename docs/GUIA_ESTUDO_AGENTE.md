# Guia de Estudo e Domínio Técnico — Agente ClarIA

> [!TIP]
> **Filosofia deste guia:** você não precisa estudar "Python inteiro" nem "IA inteira" antes de participar do código. O seu próprio repositório `claria-backend` é o laboratório. Cada módulo abaixo liga um conceito técnico diretamente às linhas exatas do seu projeto — e o `pytest` funciona como rede de segurança para você mexer sem medo de quebrar nada.

---

## 1. O "GPS" do Agente ClarIA (Jornada de uma Requisição)

Quando o aluno fala no app **React Native** (*"marca a letra B"*), o pedido atravessa exatamente esta estrada dentro do backend:

```mermaid
flowchart TD
    RN["App React Native (envia audio.m4a + ui_context + telemetria)"]
    R["1. router.py (recebe HTTP e valida payload)"]
    S["2. schemas.py (garante o contrato JSON de entrada)"]
    W["3. whisper_adapter.py (transcreve voz local em PT-BR)"]
    SVC["4. pedagogic_service.py (orquestra todo o turno)"]
    MK["5. mapek_engine.py (Monitor-Analyze-Plan-Execute)"]
    DB["6. models.py + database.py (salva perfil, sessao e telemetria)"]
    PR["7. prompts.py (monta regras EJA + ui_context)"]
    GM["8. gemini_adapter.py (gera JSON rigido via Structured Output)"]
    SAN["9. pedagogic_service.py (filtra acoes invalidas ou inseguras)"]
    EL["10. elevenlabs_adapter.py (gera MP3 e guarda no cache TTL)"]
    OUT["11. JSON final volta ao React Native (ui_adaptations + frontend_actions + speech.audio_url)"]

    RN --> R --> S --> SVC
    SVC --> W --> SVC
    SVC --> MK <--> DB
    SVC --> PR --> GM --> SAN --> EL --> OUT --> RN
```

> [!IMPORTANT]
> **Guarde esta ideia central:** o Agente ClarIA é **híbrido**. Quem decide *como a tela se adapta* é código determinístico que **você controla** ([mapek_engine.py](../app/modules/agent/mapek_engine.py)). O LLM ([gemini_adapter.py](../app/adapters/gemini_adapter.py)) entra para **entender linguagem natural e responder pedagogicamente dentro de regras fechadas**.

---

## 2. Trilha de Estudo em 6 Módulos

Estude **1 módulo por vez**, abrindo os arquivos indicados ao lado enquanto lê.

---

### Módulo 1 — A Porta de Entrada e os Contratos (FastAPI + Pydantic)

- **O que resolve na ClarIA:** expõe as rotas que o app React Native chama e valida automaticamente os dados que entram e saem (impedindo erros silenciosos).
- **O que estudar (1 a 2 horas):**
  1. `async def` e `await` em Python (por que servidores web usam código assíncrono para não travar enquanto esperam rede/banco/IA).
  2. Rotas FastAPI (`@router.post`, `@router.get`, `HTTPException`, `UploadFile`, `Depends`).
  3. Validação de dados com `BaseModel`, `Field` e `StrEnum` do Pydantic v2.
- **Onde ler no seu código:**
  - [main.py](../app/main.py) — como a aplicação nasce (`create_app`, `lifespan`, `CORSMiddleware`, `/health`).
  - [router.py](../app/modules/agent/router.py#L58-L195) — os 7 endpoints do agente (`/calibrate`, `/profile/{student_id}`, `/telemetry`, `/interact`, `/interact/voice`, `/audio/{audio_id}`, `/speak`).
  - [schemas.py](../app/modules/agent/schemas.py#L80-L190) — `UIContext`, `UIAdaptations`, `FrontendAction`, `StructuredLLMOutput` e `SpeechPayload`.
- **Você dominou este módulo quando conseguir responder:**
  - *Por que o endpoint `/interact/voice` recebe `audio: UploadFile` + `payload: str = Form(...)` em vez de um JSON comum?*
  - *O que acontece automaticamente se o React Native enviar `font_scale: 5.0` no `/calibrate`?*

---

### Módulo 2 — O Cérebro Determinístico do Agente (Ciclo MAPE-K)

> [!NOTE]
> Este é o arquivo mais estratégico para você colocar as mãos: **toda a lógica do "0 ao 1" está aqui em Python puro**, sem nenhuma caixa preta de IA.

- **O que resolve na ClarIA:** transforma sinais de comportamento do aluno (toques errados, lentidão, erros consecutivos, inatividade, acertos seguidos) em adaptações concretas de tela, texto e voz — de forma 100% previsível e explicável.
- **O que estudar (2 horas):**
  1. Arquitetura de sistemas autônomos **MAPE-K**:
     - **M**onitor (coletar dados brutos)
     - **A**nalyze (diagnosticar sintomas)
     - **P**lan (escolher ações de adaptação)
     - **E**xecute (aplicar a mudança)
     - **K**nowledge (memória persistida do aluno)
  2. `dataclass` em Python (estruturas leves para passar dados entre as fases).

#### A Régua do "0 ao 1" implementada no Agente

| Nível (`scaffolding_level`) | Modalidade (`interaction_mode`) | Interface e Linguagem | Áudio / Voz |
|---|---|---|---|
| **0 — Tradicional** | `tradicional` | Fonte `1.0x`, texto padrão, layout completo | Sob demanda |
| **1 — Apoio Leve** | `tradicional` | Fonte `1.2x`, frases simples, dica guiada | Sob demanda |
| **2 — Híbrido** | `hibrido` | Fonte `1.25x`, layout simplificado, texto muito simples | Leitura automática (`0.90x`) |
| **3 — Voz-Primeiro** | `voz_primeiro` | Fonte `1.4x`, alto contraste, layout simplificado | Leitura automática (`0.85x`) + microfone automático (`hands-free`) |

- **Onde ler no seu código (nesta ordem exata):** em [mapek_engine.py](../app/modules/agent/mapek_engine.py):
  1. `initialize_from_calibration()` ([L120](../app/modules/agent/mapek_engine.py#L120)) — como a calibragem define o ponto de partida.
  2. `monitor()` ([L184](../app/modules/agent/mapek_engine.py#L184)) — como cada evento de telemetria atualiza os contadores do perfil.
  3. `analyze()` ([L247](../app/modules/agent/mapek_engine.py#L247)) — os 5 sintomas (`high_cognitive_load`, `motor_or_ui_friction`, `reading_difficulty`, `inactivity_or_block`, `high_mastery`).
  4. `plan()` ([L296](../app/modules/agent/mapek_engine.py#L296)) — regras de escalada (suporte) e desescalada (autonomia).
  5. `execute()` ([L455](../app/modules/agent/mapek_engine.py#L455)) — persistência no `StudentAdaptiveProfile` e geração do `UIAdaptations`.
- **Você dominou este módulo quando conseguir responder:**
  - *Por que o `execute()` zera `recent_misclick_count` depois de escalar a tela?*
  - *Como o motor evita reduzir o suporte abaixo da modalidade que o próprio aluno escolheu na calibragem?*

---

### Módulo 3 — Prompts EJA, Structured Output e Controle Sem Clique

- **O que resolve na ClarIA:** garante que o Gemini fale com acolhimento adulto (sem infantilizar a EJA), prepare texto limpo para voz neural e traduza falas do aluno em comandos executáveis no React Native sem risco de alucinação.
- **O que estudar (1 a 2 horas):**
  1. Diferença entre **`system_instruction`** (regras fixas de papel e limites do agente) e **`input`** (mensagem + contexto do turno atual).
  2. **Structured Output (JSON Schema):** como passar `StructuredLLMOutput.model_json_schema()` para a API do Gemini obrigando o modelo a retornar exatamente os campos esperados.
  3. **Padrão Command / Action Dispatcher + Sanitização:** nunca confiar cegamente no JSON do LLM; o backend valida cada ação contra a lista de ações e opções válidas da tela atual (`ui_context`).
- **Onde ler no seu código:**
  - [prompts.py](../app/modules/agent/prompts.py#L49-L115) — `build_system_instruction()` e `build_user_turn_prompt()`.
  - [schemas.py](../app/modules/agent/schemas.py#L125-L176) — `LLMActionParams`, `LLMFrontendAction` e `StructuredLLMOutput`.
  - [pedagogic_service.py](../app/modules/agent/pedagogic_service.py#L670-L725) — `_sanitize_frontend_actions()`, onde ações inventadas são removidas e ações definitivas com baixa confiança exigem confirmação.
- **Você dominou este módulo quando conseguir responder:**
  - *O que impede o Gemini de mandar o React Native marcar uma alternativa `opt_z` que não existe na tela?*
  - *Por que `speech_text` é um campo separado de `assistant_message`?*

---

### Módulo 4 — Orquestração, Memória e Banco de Dados (Service + SQLAlchemy)

- **O que resolve na ClarIA:** costura todas as peças em fluxos completos (calibragem, telemetria, texto, voz, áudio) e mantém memória persistida entre sessões no SQLite.
- **O que estudar (2 horas):**
  1. Camada de Serviço (*Service Layer*): por que a rota HTTP (`router.py`) é "magra" e toda a lógica fica em `pedagogic_service.py`.
  2. SQLAlchemy 2.0 assíncrono: `DeclarativeBase`, `Mapped[...]`, `mapped_column`, `select(...)`, `AsyncSession`, `flush()` vs. `commit()`.
  3. Cache em memória com TTL (*Time-To-Live*) para servir áudio rapidamente ao `ExoPlayer`/`AVPlayer` do React Native.
- **Onde ler no seu código:**
  - [database.py](../app/core/database.py) — criação da engine e entrega de sessão por requisição (`get_db`).
  - [models.py](../app/modules/agent/models.py#L21-L125) — as 4 tabelas: `StudentAdaptiveProfile`, `AgentSession`, `AgentMessage` e `TelemetryEventRecord`.
  - [pedagogic_service.py](../app/modules/agent/pedagogic_service.py#L72-L125) (`InMemoryAudioCache`) e linhas [L216-L470](../app/modules/agent/pedagogic_service.py#L216-L470) (`process_telemetry`, `interact_text`, `interact_voice`).
- **Você dominou este módulo quando conseguir responder:**
  - *O que o agente faz se a ElevenLabs cair durante uma aula? O app trava ou continua funcionando?*
  - *Para que serve salvar `last_llm_interaction_id` em `AgentSession`?*

---

### Módulo 5 — Padrão Adapter e IA Híbrida (Desacoplamento)

- **O que resolve na ClarIA:** protege o seu domínio pedagógico contra dependência de fornecedor. Se amanhã você trocar ElevenLabs por Gemini TTS ou trocar `faster-whisper` por outra engine, **nenhuma linha de `app/modules/agent/` precisa mudar**.
- **O que estudar (1 a 2 horas):**
  1. **Padrão Adapter** e **Inversão de Dependência** com `Protocol` em Python.
  2. Por que chaves de API (`GEMINI_API_KEY`, `ELEVENLABS_API_KEY`) nunca ficam no app React Native.
  3. Execução de código bloqueante (CPU do Whisper) fora do event loop com `asyncio.to_thread()`.
- **Onde ler no seu código:**
  - [interfaces.py](../app/adapters/interfaces.py#L64-L128) — contratos `LLMAdapter`, `TTSAdapter`, `STTAdapter`.
  - [__init__.py](../app/adapters/__init__.py) — a chave `USE_MOCK_AI` decidindo entre Mock e provedores reais.
  - [gemini_adapter.py](../app/adapters/gemini_adapter.py), [elevenlabs_adapter.py](../app/adapters/elevenlabs_adapter.py) e [whisper_adapter.py](../app/adapters/whisper_adapter.py).
- **Você dominou este módulo quando conseguir responder:**
  - *Por que o `WhisperSTTAdapter` só carrega o modelo na primeira chamada (carregamento lazy) e usa `asyncio.to_thread`?*
  - *Por que o `test_architectural_boundaries_no_concrete_ai_sdk_in_agent_domain` existe?*

---

### Módulo 6 — Testes Automatizados como Rede de Segurança (`pytest` + `ruff`)

- **O que resolve na ClarIA:** permite que você altere regras do agente, rode um comando de 3 segundos e saiba imediatamente se tudo continua funcionando.
- **O que estudar (1 hora):**
  1. `pytest`, `@pytest.mark.asyncio`, `fixtures` e `dependency_overrides` do FastAPI (trocar o banco real por SQLite em memória nos testes).
  2. Como o `ruff` encontra bugs sutis e mantém o código padronizado.
- **Onde ler no seu código:**
  - [test_agent.py](../tests/test_agent.py) — leia cada função `test_*`: ela conta, em formato executável, exatamente o que o agente sabe fazer!
- **Comandos para rodar sempre que mexer no código:**
  ```powershell
  $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
  uv run ruff check app tests
  uv run pytest -v
  ```

---

## 3. Glossário Rápido da ClarIA (Sem Economês)

| Termo | Tradução direta no seu projeto |
|---|---|
| **Scaffolding (`0..3`)** | "Andaime pedagógico": quanto de apoio o aluno precisa agora (0 = autonomia total, 3 = suporte máximo por voz). Conforme aprende, o andaime é retirado. |
| **MAPE-K** | Loop de 4 passos (*Monitor, Analyze, Plan, Execute*) conectado a uma memória (*Knowledge*) que adapta o sistema automaticamente. |
| **Structured Output** | Forçar o Gemini a responder dentro de um formato JSON exato (como um formulário), em vez de texto livre imprevisível. |
| **Action Dispatcher** | Função no React Native com um `switch (action.type)` que executa os comandos devolvidos pelo agente (marcar opção, navegar, abrir microfone). |
| **Protocol / Adapter** | "Tomada universal": o agente só conhece o formato da tomada (`interfaces.py`), sem precisar saber se atrás dela está o Mock ou o Gemini/ElevenLabs. |
| **Injeção de Dependência (`Depends`)** | Forma do FastAPI entregar banco de dados e adapters prontos para cada rota, facilitando trocá-los por mocks nos testes. |
| **ORM (SQLAlchemy)** | Traduz classes Python (`StudentAdaptiveProfile`) em tabelas SQL no SQLite sem escrever SQL manual para tudo. |
| **Cache TTL** | Memória temporária onde o áudio MP3 fica salvo por alguns minutos (ex.: 5 min) para o React Native baixar via `GET /audio/{id}`, depois expira sozinho. |
| **VAD (`vad_filter=True`)** | *Voice Activity Detection*: filtro do Whisper que ignora silêncio e ruído de sala de aula antes de transcrever a fala. |

---

## 4. Suas 5 Missões "Mão na Massa" (Em Ordem Crescente)

Faça uma missão por vez. Ao terminar cada uma, rode `uv run pytest -v` e me chame para revisar o seu código!

### Missão 1 — Assinar a Voz Pedagógica da ClarIA *(Fácil — 15 min)*
- **Objetivo:** deixar a personalidade da ClarIA com a sua cara para o público da EJA.
- **Onde mexer:** [prompts.py](../app/modules/agent/prompts.py) (`_COMPLEXITY_RULES`, `_STRATEGY_RULES` e `build_system_instruction`).
- **Critério de sucesso:** incrementar `PROMPT_VERSION = "1.1.0"` e garantir que `uv run pytest -v` continua passando.

### Missão 2 — Ajustar Limiares Reais do MAPE-K *(Fácil/Médio — 25 min)*
- **Objetivo:** experimentar alterar a sensibilidade do agente.
- **Onde mexer:** [mapek_engine.py](../app/modules/agent/mapek_engine.py#L18-L22) (`_RESPONSE_TIME_THRESHOLDS_MS`) e a regra de `motor_or_ui_friction` em `analyze()` ([L260](../app/modules/agent/mapek_engine.py#L260)).
- **Desafio:** mude para que **2** toques errados (em vez de 3) já disparem fricção motora, rode o `pytest`, veja o que muda e ajuste/crie um teste em [test_agent.py](../tests/test_agent.py).

### Missão 3 — Brincar com o Agente ao Vivo no Swagger *(Fácil — 20 min)*
- **Objetivo:** ver na prática o JSON completo indo e voltando sem depender do React Native.
- **Passos:**
  1. Suba o servidor: `uv run uvicorn app.main:app --reload`
  2. Abra `http://127.0.0.1:8000/docs`
  3. Execute nesta ordem: `POST /calibrate` → `POST /telemetry` (com 3 `MISCLICK`) → `GET /profile/{student_id}` → `POST /interact` (dizendo *"marca a letra B"*).
  4. Observe no JSON de resposta como `ui_adaptations` e `frontend_actions` mudam em tempo real.

### Missão 4 — Criar Sua Primeira Ação Nova por Voz *(Médio — 45 min)*
- **Objetivo:** atravessar todas as camadas do agente criando um recurso novo do zero!
- **Ideia:** adicionar a ação `READ_OPTIONS_ALOUD` (quando o aluno disser *"lê as alternativas pra mim"*, o app lê em voz alta todas as opções da tela).
- **Caminho nos arquivos:**
  1. Adicionar `READ_OPTIONS_ALOUD` em `FrontendActionType` no [schemas.py](../app/modules/agent/schemas.py#L64).
  2. Explicar essa nova ação nas regras de [prompts.py](../app/modules/agent/prompts.py).
  3. Adicionar o reconhecimento dessa frase no [mock_adapter.py](../app/adapters/mock_adapter.py).
  4. Escrever um teste `test_voice_read_options_aloud` em [test_agent.py](../tests/test_agent.py).

### Missão 5 — Adicionar um Novo Sinal de Telemetria no MAPE-K *(Avançado — 1h)*
- **Objetivo:** dominar o ciclo completo de persistência + MAPE-K.
- **Ideia:** criar o evento `MANUAL_FONT_INCREASE` (quando o aluno aumenta manualmente a fonte no tablet) para o MAPE-K reconhecer isso e salvar a preferência automaticamente no perfil.
- **Caminho nos arquivos:** [schemas.py](../app/modules/agent/schemas.py) → [mapek_engine.py](../app/modules/agent/mapek_engine.py) → [test_agent.py](../tests/test_agent.py).

---

## 5. Checklist de Propriedade Técnica

Marque conforme for ganhando segurança em cada ponto:

- [ ] Sei subir o servidor localmente e testar rotas no Swagger (`/docs`)
- [ ] Sei rodar `uv run ruff check app tests` e `uv run pytest -v` e interpretar erros
- [ ] Consigo explicar em 2 minutos como funciona o ciclo **MAPE-K** da ClarIA
- [ ] Consigo ler [mapek_engine.py](../app/modules/agent/mapek_engine.py) e ajustar qualquer regra de adaptação por conta própria
- [ ] Entendo o papel de `ui_context`, `StructuredLLMOutput`, `frontend_actions` e `_sanitize_frontend_actions`
- [ ] Entendo por que ElevenLabs fica no backend (`audio_url` + `/speak`) e Whisper roda local no servidor
- [ ] Completei pelo menos 3 das 5 Missões Mão na Massa acima
- [ ] Consegui testar o fluxo completo com chaves reais (`USE_MOCK_AI=false`)

---

## 6. Como Trabalharmos em Modo Co-Piloto (Pair Programming)

Para você continuar avançando rápido **sem perder o controle do que está sendo feito**, pode usar estes combinados comigo a qualquer hora:

- **"Modo mentor — não escreve o código ainda, só me guia"**: eu te indico em qual arquivo e linha mexer, explico o porquê e deixo você escrever.
- **"Revisa o que eu fiz em [arquivo]"**: você altera o código, me avisa, eu analiso como um code review amigável e explico possíveis melhorias.
- **"Me explica [arquivo/função] como se estivéssemos na frente do quadro"**: eu destrincho a lógica passo a passo sem pular etapas.
- **Usar `/grill-me` antes de features grandes**: alinhamos as regras de negócio juntos em formato de entrevista antes de qualquer código ser gerado.
