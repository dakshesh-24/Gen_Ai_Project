"""Local offline code review and debugging engine (no API key required)."""
from __future__ import annotations

import ast
import difflib
import re
from dataclasses import dataclass

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

_PY_BLOCK_HEADER_RE = re.compile(
    r"^(\s*)(def|class|if|elif|else|for|while|try|except|finally|with|async\s+def|async\s+for|async\s+with)\b(.*)$"
)
_PY_COND_ASSIGN_RE = re.compile(
    r"^(\s*(?:if|elif|while)\s+[^:=!<>\n]+?)\s*=\s*([^=].*)$"
)
_PY_BUILTINS = {
    "list", "dict", "set", "tuple", "str", "int", "float", "bool",
    "id", "input", "open", "len", "sum", "min", "max", "type", "object",
}
_SECRET_NAME_RE = re.compile(
    r"(?:api[_-]?key|secret|password|passwd|pwd|token|auth[_-]?token|private[_-]?key)",
    re.IGNORECASE,
)


@dataclass
class _Issue:
    line: int | None
    severity: str
    problem: str
    why: str
    fix: str

    def to_dict(self) -> dict:
        return {
            "line": self.line,
            "severity": self.severity,
            "problem": self.problem,
            "why": self.why,
            "fix": self.fix,
        }


def _extract_error_line(error: str) -> int | None:
    """Return the last line number mentioned in an error/traceback string."""
    matches = re.findall(r"\bline\s+(\d+)\b", error, flags=re.IGNORECASE)
    if matches:
        return int(matches[-1])
    colon_matches = re.findall(r":(\d+)(?::\d+)?\b", error)
    if colon_matches:
        return int(colon_matches[-1])
    return None


def _diagnose_error_message(code: str, language: str, error: str) -> _Issue | None:
    """Create a root-cause issue from the provided error message."""
    err = error.strip()
    if not err:
        return None

    line = _extract_error_line(err)
    lines = code.splitlines()
    if line is not None and not (1 <= line <= len(lines)):
        line = None

    err_lower = err.lower()
    hints: list[tuple[str, str, str]] = [
        (
            "syntaxerror",
            "Python syntax is invalid at or just before this location.",
            "Check for missing colons (`:`), unclosed brackets/quotes, or invalid keywords.",
        ),
        (
            "indentationerror",
            "Inconsistent or unexpected indentation.",
            "Use consistent 4-space indentation for every block and avoid mixing tabs and spaces.",
        ),
        (
            "nameerror",
            "A variable or function name is used before it is defined or is misspelled.",
            "Define or import the symbol before referencing it, or fix the spelling.",
        ),
        (
            "typeerror",
            "An operation or function received a value of an incompatible type.",
            "Verify operand types and function argument counts/types before the call.",
        ),
        (
            "indexerror",
            "A sequence index is out of range.",
            "Check the collection length (`len(...)`) before indexing.",
        ),
        (
            "keyerror",
            "A dictionary key was accessed when it does not exist.",
            "Use `dict.get(key, default)` or check `if key in mapping:` first.",
        ),
        (
            "zerodivisionerror",
            "Division or modulo by zero.",
            "Guard the denominator with `if divisor != 0:` before dividing.",
        ),
        (
            "attributeerror",
            "An attribute or method does not exist on the target object (often `None`).",
            "Check that the object is not `None` and is of the expected type.",
        ),
        (
            "valueerror",
            "A function received an argument of the right type but an invalid value.",
            "Validate or sanitize input values before converting or unpacking them.",
        ),
        (
            "modulenotfounderror",
            "A required module is not installed or the import path is incorrect.",
            "Install the package in the active environment or correct the module name.",
        ),
        (
            "referenceerror",
            "A variable is referenced without being declared.",
            "Declare the variable with `let` or `const` (or check spelling) before use.",
        ),
        (
            "nullpointerexception",
            "A method or field was accessed on a `null` reference.",
            "Add a `null` check before dereferencing the object.",
        ),
        (
            "segmentation fault",
            "Invalid memory access (null/dangling pointer or out-of-bounds array access).",
            "Validate pointers for `NULL` and verify array bounds before dereferencing.",
        ),
    ]

    for needle, why, fix in hints:
        if needle in err_lower:
            extra = ""
            if needle == "nameerror":
                m = re.search(r"name '([^']+)' is not defined", err)
                if m:
                    missing = m.group(1)
                    words = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", code)) - {missing}
                    close = difflib.get_close_matches(missing, sorted(words), n=2, cutoff=0.7)
                    if close:
                        extra = f" Did you mean `{close[0]}`?"
            return _Issue(
                line=line,
                severity="high",
                problem=f"Reported {language} error: {err.splitlines()[-1][:140]}",
                why=why + extra,
                fix=fix + extra,
            )

    return _Issue(
        line=line,
        severity="high",
        problem=f"Reported {language} error: {err.splitlines()[-1][:140]}",
        why="Execution failed with this error message.",
        fix="Inspect the indicated line and inputs around the failure point.",
    )


def _auto_fix_python_syntax_lines(lines: list[str], issues: list[_Issue]) -> list[str]:
    """Fix simple, unambiguous Python syntax mistakes line by line."""
    updated = list(lines)
    for idx, raw in enumerate(updated):
        lineno = idx + 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # Missing trailing colon on compound statement header
        m = _PY_BLOCK_HEADER_RE.match(raw)
        if m and "#" not in raw and not stripped.endswith((":", "\\", "(", "[", "{", ",")):
            updated[idx] = raw.rstrip() + ":"
            issues.append(
                _Issue(
                    line=lineno,
                    severity="high",
                    problem="Missing colon `:` at the end of block header.",
                    why="Python requires a colon at the end of compound statements.",
                    fix="Append `:` to the end of the line.",
                )
            )
            raw = updated[idx]

        # Single '=' inside if/elif/while condition
        cond_m = _PY_COND_ASSIGN_RE.match(raw)
        if cond_m and ":=" not in raw:
            updated[idx] = f"{cond_m.group(1)} == {cond_m.group(2)}"
            issues.append(
                _Issue(
                    line=lineno,
                    severity="high",
                    problem="Assignment `=` used inside a conditional expression.",
                    why="`=` performs assignment rather than equality comparison (`==`), causing a SyntaxError.",
                    fix="Replace `=` with `==` (or `:=` if assignment expression was intended).",
                )
            )
    return updated


def _fix_python_ast_lines(lines: list[str], tree: ast.AST, issues: list[_Issue]) -> list[str]:
    """Analyze a valid Python AST and apply safe line-level fixes."""
    updated = list(lines)

    # Track imports and symbol usage
    imported: dict[str, int] = {}
    used_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used_names.add(node.id)
        elif isinstance(node, ast.Attribute):
            # Capture root attribute chains if needed via Name nodes already walked
            pass
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                imported.setdefault(bound, node.lineno)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    bound = alias.asname or alias.name
                    imported.setdefault(bound, node.lineno)

    for name, lineno in imported.items():
        if name not in used_names:
            issues.append(
                _Issue(
                    line=lineno,
                    severity="low",
                    problem=f"Unused import `{name}`.",
                    why="Unused imports clutter the module and increase startup overhead.",
                    fix=f"Remove unused import `{name}`.",
                )
            )

    for node in ast.walk(tree):
        # 1. Mutable default arguments
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = list(node.args.defaults)
            arg_offset = len(node.args.args) - len(defaults)
            for idx, default in enumerate(defaults):
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    arg_name = node.args.args[arg_offset + idx].arg
                    empty_lit = "[]" if isinstance(default, ast.List) else ("{}" if isinstance(default, ast.Dict) else "set()")
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="medium",
                            problem=f"Mutable default argument `{arg_name}={empty_lit}` in `{node.name}`.",
                            why="Default mutable objects are created once at function definition and shared across all calls.",
                            fix=f"Use `{arg_name}=None` and initialize `if {arg_name} is None: {arg_name} = {empty_lit}` inside `{node.name}`.",
                        )
                    )
                    line_idx = node.lineno - 1
                    if 0 <= line_idx < len(updated):
                        updated[line_idx] = re.sub(
                            rf"(\b{re.escape(arg_name)}\s*=\s*)(?:\[\]|\{{\}}|set\(\))",
                            r"\1None",
                            updated[line_idx],
                        )

            # Shadowing built-ins in parameters
            for arg in node.args.args:
                if arg.arg in _PY_BUILTINS:
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="low",
                            problem=f"Parameter `{arg.arg}` shadows a Python built-in.",
                            why="Shadowing built-ins can cause unexpected TypeErrors if the built-in is called later.",
                            fix=f"Rename `{arg.arg}` to a more descriptive name (e.g. `{arg.arg}_val`).",
                        )
                    )

            # Unreachable statements after return/raise
            _check_unreachable(node.body, issues)

        # 2. Bare except
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append(
                _Issue(
                    line=node.lineno,
                    severity="medium",
                    problem="Bare `except:` clause catches all exceptions.",
                    why="It catches system-exiting exceptions like `KeyboardInterrupt` and `SystemExit`, masking real bugs.",
                    fix="Catch a specific exception or use `except Exception:`.",
                )
            )
            line_idx = node.lineno - 1
            if 0 <= line_idx < len(updated):
                updated[line_idx] = re.sub(r"^(\s*)except\s*:", r"\1except Exception:", updated[line_idx])

        # 3. == None / != None comparisons
        if isinstance(node, ast.Compare):
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(comp, ast.Constant) and comp.value is None and isinstance(op, (ast.Eq, ast.NotEq)):
                    op_str = "==" if isinstance(op, ast.Eq) else "!="
                    repl = "is None" if isinstance(op, ast.Eq) else "is not None"
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="low",
                            problem=f"Comparison `{op_str} None` used instead of `{repl}`.",
                            why="PEP 8 recommends identity checks (`is` / `is not`) for `None`, and custom `__eq__` methods can break `== None`.",
                            fix=f"Replace `{op_str} None` with `{repl}`.",
                        )
                    )
                    line_idx = node.lineno - 1
                    if 0 <= line_idx < len(updated):
                        updated[line_idx] = re.sub(
                            r"([!=]=\s*)None\b",
                            lambda m: "is None" if m.group(1).startswith("=") else "is not None",
                            updated[line_idx],
                        )
                elif isinstance(comp, ast.Constant) and isinstance(comp.value, (str, int)) and not isinstance(comp.value, bool) and isinstance(op, (ast.Is, ast.IsNot)):
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="medium",
                            problem="Identity operator (`is` / `is not`) used with a literal value.",
                            why="`is` compares object identity rather than value equality and may fail unpredictably.",
                            fix="Use `==` or `!=` when comparing strings or numbers.",
                        )
                    )

        # 4. Division by literal zero
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
            if isinstance(node.right, ast.Constant) and node.right.value == 0:
                issues.append(
                    _Issue(
                        line=node.lineno,
                        severity="high",
                        problem="Division or modulo by literal zero.",
                        why="Executing this statement raises `ZeroDivisionError` at runtime.",
                        fix="Use a non-zero divisor or guard against zero before dividing.",
                    )
                )

        # 5. Security checks on function calls
        if isinstance(node, ast.Call):
            call_name = _get_call_name(node.func)
            if call_name in {"eval", "exec"}:
                issues.append(
                    _Issue(
                        line=node.lineno,
                        severity="high",
                        problem=f"Use of `{call_name}()` executes arbitrary code.",
                        why="Passing untrusted input to `eval`/`exec` creates a critical remote code execution vulnerability.",
                        fix="Replace with `ast.literal_eval()` for data parsing or explicit dispatch logic.",
                    )
                )
            elif call_name == "open":
                # Check if inside a With node is tricky in flat walk; check line text
                line_idx = node.lineno - 1
                if 0 <= line_idx < len(updated) and not re.match(r"^\s*(?:async\s+)?with\b", updated[line_idx]):
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="low",
                            problem="`open()` called without a `with` context manager.",
                            why="File descriptors may leak if an exception occurs before `.close()` is called.",
                            fix="Use `with open(...) as f:` so the file closes automatically.",
                        )
                    )
            elif call_name in {"subprocess.run", "subprocess.Popen", "subprocess.call", "os.system"}:
                has_shell_true = any(
                    kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                    for kw in node.keywords
                )
                if has_shell_true or call_name == "os.system":
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="high",
                            problem=f"Shell command execution via `{call_name}`.",
                            why="Using a shell (`shell=True` or `os.system`) risks command injection if arguments include user input.",
                            fix="Pass an argument list to `subprocess.run([...], shell=False)`.",
                        )
                    )
            elif call_name in {"pickle.load", "pickle.loads", "yaml.load"}:
                issues.append(
                    _Issue(
                        line=node.lineno,
                        severity="high",
                        problem=f"Unsafe deserialization via `{call_name}()`.",
                        why="Deserializing untrusted data with pickle or default yaml.load can execute arbitrary code.",
                        fix="Use `json.loads()` or `yaml.safe_load()` instead.",
                    )
                )

        # 6. Hardcoded secret literals
        if isinstance(node, ast.Assign):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) and len(node.value.value) >= 6:
                for target in node.targets:
                    if isinstance(target, ast.Name) and _SECRET_NAME_RE.search(target.id):
                        issues.append(
                            _Issue(
                                line=node.lineno,
                                severity="high",
                                problem=f"Possible hardcoded secret assigned to `{target.id}`.",
                                why="Hardcoding credentials in source code risks leaking them in version control.",
                                fix=f"Read `{target.id}` from an environment variable via `os.getenv(...)`.",
                            )
                        )

        # 7. Infinite while True without exit
        if isinstance(node, ast.While):
            if isinstance(node.test, ast.Constant) and node.test.value is True:
                has_exit = any(isinstance(sub, (ast.Break, ast.Return, ast.Raise)) for sub in ast.walk(node))
                if not has_exit:
                    issues.append(
                        _Issue(
                            line=node.lineno,
                            severity="medium",
                            problem="`while True:` loop has no `break`, `return`, or `raise`.",
                            why="Without an exit condition, the loop may run indefinitely and hang the program.",
                            fix="Add a termination condition or `break`/`return` statement.",
                        )
                    )

    return updated


def _check_unreachable(stmts: list[ast.stmt], issues: list[_Issue]) -> None:
    """Flag statements placed directly after return/raise/break/continue."""
    terminated = False
    for stmt in stmts:
        if terminated:
            issues.append(
                _Issue(
                    line=stmt.lineno,
                    severity="medium",
                    problem="Unreachable code after `return`, `raise`, `break`, or `continue`.",
                    why="This code can never execute and usually indicates a logic bug.",
                    fix="Remove the unreachable statement or move it before the terminating statement.",
                )
            )
            break
        if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            terminated = True
        for child_list_name in ("body", "orelse", "finalbody"):
            child_list = getattr(stmt, child_list_name, None)
            if isinstance(child_list, list):
                _check_unreachable(child_list, issues)


def _get_call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return f"{func.value.id}.{func.attr}"
    return ""


def _analyze_python(code: str) -> tuple[list[_Issue], str]:
    """Run AST and heuristic analysis on Python code."""
    issues: list[_Issue] = []
    lines = code.splitlines()

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        # Attempt safe line-level syntax auto-fixes, then re-parse
        fixed_lines = _auto_fix_python_syntax_lines(lines, issues)
        candidate = "\n".join(fixed_lines)
        if code.endswith("\n"):
            candidate += "\n"
        try:
            tree = ast.parse(candidate)
            lines = fixed_lines
        except SyntaxError as exc2:
            if not any(i.line == exc2.lineno for i in issues):
                issues.append(
                    _Issue(
                        line=exc2.lineno or exc.lineno,
                        severity="high",
                        problem=f"SyntaxError: {exc2.msg}",
                        why="Python cannot parse or run the file until syntax is valid.",
                        fix="Check brackets, quotes, indentation, and colons near the indicated line.",
                    )
                )
            return issues, candidate

    fixed_lines = _fix_python_ast_lines(lines, tree, issues)
    fixed_code = "\n".join(fixed_lines)
    if code.endswith("\n") and not fixed_code.endswith("\n"):
        fixed_code += "\n"
    return issues, fixed_code


def _check_balanced_delimiters(code: str, issues: list[_Issue]) -> None:
    """Check for unmatched (), [], {} in C-like languages."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {v: k for k, v in pairs.items()}
    stack: list[tuple[str, int]] = []
    in_line_comment = False
    in_block_comment = False
    quote: str | None = None
    lineno = 1
    i = 0
    n = len(code)

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""
        if ch == "\n":
            lineno += 1
            in_line_comment = False
            i += 1
            continue
        if in_line_comment:
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ('"', "'", "`"):
            quote = ch
            i += 1
            continue

        if ch in pairs:
            stack.append((ch, lineno))
        elif ch in closing:
            if not stack or stack[-1][0] != closing[ch]:
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="high",
                        problem=f"Unmatched closing `{ch}`.",
                        why="Mismatched brackets or braces cause syntax/compilation failures.",
                        fix=f"Remove the extra `{ch}` or add the matching `{closing[ch]}`.",
                    )
                )
            else:
                stack.pop()
        i += 1

    if quote:
        issues.append(
            _Issue(
                line=lineno,
                severity="high",
                problem=f"Unclosed string literal starting with `{quote}`.",
                why="An unterminated string causes syntax errors across the rest of the file.",
                fix=f"Close the string literal with a matching `{quote}`.",
            )
        )
    for opener, open_line in stack:
        issues.append(
            _Issue(
                line=open_line,
                severity="high",
                problem=f"Unclosed `{opener}` opened on line {open_line}.",
                why="Every opening bracket or brace must have a matching closing delimiter.",
                fix=f"Add a matching `{pairs[opener]}`.",
            )
        )


def _analyze_brace_language(code: str, language: str) -> tuple[list[_Issue], str]:
    """Run static checks and safe fixes for JavaScript, Java, C++, and C."""
    issues: list[_Issue] = []
    _check_balanced_delimiters(code, issues)
    lines = code.splitlines()
    updated = list(lines)

    for idx, raw in enumerate(updated):
        lineno = idx + 1
        stripped = raw.strip()
        if not stripped or stripped.startswith(("//", "/*", "*", "#")):
            continue

        # Division by literal zero
        if re.search(r"(?<![/\w])/\s*0(?![\d.])", stripped):
            issues.append(
                _Issue(
                    line=lineno,
                    severity="high",
                    problem="Division by literal zero.",
                    why="Dividing by zero causes undefined behavior, Infinity/NaN, or an exception.",
                    fix="Validate that the divisor is non-zero before dividing.",
                )
            )

        # Assignment inside if/while condition
        cond_assign = re.match(r"^(\s*(?:if|while)\s*\([^=!<>\n]+?)\s*=\s*([^=].*\).*)$", raw)
        if cond_assign:
            issues.append(
                _Issue(
                    line=lineno,
                    severity="high",
                    problem="Assignment `=` used inside an `if`/`while` condition.",
                    why="This assigns the value instead of comparing, which is a common bug.",
                    fix="Use `===` (JavaScript) or `==` (Java/C/C++) for comparison.",
                )
            )
            eq_op = "===" if language == "JavaScript" else "=="
            updated[idx] = f"{cond_assign.group(1)} {eq_op} {cond_assign.group(2)}"

        if language == "JavaScript":
            if re.match(r"^\s*var\s+", raw):
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="low",
                        problem="Use of `var` instead of `let` or `const`.",
                        why="`var` is function-scoped and hoisted, which often leads to scoping bugs.",
                        fix="Use `const` for constants or `let` for reassigned variables.",
                    )
                )
                updated[idx] = re.sub(r"^(\s*)var\b", r"\1let", updated[idx])

            if re.search(r"(?<![!=])==(?!=)|!=(?!=)", updated[idx]) and not re.search(r"[!=]=\s*null\b", updated[idx]):
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="medium",
                        problem="Loose equality (`==` / `!=`) used instead of strict equality.",
                        why="Loose equality performs implicit type coercion (e.g. `0 == ''` is true).",
                        fix="Use `===` and `!==`.",
                    )
                )
                updated[idx] = re.sub(r"(?<![!=])==(?!=)", "===", updated[idx])
                updated[idx] = re.sub(r"!=(?!=)", "!==", updated[idx])

            if re.search(r"\beval\s*\(|\.innerHTML\s*=", raw):
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="high",
                        problem="Potential XSS or code injection (`eval` / `innerHTML`).",
                        why="Evaluating strings or injecting unescaped HTML allows arbitrary script execution.",
                        fix="Use `textContent` for text or `JSON.parse()` for data.",
                    )
                )

            if "console.log(" in raw:
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="low",
                        problem="Debug `console.log()` statement present.",
                        why="Leftover debug logging clutters production output.",
                        fix="Remove debug logging or use a structured logger.",
                    )
                )

        elif language == "Java":
            str_cmp = re.search(r'("[^"]*"\s*[!=]=\s*[A-Za-z_]\w*|[A-Za-z_]\w*\s*[!=]=\s*"[^"]*")', raw)
            if str_cmp:
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="high",
                        problem="String compared with `==` or `!=` instead of `.equals()`.",
                        why="In Java, `==` compares object references rather than string contents.",
                        fix="Use `Objects.equals(a, b)` or `\"literal\".equals(var)`.",
                    )
                )

            if re.search(r"\bcatch\s*\([^)]+\)\s*\{\s*\}", raw):
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="medium",
                        problem="Empty `catch` block swallows exceptions silently.",
                        why="Hiding exceptions makes failures very difficult to diagnose.",
                        fix="Log the exception or rethrow a contextual exception.",
                    )
                )

        elif language in {"C", "C++"}:
            unsafe = re.search(r"\b(gets|strcpy|strcat|sprintf)\s*\(", raw)
            if unsafe:
                fn = unsafe.group(1)
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="high",
                        problem=f"Unsafe C function `{fn}()` used.",
                        why=f"`{fn}()` does not check destination buffer bounds and can cause buffer overflows.",
                        fix="Use bounded alternatives like `fgets()`, `strncpy()`, `strncat()`, or `snprintf()`.",
                    )
                )

            if re.search(r'\bscanf\s*\(\s*"[^"]*%s', raw):
                issues.append(
                    _Issue(
                        line=lineno,
                        severity="high",
                        problem="Unbounded `%s` format specifier in `scanf()`.",
                        why="Input longer than the buffer will overflow memory.",
                        fix="Specify a maximum field width (e.g. `%63s`) or use `fgets()`.",
                    )
                )

    fixed_code = "\n".join(updated)
    if code.endswith("\n") and not fixed_code.endswith("\n"):
        fixed_code += "\n"
    return issues, fixed_code


def _dedupe_and_sort(issues: list[_Issue], keep_first: bool) -> list[dict]:
    seen: set[tuple[int | None, str]] = set()
    unique: list[_Issue] = []
    for item in issues:
        key = (item.line, item.problem)
        if key not in seen:
            seen.add(key)
            unique.append(item)

    if keep_first and unique:
        head, tail = unique[0], unique[1:]
        tail.sort(key=lambda x: (_SEVERITY_ORDER.get(x.severity, 3), x.line or 0))
        ordered = [head] + tail
    else:
        ordered = sorted(unique, key=lambda x: (_SEVERITY_ORDER.get(x.severity, 3), x.line or 0))
    return [i.to_dict() for i in ordered]


def run_assistant(code: str, language: str, mode: str, error: str) -> dict:
    """Analyze code offline using AST and static rules without any API key."""
    root_cause = _diagnose_error_message(code, language, error) if mode == "Debug" else None

    if language == "Python":
        issues, fixed_code = _analyze_python(code)
    else:
        issues, fixed_code = _analyze_brace_language(code, language)

    if root_cause is not None:
        issues.insert(0, root_cause)

    formatted_issues = _dedupe_and_sort(issues, keep_first=(root_cause is not None))
    line_count = len(code.splitlines())

    if formatted_issues:
        summary = (
            f"Analyzed {line_count} line(s) of {language} code in {mode} mode "
            f"and found {len(formatted_issues)} issue(s)."
        )
        confidence = "high" if language == "Python" else "medium"
    else:
        summary = (
            f"Analyzed {line_count} line(s) of {language} code in {mode} mode; "
            "no static issues or syntax errors were detected."
        )
        confidence = "high" if language == "Python" else "medium"

    return {
        "summary": summary,
        "issues": formatted_issues,
        "fixed_code": fixed_code,
        "confidence": confidence,
    }
