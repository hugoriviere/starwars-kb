"""Reranking par cross-encoder (niveau 3), sans framework : ONNX Runtime + tokenizers.

Modèle : cross-encoder/ms-marco-MiniLM-L6-v2 (22 M paramètres, entraîné sur MS MARCO).
Contrairement aux embeddings (question et passage encodés séparément), le cross-encoder
lit la paire (question, passage) ensemble : plus précis, mais trop lent pour tout le
corpus -> on ne l'applique qu'aux ~30 meilleurs candidats de la recherche hybride.
"""
from __future__ import annotations

import os
from functools import lru_cache

import numpy as np

RERANK_MODEL = os.getenv("SWKB_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L6-v2")
MAX_TOKENS = 384  # question + passage ; nos passages font ~300 tokens


@lru_cache(maxsize=1)
def _model():
    import onnxruntime as ort
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(hf_hub_download(RERANK_MODEL, "tokenizer.json"))
    tok.enable_truncation(MAX_TOKENS)
    tok.enable_padding()
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    sess = ort.InferenceSession(hf_hub_download(RERANK_MODEL, "onnx/model.onnx"), opts, providers=["CPUExecutionProvider"])
    return tok, sess


def scores(question: str, passages: list[str], batch: int = 16) -> list[float]:
    """Score de pertinence (logit) de chaque passage pour la question ; plus haut = plus pertinent."""
    if not passages:
        return []
    tok, sess = _model()
    out: list[float] = []
    for i in range(0, len(passages), batch):
        enc = tok.encode_batch([(question, p) for p in passages[i : i + batch]])
        feed = {
            "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64),
        }
        out += sess.run(None, feed)[0][:, 0].tolist()
    return out
