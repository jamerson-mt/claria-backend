# 01 — Estrutura Pedagógica e Fluxo de Módulos do MVP (Português: Alfabetização e Letramento EJA)

> **Escopo deste documento:** Definir **antes de escrever código** a arquitetura curricular e o fluxo completo de atividades do **MVP inicial do ClarIA**, focado em **Língua Portuguesa (Alfabetização e Letramento Funcional)** para a Educação de Jovens e Adultos (EJA), deixando claro como cada módulo se encaixa no seguinte e como o conteúdo será adaptado à realidade de cada escola parceira.

---

## 1. Por que começar focado em Português (Alfabetização e Letramento)?

Em qualquer turma de EJA (Anos Iniciais / 1º Segmento e transição para Anos Finais), **leitura e escrita são a base de todas as outras disciplinas**. Um adulto que não lê com autonomia trava em matemática (não entende o enunciado), em ciências, no trabalho (avisos de segurança, escalas, mensagens) e na cidadania (receitas médicas, itinerários, formulários).

Ao concentrar o MVP em **uma trilha coerente e completa de Alfabetização e Letramento**, a equipe evita construir várias coisas pela metade e entrega à escola **uma progressão pedagógica fechada**:

1. **Reconhecer sons e letras** (Consciência Fonológica & Alfabeto)
2. **Juntar sílabas e formar palavras reais** (Decodificação & Consciência Silábica) — *a ponte que falta hoje*
3. **Ler e compreender textos do cotidiano** (Fluência & Letramento Funcional)
4. **Escrever palavras e mensagens úteis da vida adulta** (Produção Funcional Guiada)

---

## 2. Fluxo Geral da Jornada do Aluno no MVP

1. **Tablet na Sala (Código de 2 dígitos)** -> **Professor libera em 2 toques**.
2. **1º acesso:** passa pela **Calibração Adaptativa (Voz + Tela)**; acessos seguintes vão direto para o **Hub de Estudos**.
3. **Hub de Estudos (Trilha Recomendada pelo MAPE-K):**
   - **Módulo 1:** Alfabeto e Palavras (`PRONTO`)
   - **Módulo 2:** Sílabas e Formação de Palavras (`3ª ATIVIDADE — PRÓXIMA`)
   - **Módulo 3:** Leitura e Compreensão (`PRONTO`)
   - **Módulo 4:** Escrita Funcional do Cotidiano (`4ª ATIVIDADE — OPCIONAL MVP+`)
4. **Retorno contínuo:** telemetria MAPE-K + progresso persistido alimentam o **Painel do Professor**.

### Roteamento Inteligente pelo Perfil (Sem Rotular o Aluno)
| Perfil do Aluno | Trilha Destacada ("Recomendado para hoje") | Nível Inicial de Suporte |
| :--- | :--- | :--- |
| **Não alfabetizado / Início absoluto** | Módulo 1 (Alfabeto) -> Módulo 2 (Sílabas) | Voz acompanhando tudo, fonte ampliada, layout simplificado |
| **Reconhece letras, lê soletrando** | Módulo 2 (Sílabas) -> Módulo 3 Nível 1 (Textos curtos) | Leitura frase a frase + divisão em blocos ativada |
| **Lê frases, precisa evoluir compreensão/escrita** | Módulo 3 (Leitura) -> Módulo 4 (Escrita Funcional) | Leitura sob demanda, glossário, dicas e evidências |

---

## 3. Detalhamento dos 4 Módulos do MVP de Português

### Módulo 1 — Alfabeto, Sons e Palavras do Cotidiano (`PRONTO` — `/student/alphabet`)
- **Objetivo pedagógico:** Relação grafema–fonema (letra <-> som), vogais/consoantes, vocabulário adulto (sem infantilização) e soletração livre moderada.
- **Já implementado:** Tour das 5 vogais, A–Z com ilustrações limpas, campo livre com filtro duplo anti-conteúdo ilícito e Action Dispatcher completo.
- **Adaptação escolar futura:** Incluir palavras geradoras do bairro/turma trabalhadas pela professora.

### Módulo 2 — Sílabas e Formação de Palavras (`PRÓXIMA ATIVIDADE` — `/student/syllables`)
- **Por que esta é a escolha #1 para 3ª atividade:** Fecha o degrau pedagógico entre letras isoladas (Mód. 1) e textos completos (Mód. 3). Na alfabetização em português, o "clique" ocorre ao unir sílabas em palavras reais (`CA-SA`, `SA-Ú-DE`, `TRA-BA-LHO`).
- **3 modos progressivos na mesma tela limpa:**
  1. **Famílias Silábicas com Voz:** `BA-BE-BI-BO-BU` com palavras reais do cotidiano.
  2. **Monte a Palavra (Blocos Silábicos):** ClarIA fala a palavra + mostra imagem + sílabas embaralhadas grandes; ao tocar em cada sílaba, ouve o som dela.
  3. **Complete a Sílaba que Falta:** frase curta com 1 sílaba faltando (`[PON]` `[PAN]` `[PEN]`), fazendo a ponte direta para o Módulo 3.
- **Voz (Agent-Driven UI):** *"mostra a família do M"*, *"repete devagar"*, *"coloca a sílaba TRA"*, *"me dá uma dica"*.
- **Adaptação MAPE-K:** Erros consecutivos reduzem distratores e destacam a 1ª sílaba; acertos avançam de dissílabas simples para trissílabas e sílabas complexas.

### Módulo 3 — Leitura e Compreensão do Cotidiano (`PRONTO` — `/student/reading`)
- **Já implementado:** 5 textos reais (aviso comunitário, segurança no trabalho, saúde, transporte, cidadania), leitura sincronizada frase a frase, Dividir, Simplificar, Modo Foco, Ajuda ClarIA (Explicar/Dicas/Glossário/Exemplo) e controle total por voz.
- **Expansão para piloto (15–18 textos em 3 níveis):**
  - *Nível 1 (curtos):* placas, horários, receita simples, bilhete escolar.
  - *Nível 2 (trabalho/comunidade):* comunicados, normas de segurança, recados profissionais, contas.
  - *Nível 3 (cidadania):* direitos do consumidor, edital de curso, notícia local, documentos.

### Módulo 4 — Escrita Funcional e Prática Guiada (`MVP+` — `/student/writing`)
- **Objetivo pedagógico:** Fechar o ciclo completo (**Ouvir -> Ler -> Escrever**) sem correção punitiva.
- **2 práticas úteis da vida adulta:**
  1. **Ditado Gentil da ClarIA:** ClarIA dita palavra/frase útil, aluno digita com suporte sonoro e recebe devolutiva acolhedora destacando acertos e ajustes pontuais.
  2. **Recado / Formulário do Cotidiano:** preencher ficha simples (nome/bairro/data) ou recado prático de trabalho/escola.

---

## 4. Escopo: Apresentação vs. Piloto 1º Bimestre

| Versão | Módulos | Conteúdo | Meta |
| :--- | :--- | :--- | :--- |
| **MVP de Apresentação** | Mód. 1 + Mód. 2 + Mód. 3 | A–Z + ~15 palavras silábicas + 5 textos | Demonstrar a escada completa (Letra -> Sílaba -> Texto) e fechar Cartas de Intenção |
| **MVP Piloto (60 dias)** | Mód. 1 + Mód. 2 + Mód. 3 (expandido) + Mód. 4 | A–Z + ~40 palavras silábicas + 15–18 textos + 10 práticas de escrita | Sustentar 8–12 aulas reais com progresso salvo e relatório docente |
| **Contrato Anual** | Trilha completa + Textos da escola + (futuro) Matemática | Catálogo contínuo + personalização por escola | Renovação e expansão |

---

## 5. Como Personalizar para Cada Escola Sem Quebrar o Modelo SaaS

Separe o produto em **90% Núcleo Padrão** (pareamento, calibração, voz, MAPE-K, telas dos 4 módulos) + **10% Camada Configurável por Escola** (nome/turmas, níveis ativos por turma e 2 a 5 textos/palavras reais sugeridos pela própria coordenação). Isso encanta a escola sem transformar a equipe em fábrica de software sob medida.
