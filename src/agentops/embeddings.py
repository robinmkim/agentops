"""Offline embeddings by feature hashing.

These vectors capture shared words and word fragments, not meaning: "car
accident" is close to "motor vehicle collision" only where the catalog text uses
both. They need no model download and are identical on every machine. A semantic
model can replace this class without touching the retrieval code.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

DIM = 512
STOP = set("a an and are as at by did do does for from had has have how in is it its many me much of on one or "
           "per row show that the their there to was were what when where which who with list give each than".split())


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+", text.lower().replace("_", " "))


def stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("sses", "shes", "ches", "xes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def _features(text: str) -> Counter[str]:
    toks = [stem(w) for w in words(text) if w not in STOP]
    out: Counter[str] = Counter()
    for t in toks:
        out["w:" + t] += 3
        padded = f"^{t}$"
        for i in range(len(padded) - 3):
            out["g:" + padded[i:i + 4]] += 1
    for a, b in zip(toks, toks[1:], strict=False):
        out[f"b:{a} {b}"] += 2
    return out


class HashingEmbedder:
    name = f"hashing-{DIM}-v1"

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        for feat, n in _features(text).items():
            h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "big")
            vec[h % DIM] += (1 if h >> 63 else -1) * math.sqrt(n)
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]
