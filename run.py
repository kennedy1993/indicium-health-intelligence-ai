"""Ponto de entrada da linha de comando.

Uso:
    python run.py etl [--force]          # pipeline ETL (CSV → DuckDB)
    python run.py index                  # indexa documentação oficial e metodologia no RAG
    python run.py ask "pergunta" [--uf SP]
    python run.py report [--uf SP]       # gera relatório PDF completo
    python run.py dictionary             # gera docs/DATA_DICTIONARY.md a partir do CSV
    python run.py diagram                # gera diagrams/architecture.pdf
    python run.py app                    # inicia o dashboard Streamlit
    python run.py setup                  # etl + index + diagram
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def cmd_etl(args: argparse.Namespace) -> None:
    from src.data.pipeline import run_etl

    run = run_etl(force=args.force)
    print(f"ETL {run['status']} | run_id={run['run_id']} | versão={run.get('data_version')} | "
          f"linhas={run.get('rows_out', '-')}")


def cmd_index(_: argparse.Namespace) -> None:
    from src.tools.context import ToolContext

    ctx = ToolContext()
    kb = ctx.knowledge
    n = 0
    pdfs = sorted(ROOT.glob("Dicionario_de_Dados*.pdf")) + sorted((ROOT / "data" / "raw").glob("Dicionario*.pdf"))
    for pdf in pdfs[:1]:
        n += kb.index_pdf(pdf, "Ministério da Saúde – Dicionário de Dados SIVEP-Gripe")
    for md in ("METHODOLOGY.md", "DATA_DICTIONARY.md", "GOVERNANCE.md"):
        path = ROOT / "docs" / md
        if path.exists():
            n += kb.index_markdown(path, "Indicium Health Intelligence – documentação do projeto")
    print(f"Trechos indexados/atualizados: {n} | total no banco vetorial: {kb.store.count()}")


def cmd_ask(args: argparse.Namespace) -> None:
    from src.agents.graph import HealthIntelligenceAgent

    state = HealthIntelligenceAgent().ask(args.question, {"uf": args.uf} if args.uf else None)
    print(state["answer"])
    print("\n--- Indicadores ---")
    for i in state.get("indicators", []) + state.get("auxiliary_indicators", []):
        print(f"[{i['status']}] {i['name']}: {i['value']} {i['unit']}")
    print("\n--- Fontes de notícias ---")
    for it in (state.get("news") or {}).get("items", [])[:10]:
        print(f"- ({it['source_type']}) {it['source_name']}: {it['title']} <{it['url']}>")
    if state.get("report_path"):
        print(f"\nRelatório: {state['report_path']}")
    print(f"\nexecution_id={state['execution_id']} status={state['status']} nós={state.get('nodes')}")


def cmd_report(args: argparse.Namespace) -> None:
    args.question = "Gere um relatório epidemiológico atualizado de SRAG"
    cmd_ask(args)


def cmd_dictionary(_: argparse.Namespace) -> None:
    from scripts.build_data_dictionary import main

    main()


def cmd_diagram(_: argparse.Namespace) -> None:
    from scripts.build_architecture_diagram import main

    main()


def cmd_app(_: argparse.Namespace) -> None:
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(ROOT / "app" / "main.py")], check=False)


def cmd_setup(args: argparse.Namespace) -> None:
    args.force = False
    cmd_etl(args)
    cmd_index(args)
    cmd_diagram(args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Indicium Health Intelligence AI")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("etl")
    p.add_argument("--force", action="store_true", help="Recarrega mesmo se a versão já estiver carregada")
    p.set_defaults(func=cmd_etl)
    sub.add_parser("index").set_defaults(func=cmd_index)
    p = sub.add_parser("ask")
    p.add_argument("question")
    p.add_argument("--uf", default=None)
    p.set_defaults(func=cmd_ask)
    p = sub.add_parser("report")
    p.add_argument("--uf", default=None)
    p.set_defaults(func=cmd_report)
    sub.add_parser("dictionary").set_defaults(func=cmd_dictionary)
    sub.add_parser("diagram").set_defaults(func=cmd_diagram)
    sub.add_parser("app").set_defaults(func=cmd_app)
    sub.add_parser("setup").set_defaults(func=cmd_setup)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
