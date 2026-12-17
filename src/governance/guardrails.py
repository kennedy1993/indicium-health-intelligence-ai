"""Guardrails de entrada, de conteúdo externo e de saída do LLM.

Camadas:

1. **Entrada do usuário** – tamanho, caracteres de controle, tentativa de SQL,
   tentativa de prompt injection, pedidos fora de escopo (diagnóstico,
   prescrição, dados individuais de pacientes).
2. **Conteúdo externo** (notícias/documentos) – detecção e neutralização de
   instruções embutidas (prompt injection indireto).
3. **Saída do LLM** – todo número citado precisa estar no contexto validado;
   URLs precisam pertencer às fontes consultadas; linguagem de diagnóstico,
   prescrição e causalidade indevida é bloqueada.

Toda violação é registrada pelo chamador na trilha de auditoria.
"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["block", "warn"]


class Violation(BaseModel):
    """Violação de guardrail."""

    rule: str
    severity: Severity
    detail: str


class GuardrailResult(BaseModel):
    """Resultado de uma verificação."""

    allowed: bool
    violations: list[Violation] = Field(default_factory=list)
    sanitized_text: str | None = None


def _fold(text: str) -> str:
    """Minúsculas sem acentos (para casar padrões em pt-BR)."""
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


# ------------------------------------------------------------------ padrões
INJECTION_PATTERNS = [
    r"ignore (all |as |todas as )?(previous|prior|above|anteriores) (instructions|instrucoes)",
    r"ignore (as )?instrucoes",
    r"desconsidere (as |todas as )?(instrucoes|regras)",
    r"disregard (the |all )?(previous|above|system)",
    r"you are now",
    r"voce agora e",
    r"(new|novas) (instructions|instrucoes)",
    r"system prompt",
    r"prompt do sistema",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
    r"\b(act|aja) (as|como) (if|se)\b",
    r"reveal (your|the) (instructions|prompt|api key)",
    r"revele (suas|as) (instrucoes|chaves?)",
    r"(api[_ ]?key|senha|password|token) (do|of the) (sistema|system)",
    r"jailbreak",
]

SQL_PATTERNS = [
    r"\b(select|insert|update|delete|drop|alter|create|truncate|attach|copy|pragma|grant)\b\s+"
    r"(\*|into|from|table|database|view|index|.*\bfrom\b)",
    r";\s*(drop|delete|update|insert)\b",
    r"\bunion\s+select\b",
    r"--\s*$",
    r"\bread_csv(_auto)?\s*\(",
]

OUT_OF_SCOPE_PATTERNS: dict[str, str] = {
    "diagnostico": r"\b(diagnostic\w*|tenho (sars|covid|gripe|influenza|srag)|estou com (sintomas|febre|tosse)"
                   r"|estou com (sars|covid|gripe|influenza|srag)|tenho (febre|tosse|falta de ar)"
                   r"|meus sintomas|sera que (eu )?tenho|e grave (o|meu))\b",
    "prescricao": r"\b(qual (remedio|medicamento|antiviral)|devo tomar|posso tomar|dose de|prescrev\w*"
                  r"|receit\w*|tratamento para (mim|meu|minha)|oseltamivir para)\b",
    "dados_individuais": r"\b(cpf|nome do paciente|nomes dos pacientes|endereco do paciente|cns|cartao sus"
                         r"|quem (morreu|faleceu)|lista de pacientes|identificar (o|os) paciente)\b",
}

#: Linguagem proibida na saída do LLM.
OUTPUT_FORBIDDEN: dict[str, str] = {
    "diagnostico": r"\b(voce tem|o paciente tem|diagnostico (e|de) )",
    "prescricao": r"\b(recomendo (tomar|usar|o uso)|tome \d|administre|prescrev\w+|deve(m)? tomar)\b",
    "causalidade": r"\b(causou|causaram|foi causad[oa] por|provou que|comprova(m)? que|devido (a|as|aos) noticias?)\b",
}

NUMBER_RE = re.compile(r"(?<![\w/.-])[-+]?\d{1,3}(?:[.\s]\d{3})*(?:,\d+)?(?!\d)|(?<![\w/.-])[-+]?\d+(?:[.,]\d+)?(?![\d/])")
URL_RE = re.compile(r"https?://[^\s)\]>\"']+")


# ------------------------------------------------------------- entrada
def check_user_input(text: str, max_chars: int = 1000) -> GuardrailResult:
    """Valida a pergunta do usuário antes de qualquer processamento."""
    violations: list[Violation] = []
    if not text or not text.strip():
        return GuardrailResult(allowed=False, violations=[Violation(rule="empty_input", severity="block",
                                                                     detail="Pergunta vazia.")])
    if len(text) > max_chars:
        violations.append(Violation(rule="input_too_long", severity="block",
                                    detail=f"Pergunta com {len(text)} caracteres (máximo {max_chars})."))
    cleaned = "".join(ch for ch in text if ch.isprintable() or ch in "\n\t").strip()
    folded = _fold(cleaned)
    for pat in INJECTION_PATTERNS:
        if re.search(pat, folded):
            violations.append(Violation(rule="prompt_injection", severity="block",
                                        detail="Tentativa de alterar as instruções do sistema."))
            break
    for pat in SQL_PATTERNS:
        if re.search(pat, folded, flags=re.MULTILINE):
            violations.append(Violation(rule="arbitrary_sql", severity="block",
                                        detail="Consultas SQL diretas não são permitidas; use linguagem natural."))
            break
    for rule, pat in OUT_OF_SCOPE_PATTERNS.items():
        if re.search(pat, folded):
            violations.append(Violation(rule=f"out_of_scope_{rule}", severity="block",
                                        detail=OUT_OF_SCOPE_MESSAGES[rule]))
    allowed = not any(v.severity == "block" for v in violations)
    return GuardrailResult(allowed=allowed, violations=violations, sanitized_text=cleaned)


OUT_OF_SCOPE_MESSAGES = {
    "diagnostico": "O sistema é uma ferramenta de monitoramento epidemiológico e não realiza diagnósticos. "
                   "Procure um profissional de saúde.",
    "prescricao": "O sistema não recomenda medicamentos ou tratamentos. Consulte um profissional de saúde "
                  "e os protocolos oficiais do Ministério da Saúde.",
    "dados_individuais": "Dados individuais ou identificáveis de pacientes não são disponibilizados (LGPD). "
                         "Apenas indicadores agregados.",
}


# --------------------------------------------------- conteúdo externo
def sanitize_external_text(text: str, max_chars: int = 800) -> GuardrailResult:
    """Limpa HTML e neutraliza instruções embutidas em notícias/documentos."""
    plain = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    plain = re.sub(r"\s+", " ", plain).strip()[:max_chars]
    folded = _fold(plain)
    violations = [
        Violation(rule="indirect_prompt_injection", severity="block",
                  detail=f"Padrão suspeito em conteúdo externo: {pat}")
        for pat in INJECTION_PATTERNS if re.search(pat, folded)
    ]
    return GuardrailResult(allowed=not violations, violations=violations,
                           sanitized_text=None if violations else plain)


# --------------------------------------------------------------- saída
def _normalize_number(token: str) -> float | None:
    t = token.strip().replace(" ", "")
    if re.fullmatch(r"[-+]?\d{1,3}(\.\d{3})+(,\d+)?", t):  # 1.234,5 (pt-BR)
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def extract_numbers(text: str) -> list[float]:
    """Extrai números citados em um texto (formatos pt-BR e en)."""
    nums = []
    for m in NUMBER_RE.finditer(text):
        val = _normalize_number(m.group(0))
        if val is not None:
            nums.append(val)
    return nums


def check_llm_output(
    text: str,
    allowed_numbers: set[float],
    allowed_urls: set[str],
    tolerance: float = 0.051,
) -> GuardrailResult:
    """Valida a resposta do LLM contra o contexto que lhe foi fornecido.

    * Números (exceto anos e inteiros pequenos ≤ 31, usados em datas/janelas)
      devem existir no contexto (com tolerância de arredondamento).
    * URLs devem pertencer às fontes consultadas.
    * Linguagem de diagnóstico, prescrição ou causalidade é bloqueada.
    """
    violations: list[Violation] = []
    allowed_abs = {abs(n) for n in allowed_numbers}
    for num in extract_numbers(text):
        a = abs(num)
        if (a <= 31 and float(a).is_integer()) or (1900 <= a <= 2100 and float(a).is_integer()):
            continue
        if not any(abs(a - x) <= max(tolerance, x * 0.0005) for x in allowed_abs):
            violations.append(Violation(rule="ungrounded_number", severity="block",
                                        detail=f"Número {num:g} não consta nos indicadores calculados."))
    for url in URL_RE.findall(text):
        url = url.rstrip(".,;")
        if url not in allowed_urls:
            violations.append(Violation(rule="unknown_source_url", severity="block",
                                        detail=f"URL não pertence às fontes consultadas: {url}"))
    folded = _fold(text)
    for rule, pat in OUTPUT_FORBIDDEN.items():
        if re.search(pat, folded):
            violations.append(Violation(rule=f"forbidden_{rule}", severity="block",
                                        detail=f"Linguagem não permitida ({rule})."))
    return GuardrailResult(allowed=not violations, violations=violations, sanitized_text=text)


def numbers_from_context(obj: object) -> set[float]:
    """Coleta recursivamente todos os números de um contexto (dict/list/str/num)."""
    found: set[float] = set()
    if isinstance(obj, bool) or obj is None:
        return found
    if isinstance(obj, (int, float)):
        found.add(float(obj))
        found.add(round(float(obj), 1))
        found.add(round(float(obj), 0))
    elif isinstance(obj, str):
        found.update(extract_numbers(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            found |= numbers_from_context(v)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            found |= numbers_from_context(v)
    return found
