# ClarIA — Avaliação Geral do Software, Plano de MVP, Guia de Apresentação Escolar e Estratégia B2B/B2G

> **Propósito deste documento:** Dar à equipe uma visão honesta e prática de **onde o ClarIA está hoje**, **o que falta ajustar para deixá-lo pronto para rodar em escolas reais**, **como se preparar e apresentar o projeto no fim de ano para começar forte no próximo ano letivo**, e **quanto custa / quanto cobrar** nos modelos B2B e B2G no Brasil.

---

## Parte 1 — Diagnóstico Real do Software (Auditoria Técnica e de Produto)

### 1.1 O que já está muito forte (maiores trunfos na demonstração)

| Pilar | Estado Atual | Por que impressiona uma escola |
| :--- | :--- | :--- |
| **Acesso Zero-Atrito (2 toques)** | Pronto e blindado (código aleatório de 2 dígitos, cooldown de 60 min, expiração automática, desconexão limpa) | Resolve a **dor nº 1 da EJA**: alunos adultos/idosos que não têm e-mail, esquecem senha e travam no login. |
| **Voz Neural + Interação Guiada** | ElevenLabs (Layla PT-BR) + Whisper local + cache em disco + HTTP Range `206` + pré-download | A ClarIA fala com naturalidade, não trava no meio das palavras e guia o aluno sem infantilizá-lo. |
| **Agent-Driven UI (IA que opera a tela)** | Prompt `v1.2.0` + Action Dispatcher em `alphabet.tsx` e `reading.tsx` + moderação anti-conteúdo ilícito | O aluno diz *"me ensina as vogais"*, *"soletra abacaxi"* ou *"simplifica o texto e marca a B"* e a tela executa sozinha. |
| **Motor Adaptativo MAPE-K** | Implementado (`Monitor -> Analyze -> Plan -> Execute -> Knowledge`) + acessibilidade WCAG 2.2 AAA | Diferencial técnico/pedagógico defensável frente a gestores e secretarias: o sistema se adapta ao ritmo real do estudante. |
| **Duas Atividades Completas** | **Alfabeto e Palavras** (A–Z, 20 ilustrações SVG, palavra livre moderada) + **Leitura e Compreensão** (5 textos do cotidiano EJA, dividir, simplificar, modo foco, glossário, dicas) | Já permite demonstrar a jornada completa: do aluno **não alfabetizado** até o aluno em **consolidação de leitura**. |
| **Qualidade de Engenharia** | Monólito modular desacoplado, `Dockerfile`, `eas.json` (APK), 32 testes `pytest`, `ruff`, `tsc` e `expo lint` zerados | Base saudável para evoluir sem reescrita. |

---

### 1.2 Os 7 Gargalos Reais antes de rodar piloto em escola

> **Leitura sincera de produto:** Hoje o ClarIA já está **excelente para uma demonstração assistida de 15 minutos**, mas ainda precisa fechar os 7 itens abaixo para rodar sozinho em turmas reais de 25 alunos por 30–60 dias.

| Prioridade | Gargalo encontrado no código | Impacto na escola / venda | Solução objetiva |
| :---: | :--- | :--- | :--- |
| **P0 (Crítico)** | **Sem painel de progresso/relatório para Professor e Gestor** (`teacher/class/[id].tsx` e `admin/index.tsx` só fazem cadastro e chamada; os dados já existem em `agent_telemetry_events` e `agent_student_profiles`, mas não são exibidos) | **Mata a venda B2B/B2G.** Quem aprova orçamento (diretor, coordenador, secretário) compra **evidência mensurável** de aprendizagem e engajamento. | Criar endpoint de resumo pedagógico por aluno/turma + aba **"Acompanhamento"** (questões feitas, taxa de acerto, nível de suporte MAPE-K, alertas de dificuldade) + exportação (PDF/CSV). |
| **P0 (Crítico)** | **Progresso do aluno não persiste entre sessões/tablets** (`reading.tsx` guarda `solvedIds` e `questionIndex` apenas em `useState`; `alphabet.tsx` não salva letras praticadas) | Como a EJA usa **tablets compartilhados**, se o aluno pegar outro tablet na aula seguinte, perde o avanço e volta à questão 1. | Criar tabela `student_activity_progress` no backend para salvar conclusão, acertos e última questão por `student_id`. |
| **P0 (Crítico)** | **Rotas `/api/v1/agent/*` abertas sem autenticação nem rate-limit** (`app/modules/agent/router.py`) | Qualquer pessoa com a URL pública da API pode disparar chamadas no Gemini e ElevenLabs e **esgotar os créditos** rapidamente. | Emitir `tablet_session_token` no pareamento (`X-Tablet-Token`) + rate-limit por IP/aluno + teto diário de caracteres TTS. |
| **P0 (Crítico)** | **Backend rodando via ngrok local** (`eas.json` aponta para `ngrok-free.dev`) | Se o computador hibernar, a demo na escola cai na frente do diretor. | Subir o `Dockerfile` em VPS fixa com HTTPS e domínio próprio (ex.: `api.claria.edu.br`). |
| **P1 (Alto)** | **Banco sem migrações (Alembic) e sem multi-escola real** (`school_name` hoje é apenas texto livre; SQLite `claria.db`) | Ao rodar em 2 escolas simultâneas, os dados não ficam isolados por `school_id`; alterar tabela quebra o banco existente. | Adicionar **Alembic**, criar entidade `School` (`school_id`) nas tabelas de `access` e migrar para PostgreSQL acima de 2–3 escolas. |
| **P1 (Alto)** | **Gargalo de concorrência no Whisper local em CPU** (`faster-whisper: base`) | Com 1–3 tablets (demo) é rápido; com **20 alunos falando juntos** numa sala, CPU simples vai enfileirar e gerar latência. | Para piloto de 1 turma: VPS 4 vCPU + fila assíncrona. Para 2+ turmas simultâneas: adapter opcional de STT via nuvem (Groq Whisper / Scribe). |
| **P1 (Alto)** | **Volume de conteúdo e resiliência a Wi-Fi fraco** (5 textos de leitura acabam em 1 aula; escolas públicas noturnas têm Wi-Fi instável) | Um piloto de 4–8 semanas precisa de trilha para 8–12 aulas e não pode travar se o Wi-Fi oscilar. | Expandir Leitura para **15–20 textos graduados** (3 níveis) + 3ª atividade (**Sílabas/Formação de Palavras** ou **Matemática do Cotidiano**) + cache local de áudios estáticos no app. |

**Atenção especial à LGPD (Lei 13.709/2018):** O cadastro registra dificuldades pedagógicas/visuais/motoras (`difficulties_json`), dado potencialmente sensível (e a EJA inclui jovens de 15 a 17 anos). Antes de alunos reais: (1) Termo de Piloto + Consentimento com a escola, (2) opção de operar apenas com `preferred_name` (sem CPF/nome completo obrigatório), e (3) declaração clara de que o áudio de voz é transcrito e **descartado imediatamente** (já implementado em `whisper_adapter.py`).

---

## Parte 2 — Escopo e Roadmap do MVP

### Fase 1 — "Pronto para Apresentar nas Escolas" (Próximas 2 semanas)
- [ ] Deploy fixo em nuvem (HTTPS) do `claria-backend` + APK apontando para o domínio fixo.
- [ ] Proteção das rotas `/agent/*` (`X-Tablet-Token` + rate-limit).
- [ ] Mini-painel de acompanhamento do professor (ver atividades feitas, acertos, suporte MAPE-K e dificuldades do aluno).
- [ ] Persistência de progresso de `Leitura` e `Alfabeto` no backend.
- [ ] Kit de Demo (2 aparelhos configurados + 4G próprio + vídeo de backup de 90s + One-Pager em PDF).

### Fase 2 — "Pronto para Rodar 1º Bimestre em Turma Piloto" (Janeiro–Fevereiro)
- [ ] Expandir Leitura para 15–20 textos do cotidiano em 3 níveis.
- [ ] Criar a 3ª atividade (*Sílabas e Formação de Palavras* ou *Matemática do Cotidiano*).
- [ ] Relatório exportável (PDF/CSV) da turma para coordenação e direção.
- [ ] Alembic + isolamento multi-escola (`school_id`) + Termo LGPD.
- [ ] Teste de carga com 10–20 requisições simultâneas de voz.

### Fase 3 — "Pronto para Escala B2B / B2G" (Pós-Piloto)
- [ ] PostgreSQL gerenciado + backups automáticos.
- [ ] Painel Web do Gestor/Secretaria (visão multi-escola e indicadores por habilidade).
- [ ] Criação assistida de textos/atividades pelo próprio professor.

---

## Parte 3 — Estratégia de Fim de Ano -> Próximo Ano Letivo

Escolas não trocam ferramenta no meio do semestre, mas **fecham o planejamento e o PPP entre novembro e fevereiro** (Semana Pedagógica). Oferecer **vagas limitadas no Programa Escola Piloto do 1º Bimestre** cria urgência real e gera Cartas de Intenção assinadas ainda este ano.

| Período | Meta | Ações Práticas |
| :--- | :--- | :--- |
| **Dezembro (Agora)** | Abrir portas e gerar 2–3 Cartas de Intenção | Visitar 10–15 escolas/instituições (públicas, SESI, supletivos, ONGs), fazer demo de 15 min e reservar vagas do Piloto Gratuito. |
| **Janeiro** | Fechar Fase 2 do MVP | Persistência, 15–20 textos, painel do professor, LGPD, teste de carga e cadastro das turmas parceiras. |
| **Fevereiro (Semana Pedagógica)** | Capacitar professores (1h) | Treinar professores no fluxo de 2 toques e aplicar diagnóstico inicial. |
| **Março–Abril (Piloto 60 dias)** | Medir impacto e gerar Estudo de Caso | Acompanhar início presencialmente e entregar Relatório de Impacto para escola, Secretaria e patrocinadores ESG. |

**Os 4 KPIs obrigatórios do Piloto:**
1. Tempo de início da aula (meta: < 3 min para 20 alunos vs. 15–20 min com login tradicional).
2. Taxa de conclusão autônoma das atividades com apoio de voz.
3. Evolução pedagógica (pré vs. pós: acertos, erros consecutivos, redução do scaffolding MAPE-K).
4. Frequência/retenção e depoimentos autorizados de professores e alunos.

---

## Parte 4 — Guia de Estudos da Equipe

1. **Realidade da EJA no Brasil:** Dados do Censo Escolar (INEP) sobre evasão noturna; **Andragogia** (Malcolm Knowles) e **Paulo Freire** (autonomia do adulto, textos do cotidiano, nunca infantilizar); Diretrizes Curriculares da EJA (Res. CNE/CEB nº 1/2021).
2. **Acessibilidade & DUA:** Desenho Universal para a Aprendizagem (UDL), WCAG 2.2, Lei Brasileira de Inclusão (LBI 13.146/2015) e Salas de AEE.
3. **Vendas B2B Consultivas:** *The Mom Test* (Rob Fitzpatrick), **SPIN Selling** (Neil Rackham) e mapa de decisores (Professor = usuário; Coordenador = validador pedagógico; Diretor = patrocinador interno; Mantenedor/Secretário/Diretor ESG = pagador).
4. **Compras Públicas & LGPD:** Lei Complementar nº 182/2021 (CPSI — Marco Legal das Startups), Nova Lei de Licitações (Lei 14.133/2021) e LGPD (Controlador vs. Operador).
5. **Métricas SaaS & Unit Economics:** CAC, LTV, Churn, MRR/ARR e Margem Bruta em IA.

---

## Parte 5 — Roteiro de Apresentação e Demo ao Vivo (15 Minutos)

1. **0–2 min (Dor real):** Pergunte antes de apresentar: *"Qual é hoje o maior desafio nas turmas de EJA — níveis muito misturados ou manter o aluno vindo à aula?"*
2. **2–4 min (Proposta de valor em 1 frase):** Assistente por voz e tela adaptativa que permite ao professor atender cada nível individualmente sem e-mail, senha ou leitura prévia.
3. **4–11 min (Demo ao vivo em 3 atos):**
   - *Ato 1:* Pareamento em 2 toques (tablet do aluno libera falando o nome dele).
   - *Ato 2:* **Alfabeto e Palavras** — *"ClarIA, me ensina as vogais"* + soletrar palavra sugerida pelo próprio diretor.
   - *Ato 3:* **Leitura e Compreensão** — leitura sincronizada frase a frase + *"simplifica o texto"* + *"divide em blocos"* + *"marca a letra B e confirma"*.
4. **11–13 min (Benefício para gestão e docentes):** Menos sobrecarga docente + dados mensuráveis de aprendizagem.
5. **13–15 min (Fechamento):** Propor reserva em 1 das 3 vagas do **Piloto Gratuito de 60 dias** no 1º bimestre com Carta de Intenção.

---

## Parte 6 — Custos Reais (Unit Economics) e Modelos de Negócio B2B / B2G

### 6.1 Custo Variável Estimado (COGS) por Aluno Ativo/Mês
Premissas: 12 aulas/mês × 20 interações = **240 turnos/aluno/mês** (câmbio de referência: US$ 1,00 = R$ 5,80).

| Componente | Modelo Atual | Consumo / Aluno / Mês | Custo Estimado (BRL) |
| :--- | :--- | :--- | :---: |
| **LLM** | `gemini-3.5-flash-lite` | ~530k input + ~43k output tokens | **R$ 1,55** |
| **TTS (com cache em disco)** | `eleven_v4_turbo` / `eleven_flash_v2_5` | ~9.000 chars novos (65–70% via cache) | **R$ 2,10** |
| **STT** | `faster-whisper` local (ou STT nuvem em escala) | ~20 min áudio/mês | **R$ 0,60** |
| **Infraestrutura (VPS + DB)** | VPS 4 vCPU / 8 GB (~R$ 150/mês) rateada por 100 alunos | Fixo rateado | **R$ 1,50** |
| **TOTAL (1 escola / 100 alunos)** | — | — | **~R$ 5,75 / aluno / mês** |
| **TOTAL (Escala 500+ alunos)** | Com cache TTS global + context caching | — | **~R$ 3,80 / aluno / mês** |

> **Alerta de custo:** TTS (ElevenLabs) é o maior custo variável (~60% do COGS). Mantenha o cache global compartilhado entre escolas sempre ativo e use modelos Turbo/Flash (US$ 0,04/1k chars em vez de US$ 0,08).

### 6.2 Três Trilhas de Receita (B2B + ESG + B2G)

1. **B2B Educacional Privado & Sistema S (ciclo rápido — 30 a 90 dias):**
   - Alvos: **SESI/SENAI/SESC/SENAC** (Nova EJA), supletivos, escolas privadas de EJA e ONGs educacionais.
   - Preço sugerido: **R$ 1.490/mês** (até 60 alunos), **R$ 2.990/mês** (até 150 alunos), **R$ 18–25/aluno extra** + **R$ 1.500–3.000** de formação/implantação.
2. **B2B Corporativo / ESG — "Adote uma Escola de EJA" (ciclo privado com impacto público!):**
   - Alvos: indústrias, construtoras, supermercados, cooperativas e empresas locais com agenda ESG ou EJA interna.
   - A empresa paga **R$ 2.500 a R$ 6.000/mês** (R$ 30k–72k/ano) para patrocinar o ClarIA em uma escola pública da cidade (ou em sua própria turma de colaboradores) e recebe **Relatório Trimestral de Impacto Social**.
3. **B2G — Prefeituras e Secretarias de Educação (maior escala):**
   - Entrada via **Piloto sem ônus (60–90 dias)** -> **Dispensa por valor (Lei 14.133/2021)** para 1–3 escolas -> **CPSI (Marco Legal das Startups — LC 182/2021)**: Fase 1 de teste pago até **R$ 1.600.000** (12+12 meses) + Fase 2 de fornecimento direto sem nova licitação até **5x o limite (~R$ 8.000.000)** por até 24+24 meses.
   - Preço referência em volume: **R$ 12 a R$ 22 / aluno / mês** (R$ 140–240/aluno/ano).

### Tabela Resumo de Precificação e Margens

| Modelo / Plano | Público-Alvo | Preço Sugerido | COGS Estimado | Margem Bruta |
| :--- | :--- | :---: | :---: | :---: |
| **Piloto Validado (60 dias)** | 2–3 escolas parceiras (1º bimestre) | **R$ 0** (ou R$ 500/mês simbólico) | ~R$ 250–350/mês | Validação |
| **B2B Escola (até 60 alunos)** | Supletivos, EJA privada, ONGs | **R$ 1.490/mês** | ~R$ 345/mês | **~77%** |
| **B2B Sistema S / Rede (150 alunos)** | Unidades SESI/SENAC/redes | **R$ 2.990/mês** | ~R$ 720/mês | **~76%** |
| **B2B ESG — Escola Adotada** | Empresas patrocinando escola pública | **R$ 3.500/mês** | ~R$ 575/mês (100 alunos) | **~83%** |
| **B2G Prefeitura (500 alunos)** | Secretaria Municipal de Educação | **R$ 7.500/mês** (R$ 15/aluno) | ~R$ 1.900/mês | **~75%** |

---

## Parte 7 — Plano de Ação dos Próximos 14 Dias

1. **Semana 1 (Produto/Infra):**
   - Subir `claria-backend` em VPS fixa com HTTPS e gerar APK definitivo sem ngrok.
   - Proteger `/api/v1/agent/*` com token de sessão do tablet + rate-limit.
   - Implementar **persistência de progresso** (`Alfabeto` e `Leitura`) e **aba de Acompanhamento Pedagógico** no app do professor.
2. **Semana 2 (Comercial/Apresentação):**
   - Criar **One-Pager em PDF** (1 folha) + **Carta de Intenção de Piloto** (1 folha).
   - Mapear **15 alvos na região** (5 escolas públicas com EJA, 3 Sistema S/SESI, 4 supletivos/ONGs e 3 empresas locais para tese ESG).
   - Ensaiar a demo de 15 minutos 3 vezes com roteador 4G e vídeo de backup.
