"""Orquestração do pipeline ETL (Extract → Transform → Load).

Reexecutável e idempotente: se a mesma versão do arquivo (SHA-256) já estiver
carregada, a carga é ignorada (a menos que ``force=True``). Toda execução,
inclusive as que falham, é registrada em ``pipeline_runs``.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from src.config.settings import Settings, get_settings
from src.data.cleaning import transform
from src.data.database import Database
from src.data.ingestion import extract, file_sha256
from src.governance.monitoring import get_logger

log = get_logger(__name__)


def run_etl(settings: Settings | None = None, force: bool = False, csv_path: Path | None = None) -> dict:
    """Executa o pipeline completo e retorna o registro da execução."""
    settings = settings or get_settings()
    db = Database(settings.database_path)
    source = csv_path or settings.raw_csv_path
    run = {
        "run_id": uuid.uuid4().hex[:12],
        "started_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "source_file": source.name,
        "status": "running",
    }
    try:
        sha = file_sha256(source)
        run["source_sha256"] = sha
        data_version = f"{source.stem}@{sha[:10]}"
        run["data_version"] = data_version
        if not force and db.is_version_loaded(sha):
            run.update(status="skipped_already_loaded", finished_at=datetime.now(timezone.utc).replace(tzinfo=None))
            db.record_run(run)
            log.info("etl_skipped", extra={"run_id": run["run_id"], "data_version": data_version})
            return run

        log.info("etl_extract_start", extra={"run_id": run["run_id"], "source": str(source)})
        raw, meta = extract(source)
        run["rows_in"] = meta.n_rows

        if settings.pseudonymization_salt.get_secret_value() == "troque-este-salt-no-env":
            log.warning("default_pseudonymization_salt", extra={"run_id": run["run_id"]})
        clean, report = transform(raw, settings.pseudonymization_salt.get_secret_value())
        del raw
        run["rows_out"] = report.output_rows

        db.load_cases(clean, data_version, sha, source.name, report.data_cut_date)
        run["report"] = {
            "source": {k: v for k, v in meta.__dict__.items() if k != "columns"},
            "transform": report.to_dict(),
        }
        run["status"] = "success"
        processed = settings.resolve(settings.processed_dir)
        processed.mkdir(parents=True, exist_ok=True)
        (processed / f"etl_report_{run['run_id']}.json").write_text(
            json.dumps(run["report"], ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
    except Exception as exc:  # registra falha e propaga
        run["status"] = "failed"
        run["error"] = f"{type(exc).__name__}: {exc}"
        log.exception("etl_failed", extra={"run_id": run["run_id"]})
        raise
    finally:
        run["finished_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
        try:
            db.record_run(run)
        except Exception:  # pragma: no cover - não mascarar erro original
            log.exception("etl_record_run_failed")
    log.info("etl_done", extra={"run_id": run["run_id"], "rows_out": run.get("rows_out")})
    return run
