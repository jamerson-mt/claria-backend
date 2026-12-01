# Guia de Estudos da Arquitetura ClarIA — Agent-Driven UI, Atividades Dinâmicas, Voz Neural e Segurança

> [!TIP]
> **Como usar este guia com a equipe:** este documento complementa o [GUIA_ESTUDO_AGENTE.md](./GUIA_ESTUDO_AGENTE.md) (focado no motor MAPE-K e FastAPI) e cobre o **próximo nível da arquitetura da ClarIA**: como a IA entende a tela atual e interage dinamicamente com as atividades do app React Native, como criar novas atividades pedagógicas sem quebrar o agente, como calibrar voz neural em PT-BR e como manter sessões seguras em tablets compartilhados.

---

## 1. Visão Geral: O que é a arquitetura **Agent-Driven UI**?

Na maioria dos aplicativos com IA, o LLM funciona apenas como um **chat passivo** (o usuário pergunta, a IA devolve texto).  
Na **ClarIA**, a IA atua como uma **co-piloto da interface** (*Agent-Driven UI* / *UI Tool Calling* / protocolo *AG-UI*): ela **enxerga o estado real da tela atual**, entende o que o aluno quer em linguagem natural e devolve **fala + comandos tipados** que o próprio aplicativo executa visualmente (iluminar botões, preencher campos, abrir palavras, soletrar, navegar).

```mermaid
sequenceDiagram
    participant A as "Aluno (Voz ou Toque)"
    participant UI as "Tela da Atividade (ex.: alphabet.tsx)"
    participant VP as "StudentVoiceProvider (Mediator)"
    participant API as "FastAPI + PedagogicService"
    participant LLM as "Gemini (Structured Output)"
    participant GRD as "Action Guard + Moderação"
    participant TTS as "ElevenLabs (Voz Layla)"

    A->>VP: Fala: "Quero conhecer a palavra escola"
    VP->>UI: getUiContext() (snapshot do estado + ações permitidas)
    UI-->>VP: current_screen="student_alphabet", subview="letters", available_actions=[ACTIVITY_ACTION...]
    VP->>API: POST /api/v1/agent/interact/voice (áudio + ui_context)
    API->>LLM: system_instruction + ui_context + fala transcrita
    LLM-->>API: JSON rígido (speech_text + ACTIVITY_ACTION spell_word "Escola")
    API->>GRD: _sanitize_frontend_actions() + _moderate_activity_actions()
    GRD-->>API: Ação aprovada e segura
    API->>TTS: Sintetiza resposta curta em PT-BR (com cache)
    API-->>VP: JSON final (speech + frontend_actions)
    VP->>UI: onResponse(response) -> Action Dispatcher
    UI->>A: Preenche campo "Escola" com destaque visual enquanto a ClarIA fala
    Note over VP,UI: Assim que a voz termina -> afterSpeechAction()
    UI->>A: Abre Soletração Guiada (E-S-C-O-L-A -> Escola!)
```

> [!IMPORTANT]
> **Regra fundamental da arquitetura:** o front-end **nunca** tenta adivinhar com `if/regex` o que o aluno disse em português livre, e o LLM **nunca** acessa ou manipula componentes diretamente. Toda comunicação acontece por um **contrato JSON fechado** (`UIContext` na ida, `FrontendAction[]` na volta).

---

## 2. Os 6 Padrões de Engenharia que a Equipe Deve Dominar

Cada padrão abaixo já existe funcionando no código da ClarIA. Estudem **conceito + arquivo real** juntos.

### Padrão 1 — Structured Outputs & UI Tool Calling (Contrato IA ↔ App)
- **O que é:** em vez de pedir para o LLM "responder em texto", enviamos um **JSON Schema estrito** (`response_schema`) gerado pelo Pydantic. O modelo fica matematicamente restrito a preencher apenas os tipos e campos existentes no contrato.
- **Por que isso importa (Estudo de Caso real da ClarIA):**
  - Quando pedimos *"me ensina as vogais"* dentro da tela de Alfabeto antes de criar `ACTIVITY_ACTION`, o schema `LLMActionParams` não tinha campos `command`, `letter` ou `word`. Sem ferramenta para agir na tela, o Gemini escolheu a única ação parecida disponível (`SET_PREFERENCE(ouvir=true)`), o que disparou a macro de Acessibilidade e tirou o aluno da atividade.
- **Onde ler no código:**
  - [schemas.py](../app/modules/agent/schemas.py) — `FrontendActionType`, `LLMActionParams`, `StructuredLLMOutput` e `UIContext`.
  - [gemini_adapter.py](../app/adapters/gemini_adapter.py) — envio de `request.response_schema.model_json_schema()`.
- **O que estudar:** *Structured Outputs* (Google Gemini Interactions API), *JSON Schema* e *Function Calling / Tool Use*.

### Padrão 2 — Screen-Scoped Intent Routing (*Princípio do Contexto Local Primeiro*)
- **O que é:** a mesma frase do aluno muda de significado conforme a tela onde ele está.
  - Na tela de **Ajustes**, *"quero ouvir"* significa ativar a preferência global `ouvir`.
  - Na tela de **Alfabeto**, *"quero ouvir a palavra casa"* significa executar `ACTIVITY_ACTION(command="spell_word", word="Casa")` **sem sair da atividade**.
- **Regra de ouro:** pedidos sobre o conteúdo da atividade atual são resolvidos localmente via `ACTIVITY_ACTION`. Ações globais (`SET_PREFERENCE`, `NAVIGATE`) só disparam quando o pedido é explicitamente sobre acessibilidade ou troca de tela — e, se o aluno ajustar acessibilidade a partir de uma atividade, a macro deve devolvê-lo para aquela mesma atividade (`returnRoute`).
- **Onde ler no código:**
  - [prompts.py](../app/modules/agent/prompts.py) — seção *Princípio do Contexto Local Primeiro*.
  - [mock_adapter.py](../app/adapters/mock_adapter.py) — bloco `0. Contexto local prioritário` avaliado antes das preferências globais.

### Padrão 3 — Command Pattern + Action Dispatcher + Mediator/Registry (Front-end)
- **O que é:**
  - **Mediator / Registry (`StudentVoiceProvider`):** existe um único motor de microfone, VAD (detecção de silêncio) e reprodução de voz no layout do aluno (`student/_layout.tsx`). Quando uma tela entra em foco, ela apenas se registra (`registerScreen`); ao sair, ela se desregistra.
  - **Command Pattern (`FrontendAction`):** cada ação emitida pela IA é um objeto de comando autocontido (`{ type, target_id, params }`).
  - **Action Dispatcher (`onResponse`):** a tela recebe a lista de comandos e decide **2 momentos**:
    1. **Imediato (enquanto a IA fala):** destacar o botão, preencher o campo de texto, preparar o visual.
    2. **Pós-fala (`afterSpeechAction`):** executar a transição, tour animado ou soletração assim que o áudio da resposta terminar.
- **Onde ler no código (`claria-app`):**
  - `src/features/speech/StudentVoiceContext.tsx` — o Mediator/Registry global.
  - `src/features/speech/useVoiceInteraction.ts` — ciclo completo `gravar -> transcrever -> onResponse -> falar -> afterSpeechAction`.
  - `src/app/student/alphabet.tsx` — exemplo de referência do **Action Dispatcher** completo.
- **O que estudar:** *Command Pattern*, *Mediator Pattern*, *React Context + Custom Hooks* e a arquitetura do *AG-UI Protocol / CopilotKit*.

### Padrão 4 — Máquina de Estados Finita (FSM) em Telas Interativas
- **O que é:** modelar cada atividade em estados explícitos e finitos em vez de dezenas de booleanos soltos (`isShowingWords`, `isSpelling`, `isTyping`...).
- **Na atividade de Alfabeto (`alphabet.tsx`):**

```mermaid
stateDiagram-v2
    [*] --> letters: "Entrada (Vogais + A-Z + Campo livre)"
    letters --> words: "Tocar letra / open_letter"
    letters --> spelling: "Digitar palavra / spell_word"
    words --> spelling: "Tocar imagem / word-X"
    words --> letters: "Voltar / show_letters"
    spelling --> words: "Voltar (se veio de words)"
    spelling --> letters: "Outra palavra / show_letters"
```

- **Por que isso ajuda a IA:** o `getUiContext()` envia `subview` e `available_options` dinâmicos para o estado atual, evitando ações impossíveis e simplificando drasticamente os testes.
- **O que estudar:** *Finite State Machines (FSM)* em UI (*Statecharts* / conceitos de XState aplicados a React).

### Padrão 5 — Defense in Depth (Sanitização de Ações + Moderação em 2 Camadas)
- **O que é:** segurança nunca depende de uma única camada — nem só do front-end, nem só do prompt da IA.
- **Como funciona na ClarIA:**
  1. **Pré-checagem local no app (`moderation.ts`):** feedback imediato mesmo offline (normalização de acentos, deofuscação de *leetspeak* como `p0rr4`/`c@r@lho`, colapso de letras repetidas como `pooooorra`, detecção de separadores como `p.o.r.r.a` e whitelist pedagógica para evitar falsos positivos do *Scunthorpe problem* em palavras como `computador`, `educação`, `sexta`, `óculos`).
  2. **Moderação autoritativa no backend (`moderation.py` + `POST /api/v1/agent/alphabet/validate`):** filtro lexical determinístico + segunda camada semântica via Gemini (com cache LRU em memória).
  3. **Server-Side Action Guard (`pedagogic_service.py`):** `_sanitize_frontend_actions()` bloqueia ações fora de `available_actions` e `_moderate_activity_actions()` intercepta até comandos falados por voz antes de chegarem à UI ou ao TTS.
- **Onde ler no código:**
  - [moderation.py](../app/modules/agent/moderation.py) e [pedagogic_service.py](../app/modules/agent/pedagogic_service.py).
  - [test_agent.py](../tests/test_agent.py) — testes automatizados de bloqueio, ofuscação e proteção contra falsos positivos.

### Padrão 6 — Engenharia de Voz Neural (TTS PT-BR), Concorrência e Sessões Compartilhadas
Três lições práticas que economizam semanas de depuração em apps educacionais reais:

1. **Prosódia de Voz Neural (`elevenlabs_adapter.py`):**
   - Modelos expressivos (como ElevenLabs v4 Turbo) tratam sílabas isoladas com `"h"` (`"ah"`, `"eh"`, `"oh"`, `"uh"`) como **interjeições/suspiros**.
   - **Boas práticas obrigatórias:** usar vogais tônicas secas (`"Á."`, `"É."`, `"Í."`, `"Ó."`, `"Ú."`), âncora silábica quando possível (`"Letra á."`), alta estabilidade (`stability >= 0.90`, `style = 0.0`, `speed = 1.0`), contexto silencioso via `previous_text` + `next_text` e versionamento de chave de cache (`VOICE_TUNING_TAG`) sempre que ajustar a afinação de voz.
2. **Controle de Concorrência no App (`sessionGenRef` / `sequenceIdRef`):**
   - Toda operação assíncrona longa (polling de rede, sequência de soletração, fila de áudio) carrega um **token/geração monotônico**. Se o aluno mudar de tela, parar a voz ou desconectar, o contador incrementa e qualquer resposta antiga em voo é descartada silenciosamente.
   - Em React Native / Expo Router (especialmente Android): nunca manter `setInterval` rodando em tela fora de foco (usar `useFocusEffect`) e sempre fechar `<Modal>` / `BottomSheet` antes de desmontar a tela na desconexão.
3. **Sessões em Dispositivos Compartilhados (`access/service.py`):**
   - Tokens de login têm TTL curto (`auth_session_ttl_minutes = 120`) e tratamento de `HTTP 401` no app.
   - Números de pareamento usam **heartbeat (`last_seen_at`) + TTL** para sumir da fila se o tablet for fechado, e **sorteio aleatório com cooldown (`60 min`)** para nunca repetir um número recente e evitar colisão entre alunos.

---

## 3. Playbook: Como Construir uma Nova Atividade com IA (Passo a Passo)

Sempre que a equipe for criar uma nova atividade (ex.: **Leitura e Compreensão**, **Matemática do Cotidiano**, **Ditado Guiado**), sigam exatamente este checklist de **5 passos**:

### Passo 1 — Desenhar a Máquina de Estados (FSM) e os Comandos
Antes de abrir o editor, preencham uma tabela simples como esta (exemplo para a futura tela **Leitura e Compreensão**):

| Estado (`subview`) | O que está na tela | Comandos `ACTIVITY_ACTION` necessários |
|---|---|---|
| `catalog` | Lista de textos do cotidiano | `open_story(text)` |
| `reading` | Texto dividido em blocos + modo foco | `read_block`, `next_block`, `previous_block`, `toggle_simplify`, `toggle_focus` |
| `comprehension` | Pergunta de compreensão com 3 opções | `SELECT_OPTION`, `REQUEST_HINT`, `SUBMIT_ANSWER` |

### Passo 2 — Verificar o Contrato (`schemas.py` e `types.ts`)
- Reaproveite `FrontendActionType.ACTIVITY_ACTION` e os campos genéricos já prontos em `LLMActionParams` (`command`, `letter`, `word`, `text`, `label`, `enabled`, `auto_run`).
- Só adicione um novo campo em `LLMActionParams` se ele for realmente reutilizável por várias atividades — e espelhe no TypeScript em `claria-app/src/features/agent/types.ts`.

### Passo 3 — Ensinar a Nova Tela ao Agente (`prompts.py` + `mock_adapter.py` + Guard)
1. Em [prompts.py](../app/modules/agent/prompts.py): adicione a rota válida em `NAVIGATE` e um bloco objetivo descrevendo `current_screen == 'student_<nome>'`, os `command`s aceitos e a regra de **Contexto Local Primeiro**.
2. Em [pedagogic_service.py](../app/modules/agent/pedagogic_service.py): adicione validações/moderação no `_moderate_activity_actions()` para qualquer entrada livre vinda do aluno.
3. Em [mock_adapter.py](../app/adapters/mock_adapter.py): adicione um handler determinístico equivalente para a nova tela (garante testes rápidos sem gastar créditos do Gemini!).

### Passo 4 — Implementar a Tela + Action Dispatcher no `claria-app`
1. Use `useFocusEffect` para registrar a tela no `StudentVoiceProvider` e pausar polling/áudio ao desfocar.
2. Envie o estado real em `getUiContext()` (`current_screen`, `available_actions`, `available_options` dinâmicas e `extra`).
3. Em `onResponse()`: trate **`ACTIVITY_ACTION` primeiro**, depois `SELECT_OPTION`, depois `SET_PREFERENCE` (passando o `returnRoute` da própria atividade!), e por último `NAVIGATE`/`REPEAT_AUDIO`.
4. Use `sequenceIdRef` para qualquer animação/leitura sequencial poder ser cancelada instantaneamente.

### Passo 5 — Blindar com Testes Automatizados
- **Backend:** adicione testes em [test_agent.py](../tests/test_agent.py) garantindo que comandos da atividade emitem `ACTIVITY_ACTION` (e **não** disparam `SET_PREFERENCE` por acidente) e rode:
  ```bash
  uv run pytest
  uv run ruff check app tests
  ```
- **Front-end:** rode sempre antes de abrir PR ou gerar APK:
  ```bash
  npm run typecheck
  npm run lint
  ```

---

## 4. Roteiro de Estudos Recomendado para a Equipe (4 Semanas)

Vocês podem dividir o estudo em encontros curtos de **1h a 2h** usando o próprio código da ClarIA como exercício prático:

| Semana | Foco | Conceitos para estudar | Prática direta no repositório |
|---|---|---|---|
| **Semana 1** | **Contratos e Fluxo Completo** | FastAPI, Pydantic v2, Structured Outputs (JSON Schema), Fronteiras Arquiteturais | Ler `router.py`, `schemas.py`, `GUIA_ESTUDO_AGENTE.md` e rodar `pytest` entendendo cada teste |
| **Semana 2** | **Agent-Driven UI & Action Dispatcher** | AG-UI / UI Tool Calling, Command Pattern, Mediator (`StudentVoiceProvider`), FSM | Ler `prompts.py`, `pedagogic_service.py` e `alphabet.tsx`; adicionar 1 novo comando simples (ex.: `spell_random_word`) |
| **Semana 3** | **Áudio, Voz Neural e Segurança** | Prosódia TTS (`stability`, `previous_text`/`next_text`), VAD, Cache TTL, Defense in Depth, Moderação | Ler `elevenlabs_adapter.py`, `speechService.ts`, `moderation.py` e testar casos extremos no `pytest` |
| **Semana 4** | **Estado, Sessões e Nova Atividade** | Expiração de tokens/heartbeat, `useFocusEffect`, Concorrência (`genRef`), WCAG 2.2 AAA | Desenhar em equipe a FSM + contrato `ACTIVITY_ACTION` da próxima tela (**Leitura e Compreensão**) |

---

## 5. Termos-Chave para Pesquisar e Aprofundar

Se a equipe quiser buscar artigos, vídeos ou documentações oficiais de referência:

- **Google Gemini Interactions API — Structured Outputs & Function Calling** (como forçar JSON Schema rígido com baixa latência em modelos Flash/Flash-Lite).
- **AG-UI Protocol (Agent-User Interaction Protocol)** e **CopilotKit Architecture** (referência de mercado para agentes que observam estado da UI e executam ações no front-end).
- **Design Patterns (Refactoring Guru):** *Command*, *Mediator*, *Adapter* e *State* (os quatro padrões exatos que estruturam a ClarIA).
- **Statecharts / Finite State Machines in React** (modelagem de fluxos interativos sem bugs de tela).
- **ElevenLabs Prompting & Voice Settings Guide** (`stability`, `style`, `previous_text`, `next_text` para prosódia consistente).
- **WCAG 2.2 AAA & Acessibilidade Cognitiva (COGA)** (base pedagógica e visual da EJA na ClarIA).
