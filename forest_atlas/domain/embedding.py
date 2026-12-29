"""Offline text embeddings based on signed feature hashing.

The project deliberately ships without a model download or a network call.  Text is
turned into a fixed-size, L2-normalised vector from lexical unigrams and adjacent
token bigrams.  It is a real embedding (a dense vector with cosine geometry), just a
deterministic and dependency-free one; ``EMBEDDING_VERSION`` is persisted alongside
searchable entries so a future model adapter can invalidate old vectors.
"""

from __future__ import annotations

import math
import unicodedata
import zlib
from collections import Counter
from collections.abc import Iterable
from itertools import pairwise

from forest_atlas.domain.text import content_tokens

EMBEDDING_VERSION = "hash-ngram-v1"
DEFAULT_DIM = 512
_BIGRAM_WEIGHT = 0.6


def normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).lower().split())


def _bucket(feature: str, dim: int) -> tuple[int, float]:
    code = zlib.crc32(feature.encode("utf-8"))
    return code % dim, 1.0 if code & 0x80000000 else -1.0


def token_features(text: str) -> Counter:
    """Lexical features: unigrams plus adjacent bigrams, both from the shared tokenizer."""
    tokens = content_tokens([normalize_text(text)])
    features: Counter = Counter()
    for token in tokens:
        features[token] += 1.0
    for left, right in pairwise(tokens):
        features[f"{left}\u0001{right}"] += _BIGRAM_WEIGHT
    return features


def embed_text(text: str, dim: int = DEFAULT_DIM) -> tuple[float, ...]:
    features = token_features(text)
    vector = [0.0] * dim
    for feature, weight in features.items():
        position, sign = _bucket(feature, dim)
        vector[position] += sign * (1.0 + math.log(weight)) if weight >= 1.0 else sign * weight
    norm = math.sqrt(sum(value * value for value in vector))
    if not norm:
        return tuple(vector)
    return tuple(value / norm for value in vector)


def embed_many(texts: Iterable[str], dim: int = DEFAULT_DIM) -> tuple[tuple[float, ...], ...]:
    return tuple(embed_text(text, dim) for text in texts)


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right))))


def chunk_text(text: str, size: int = 420, overlap: int = 60) -> tuple[str, ...]:
    """Split long markdown into overlapping windows that prefer paragraph boundaries."""
    clean = str(text or "").strip()
    if not clean:
        return ()
    if len(clean) <= size:
        return (clean,)
    chunks: list[str] = []
    start = 0
    length = len(clean)
    while start < length:
        end = min(start + size, length)
        if end < length:
            window = clean[start:end]
            boundary = max(window.rfind("\n"), window.rfind("。"), window.rfind(". "))
            if boundary >= int(size * 0.6):
                end = start + boundary + 1
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return tuple(chunks)
