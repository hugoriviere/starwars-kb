"""Traces d'exécution en JSONL : une ligne = une exécution (niveau, étapes, outils, arguments,
tokens, durées), pour l'analyse d'erreurs. Écrites par l'interface et par eval.py."""
from __future__ import annotations

import json
import time
from pathlib import Path

from app import config


def write(record: dict, path: Path | None = None) -> Path:
    path = path or config.TRACES_DIR / f"app_{time.strftime('%Y%m%d')}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **record}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return path


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
