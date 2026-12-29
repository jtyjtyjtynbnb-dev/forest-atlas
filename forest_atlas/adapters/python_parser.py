from __future__ import annotations

import ast
import builtins
import hashlib
import io
import os
import stat
import sys
import tokenize
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from forest_atlas.domain.models import (
    PARSER_VERSION,
    Diagnostic,
    Edge,
    Evidence,
    Node,
    SourceFile,
    digest,
    node_key,
)

DEFAULT_MAX_FILES = 500
DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 20 * 1024 * 1024
DEFAULT_EXCLUDED_DIRS = frozenset({
    ".git", ".venv", "venv", "env", "node_modules", "build", "dist",
    "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox", ".nox",
})
MAX_UNRESOLVED_DIAGNOSTICS = 2000
MAX_IDENTIFIERS = 300

DEF_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
CODE_KINDS = frozenset({"class", "function", "async_function"})
BUILTIN_NAMES = frozenset(dir(builtins))
SYNTAX_VALUES: dict[type, str] = {
    ast.Await: "Await", ast.AsyncFor: "AsyncFor", ast.AsyncWith: "AsyncWith", ast.Try: "Try",
    ast.TryStar: "Try", ast.Raise: "Raise", ast.With: "With", ast.Yield: "Yield", ast.YieldFrom: "Yield",
    ast.ListComp: "Comprehension", ast.SetComp: "Comprehension", ast.DictComp: "Comprehension",
    ast.GeneratorExp: "Comprehension", ast.Lambda: "Lambda", ast.Match: "Match", ast.NamedExpr: "NamedExpr",
    ast.Global: "Global", ast.Nonlocal: "Global", ast.Assert: "Assert",
}


@dataclass(frozen=True)
class ParserConfig:
    max_files: int = DEFAULT_MAX_FILES
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES
    excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS
    source_roots: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParseResult:
    files: tuple[SourceFile, ...]
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    diagnostics: tuple[Diagnostic, ...]
    evidence: tuple[Evidence, ...]
    counts: dict[str, int]
    coverage: str
    import_environments: dict[str, str] = field(default_factory=dict)
    project_id: str = ""
    parser_version: str = PARSER_VERSION
    syntax_version: str = ""

    @property
    def parsed_files(self) -> tuple[SourceFile, ...]:
        return tuple(item for item in self.files if item.status == "parsed")

    @property
    def unresolved_count(self) -> int:
        return self.counts.get("unresolved_calls", 0)


@dataclass(frozen=True)
class _FrozenFile:
    path: str
    absolute: Path
    raw: bytes
    text: str
    encoding: str
    status: str


@dataclass(eq=False)
class _Def:
    ast_node: ast.AST
    parent: _Def | None
    base_name: str
    module: str
    package: str
    path: str
    qualified_name: str
    kind: str
    body: list[tuple[ast.AST, str]] = field(default_factory=list)
    header: list[tuple[ast.AST, str]] = field(default_factory=list)
    node: Node | None = None

    @property
    def key(self) -> str:
        return self.node.key if self.node else ""


@dataclass(eq=False)
class _Scope:
    owner: _Def
    defs: dict[str, list[_Def]] = field(default_factory=dict)
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    shadowed: set[str] = field(default_factory=set)
    star: bool = False


def _posix_relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _is_reparse_point(entry: Path) -> bool:
    try:
        info = entry.stat(follow_symlinks=False)
        return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except (OSError, AttributeError):
        return False


def _decode_source(raw: bytes) -> tuple[str, str]:
    readline = io.BytesIO(raw).readline
    encoding, _ = tokenize.detect_encoding(readline)
    return raw.decode(encoding), encoding


def _ast_line(node: ast.AST, default: int = 1) -> int:
    return max(1, int(getattr(node, "lineno", default) or default))


def _ast_end_line(node: ast.AST, default: int = 1) -> int:
    return max(_ast_line(node, default), int(getattr(node, "end_lineno", _ast_line(node, default)) or default))


def _dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        left = _dotted_name(node.value)
        return f"{left}.{node.attr}" if left else node.attr
    return None


def _module_name(relative: str) -> str:
    parts = relative[:-3].split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(item for item in parts if item)


def _package_name(relative: str) -> str:
    module = _module_name(relative)
    if relative.endswith("__init__.py"):
        return module
    return module.rsplit(".", 1)[0] if "." in module else ""


def _walk_own(roots: Iterable[tuple[ast.AST, str]]) -> Iterator[tuple[ast.AST, str]]:
    """Pre-order walk that yields nested definitions but never descends into them."""
    stack = list(reversed(list(roots)))
    while stack:
        current, context = stack.pop()
        yield current, context
        if isinstance(current, DEF_TYPES):
            continue
        stack.extend((child, context) for child in reversed(list(ast.iter_child_nodes(current))))


def _decision_points(node: ast.AST) -> int:
    if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert)):
        return 1
    if isinstance(node, ast.BoolOp):
        return max(0, len(node.values) - 1)
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    if isinstance(node, ast.match_case):
        return 1
    return 0


def _header_roots(node: ast.AST) -> list[tuple[ast.AST, str]]:
    roots: list[tuple[ast.AST, str]] = [(item, "decorator") for item in getattr(node, "decorator_list", [])]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        roots.extend((item, "header") for item in node.args.defaults)
        roots.extend((item, "header") for item in node.args.kw_defaults if item is not None)
    elif isinstance(node, ast.ClassDef):
        roots.extend((item, "header") for item in node.bases)
        roots.extend((item.value, "header") for item in node.keywords)
    return roots


class PythonParser:
    def __init__(
        self,
        root: str | os.PathLike[str] | None = None,
        project_id: str = "local",
        config: ParserConfig | None = None,
        *,
        max_files: int | None = None,
        max_file_bytes: int | None = None,
        max_total_bytes: int | None = None,
        excluded_dirs: Iterable[str] | None = None,
        source_roots: Iterable[str] | None = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve(strict=True) if root is not None else None
        if self.root is not None and not self.root.is_dir():
            raise NotADirectoryError(str(root))
        self._frozen_input: tuple[SourceFile, ...] | None = None
        base = config or ParserConfig()
        self.project_id = project_id
        self.config = ParserConfig(
            max_files=max_files if max_files is not None else base.max_files,
            max_file_bytes=max_file_bytes if max_file_bytes is not None else base.max_file_bytes,
            max_total_bytes=max_total_bytes if max_total_bytes is not None else base.max_total_bytes,
            excluded_dirs=frozenset(excluded_dirs if excluded_dirs is not None else base.excluded_dirs),
            source_roots=tuple(source_roots if source_roots is not None else base.source_roots),
        )

    def parse(self, progress: Callable[[int, str], None] | None = None) -> ParseResult:
        report = progress or (lambda _value, _label: None)
        report(0, "准备扫描项目")
        if self.root is None:
            if self._frozen_input is None:
                raise ValueError("Parser root or frozen sources is required")
            frozen = [_FrozenFile(item.path, Path(item.path), item.text.encode(item.encoding)
                                  if item.status != "encoding_error" else b"", item.text, item.encoding, item.status)
                      for item in self._frozen_input]
            scan_diagnostics: list[Diagnostic] = []
        else:
            frozen, scan_diagnostics = self._freeze_scan(report)
        report(55, f"已发现 {len(frozen)} 个 Python 文件，开始解析")
        files: list[SourceFile] = []
        parsed: list[tuple[_FrozenFile, ast.Module]] = []
        diagnostics = list(scan_diagnostics)
        for index, item in enumerate(frozen, start=1):
            raw_sha = hashlib.sha256(item.raw).hexdigest()
            files.append(SourceFile(item.path, raw_sha, item.encoding, item.text, item.status))
            if item.status != "parsed":
                continue
            try:
                tree = ast.parse(item.text, filename=item.path, mode="exec", type_comments=True)
            except (SyntaxError, ValueError, MemoryError) as exc:
                line = max(1, int(getattr(exc, "lineno", 1) or 1))
                diagnostics.append(Diagnostic(item.path, line, "syntax_error", "无法解析 Python 语法。"))
                files[-1] = SourceFile(item.path, raw_sha, item.encoding, item.text, "syntax_error")
                continue
            parsed.append((item, tree))
            report(55 + int(index / max(1, len(frozen)) * 20), f"正在解析源码（{index}/{len(frozen)}）")

        self._reset()
        for item, tree in parsed:
            self._extract_file(item, tree, diagnostics)
        report(78, "正在建立作用域与继承关系")
        for definition in self._defs:
            self._scopes[definition.key] = self._build_scope(definition)
        for definition in self._defs:
            if definition.kind == "class":
                self._class_bases[definition.key] = self._resolve_bases(definition)
        report(82, "正在解析调用与导入")
        for definition in self._defs:
            self._collect(definition, diagnostics)
        for definition in self._defs:
            if definition.parent is not None:
                self._add_edge(definition.parent, definition, "contains", definition.node.line)
        if self._unresolved_dropped:
            diagnostics.append(Diagnostic("", 1, "unresolved_call_truncated",
                                          f"另有 {self._unresolved_dropped} 处未解析调用未逐条列出。"))

        if self.root is not None:
            diagnostics.extend(self._verify_frozen(frozen))
        report(92, "正在整理代码关系")
        partial_codes = {"scan_limit", "encoding_error", "syntax_error", "unstable_source", "symlink_outside"}
        coverage = "partial" if any(d.code in partial_codes for d in diagnostics) else "complete"
        nodes = tuple(definition.node for definition in self._defs)
        counts = {
            "scanned": len(frozen),
            "parsed": sum(file.status == "parsed" for file in files),
            "syntax_error": sum(file.status == "syntax_error" for file in files),
            "encoding_error": sum(file.status == "encoding_error" for file in files),
            "ignored": sum(d.code in {"ignored_directory", "symlink_ignored", "reparse_point_ignored"} for d in diagnostics),
            "nodes": len(nodes),
            "edges": len(self._edges),
            "internal_calls": sum(edge.kind == "call" for edge in self._edges),
            "imports": sum(edge.kind == "import" for edge in self._edges),
            "inherits": sum(edge.kind == "inherits" for edge in self._edges),
            "call_sites": self._call_sites,
            "resolved_calls": self._resolved_calls,
            "external_calls": self._external_calls,
            "unresolved_calls": self._call_sites - self._resolved_calls - self._external_calls,
        }
        roots = self.config.source_roots or (".",)
        files_digest = digest([item.path for item in files])
        environments = {path: digest({"path": path, "roots": roots, "files": files_digest})
                        for path in {node.path for node in nodes}}
        import_environments = {node.key: environments[node.path] for node in nodes}
        report(100, "分析完成")
        return ParseResult(tuple(files), nodes, tuple(self._edges), tuple(diagnostics), tuple(self._evidence),
                           counts, coverage, import_environments, self.project_id,
                           f"{sys.version_info.major}.{sys.version_info.minor}")

    analyze = parse

    def parse_sources(self, frozen: Iterable[SourceFile], project_id: str = "local") -> ParseResult:
        self.project_id = project_id
        self._frozen_input = tuple(frozen)
        return self.parse()

    def _reset(self) -> None:
        self._defs: list[_Def] = []
        self._modules: dict[str, _Def] = {}
        self._children: dict[str, dict[str, list[_Def]]] = {}
        self._scopes: dict[str, _Scope] = {}
        self._class_bases: dict[str, list[_Def]] = {}
        self._edges: list[Edge] = []
        self._edge_keys: set[tuple[str, str, str]] = set()
        self._evidence: list[Evidence] = []
        self._evidence_keys: set[tuple[str, str, str, str]] = set()
        self._call_sites = self._resolved_calls = self._external_calls = 0
        self._unresolved_logged = self._unresolved_dropped = 0

    def _freeze_scan(self, progress: Callable[[int, str], None] | None = None
                     ) -> tuple[list[_FrozenFile], list[Diagnostic]]:
        report = progress or (lambda _value, _label: None)
        frozen: list[_FrozenFile] = []
        diagnostics: list[Diagnostic] = []
        total = 0
        for current, dirs, names in os.walk(self.root, topdown=True, followlinks=False):
            current_path = Path(current)
            kept_dirs: list[str] = []
            for dirname in sorted(dirs):
                if dirname in self.config.excluded_dirs:
                    diagnostics.append(Diagnostic(_posix_relative(current_path / dirname, self.root), 1,
                                                  "ignored_directory", "目录按扫描规则忽略。"))
                    continue
                entry = current_path / dirname
                if entry.is_symlink():
                    target = entry.resolve(strict=False)
                    code = "symlink_outside" if not _under(target, self.root) else "symlink_ignored"
                    diagnostics.append(Diagnostic(_posix_relative(entry, self.root), 1, code, "链接目录未扫描。"))
                    continue
                if _is_reparse_point(entry):
                    diagnostics.append(Diagnostic(_posix_relative(entry, self.root), 1, "reparse_point_ignored",
                                                  "重解析目录未扫描。"))
                    continue
                kept_dirs.append(dirname)
            dirs[:] = kept_dirs
            for filename in sorted(names):
                if not filename.endswith(".py"):
                    continue
                path = current_path / filename
                relative = _posix_relative(path, self.root)
                if path.is_symlink():
                    target = path.resolve(strict=False)
                    code = "symlink_outside" if not _under(target, self.root) else "symlink_ignored"
                    diagnostics.append(Diagnostic(relative, 1, code, "链接文件未扫描。"))
                    continue
                if _is_reparse_point(path):
                    diagnostics.append(Diagnostic(relative, 1, "reparse_point_ignored", "重解析文件未扫描。"))
                    continue
                if len(frozen) >= self.config.max_files:
                    diagnostics.append(Diagnostic(relative, 1, "scan_limit", "超过单次扫描文件数量限制。"))
                    continue
                try:
                    raw = path.read_bytes()
                except OSError:
                    diagnostics.append(Diagnostic(relative, 1, "read_error", "文件无法读取。"))
                    continue
                if len(raw) > self.config.max_file_bytes:
                    diagnostics.append(Diagnostic(relative, 1, "scan_limit", "文件超过单文件大小限制。"))
                    continue
                if total + len(raw) > self.config.max_total_bytes:
                    diagnostics.append(Diagnostic(relative, 1, "scan_limit", "超过源码总大小限制。"))
                    continue
                total += len(raw)
                try:
                    text, encoding = _decode_source(raw)
                    status = "parsed"
                except (SyntaxError, UnicodeDecodeError, LookupError):
                    text, encoding, status = "", "utf-8", "encoding_error"
                    diagnostics.append(Diagnostic(relative, 1, "encoding_error", "文件编码无法解码。"))
                frozen.append(_FrozenFile(relative, path, raw, text, encoding, status))
                report(min(50, 5 + len(frozen) // 10), f"正在扫描源码（已发现 {len(frozen)} 个文件）")
        return frozen, diagnostics

    def _verify_frozen(self, frozen: list[_FrozenFile]) -> list[Diagnostic]:
        result: list[Diagnostic] = []
        for item in frozen:
            try:
                if hashlib.sha256(item.absolute.read_bytes()).digest() != hashlib.sha256(item.raw).digest():
                    result.append(Diagnostic(item.path, 1, "unstable_source", "扫描期间文件内容发生变化。"))
            except OSError:
                result.append(Diagnostic(item.path, 1, "unstable_source", "扫描期间文件不可读取。"))
        return result

    def _extract_file(self, item: _FrozenFile, tree: ast.Module, diagnostics: list[Diagnostic]) -> None:
        module_name = _module_name(item.path)
        package = _package_name(item.path)
        total_lines = max(1, len(item.text.splitlines()))
        module = _Def(tree, None, module_name, module_name, package, item.path, module_name, "module",
                      body=[(statement, "body") for statement in tree.body])
        self._finish_def(module, item.text, total_lines)
        self._register_module(module_name, module)
        self._visit_children(module, tree.body, item, total_lines, diagnostics)

    def _register_module(self, name: str, module: _Def) -> None:
        self._modules.setdefault(name, module)
        for prefix in ("src.", "lib."):
            if name.startswith(prefix):
                self._modules.setdefault(name[len(prefix):], module)

    def _visit_children(self, owner: _Def, body: list[ast.stmt], item: _FrozenFile, total_lines: int,
                        diagnostics: list[Diagnostic]) -> None:
        used: dict[str, int] = {}
        for statement in self._nested_definitions(body):
            base = statement.name
            used[base] = used.get(base, 0) + 1
            qualified = f"{owner.qualified_name}.{base}" if owner.kind != "module" else base
            if used[base] > 1:
                qualified += f"#{used[base]}"
                diagnostics.append(Diagnostic(item.path, _ast_line(statement), "duplicate_definition",
                                              "同一作用域重复定义名称，调用解析将保持未确定。"))
            kind = ("async_function" if isinstance(statement, ast.AsyncFunctionDef)
                    else "function" if isinstance(statement, ast.FunctionDef) else "class")
            definition = _Def(statement, owner, base, owner.module, owner.package, item.path, qualified, kind,
                              body=[(child, "body") for child in statement.body], header=_header_roots(statement))
            self._finish_def(definition, item.text, total_lines)
            self._children.setdefault(owner.key, {}).setdefault(base, []).append(definition)
            self._visit_children(definition, statement.body, item, total_lines, diagnostics)

    @staticmethod
    def _nested_definitions(body: list[ast.stmt]) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]:
        """Definitions whose innermost enclosing definition is the owner (also inside if/try/with blocks)."""
        for node, _ in _walk_own((statement, "body") for statement in body):
            if isinstance(node, DEF_TYPES):
                yield node

    def _finish_def(self, definition: _Def, text: str, total_lines: int) -> None:
        own = list(_walk_own(definition.body))
        complexity = 1 + sum(_decision_points(node) for node, _ in own)
        identifiers = self._identifiers(definition, own)
        ast_node = definition.ast_node
        line = 1 if definition.kind == "module" else _ast_line(ast_node)
        end_line = total_lines if definition.kind == "module" else min(total_lines, _ast_end_line(ast_node, line))
        docstring = ast.get_docstring(ast_node) or ""
        definition.node = Node(
            node_key(self.project_id, definition.path, definition.kind, definition.qualified_name),
            definition.path, definition.kind, definition.qualified_name, line, max(line, end_line),
            digest(ast.dump(ast_node, include_attributes=False)), docstring, complexity - 1,
            bool(getattr(ast_node, "decorator_list", None)), complexity, max(line, end_line) - line + 1,
            identifiers, definition.parent.key if definition.parent else "",
        )
        self._defs.append(definition)

    @staticmethod
    def _identifiers(definition: _Def, own: list[tuple[ast.AST, str]]) -> str:
        tokens: list[str] = []
        if definition.kind != "module":
            tokens.append(definition.base_name)
        ast_node = definition.ast_node
        if isinstance(ast_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ast_node.args
            tokens.extend(arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs))
        elif isinstance(ast_node, ast.ClassDef):
            tokens.extend(name for base in ast_node.bases if (name := _dotted_name(base)))
        for node, _ in own:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                tokens.append(node.id)
            elif isinstance(node, ast.Attribute):
                tokens.append(node.attr)
            elif isinstance(node, ast.Call) and (name := _dotted_name(node.func)):
                tokens.append(name.rsplit(".", 1)[-1])
        docstring = ast.get_docstring(ast_node) if isinstance(ast_node, (ast.Module, *DEF_TYPES)) else None
        if docstring:
            tokens.extend(docstring.strip().splitlines()[0].split())
        seen: dict[str, None] = {}
        for token in tokens:
            if token and token not in {"self", "cls"}:
                seen.setdefault(token, None)
                if len(seen) >= MAX_IDENTIFIERS:
                    break
        return " ".join(seen)

    def _build_scope(self, definition: _Def) -> _Scope:
        scope = _Scope(definition, defs=self._children.get(definition.key, {}))
        ast_node = definition.ast_node
        if isinstance(ast_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ast_node.args
            for argument in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
                if argument is not None:
                    scope.shadowed.add(argument.arg)
        for node, _ in _walk_own(definition.body):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                scope.shadowed.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name or isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                scope.shadowed.add(node.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        scope.imports[alias.asname] = (alias.name, None)
                    else:
                        head = alias.name.split(".")[0]
                        scope.imports[head] = (head, None)
            elif isinstance(node, ast.ImportFrom):
                module = self._resolve_from_module(definition.package, node.level, node.module)
                for alias in node.names:
                    if alias.name == "*":
                        scope.star = True
                    else:
                        scope.imports[alias.asname or alias.name] = (module, alias.name)
        scope.shadowed -= set(scope.imports)
        return scope

    @staticmethod
    def _resolve_from_module(package: str, level: int, module: str | None) -> str:
        if level <= 0:
            return module or ""
        parts = package.split(".") if package else []
        prefix = parts[: max(0, len(parts) - (level - 1))]
        if module:
            prefix.append(module)
        return ".".join(prefix)

    def _enclosing_scope(self, scope: _Scope) -> _Scope | None:
        parent = scope.owner.parent
        while parent is not None and parent.kind == "class":
            parent = parent.parent
        return self._scopes.get(parent.key) if parent is not None else None

    def _lookup(self, name: str, scope: _Scope | None) -> tuple | None:
        current = scope
        while current is not None:
            if name in current.shadowed:
                return ("local",)
            defs = current.defs.get(name)
            if defs:
                return ("def", defs[0]) if len(defs) == 1 else ("local",)
            imported = current.imports.get(name)
            if imported:
                return ("import", imported)
            current = self._enclosing_scope(current)
        return None

    def _in_project(self, module: str) -> bool:
        parts = module.split(".")
        return any(".".join(parts[:index]) in self._modules for index in range(len(parts), 0, -1))

    def _resolve_path(self, dotted: str, depth: int = 0) -> _Def | None:
        """Resolve ``pkg.mod.Class.method`` against project modules, following re-exports in packages."""
        if not dotted or depth > 4:
            return None
        parts = dotted.split(".")
        for index in range(len(parts), 0, -1):
            module = self._modules.get(".".join(parts[:index]))
            if module is None:
                continue
            current: _Def | None = module
            for position, part in enumerate(parts[index:], start=index):
                current = self._member(current, part, ".".join(parts[position + 1:]), depth)
                if current is None:
                    return None
            return current
        return None

    def _member(self, owner: _Def, name: str, rest: str, depth: int) -> _Def | None:
        if owner.kind == "class":
            return self._mro_lookup(owner, name)
        children = self._children.get(owner.key, {}).get(name, [])
        if len(children) == 1:
            return children[0]
        if owner.kind != "module" or children:
            return None
        submodule = self._modules.get(f"{owner.module}.{name}" if owner.module else name)
        if submodule is not None:
            return submodule
        imported = self._scopes[owner.key].imports.get(name)
        if imported:
            module, member = imported
            target = self._resolve_path(".".join(part for part in (module, member) if part), depth + 1)
            return target
        return None

    def _mro_lookup(self, cls: _Def, name: str, skip_self: bool = False, seen: set[str] | None = None) -> _Def | None:
        seen = seen if seen is not None else set()
        if cls.key in seen:
            return None
        seen.add(cls.key)
        if not skip_self:
            children = self._children.get(cls.key, {}).get(name, [])
            if len(children) == 1:
                return children[0]
            if children:
                return None
        for base in self._class_bases.get(cls.key, ()):
            found = self._mro_lookup(base, name, False, seen)
            if found is not None:
                return found
        return None

    def _binding_target(self, binding: tuple | None, rest: list[str]) -> _Def | None:
        if binding is None or binding[0] == "local":
            return None
        if binding[0] == "def":
            current: _Def | None = binding[1]
            for part in rest:
                current = self._member(current, part, "", 0) if current is not None else None
            return current
        module, member = binding[1]
        return self._resolve_path(".".join(part for part in (module, member, *rest) if part))

    @staticmethod
    def _method_class(definition: _Def) -> _Def | None:
        current = definition
        while current is not None and current.kind in {"function", "async_function"}:
            if current.parent is not None and current.parent.kind == "class":
                return current.parent
            current = current.parent
        return None

    def _resolve_expression(self, expression: ast.AST, definition: _Def, scope: _Scope | None) -> _Def | None:
        if isinstance(expression, ast.Subscript):
            expression = expression.value
        if isinstance(expression, ast.Name):
            return self._binding_target(self._lookup(expression.id, scope), [])
        if not isinstance(expression, ast.Attribute):
            return None
        value = expression.value
        if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "super"
                and not value.args):
            cls = self._method_class(definition)
            return self._mro_lookup(cls, expression.attr, skip_self=True) if cls else None
        dotted = _dotted_name(expression)
        if dotted is None or not isinstance(value, (ast.Name, ast.Attribute)):
            return None
        parts = dotted.split(".")
        if parts[0] in {"self", "cls"}:
            cls = self._method_class(definition)
            if cls is None or len(parts) != 2 or (scope and parts[0] in scope.shadowed and definition.kind == "class"):
                return None
            return self._mro_lookup(cls, parts[1])
        return self._binding_target(self._lookup(parts[0], scope), parts[1:])

    def _normalize(self, dotted: str, scope: _Scope | None) -> str:
        parts = dotted.split(".")
        if parts[0] in {"self", "cls", "super"}:
            return dotted
        binding = self._lookup(parts[0], scope)
        if binding is None or binding[0] == "local":
            return dotted
        if binding[0] == "def":
            target: _Def = binding[1]
            prefix = ".".join(part for part in (target.module, target.qualified_name) if part)
            if target.kind == "module":
                prefix = target.module
        else:
            module, member = binding[1]
            prefix = ".".join(part for part in (module, member) if part)
        return ".".join(part for part in (prefix, *parts[1:]) if part)

    def _is_external(self, expression: ast.AST, scope: _Scope | None) -> bool:
        dotted = _dotted_name(expression)
        if dotted is None:
            return False
        head = dotted.split(".")[0]
        binding = self._lookup(head, scope)
        if binding is None:
            return head in BUILTIN_NAMES and not (scope and self._any_star(scope))
        if binding[0] == "import":
            module, member = binding[1]
            return not self._in_project(".".join(part for part in (module, member) if part))
        return False

    def _any_star(self, scope: _Scope) -> bool:
        current: _Scope | None = scope
        while current is not None:
            if current.star:
                return True
            current = self._enclosing_scope(current)
        return False

    def _resolve_bases(self, definition: _Def) -> list[_Def]:
        scope = self._scopes.get(definition.parent.key) if definition.parent else None
        bases = []
        for base in getattr(definition.ast_node, "bases", []):
            target = self._resolve_expression(base, definition.parent or definition, scope)
            if target is not None and target.kind == "class" and target is not definition:
                bases.append(target)
        return bases

    def _collect(self, definition: _Def, diagnostics: list[Diagnostic]) -> None:
        node = definition.node
        own_scope = self._scopes[definition.key]
        outer_scope = self._scopes.get(definition.parent.key) if definition.parent else None
        if definition.kind in {"function", "async_function"}:
            self._add_evidence(node, node.line, "syntax",
                               "AsyncFunctionDef" if definition.kind == "async_function" else "FunctionDef")
        elif definition.kind == "class":
            self._add_evidence(node, node.line, "syntax", "ClassDef")
            for base in definition.ast_node.bases:
                dotted = _dotted_name(base.value if isinstance(base, ast.Subscript) else base)
                if dotted:
                    target = next((item for item in self._class_bases.get(definition.key, ())
                                   if item.ast_node in {base, getattr(base, "value", None)}), None)
                    value = (".".join(part for part in (target.module, target.qualified_name) if part)
                             if target else self._normalize(dotted, outer_scope))
                    self._add_evidence(node, _ast_line(base), "base", value)
            for base in self._class_bases.get(definition.key, ()):
                self._add_edge(definition, base, "inherits", node.line)
        for decorator in getattr(definition.ast_node, "decorator_list", []):
            dotted = _dotted_name(decorator.func if isinstance(decorator, ast.Call) else decorator)
            if dotted:
                self._add_evidence(node, _ast_line(decorator), "decorator", self._normalize(dotted, outer_scope),
                                   "definition")
        for current, context in _walk_own(definition.header):
            if isinstance(current, ast.Call):
                self._call(definition, current, outer_scope, "decorator" if context == "decorator" else "header",
                           diagnostics)
        for current, _ in _walk_own(definition.body):
            if isinstance(current, DEF_TYPES):
                continue
            value = SYNTAX_VALUES.get(type(current))
            if value:
                self._add_evidence(node, _ast_line(current, node.line), "syntax", value)
            if isinstance(current, ast.Call):
                self._call(definition, current, own_scope, "body", diagnostics)
            elif isinstance(current, ast.Import):
                self._imports_plain(definition, current)
            elif isinstance(current, ast.ImportFrom):
                self._imports_from(definition, current, diagnostics)

    def _call(self, definition: _Def, call: ast.Call, scope: _Scope | None, context: str,
              diagnostics: list[Diagnostic]) -> None:
        node = definition.node
        line = _ast_line(call, node.line)
        dotted = _dotted_name(call.func)
        self._call_sites += 1
        if dotted:
            self._add_evidence(node, line, "call", self._normalize(dotted, scope), context)
        target = self._resolve_expression(call.func, definition, scope)
        if target is not None and target.kind in CODE_KINDS:
            self._resolved_calls += 1
            if target is definition:
                self._add_evidence(node, line, "syntax", "Recursion")
            else:
                self._add_edge(definition, target, "call", line, context=context)
            return
        if self._is_external(call.func, scope):
            self._external_calls += 1
            return
        if self._unresolved_logged < MAX_UNRESOLVED_DIAGNOSTICS:
            self._unresolved_logged += 1
            diagnostics.append(Diagnostic(node.path, line, "unresolved_call",
                                          f"调用 {dotted or '<动态表达式>'} 无法由静态绑定唯一确定。", node.key))
        else:
            self._unresolved_dropped += 1

    def _imports_plain(self, definition: _Def, statement: ast.Import) -> None:
        node = definition.node
        line = _ast_line(statement, node.line)
        for alias in statement.names:
            self._add_evidence(node, line, "import", alias.name)
            parts = alias.name.split(".")
            target = next((self._modules[".".join(parts[:index])] for index in range(len(parts), 0, -1)
                           if ".".join(parts[:index]) in self._modules), None)
            if target is not None and target.path != node.path:
                self._add_edge(definition, target, "import", line)

    def _imports_from(self, definition: _Def, statement: ast.ImportFrom, diagnostics: list[Diagnostic]) -> None:
        node = definition.node
        line = _ast_line(statement, node.line)
        module = self._resolve_from_module(definition.package, statement.level, statement.module)
        if module:
            self._add_evidence(node, line, "import", module)
        module_def = self._modules.get(module) if module else None
        for alias in statement.names:
            if alias.name == "*":
                diagnostics.append(Diagnostic(node.path, line, "unresolved_import", "星号导入无法唯一解析。", node.key))
                continue
            full = f"{module}.{alias.name}" if module else alias.name
            self._add_evidence(node, line, "import", full)
            target = self._resolve_path(full) or module_def
            if target is not None and target.path != node.path:
                self._add_edge(definition, target, "import", line)

    def _add_evidence(self, node: Node, line: int, predicate: str, value: str, context: str = "body") -> None:
        key = (node.key, predicate, value, context)
        if key in self._evidence_keys:
            return
        self._evidence_keys.add(key)
        self._evidence.append(Evidence(node.key, node.path, max(1, line), predicate, value, context))

    def _add_edge(self, source: _Def, target: _Def, kind: str, line: int, *, context: str = "body") -> None:
        key = (source.key, target.key, kind)
        if key in self._edge_keys or source.key == target.key:
            return
        self._edge_keys.add(key)
        self._edges.append(Edge(source.key, target.key, kind, source.path, max(1, line), context=context,
                                method=PARSER_VERSION, confidence="static_binding"))


def parse_repository(root: str | os.PathLike[str], project_id: str = "local", **kwargs: object) -> ParseResult:
    return PythonParser(root, project_id=project_id, **kwargs).parse()


def parse(root: str | os.PathLike[str], project_id: str = "local", **kwargs: object) -> ParseResult:
    return parse_repository(root, project_id=project_id, **kwargs)
