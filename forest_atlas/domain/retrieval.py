"""Local hybrid retrieval over knowledge-base entries, code, notes and business terms.

Ranking combines two signals that are both computed in-process:

* cosine similarity between signed hashing embeddings (see :mod:`forest_atlas.domain.embedding`);
* Okapi BM25 over the shared lexical tokenizer.

Every hit keeps its source document, raw component scores and citation metadata so the
UI can show *why* something matched instead of an opaque "AI answer".
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from forest_atlas.domain.embedding import DEFAULT_DIM, cosine, embed_text, normalize_text
from forest_atlas.domain.text import content_tokens

K1 = 1.5
B = 0.75
EMBEDDING_WEIGHT = 0.62
LEXICAL_WEIGHT = 0.38
TITLE_BONUS = 0.06
MAX_PER_SOURCE = 2


@dataclass(frozen=True)
class Document:
    """One searchable unit. ``ref`` groups chunks that belong to the same entry or node."""

    doc_id: str
    kind: str
    title: str
    text: str
    ref: str = ""
    path: str = ""
    line: int = 0
    meta: tuple[tuple[str, str], ...] = ()

    @property
    def identity(self) -> str:
        return self.ref or self.doc_id


@dataclass(frozen=True)
class Hit:
    document: Document
    score: float
    embedding: float
    lexical: float


def _index_text(document: Document) -> str:
    return f"{document.title}\n{document.title}\n{document.text}"


def _terms(document: Document) -> tuple[str, ...]:
    return tuple(content_tokens([document.title, document.title, document.text]))


def snippet(document: Document, query: str = "", size: int = 180) -> str:
    text = document.text.strip()
    if len(text) <= size:
        return text
    lowered = text.lower()
    positions = [lowered.find(term) for term in content_tokens([query]) if len(term) >= 2 and lowered.find(term) >= 0]
    start = max(0, (min(positions) if positions else 0) - size // 4)
    end = min(len(text), start + size)
    prefix = "…" if start else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


class SearchIndex:
    """Immutable index; rebuild it when the knowledge base or analyzed snapshot changes."""

    def __init__(self, documents: Iterable[Document], dim: int = DEFAULT_DIM):
        self.documents = tuple(document for document in documents if document.text.strip())
        self.dim = dim
        self._vectors = tuple(embed_text(_index_text(document), dim) for document in self.documents)
        self._terms = tuple(_terms(document) for document in self.documents)
        self._counts = tuple(Counter(terms) for terms in self._terms)
        self._lengths = tuple(len(terms) for terms in self._terms)
        self._average = sum(self._lengths) / len(self._lengths) if self._lengths else 0.0
        self._document_frequency = Counter()
        for terms in self._terms:
            self._document_frequency.update(set(terms))
        total = len(self.documents)
        self._idf = {
            term: math.log(1.0 + (total - frequency + 0.5) / (frequency + 0.5))
            for term, frequency in self._document_frequency.items()
        }

    def __len__(self) -> int:
        return len(self.documents)

    def stats(self) -> dict:
        kinds = Counter(document.kind for document in self.documents)
        return {"documents": len(self.documents), "dim": self.dim, "terms": len(self._document_frequency),
                "kinds": dict(kinds)}

    def _bm25(self, position: int, terms: Iterable[str]) -> float:
        counts = self._counts[position]
        length = self._lengths[position]
        score = 0.0
        for term in terms:
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            norm = K1 * (1.0 - B + B * length / self._average) if self._average else K1
            score += self._idf.get(term, 0.0) * frequency * (K1 + 1.0) / (frequency + norm)
        return score

    def search(self, query: str, top_k: int = 8, kinds: Iterable[str] | None = None,
               min_score: float = 0.0) -> tuple[Hit, ...]:
        query = str(query or "").strip()
        if not query or not self.documents:
            return ()
        allowed = set(kinds) if kinds is not None else None
        positions = [position for position, document in enumerate(self.documents)
                     if allowed is None or document.kind in allowed]
        if not positions:
            return ()
        query_vector = embed_text(query, self.dim)
        terms = tuple(dict.fromkeys(content_tokens([query])))
        scored = [(position, cosine(query_vector, self._vectors[position]),
                   self._bm25(position, terms)) for position in positions]
        best_lexical = max((lexical for _, _, lexical in scored), default=0.0)
        query_title = normalize_text(query)
        hits: list[Hit] = []
        for position, embedding, lexical in scored:
            normalized_lexical = lexical / best_lexical if best_lexical else 0.0
            score = EMBEDDING_WEIGHT * embedding + LEXICAL_WEIGHT * normalized_lexical
            if query_title and query_title in normalize_text(self.documents[position].title):
                score += TITLE_BONUS
            if score > min_score:
                hits.append(Hit(self.documents[position], round(min(1.0, score), 4),
                                round(embedding, 4), round(lexical, 4)))
        hits.sort(key=lambda hit: (-hit.score, hit.document.doc_id))
        return tuple(_diversify(hits, top_k))


def _diversify(hits: list[Hit], top_k: int) -> list[Hit]:
    """Keep at most two chunks per source so one long document cannot fill every slot."""
    seen: Counter = Counter()
    result: list[Hit] = []
    for hit in hits:
        if seen[hit.document.identity] >= MAX_PER_SOURCE:
            continue
        seen[hit.document.identity] += 1
        result.append(hit)
        if len(result) >= top_k:
            break
    return result


def build_index(documents: Iterable[Document], dim: int = DEFAULT_DIM) -> SearchIndex:
    return SearchIndex(documents, dim)
