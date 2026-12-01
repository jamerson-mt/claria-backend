# 06 — Prompt Mestre: Construção do Módulo Inicial Completo (Alfabetização e Letramento do Zero — EJA & Fundamental)

> **Como usar:** Copie todo o bloco abaixo e cole em uma nova conversa (ou com `/plan` / `/goal`) quando a equipe estiver pronta para implementar as próximas etapas do Módulo Inicial Unificado de Alfabetização e Letramento.

---

```markdown
Quero evoluir a plataforma ClarIA (`c:\Users\Jamerson\projetos\claria-backend` e `c:\Users\Jamerson\projetos\claria-app`, mobile + web) para completar o **Módulo Inicial Unificado: "Alfabetização e Letramento do Zero"** pronto para produção em escolas públicas e privadas.

Execute este trabalho de forma calma, faseada e rigorosa, validando testes, lint e typecheck ao final de cada fase antes de avançar para a próxima.

## 1. Diretrizes Inegociáveis
- **Acessibilidade em 1º lugar:** WCAG 2.2 AAA (>= 7:1), zero vermelho punitivo, alvos grandes (>= 56–64px), adaptação real a `audience_profile` (`eja` | `fundamental`), `age_group` e `difficulties` (`Baixa visão`, `Dificuldade motora`, `Dificuldade auditiva`, `TDAH`, `TEA (Autismo)`, `Dislexia`, `Não alfabetizado`, `Prefere áudio`, `Ritmo pausado`).
- **Dual (EJA + Ensino Fundamental no mesmo código):** conteúdos e tom adaptados automaticamente por `resolveStudentAudience(student.age_group)` — sem infantilizar adultos na EJA e com exemplos acolhedores escolares no Fundamental.
- **Fronteiras arquiteturais:** `access` nunca importa `agent`/`adapters`; `agent` só importa `app.adapters.interfaces`; Princípio do Contexto Local Primeiro nos prompts e em `_moderate_activity_actions`; fallback completo no `MockLLMAdapter`; React 19 Compiler ESLint rules; ciclo de vida seguro (`useFocusEffect`, `sequenceIdRef`, `<ClarIALoadingScreen>`); compatibilidade Web (`expo export --platform web`) e Mobile; zero botões/senhas de teste hardcoded.

## 2. Escopo do Módulo Inicial Unificado (Trilha de 4 Etapas em `/student/session`)
1. **Etapa 1 — Alfabeto, Sons e Palavras (`/student/alphabet` — pronta):** conectar à persistência de progresso.
2. **Etapa 2 — Sílabas e Formação de Palavras (`/student/syllables` — NOVA):** 3 submodos (*Famílias Silábicas*, *Monte a Palavra*, *Complete a Sílaba*), catálogo dual (15+ palavras `eja` e 15+ `fundamental`), áudio com `preloadSpeech`, Action Dispatcher (`open_family`, `speak_syllables`, `pick_syllable`, `switch_mode`, `show_hint`, `retry_item`, `NEXT_QUESTION`, `PREVIOUS_QUESTION`) e adaptação MAPE-K.
3. **Etapa 3 — Leitura e Compreensão (`/student/reading` — pronta, dual):** expandir para 10–15 textos graduados (níveis 1–3) por perfil e conectar ao progresso persistido.
4. **Etapa 4 — Escrita Funcional e Prática Guiada (`/student/writing` — NOVA):** *Ditado Gentil* (feedback letra a letra sem vermelho punitivo) + *Recado/Ficha do Cotidiano* (dual `eja` e `fundamental`), Action Dispatcher (`dictate_item`, `dictate_slow`, `show_hint`, `submit_writing`, `retry_item`, `NEXT_QUESTION`) e progresso.

## 3. Persistência de Progresso e Acompanhamento Pedagógico
- Tabela `agent_student_progress` no módulo `agent` + endpoints `GET /api/v1/agent/progress/{student_id}`, `POST /api/v1/agent/progress` e `GET /api/v1/agent/analytics/students`.
- Aba/modal **Acompanhamento** na tela do professor (`teacher/class/[id].tsx`) e indicadores resumidos no gestor (`admin/index.tsx`).

## 4. Ordem de Execução em Fases
- **Fase 1:** Persistência de progresso + Hub unificado com selo "Recomendado para hoje" + integração com Etapa 1 e Etapa 3.
- **Fase 2:** Etapa 2 (`/student/syllables`) completa (backend + app + testes).
- **Fase 3:** Etapa 4 (`/student/writing`) completa (backend + app + testes).
- **Fase 4:** Painel de Acompanhamento Pedagógico (professor/gestor) + expansão dos textos graduados de Leitura.
- **Fase 5:** Validação final completa (`pytest`, `ruff`, `npm.cmd run typecheck`, `npm.cmd run lint`, `npx.cmd expo export --platform web`) e revisão de produção.

Comece apresentando o plano objetivo da Fase 1 e execute fase por fase validando cada entrega.
```
