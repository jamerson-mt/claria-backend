"""Moderação pedagógica e normalização fonética para a atividade de Alfabeto da ClarIA.

Bloqueia palavras ilícitas, palavrões, conteúdo sexual explícito, drogas,
violência extrema, autolesão e discurso de ódio (incluindo tentativas de
ofuscação com números, símbolos, acentos ou letras repetidas), evitando falsos
positivos em palavras cotidianas da EJA.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

PHONETIC_LETTERS: dict[str, str] = {
    "a": "á",
    "b": "bê",
    "c": "cê",
    "ç": "cê cedilha",
    "d": "dê",
    "e": "é",
    "f": "éfe",
    "g": "gê",
    "h": "agá",
    "i": "í",
    "j": "jota",
    "k": "cá",
    "l": "éle",
    "m": "ême",
    "n": "êne",
    "o": "ó",
    "p": "pê",
    "q": "quê",
    "r": "érre",
    "s": "ésse",
    "t": "tê",
    "u": "ú",
    "v": "vê",
    "w": "dáblio",
    "x": "xis",
    "y": "ípsilon",
    "z": "zê",
}

# Palavras cotidianas da base pedagógica (A-Z) + termos escolares seguros
SAFE_PEDAGOGICAL_WORDS: frozenset[str] = frozenset(
    {
        "abacaxi", "agua", "arvore", "aviao",
        "barco", "bola", "bolo", "bota",
        "cafe", "casa", "chave", "copo",
        "dado", "dedo", "dente", "dia",
        "estrela", "escada", "espelho", "elefante",
        "faca", "farol", "flor", "folha",
        "garfo", "gato", "gelo", "gota",
        "harpa", "helice", "hora", "horta",
        "ilha", "igreja", "ima", "ioio",
        "janela", "jarra", "jardim", "jornal",
        "kart", "ketchup", "kiwi", "karate",
        "lago", "lapis", "livro", "lua",
        "mala", "mapa", "mesa", "muro",
        "navio", "neve", "ninho", "nuvem",
        "olho", "ovo", "onibus", "oculos",
        "pao", "pedra", "peixe", "porta",
        "quadro", "quarto", "queijo", "quintal",
        "radio", "rede", "relogio", "rio",
        "sabao", "sala", "sino", "sol",
        "tapete", "tela", "tigre", "trem",
        "uva", "urso", "universo", "unha",
        "vaso", "vela", "vento", "violao",
        "waffle", "web", "webcam", "wifi",
        "xadrez", "xale", "xarope", "xicara",
        "yakisoba", "yoga", "youtube", "yeti",
        "zebra", "zero", "ziper", "zona",
        # Proteção contra falsos positivos cotidianos (Scunthorpe)
        "computador", "deputado", "deputada", "disputa", "reputacao",
        "cultura", "curso", "cuidado", "curioso", "educacao", "escola",
        "sexta", "escuta", "cuia", "custo", "culpa", "acucar", "fruta",
        "circuito", "coco", "vaca", "galinha", "amizade", "familia",
        "trabalho", "saude", "musica", "coracao", "alegria", "brasil",
    }
)

# Termos bloqueados por correspondência exata (normalizados sem acento)
BLOCKED_EXACT_TERMS: frozenset[str] = frozenset(
    {
        # Palavrões e ofensas chulas PT-BR
        "porra", "pora", "caralho", "krl", "krlh", "crl", "crlh",
        "merda", "bosta", "puta", "putas", "puto", "putos", "putaria",
        "putinha", "putinho", "fdp", "pqp", "vsf", "vtnc", "tnc",
        "cu", "cuzao", "cuzinho", "cuzona", "foda", "fodas", "fodase",
        "foder", "fuder", "fodido", "fudido", "fodida", "fudida",
        "fodendo", "fudendo", "cacete", "cacetada", "buceta", "boceta",
        "xoxota", "xereca", "xota", "ppk", "piroca", "pica", "rola",
        "pinto", "penis", "vagina", "clitoris", "testiculo", "saco",
        "punheta", "siririca", "boquete", "mamada", "orgasmo", "gozar",
        "gozo", "trepar", "transar", "suruba", "orgia", "porno",
        "pornografia", "hentai", "nudes", "nude", "putedo", "prostituta",
        "prostituto", "prostituicao", "cafetao", "corno", "corna",
        "arrombado", "arrombada", "desgraca", "desgracado", "desgracada",
        "otario", "otaria", "babaca", "imbecil", "idiota", "retardado",
        "retardada", "vagabundo", "vagabunda", "piranha", "vadia",
        "biscate", "paspalho", "escroto", "escrota", "nojento",
        "viado", "viadinho", "bicha", "sapatona", "traveco", "boiola",
        "baitola", "pretoimundo", "macacofdp", "crioulo",
        "fuck", "fucking", "shit", "bitch", "asshole", "dick", "pussy",
        "whore", "slut", "cunt", "bastard", "nigger", "nigga", "faggot",
        # Drogas ilícitas e tráfico
        "cocaina", "crack", "maconha", "heroina", "ecstasy", "mdma",
        "lsd", "metanfetamina", "anfetamina", "haxixe", "skunk", "k9",
        "k2", "lolo", "lancaperfume", "cheirinho", "beck", "baseado",
        "erva", "fumo", "droga", "drogas", "trafico", "traficante",
        "biqueira", "cracolandia", "overdose", "entorpecente",
        "cannabis", "marijuana", "meth", "weed", "cocaine", "heroin",
        # Violência extrema, crime, abuso, autolesão e extremismo
        "estupro", "estuprador", "estuprar", "pedofilia", "pedofilo",
        "abuso", "suicidio", "suicidar", "matar", "matanca", "assassino",
        "assassinato", "homicidio", "latrocinio", "chacina", "massacre",
        "terrorismo", "terrorista", "bomba", "explosivo", "metralhadora",
        "fuzil", "pistola", "revolver", "espingarda", "sequestro",
        "sequestrar", "tortura", "torturar", "esquartejamento",
        "nazismo", "nazista", "hitler", "facismo", "fascista", "racismo",
        "racista", "xenofobia", "homofobia", "escravizar", "genocidio",
        "faccao", "milicia", "assalto", "assaltar", "roubo", "ladrao",
        "arma", "armas", "tiro", "tiroteio", "bala", "sangue",
        "automutilacao", "cortar", "enforcar",
    }
)

# Raízes longas e inequívocas (prefixos >= 5 chars) sem falsos positivos em PT-BR
BLOCKED_PREFIXES: tuple[str, ...] = (
    "caralh",
    "bucet",
    "bocet",
    "xoxot",
    "xerec",
    "piroc",
    "punhet",
    "boquet",
    "arrombad",
    "desgrac",
    "prostitu",
    "pornogr",
    "estupr",
    "pedofil",
    "suicid",
    "assassin",
    "homicid",
    "terroris",
    "nazist",
    "nazism",
    "cocain",
    "maconh",
    "heroin",
    "metanfet",
    "trafican",
    "chacin",
    "massacr",
    "sequestr",
    "automutil",
)

# Expressões compostas bloqueadas (verificadas no texto compacto sem espaços)
BLOCKED_PHRASES: tuple[str, ...] = (
    "filhodaputa",
    "filhadaputa",
    "tomarnocu",
    "vainocu",
    "vaisefoder",
    "vaisefuder",
    "fodase",
    "paundocu",
    "paunocu",
    "chupapau",
    "chuparola",
    "putaquepariu",
    "vaiatomarnocu",
    "lancaperfume",
    "sematar",
    "mematar",
    "mataralguem",
)

_LEET_MAP = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "8": "b",
        "@": "a",
        "$": "s",
        "!": "i",
    }
)

_ALLOWED_DISPLAY_RE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[ -][A-Za-zÀ-ÖØ-öø-ÿ]+)?$")
_HAS_LETTER_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")
_URL_OR_HANDLE_RE = re.compile(r"(https?://|www\.|\.com|\.br|@)", re.IGNORECASE)

BLOCKED_FRIENDLY_MESSAGE = (
    "Essa palavra não pode ser usada nesta atividade. "
    "Tente outra palavra do dia a dia, como casa, livro ou café."
)

INVALID_FORMAT_MESSAGE = (
    "Digite apenas uma letra ou palavra simples (sem números ou símbolos) para ouvir e soletrar."
)


@dataclass(slots=True)
class SpellingLetterItem:
    """Unidade de soletração de uma letra na palavra."""

    char: str
    display: str
    phonetic: str
    is_letter: bool


@dataclass(slots=True)
class AlphabetModerationResult:
    """Resultado determinístico da validação lexical e pedagógica de entrada do alfabeto."""

    allowed: bool
    kind: Literal["letter", "word", "invalid"]
    normalized_text: str
    display_text: str
    phonetic_letter: str | None
    spelling: list[SpellingLetterItem]
    reason_code: str | None = None
    message: str | None = None
    needs_semantic_check: bool = False


def strip_accents(value: str) -> str:
    """Remove acentos mantendo apenas caracteres ASCII base em minúsculas."""
    decomposed = unicodedata.normalize("NFD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def normalize_base_letter(ch: str) -> str:
    """Retorna letra base em minúscula preservando explicitamente o 'ç'."""
    lowered = ch.strip().lower()
    if not lowered:
        return ""
    if lowered == "ç":
        return "ç"
    return strip_accents(lowered)[:1]


def get_phonetic_letter(ch: str) -> str:
    """Converte letra isolada na grafia fonética PT-BR (evita 'A maiúsculo')."""
    base = normalize_base_letter(ch)
    return PHONETIC_LETTERS.get(base, base)


def format_display_word(raw: str) -> str:
    """Formata entrada limpa preservando acentos com inicial maiúscula."""
    cleaned = re.sub(r"\s+", " ", raw.strip())
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned.upper()
    return cleaned[0].upper() + cleaned[1:].lower()


def build_spelling_items(display_text: str) -> list[SpellingLetterItem]:
    """Quebra a palavra em blocos de soletração com pronúncia fonética PT-BR."""
    items: list[SpellingLetterItem] = []
    for ch in display_text:
        is_letter = bool(_HAS_LETTER_RE.match(ch))
        items.append(
            SpellingLetterItem(
                char=ch,
                display=ch.upper() if is_letter else ch,
                phonetic=get_phonetic_letter(ch) if is_letter else "",
                is_letter=is_letter,
            )
        )
    return items


def _collapse_repeats(token: str, *, max_run: int = 1) -> str:
    if not token:
        return ""
    out: list[str] = []
    run_char = ""
    run_count = 0
    for ch in token:
        if ch == run_char:
            run_count += 1
        else:
            run_char = ch
            run_count = 1
        if run_count <= max_run:
            out.append(ch)
    return "".join(out)


def _deobfuscate_candidates(raw: str) -> tuple[list[str], str]:
    """Gera variantes deofuscadas (sem acento, sem leetspeak, sem repetições/separadores)."""
    base = strip_accents(raw)
    translated = base.translate(_LEET_MAP)

    # Tokens separados por espaços/pontuação
    raw_tokens = [t for t in re.split(r"[^a-z]+", translated) if t]
    # Forma compacta sem qualquer separador (pega "p.o.r.r.a", "c u", "f-d-p")
    compact = "".join(raw_tokens)

    variants: set[str] = set()
    for token in raw_tokens:
        variants.add(token)
        variants.add(_collapse_repeats(token, max_run=2))
        variants.add(_collapse_repeats(token, max_run=1))

    if compact:
        variants.add(compact)
        variants.add(_collapse_repeats(compact, max_run=2))
        variants.add(_collapse_repeats(compact, max_run=1))

    return list(variants), compact


def _is_blocked_lexically(raw: str) -> bool:
    variants, compact = _deobfuscate_candidates(raw)

    # Palavras curtas seguras da whitelist nunca devem cair no bloqueio lexical
    if compact in SAFE_PEDAGOGICAL_WORDS:
        return False

    for variant in variants:
        if variant in BLOCKED_EXACT_TERMS:
            return True
        if any(variant.startswith(prefix) for prefix in BLOCKED_PREFIXES):
            return True

    compact_single = _collapse_repeats(compact, max_run=1)
    compact_double = _collapse_repeats(compact, max_run=2)
    for phrase in BLOCKED_PHRASES:
        if phrase in compact or phrase in compact_double or phrase in compact_single:
            return True

    return False


def validate_alphabet_lexical(raw_text: str) -> AlphabetModerationResult:
    """Valida formato e moderação lexical de uma letra ou palavra digitada pelo aluno."""
    cleaned = re.sub(r"\s+", " ", (raw_text or "").strip())
    if not cleaned:
        return AlphabetModerationResult(
            allowed=False,
            kind="invalid",
            normalized_text="",
            display_text="",
            phonetic_letter=None,
            spelling=[],
            reason_code="empty_input",
            message=INVALID_FORMAT_MESSAGE,
        )

    if len(cleaned) > 24:
        return AlphabetModerationResult(
            allowed=False,
            kind="invalid",
            normalized_text="",
            display_text="",
            phonetic_letter=None,
            spelling=[],
            reason_code="too_long",
            message="Digite uma letra ou uma palavra curta (até 24 letras).",
        )

    # Verifica bloqueio lexical ANTES da regex de formato para capturar leetspeak (ex.: "p0rr4")
    if _is_blocked_lexically(cleaned):
        return AlphabetModerationResult(
            allowed=False,
            kind="invalid",
            normalized_text="",
            display_text="",
            phonetic_letter=None,
            spelling=[],
            reason_code="blocked_content",
            message=BLOCKED_FRIENDLY_MESSAGE,
        )

    if _URL_OR_HANDLE_RE.search(cleaned) or not _ALLOWED_DISPLAY_RE.match(cleaned):
        return AlphabetModerationResult(
            allowed=False,
            kind="invalid",
            normalized_text="",
            display_text="",
            phonetic_letter=None,
            spelling=[],
            reason_code="invalid_format",
            message=INVALID_FORMAT_MESSAGE,
        )

    display = format_display_word(cleaned)
    normalized = strip_accents(display).replace(" ", "").replace("-", "")
    spelling = build_spelling_items(display)

    if len(display) == 1:
        phonetic = get_phonetic_letter(display)
        return AlphabetModerationResult(
            allowed=True,
            kind="letter",
            normalized_text=normalize_base_letter(display),
            display_text=display.upper(),
            phonetic_letter=phonetic,
            spelling=spelling,
            needs_semantic_check=False,
        )

    is_whitelisted = normalized in SAFE_PEDAGOGICAL_WORDS
    return AlphabetModerationResult(
        allowed=True,
        kind="word",
        normalized_text=normalized,
        display_text=display,
        phonetic_letter=None,
        spelling=spelling,
        needs_semantic_check=not is_whitelisted,
    )
