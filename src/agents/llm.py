"""Fábrica de modelos de linguagem (LangChain), independente de provedor.

O provedor é escolhido por ``LLM_PROVIDER`` sem alterar regras de negócio.
Quando nenhum provedor está configurado, retorna ``None`` e o agente usa o
narrador determinístico (explicitamente identificado na resposta e na auditoria).
"""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from src.config.settings import Settings

#: Provedores com API compatível com a da OpenAI (mesmo cliente, outro endereço).
OPENAI_COMPATIBLE_URLS = {
    "openai": None,
    "xai": "https://api.x.ai/v1",               # Grok (xAI) – console.x.ai
    "groq": "https://api.groq.com/openai/v1",   # Groq – console.groq.com
}


def get_chat_model(settings: Settings) -> BaseChatModel | None:
    """Instancia o modelo de chat configurado (ou ``None`` se desabilitado)."""
    if not settings.llm_enabled:
        return None
    key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    model = settings.effective_llm_model
    if settings.llm_provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        # Modelos Claude atuais não aceitam parâmetros de amostragem (temperature/top_p).
        return ChatAnthropic(model=model, api_key=key, max_tokens=settings.llm_max_tokens,
                             timeout=settings.llm_timeout_seconds, max_retries=2)
    if settings.llm_provider in OPENAI_COMPATIBLE_URLS:
        from langchain_openai import ChatOpenAI

        base_url = settings.llm_base_url or OPENAI_COMPATIBLE_URLS[settings.llm_provider]
        return ChatOpenAI(model=model, api_key=key, temperature=0, base_url=base_url,
                          max_tokens=settings.llm_max_tokens, timeout=settings.llm_timeout_seconds, max_retries=2)
    if settings.llm_provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=model, temperature=0, base_url=settings.llm_base_url or "http://localhost:11434")
    return None


def message_text(message: object) -> str:
    """Extrai apenas o texto final de uma mensagem LangChain (ignora blocos de raciocínio)."""
    text = getattr(message, "text", None)  # propriedade em langchain-core >= 1.0
    if isinstance(text, str) and text:
        return text
    content = getattr(message, "content", "")
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content)
