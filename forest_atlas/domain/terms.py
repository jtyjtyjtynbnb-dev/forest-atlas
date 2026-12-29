"""Business-term mining: surface project-specific concepts the built-in catalog cannot know.

Generic catalogs cover "装饰器" or "二分查找" but not "退款单" or "库存预占". This
module mines candidate domain terms from identifiers so a team can promote
them into a project knowledge pack with one click. It is purely statistical
(no model, fully offline and explainable):

    score(t) = Σ_nodes tf(t, n) · idf(t) · spread(t) · (1.3 if t is a bigram)

where idf = ln(N / df), spread = 1 + ln(files containing t). Terms that are
too common (df/N > max_df), too rare (df < min_df), generic programming
vocabulary, or already covered by the catalog are dropped.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from forest_atlas.domain.code_graph import is_test_path
from forest_atlas.domain.models import Node
from forest_atlas.domain.text import STOPWORDS, split_identifier

GENERIC_TERMS = frozenset(["get", "set", "load", "save", "run", "init", "config", "conf", "util", "utils", "helper", "helpers", "test", "tests", "error", "errors", "handler", "handle", "manager", "service", "services", "base", "value", "name", "type", "path", "file", "files", "dir", "list", "data", "item", "items", "key", "keys", "index", "count", "result", "results", "update", "create", "delete", "add", "remove", "check", "process", "build", "parse", "read", "write", "open", "close", "start", "stop", "main", "info", "object", "model", "models", "new", "old", "default", "option", "options", "param", "params", "arg", "field", "fields", "attr", "attrs", "method", "methods", "func", "function", "class", "self", "cls", "module", "package", "app", "application", "api", "client", "server", "request", "response", "message", "msg", "text", "string", "number", "num", "size", "length", "total", "max", "min", "sum", "avg", "start", "end", "begin", "time", "date", "now", "id", "ids", "uid", "obj", "tmp", "temp", "flag", "status", "state", "mode", "level", "context", "ctx", "env", "setup", "teardown", "wrapper", "decorator", "callback", "cache", "logger", "log", "logging", "debug", "warn", "warning", "exception", "raise", "return", "yield", "async", "await", "lock", "thread", "queue", "pool", "task", "job", "worker", "event", "events", "loop", "sort", "sorted", "search", "find", "filter", "map", "reduce", "apply", "call", "invoke", "execute", "exec", "register", "registry", "factory", "builder", "adapter", "strategy", "observer", "repository", "repo", "store", "storage", "db", "database", "sql", "query", "row", "rows", "table", "column", "schema", "record", "records", "conn", "connection", "cursor", "session", "transaction", "commit", "rollback", "http", "url", "uri", "route", "router", "view", "views", "template", "render", "json", "yaml", "xml", "csv", "dict", "tuple", "bool", "float", "int", "str", "bytes", "byte", "char", "chars", "line", "lines", "token", "tokens", "node", "nodes", "edge", "edges", "graph", "tree", "parent", "child", "children", "root", "leaf", "first", "last", "next", "prev", "previous", "current", "source", "target", "input", "output", "src", "dst", "out", "inp"])

_SLUG = re.compile(r"[^a-z0-9一-鿿]+")


@dataclass(frozen=True)
class TermSuggestion:
    term: str
    suggested_id: str
    score: float
    node_count: int
    file_count: int
    examples: tuple[str, ...]


def _terms(identifier: str) -> list[str]:
    parts = [part for part in split_identifier(identifier) if not ("一" <= part[0] <= "鿿" and len(part) == 2)]
    words = [part for part in parts if part not in STOPWORDS and not part.isdigit()]
    result = [word for word in words if len(word) >= 3 or "一" <= word[0] <= "鿿"]
    result.extend(f"{a} {b}" for a, b in pairwise(words) if a != b)
    return result


def catalog_vocabulary(catalog: Mapping) -> set[str]:
    vocabulary: set[str] = set()
    for item in catalog.get("nodes", ()):
        for text in (item.get("id", ""), item.get("name", ""), *item.get("keywords", ())):
            vocabulary.update(split_identifier(text))
            vocabulary.add(str(text).lower())
    return vocabulary


def mine_terms(nodes: Sequence[Node], catalog: Mapping, *, limit: int = 30, min_df: int = 2,
               max_df: float = 0.3, exclude: Iterable[str] = ()) -> tuple[TermSuggestion, ...]:
    units = [node for node in nodes if node.kind != "module" and not is_test_path(node.path)]
    if not units:
        return ()
    covered = catalog_vocabulary(catalog) | {item.lower() for item in exclude}
    term_frequency: dict[str, Counter[str]] = {}
    for node in units:
        counts: Counter[str] = Counter()
        for identifier in (node.qualified_name.replace(".", " ") + " " + node.identifiers).split():
            counts.update(_terms(identifier))
        term_frequency[node.key] = counts
    document_frequency: Counter[str] = Counter()
    files: dict[str, set[str]] = {}
    examples: dict[str, list[str]] = {}
    for node in units:
        for term in term_frequency[node.key]:
            document_frequency[term] += 1
            files.setdefault(term, set()).add(node.path)
            examples.setdefault(term, []).append(node.qualified_name)
    total = len(units)
    ceiling = max(min_df, math.floor(max_df * total))
    scored: list[TermSuggestion] = []
    for term, df in document_frequency.items():
        words = term.split()
        if df < min_df or df > ceiling:
            continue
        if any(word in GENERIC_TERMS for word in words) and len(words) == 1:
            continue
        if all(word in GENERIC_TERMS for word in words) or term in covered or all(word in covered for word in words):
            continue
        idf = math.log(total / df) + 1.0
        spread = 1.0 + math.log(len(files[term]))
        tf = sum(term_frequency[key][term] for key in term_frequency)
        score = tf * idf * spread * (1.3 if len(words) > 1 else 1.0)
        slug = _SLUG.sub("-", term.lower()).strip("-")
        scored.append(TermSuggestion(term, f"biz-{slug}", round(score, 3), df, len(files[term]),
                                     tuple(sorted(set(examples[term]))[:5])))
    scored.sort(key=lambda item: (-item.score, item.term))
    chosen: list[TermSuggestion] = []
    for item in scored:
        if any(item.term in other.term.split() or other.term in item.term.split() for other in chosen
               if " " in other.term or " " in item.term):
            continue
        chosen.append(item)
        if len(chosen) >= limit:
            break
    return tuple(chosen)
