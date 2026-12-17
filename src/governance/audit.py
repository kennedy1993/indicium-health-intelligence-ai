"""Trilha de auditoria (append-only, JSON Lines).

Registra decisões OPERACIONAIS do agente (nós executados, ferramentas, consultas,
indicadores, fontes, validações, modelo de LLM, tempos e erros). Não armazena
raciocínio interno do modelo nem dados pessoais: a pergunta do usuário é
gravada após sanitização e truncada.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    """Execução de uma ferramenta."""

    name: str
    args: dict = Field(default_factory=dict)
    status: str = "ok"
    elapsed_ms: float = 0.0
    error: str | None = None


class AuditRecord(BaseModel):
    """Registro completo de uma execução do agente."""

    execution_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    request: str
    intent: dict = Field(default_factory=dict)
    agent: str = "HealthIntelligenceOrchestrator"
    nodes_executed: list[str] = Field(default_factory=list)
    tools_used: list[ToolCall] = Field(default_factory=list)
    queries: list[dict] = Field(default_factory=list)
    indicators: list[dict] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)
    validation: dict = Field(default_factory=dict)
    guardrail_violations: list[dict] = Field(default_factory=list)
    llm: dict = Field(default_factory=dict)
    data_version: str | None = None
    evidence_sufficient: bool = True
    report_path: str | None = None
    elapsed_ms: float = 0.0
    errors: list[str] = Field(default_factory=list)
    status: str = "completed"


class AuditLogger:
    """Persiste e lê registros de auditoria."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    def _file(self, prefix: str) -> Path:
        return self.directory / f"{prefix}_{datetime.now(timezone.utc):%Y%m%d}.jsonl"

    def write(self, record: AuditRecord) -> Path:
        """Acrescenta o registro ao arquivo do dia."""
        path = self._file("audit")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(record.model_dump_json() + "\n")
        if record.guardrail_violations:
            with self._file("guardrail_violations").open("a", encoding="utf-8") as fh:
                for v in record.guardrail_violations:
                    fh.write(json.dumps({"execution_id": record.execution_id,
                                         "timestamp": record.timestamp.isoformat(), **v},
                                        ensure_ascii=False) + "\n")
        return path

    def read(self, prefix: str = "audit", limit: int = 500) -> list[dict]:
        """Lê os registros mais recentes."""
        rows: list[dict] = []
        for path in sorted(self.directory.glob(f"{prefix}_*.jsonl"), reverse=True):
            for line in reversed(path.read_text(encoding="utf-8").splitlines()):
                if line.strip():
                    rows.append(json.loads(line))
                if len(rows) >= limit:
                    return rows
        return rows

    def summary_frame(self, limit: int = 500) -> pd.DataFrame:
        """Tabela resumida para o painel de governança."""
        rows = self.read(limit=limit)
        return pd.DataFrame([{
            "execution_id": r["execution_id"],
            "timestamp": r["timestamp"],
            "status": r["status"],
            "pergunta": r["request"][:80],
            "ferramentas": ", ".join(t["name"] for t in r.get("tools_used", [])),
            "indicadores": len(r.get("indicators", [])),
            "fontes": len(r.get("sources", [])),
            "violações": len(r.get("guardrail_violations", [])),
            "evidência_suficiente": r.get("evidence_sufficient"),
            "llm": f"{r.get('llm', {}).get('provider')}/{r.get('llm', {}).get('model')}",
            "tempo_ms": r.get("elapsed_ms"),
        } for r in rows])
