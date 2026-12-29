from __future__ import annotations

import re
from collections.abc import Iterable

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*|[0-9]+|[一-鿿]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")

STOPWORDS = frozenset({
    "self", "cls", "the", "and", "for", "not", "none", "true", "false", "return", "def", "class",
    "import", "from", "with", "as", "in", "is", "of", "to", "if", "else", "elif", "try", "except",
    "args", "kwargs", "value", "values", "item", "items", "data", "result", "obj", "init", "str",
    "int", "list", "dict", "set", "tuple", "bool", "float", "len", "get", "an", "or", "be",
    "it", "this", "that", "on", "at", "by", "we", "are", "was", "use", "used",
})


def split_identifier(text: str) -> list[str]:
    """Split snake_case / camelCase / dotted names and CJK runs into lowercase sub-tokens.

    ``HTTPServerError.retry_count`` → ``["http", "server", "error", "retry", "count"]``.
    CJK runs are kept whole and additionally emitted as character bigrams so that
    "动态规划" can match "动态" or "规划".
    """
    tokens: list[str] = []
    for word in _WORD.findall(text or ""):
        if "一" <= word[0] <= "鿿":
            tokens.append(word)
            tokens.extend(word[index:index + 2] for index in range(len(word) - 1))
            continue
        for part in _CAMEL.findall(word):
            lowered = part.lower()
            if len(lowered) >= 2 or lowered.isdigit():
                tokens.append(lowered)
    return tokens


def content_tokens(texts: Iterable[str], limit: int | None = None) -> list[str]:
    """Sub-tokens with stopwords and pure numbers removed, preserving order and duplicates."""
    result: list[str] = []
    for text in texts:
        for token in split_identifier(text):
            if token in STOPWORDS or token.isdigit():
                continue
            result.append(token)
            if limit is not None and len(result) >= limit:
                return result
    return result
