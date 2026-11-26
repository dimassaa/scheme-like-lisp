"""A small Scheme-like Lisp in one file.

Design choices and their reasons:

* Proper lists only (no dotted pairs).  Cons cells would force every builtin
  and the printer through a Pair abstraction; for a teaching-sized Lisp the
  gain is small, so `cons` extends lists and `(cons 1 2)` is an error.
* Symbols are interned, so `eq?` is identity comparison for them.
* Tail calls consume no Python stack: `eval` is a loop that reassigns the
  expression/environment instead of recursing, so a tail-recursive loop can
  run millions of iterations.
* Macros are non-hygienic fexprs (`define-macro`): arguments arrive unevaluated,
  the expansion is evaluated in the caller's position.  Convenient, unsafe,
  documented.
* Continuations are escape-only via a Python exception.  That covers early
  exit/escape, not re-entry.
* Integers and floats only.  `/` on integers returns an int when the division
  is exact, otherwise a float.
"""

from __future__ import annotations

import math
import os
import sys

sys.setrecursionlimit(20000)

__all__ = ["Interp", "LispError", "read", "write_str", "run_source", "main"]


# --------------------------------------------------------------------------
# Data types
# --------------------------------------------------------------------------


class LispError(Exception):
    """An error raised by Lisp code, carrying the recent call chain."""

    def __init__(self, message, calls=None):
        super().__init__(message)
        self.message = message
        self.calls = list(calls or [])

    def __str__(self):
        text = self.message
        if self.calls:
            text += "\n  recent calls:\n" + "\n".join(
                "    " + c for c in self.calls[-8:]
            )
        return text


class Symbol:
    """An interned identifier.  Use `sym("name")`, never the constructor."""

    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name

    def __eq__(self, other):
        return isinstance(other, Symbol) and self.name == other.name

    def __hash__(self):
        return hash(("symbol", self.name))


_SYMBOLS: dict[str, Symbol] = {}


def sym(name: str) -> Symbol:
    found = _SYMBOLS.get(name)
    if found is None:
        found = _SYMBOLS[name] = Symbol(name)
    return found


class Void:
    """The value of side-effecting forms; prints as nothing."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self):
        return "#<void>"


VOID = Void()

#: Sentinel for arity helpers: "no maximum was supplied".
_EXACT = object()


class Builtin:
    __slots__ = ("name", "fn", "needs_interp")

    def __init__(self, name, fn):
        self.name = name
        self.fn = fn
        self.needs_interp = fn.__code__.co_argcount == 2

    def __repr__(self):
        return f"#<builtin {self.name}>"


class Closure:
    __slots__ = ("params", "body", "env", "name")

    def __init__(self, params, body, env, name="lambda"):
        self.params = params
        self.body = body
        self.env = env
        self.name = name

    def __repr__(self):
        return f"#<closure {self.name}>"


class Macro:
    __slots__ = ("params", "body", "env", "name")

    def __init__(self, params, body, env, name="macro"):
        self.params = params
        self.body = body
        self.env = env
        self.name = name

    def __repr__(self):
        return f"#<macro {self.name}>"


class Tail:
    """Returned by special forms to ask eval() to continue the loop."""

    __slots__ = ("expr", "env")

    def __init__(self, expr, env):
        self.expr = expr
        self.env = env


class Escape(Exception):
    """Thrown by a continuation invocation."""

    def __init__(self, tag, value):
        super().__init__("continuation escape")
        self.tag = tag
        self.value = value


# --------------------------------------------------------------------------
# Printer
# --------------------------------------------------------------------------


def write_str(value, display=False) -> str:
    if value is True:
        return "#t"
    if value is False:
        return "#f"
    if value is None:
        return "#<nil>"
    if value is VOID:
        return ""
    if isinstance(value, Symbol):
        return value.name
    if isinstance(value, str):
        if display:
            return value
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(value, float):
        if math.isinf(value) or math.isnan(value):
            return repr(value)
        return repr(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "(" + " ".join(write_str(v) for v in value) + ")"
    if isinstance(value, (Closure, Macro, Builtin)):
        return repr(value)
    return repr(value)


def display_str(value) -> str:
    return write_str(value, display=True)


# --------------------------------------------------------------------------
# Reader
# --------------------------------------------------------------------------


def tokenize(source: str):
    i, n = 0, len(source)
    delimiters = set(" \t\r\n" + "()[]" + "'`" + ',"' + ";")
    while i < n:
        ch = source[i]
        if ch in " \t\r\n":
            i += 1
        elif ch == ";":
            while i < n and source[i] != "\n":
                i += 1
        elif ch in "([":
            yield "("
            i += 1
        elif ch in ")]":
            yield ")"
            i += 1
        elif ch == "'":
            yield "'"
            i += 1
        elif ch == "`":
            yield "`"
            i += 1
        elif ch == ",":
            if source[i : i + 2] == ",@":
                yield ",@"
                i += 2
            else:
                yield ","
                i += 1
        elif ch == '"':
            i += 1
            chars = []
            while True:
                if i >= n:
                    raise LispError("reader: unterminated string literal")
                c = source[i]
                if c == '"':
                    i += 1
                    break
                if c == "\\":
                    i += 1
                    if i >= n:
                        raise LispError("reader: bad escape at end of input")
                    esc = source[i]
                    chars.append(
                        {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(esc, esc)
                    )
                    i += 1
                else:
                    chars.append(c)
                    i += 1
            yield ("STRING", "".join(chars))
        else:
            start = i
            while i < n and source[i] not in delimiters:
                i += 1
            if i == start:
                raise LispError(f"reader: unexpected character {source[i]!r}")
            yield ("ATOM", source[start:i])


def parse_atom(text: str):
    if text == "#t":
        return True
    if text == "#f":
        return False
    try:
        if text.startswith(("#x", "#X")):
            return int(text[2:], 16)
        if text.startswith(("#b", "#B")):
            return int(text[2:], 2)
        if text.startswith(("#o", "#O")):
            return int(text[2:], 8)
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return sym(text)


def read(source: str):
    """Read every datum in `source`.  Returns a list of forms."""
    tokens = list(tokenize(source))
    pos = 0

    def datum():
        nonlocal pos
        if pos >= len(tokens):
            raise LispError("reader: unexpected end of input")
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            items = []
            while True:
                if pos >= len(tokens):
                    raise LispError("reader: missing closing paren")
                if tokens[pos] == ")":
                    pos += 1
                    return items
                items.append(datum())
        if tok == ")":
            raise LispError("reader: unexpected ')'")
        if tok == "'":
            return [sym("quote"), datum()]
        if tok == "`":
            return [sym("quasiquote"), datum()]
        if tok == ",":
            return [sym("unquote"), datum()]
        if tok == ",@":
            return [sym("unquote-splicing"), datum()]
        if isinstance(tok, tuple):
            kind, text = tok
            return text if kind == "STRING" else parse_atom(text)
        raise LispError(f"reader: bad token {tok!r}")

    forms = []
    while pos < len(tokens):
        forms.append(datum())
    return forms


def read_one(source: str):
    forms = read(source)
    if len(forms) != 1:
        raise LispError(f"reader: expected exactly one form, got {len(forms)}")
    return forms[0]


# --------------------------------------------------------------------------
# Environments
# --------------------------------------------------------------------------


class Env:
    __slots__ = ("vars", "parent")

    def __init__(self, parent=None):
        self.vars: dict[str, object] = {}
        self.parent = parent

    def define(self, name: str, value):
        self.vars[name] = value
        return value

    def lookup(self, name: str):
        env = self
        while env is not None:
            found = env.vars
            if name in found:
                return found[name]
            env = env.parent
        raise LispError(f"unbound variable: {name}")

    def set(self, name: str, value):
        env = self
        while env is not None:
            if name in env.vars:
                env.vars[name] = value
                return value
            env = env.parent
        raise LispError(f"set!: unbound variable: {name}")


# --------------------------------------------------------------------------
# Interpreter
# --------------------------------------------------------------------------


class Interp:
    """Holds a global environment and evaluates forms in it."""

    def __init__(self, out=None):
        self.global_env = Env()
        self.calls: list[str] = []
        self.out = out or sys.stdout.write
        self.gensym_counter = 0
        self.current_file = None
        self.special_forms = {
            "quote": self._sf_quote,
            "if": self._sf_if,
            "define": self._sf_define,
            "set!": self._sf_set,
            "lambda": self._sf_lambda,
            "begin": self._sf_begin,
            "let": self._sf_let,
            "let*": self._sf_let_star,
            "letrec": self._sf_letrec,
            "cond": self._sf_cond,
            "case": self._sf_case,
            "and": self._sf_and,
            "or": self._sf_or,
            "when": self._sf_when,
            "unless": self._sf_unless,
            "quasiquote": self._sf_quasiquote,
            "define-macro": self._sf_define_macro,
        }
        install_builtins(self)

    # -- error context -----------------------------------------------------

    def _note_call(self, proc, form):
        name = getattr(proc, "name", "?")
        text = write_str(form)
        if len(text) > 120:
            text = text[:117] + "..."
        self.calls.append(f"{name} <- {text}")
        if len(self.calls) > 64:
            del self.calls[:32]

    def error(self, message):
        raise LispError(message, self.calls)

    # -- evaluation --------------------------------------------------------

    def eval(self, expr, env=None):
        """Evaluate `expr`; tail positions loop instead of recursing."""
        if env is None:
            env = self.global_env
        while True:
            if isinstance(expr, Symbol):
                return env.lookup(expr.name)
            if not isinstance(expr, list):
                return expr
            if not expr:
                return []
            head = expr[0]

            if isinstance(head, Symbol):
                special = self.special_forms.get(head.name)
                if special is not None:
                    result = special(expr, env)
                    if isinstance(result, Tail):
                        expr, env = result.expr, result.env
                        continue
                    return result

            proc = self.eval(head, env)
            args = expr[1:]

            if isinstance(proc, Macro):
                expr = self.expand_macro(proc, args, env, expr)
                continue

            values = [self.eval(a, env) for a in args]

            if isinstance(proc, Closure):
                self._note_call(proc, expr)
                env = self.bind(proc, values, expr)
                body = proc.body
                for form in body[:-1]:
                    self.eval(form, env)
                expr = body[-1]
                continue

            if isinstance(proc, Builtin):
                try:
                    return proc.fn(self, values) if proc.needs_interp else proc.fn(values)
                except LispError as exc:
                    if not exc.calls:
                        exc.calls = list(self.calls)
                    raise

            raise LispError(f"not applicable: {write_str(proc)}", self.calls)

    def eval_seq(self, forms, env):
        if not forms:
            return VOID
        for form in forms[:-1]:
            self.eval(form, env)
        return self.eval(forms[-1], env)

    def call(self, proc, values):
        """Apply a procedure to already-evaluated arguments."""
        if isinstance(proc, Builtin):
            return proc.fn(self, values) if proc.needs_interp else proc.fn(values)
        if isinstance(proc, Closure):
            self._note_call(proc, [sym(proc.name)] + list(values))
            env = self.bind(proc, values, None)
            return self.eval_seq(proc.body, env)
        if isinstance(proc, Macro):
            raise LispError("cannot apply a macro as a procedure")
        raise LispError(f"not applicable: {write_str(proc)}", self.calls)

    def bind(self, proc, values, form):
        env = Env(proc.env)
        params = proc.params
        where = proc.name or "lambda"
        if isinstance(params, Symbol):
            env.define(params.name, list(values))
            return env

        def wrong_count():
            return LispError(
                f"{where}: expected {len(params)} arguments, got {len(values)}"
                + (f" in {write_str(form)}" if form else "")
            )

        i = 0
        while i < len(params):
            param = params[i]
            if isinstance(param, Symbol) and param.name in ("&rest", "."):
                if i + 1 != len(params) - 1:
                    raise LispError(f"{where}: &rest must be last in {write_str(params)}")
                env.define(params[i + 1].name, list(values[i:]))
                return env
            if i >= len(values):
                raise wrong_count()
            self.bind_pattern(env, param, values[i], where)
            i += 1
        if len(values) != len(params):
            raise wrong_count()
        return env

    def bind_pattern(self, env, pattern, value, where):
        """Bind a parameter pattern.  Plain symbols bind directly; lists
        destructure (used by macros such as `dotimes`)."""
        if isinstance(pattern, Symbol):
            env.define(pattern.name, value)
            return
        if isinstance(pattern, list):
            if not isinstance(value, list) or len(value) != len(pattern):
                raise LispError(
                    f"{where}: cannot destructure {write_str(value)} "
                    f"against {write_str(pattern)}"
                )
            for sub_pattern, sub_value in zip(pattern, value):
                self.bind_pattern(env, sub_pattern, sub_value, where)
            return
        raise LispError(f"{where}: bad parameter {write_str(pattern)}")

    def expand_macro(self, macro, raw_args, env, form):
        macro_env = self.bind(macro, raw_args, form)
        return self.eval_seq(macro.body, macro_env)

    def run(self, source, env=None):
        """Read and evaluate all forms in `source`; returns the last value."""
        result = VOID
        for form in read(source):
            result = self.eval(form, env)
        return result

    def load(self, path, env=None):
        """Load a file.  Relative paths resolve against the file currently
        being loaded, so a library may load its neighbours regardless of cwd."""
        if not os.path.isabs(path) and self.current_file:
            candidate = os.path.join(os.path.dirname(self.current_file), path)
            if os.path.exists(candidate):
                path = candidate
        with open(path, "r", encoding="utf-8") as fh:
            source = fh.read()
        previous = self.current_file
        self.current_file = os.path.abspath(path)
        try:
            return self.run(source, env)
        finally:
            self.current_file = previous

    # -- special forms -----------------------------------------------------

    @staticmethod
    def _check_args(name, args, minimum, maximum=_EXACT):
        if maximum is _EXACT:
            maximum = minimum
        if maximum is None:
            if len(args) < minimum:
                raise LispError(f"{name}: expected at least {minimum} subforms, got {len(args)}")
            return
        if not minimum <= len(args) <= maximum:
            expected = str(minimum) if minimum == maximum else f"{minimum}..{maximum}"
            raise LispError(f"{name}: expected {expected} subforms, got {len(args)}")

    def _sf_quote(self, form, env):
        self._check_args("quote", form[1:], 1)
        return form[1]

    def _sf_if(self, form, env):
        self._check_args("if", form[1:], 2, 3)
        _, test, then, *else_part = form
        branch = then if truthy(self.eval(test, env)) else (else_part[0] if else_part else VOID)
        return Tail(branch, env)

    def _sf_define(self, form, env):
        if len(form) < 3:
            raise LispError("define: expected (define name value) or (define (name args...) body...)")
        target = form[1]
        if isinstance(target, list):
            if not target or not isinstance(target[0], Symbol):
                raise LispError(f"define: bad procedure header {write_str(target)}")
            name = target[0]
            closure = Closure(target[1:], form[2:], env, name.name)
            return env.define(name.name, closure)
        if not isinstance(target, Symbol):
            raise LispError(f"define: name must be a symbol, got {write_str(target)}")
        if len(form) != 3:
            raise LispError("define: expected exactly one value form")
        return env.define(target.name, self.eval(form[2], env))

    def _sf_set(self, form, env):
        self._check_args("set!", form[1:], 2)
        target = form[1]
        if not isinstance(target, Symbol):
            raise LispError(f"set!: target must be a symbol, got {write_str(target)}")
        return env.set(target.name, self.eval(form[2], env))

    def _sf_lambda(self, form, env):
        if len(form) < 3:
            raise LispError("lambda: expected (lambda (params...) body...)")
        params = form[1]
        if not isinstance(params, list) and not isinstance(params, Symbol):
            raise LispError(f"lambda: bad parameter list {write_str(params)}")
        if isinstance(params, list):
            for p in params:
                if not isinstance(p, Symbol):
                    raise LispError(f"lambda: parameter must be a symbol, got {write_str(p)}")
        return Closure(params, form[2:], env)

    def _sf_begin(self, form, env):
        if len(form) == 1:
            return VOID
        for sub in form[1:-1]:
            self.eval(sub, env)
        return Tail(form[-1], env)

    def _sf_let(self, form, env):
        if len(form) < 3:
            raise LispError("let: expected (let ((name value)...) body...)")
        if isinstance(form[1], Symbol):
            # named let: (let loop ((i 0)) body...) -> ((letrec ((loop ...)) loop) 0)
            if len(form) < 4:
                raise LispError("let: named let needs bindings and a body")
            name, bindings = form[1], form[2]
            if not isinstance(bindings, list):
                raise LispError("let: bad bindings")
            names, inits = self._split_bindings("let", bindings)
            loop_env = Env(env)
            closure = Closure(names, form[3:], loop_env, name.name)
            loop_env.define(name.name, closure)
            values = [self.eval(init, env) for init in inits]
            bound = self.bind(closure, values, form)
            return Tail([sym("begin")] + closure.body, bound)
        bindings = form[1]
        if not isinstance(bindings, list):
            raise LispError(f"let: bindings must be a list, got {write_str(bindings)}")
        names, inits = self._split_bindings("let", bindings)
        values = [self.eval(init, env) for init in inits]
        new_env = Env(env)
        for name, value in zip(names, values):
            new_env.define(name.name, value)
        if len(form) == 2:
            return VOID
        return Tail([sym("begin")] + form[2:], new_env)

    def _split_bindings(self, who, bindings):
        names, inits = [], []
        for pair in bindings:
            if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], Symbol):
                raise LispError(f"{who}: bad binding {write_str(pair)}")
            names.append(pair[0])
            inits.append(pair[1])
        return names, inits

    def _sf_let_star(self, form, env):
        self._check_args("let*", form[1:], 1, None)
        if not isinstance(form[1], list):
            raise LispError("let*: bindings must be a list")
        current = Env(env)
        for pair in form[1]:
            if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], Symbol):
                raise LispError(f"let*: bad binding {write_str(pair)}")
            current.define(pair[0].name, self.eval(pair[1], current))
        if len(form) == 2:
            return VOID
        return Tail([sym("begin")] + form[2:], current)

    def _sf_letrec(self, form, env):
        self._check_args("letrec", form[1:], 1, None)
        if not isinstance(form[1], list):
            raise LispError("letrec: bindings must be a list")
        current = Env(env)
        names, inits = self._split_bindings("letrec", form[1])
        for name in names:
            current.define(name.name, VOID)  # placeholders make mutual recursion work
        for name, init in zip(names, inits):
            current.set(name.name, self.eval(init, current))
        if len(form) == 2:
            return VOID
        return Tail([sym("begin")] + form[2:], current)

    def _sf_cond(self, form, env):
        for clause in form[1:]:
            if not isinstance(clause, list) or not clause:
                raise LispError(f"cond: bad clause {write_str(clause)}")
            if isinstance(clause[0], Symbol) and clause[0].name == "else":
                return Tail([sym("begin")] + clause[1:], env)
            test = self.eval(clause[0], env)
            if truthy(test):
                if len(clause) == 1:
                    return test
                if len(clause) == 3 and isinstance(clause[1], Symbol) and clause[1].name == "=>":
                    receiver = self.eval(clause[2], env)
                    return self.call(receiver, [test])
                return Tail([sym("begin")] + clause[1:], env)
        return VOID

    def _sf_case(self, form, env):
        self._check_args("case", form[1:], 1, None)
        key = self.eval(form[1], env)
        for clause in form[2:]:
            if not isinstance(clause, list) or not clause:
                raise LispError(f"case: bad clause {write_str(clause)}")
            data = clause[0]
            if isinstance(data, Symbol) and data.name == "else":
                return Tail([sym("begin")] + clause[1:], env)
            if not isinstance(data, list):
                raise LispError(f"case: datum list expected, got {write_str(data)}")
            if any(equal(key, datum) for datum in data):
                return Tail([sym("begin")] + clause[1:], env)
        return VOID

    def _sf_and(self, form, env):
        subs = form[1:]
        if not subs:
            return True
        for sub in subs[:-1]:
            result = self.eval(sub, env)
            if not truthy(result):
                return result
        return Tail(subs[-1], env)

    def _sf_or(self, form, env):
        subs = form[1:]
        if not subs:
            return False
        for sub in subs[:-1]:
            result = self.eval(sub, env)
            if truthy(result):
                return result
        return Tail(subs[-1], env)

    def _sf_when(self, form, env):
        self._check_args("when", form[1:], 1, None)
        if truthy(self.eval(form[1], env)):
            if len(form) == 2:
                return VOID
            return Tail([sym("begin")] + form[2:], env)
        return VOID

    def _sf_unless(self, form, env):
        self._check_args("unless", form[1:], 1, None)
        if not truthy(self.eval(form[1], env)):
            if len(form) == 2:
                return VOID
            return Tail([sym("begin")] + form[2:], env)
        return VOID

    def _sf_quasiquote(self, form, env):
        self._check_args("quasiquote", form[1:], 1)
        return quasi(self, form[1], env, 1)

    def _sf_define_macro(self, form, env):
        if len(form) < 3:
            raise LispError("define-macro: expected (define-macro (name args...) body...)")
        target = form[1]
        if not isinstance(target, list) or not target or not isinstance(target[0], Symbol):
            raise LispError("define-macro: header must be (name args...)")
        macro = Macro(target[1:], form[2:], env, target[0].name)
        return env.define(target[0].name, macro)


def truthy(value) -> bool:
    return value is not False and value is not None and value != []


def eqv(a, b) -> bool:
    if (
        isinstance(a, (int, float))
        and isinstance(b, (int, float))
        and not isinstance(a, bool)
        and not isinstance(b, bool)
    ):
        return a == b
    if isinstance(a, (Symbol, str, bool)) and isinstance(b, type(a)):
        return a == b
    return a is b


def equal(a, b) -> bool:
    if a is b:
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if isinstance(a, bool) or isinstance(b, bool):
            return False  # #t is not 1; Python would happily say otherwise
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if isinstance(a, Symbol) and isinstance(b, Symbol):
        return a.name == b.name
    return a == b


def quasi(interp, expr, env, depth):
    if not isinstance(expr, list):
        return expr
    if expr and isinstance(expr[0], Symbol):
        head = expr[0].name
        if head == "unquote":
            if depth == 1:
                return interp.eval(expr[1], env)
            return [sym("unquote"), quasi(interp, expr[1], env, depth - 1)]
        if head == "quasiquote":
            return [sym("quasiquote"), quasi(interp, expr[1], env, depth + 1)]
    result = []
    for item in expr:
        if (
            depth == 1
            and isinstance(item, list)
            and item
            and isinstance(item[0], Symbol)
            and item[0].name == "unquote-splicing"
        ):
            spliced = interp.eval(item[1], env)
            if not isinstance(spliced, list):
                raise LispError(f"unquote-splicing: expected a list, got {write_str(spliced)}")
            result.extend(spliced)
        else:
            result.append(quasi(interp, item, env, depth))
    return result


# --------------------------------------------------------------------------
# Builtins
# --------------------------------------------------------------------------


def arity(name, args, low, high=_EXACT):
    """Check argument count.  `high=None` means unbounded; omitting it means exact."""
    if high is _EXACT:
        high = low
    if high is None:
        ok = len(args) >= low
        expected = f"at least {low}"
    else:
        ok = low <= len(args) <= high
        expected = str(low) if low == high else f"{low}..{high}"
    if not ok:
        raise LispError(f"{name}: expected {expected} arguments, got {len(args)}")


def want_number(value, who):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LispError(f"{who}: expected a number, got {write_str(value)}")
    return value


def want_int(value, who):
    want_number(value, who)
    if not isinstance(value, int):
        raise LispError(f"{who}: expected an integer, got {write_str(value)}")
    return value


def fold_numbers(args, who, start, combine):
    total = start
    for arg in args:
        total = combine(total, want_number(arg, who))
    return total


def install_builtins(interp: "Interp"):
    env = interp.global_env

    def put(name):
        def register(fn):
            env.define(name, Builtin(name, fn))
            return fn

        return register

    # -- arithmetic --------------------------------------------------------

    @put("+")
    def _add(args):
        return fold_numbers(args, "+", 0, lambda a, b: a + b)

    @put("*")
    def _mul(args):
        return fold_numbers(args, "*", 1, lambda a, b: a * b)

    @put("-")
    def _sub(args):
        arity("-", args, 1, None)
        if len(args) == 1:
            return -want_number(args[0], "-")
        return fold_numbers(args[1:], "-", want_number(args[0], "-"), lambda a, b: a - b)

    @put("/")
    def _div(args):
        arity("/", args, 1, None)
        nums = [want_number(a, "/") for a in args]
        if len(nums) == 1:
            nums = [1] + nums

        def divide(a, b):
            if b == 0:
                raise LispError("/: division by zero")
            if isinstance(a, int) and isinstance(b, int) and a % b == 0:
                return a // b
            return a / b

        total = nums[0]
        for n in nums[1:]:
            total = divide(total, n)
        return total

    @put("quotient")
    def _quotient(args):
        arity("quotient", args, 2)
        a, b = want_int(args[0], "quotient"), want_int(args[1], "quotient")
        if b == 0:
            raise LispError("quotient: division by zero")
        return int(a / b)

    @put("remainder")
    def _remainder(args):
        arity("remainder", args, 2)
        a, b = want_int(args[0], "remainder"), want_int(args[1], "remainder")
        if b == 0:
            raise LispError("remainder: division by zero")
        return a - b * int(a / b)

    @put("modulo")
    def _modulo(args):
        arity("modulo", args, 2)
        a, b = want_int(args[0], "modulo"), want_int(args[1], "modulo")
        if b == 0:
            raise LispError("modulo: division by zero")
        return a % b

    @put("abs")
    def _abs(args):
        arity("abs", args, 1)
        return abs(want_number(args[0], "abs"))

    @put("min")
    def _min(args):
        arity("min", args, 1, None)
        return min(want_number(a, "min") for a in args)

    @put("max")
    def _max(args):
        arity("max", args, 1, None)
        return max(want_number(a, "max") for a in args)

    @put("gcd")
    def _gcd(args):
        result = 0
        for arg in args:
            result = math.gcd(result, want_int(arg, "gcd"))
        return abs(result)

    @put("lcm")
    def _lcm(args):
        result = 1
        for arg in args:
            result = abs(result * want_int(arg, "lcm")) // math.gcd(result, arg) if result and arg else 0
        return result

    @put("expt")
    def _expt(args):
        arity("expt", args, 2)
        return want_number(args[0], "expt") ** want_number(args[1], "expt")

    @put("sqrt")
    def _sqrt(args):
        arity("sqrt", args, 1)
        value = want_number(args[0], "sqrt")
        if value < 0:
            raise LispError("sqrt: negative argument")
        root = math.isqrt(value) if isinstance(value, int) else math.sqrt(value)
        if isinstance(value, int) and root * root == value:
            return root
        return math.sqrt(value)

    @put("floor")
    def _floor(args):
        arity("floor", args, 1)
        return math.floor(want_number(args[0], "floor"))

    @put("ceiling")
    def _ceiling(args):
        arity("ceiling", args, 1)
        return math.ceil(want_number(args[0], "ceiling"))

    @put("round")
    def _round(args):
        arity("round", args, 1)
        return round(want_number(args[0], "round"))

    @put("truncate")
    def _truncate(args):
        arity("truncate", args, 1)
        return math.trunc(want_number(args[0], "truncate"))

    # -- comparison --------------------------------------------------------

    def compare(name, test):
        def compare_fn(args):
            arity(name, args, 1, None)
            nums = [want_number(a, name) for a in args]
            return all(test(x, y) for x, y in zip(nums, nums[1:]))

        return compare_fn

    for name, test in [
        ("=", lambda a, b: a == b),
        ("<", lambda a, b: a < b),
        (">", lambda a, b: a > b),
        ("<=", lambda a, b: a <= b),
        (">=", lambda a, b: a >= b),
    ]:
        put(name)(compare(name, test))

    # -- predicates --------------------------------------------------------

    def predicate(name, test):
        def predicate_fn(args):
            arity(name, args, 1)
            return bool(test(args[0]))

        return predicate_fn

    for name, test in [
        ("number?", lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)),
        ("integer?", lambda x: isinstance(x, int) and not isinstance(x, bool)),
        ("real?", lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)),
        ("string?", lambda x: isinstance(x, str)),
        ("symbol?", lambda x: isinstance(x, Symbol)),
        ("boolean?", lambda x: isinstance(x, bool)),
        ("null?", lambda x: x == []),
        ("pair?", lambda x: isinstance(x, list) and len(x) > 0),
        ("list?", lambda x: isinstance(x, list)),
        ("procedure?", lambda x: isinstance(x, (Closure, Builtin))),
        ("macro?", lambda x: isinstance(x, Macro)),
        ("void?", lambda x: x is VOID),
    ]:
        put(name)(predicate(name, test))

    put("not")(predicate("not", lambda x: not truthy(x)))
    put("zero?")(predicate("zero?", lambda x: isinstance(x, (int, float)) and x == 0))
    put("positive?")(predicate("positive?", lambda x: isinstance(x, (int, float)) and x > 0))
    put("negative?")(predicate("negative?", lambda x: isinstance(x, (int, float)) and x < 0))
    put("even?")(predicate("even?", lambda x: isinstance(x, int) and x % 2 == 0))
    put("odd?")(predicate("odd?", lambda x: isinstance(x, int) and x % 2 == 1))

    @put("eq?")
    def _eq(args):
        arity("eq?", args, 2)
        a, b = args
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return a == b
        return a is b or (isinstance(a, Symbol) and isinstance(b, Symbol) and a.name == b.name)

    @put("eqv?")
    def _eqv(args):
        arity("eqv?", args, 2)
        return eqv(args[0], args[1])

    @put("equal?")
    def _equal(args):
        arity("equal?", args, 2)
        return equal(args[0], args[1])

    # -- pairs and lists ---------------------------------------------------

    @put("cons")
    def _cons(args):
        arity("cons", args, 2)
        if not isinstance(args[1], list):
            raise LispError("cons: second argument must be a list (no dotted pairs in this Lisp)")
        return [args[0]] + args[1]

    @put("car")
    def _car(args):
        arity("car", args, 1)
        if not isinstance(args[0], list) or not args[0]:
            raise LispError(f"car: expected a non-empty list, got {write_str(args[0])}")
        return args[0][0]

    @put("cdr")
    def _cdr(args):
        arity("cdr", args, 1)
        if not isinstance(args[0], list) or not args[0]:
            raise LispError(f"cdr: expected a non-empty list, got {write_str(args[0])}")
        return args[0][1:]

    def make_cxr(pattern):
        def cxr(args):
            arity("c" + pattern + "r", args, 1)
            value = args[0]
            for step in reversed(pattern):
                if not isinstance(value, list) or not value:
                    raise LispError(f"c{pattern}r: list too short")
                value = value[0] if step == "a" else value[1:]
            return value

        return cxr

    for pattern in ["a", "d", "aa", "ad", "da", "dd", "aaa", "aad", "ada", "add", "ddd", "addd"]:
        name = "c" + pattern + "r"
        if name not in env.vars:
            put(name)(make_cxr(pattern))

    @put("list")
    def _list(args):
        return list(args)

    @put("length")
    def _length(args):
        arity("length", args, 1)
        if not isinstance(args[0], list):
            raise LispError(f"length: expected a list, got {write_str(args[0])}")
        return len(args[0])

    @put("append")
    def _append(args):
        if not args:
            return []
        if not all(isinstance(a, list) for a in args):
            raise LispError("append: all arguments must be lists")
        result = []
        for a in args:
            result.extend(a)
        return result

    @put("reverse")
    def _reverse(args):
        arity("reverse", args, 1)
        if not isinstance(args[0], list):
            raise LispError("reverse: expected a list")
        return list(reversed(args[0]))

    @put("list-ref")
    def _list_ref(args):
        arity("list-ref", args, 2)
        lst, index = args
        if not isinstance(lst, list):
            raise LispError("list-ref: expected a list")
        index = want_int(index, "list-ref")
        if not 0 <= index < len(lst):
            raise LispError(f"list-ref: index {index} out of range")
        return lst[index]

    @put("list-tail")
    def _list_tail(args):
        arity("list-tail", args, 2)
        lst, index = args
        if not isinstance(lst, list):
            raise LispError("list-tail: expected a list")
        index = want_int(index, "list-tail")
        if not 0 <= index <= len(lst):
            raise LispError(f"list-tail: index {index} out of range")
        return lst[index:]

    @put("last")
    def _last(args):
        arity("last", args, 1)
        if not isinstance(args[0], list) or not args[0]:
            raise LispError("last: expected a non-empty list")
        return args[0][-1]

    @put("take")
    def _take(args):
        arity("take", args, 2)
        n = want_int(args[1], "take")
        return args[0][:n]

    @put("drop")
    def _drop(args):
        arity("drop", args, 2)
        n = want_int(args[1], "drop")
        return args[0][n:]

    @put("iota")
    def _iota(args):
        arity("iota", args, 1, 3)
        if len(args) == 1:
            count, start, step = args[0], 0, 1
        elif len(args) == 2:
            count, start, step = args[0], args[1], 1
        else:
            count, start, step = args
        count = want_int(count, "iota")
        start = want_number(start, "iota")
        step = want_number(step, "iota")
        return [start + i * step for i in range(count)]

    @put("range")
    def _range(args):
        arity("range", args, 1, 2)
        if len(args) == 1:
            return list(range(want_int(args[0], "range")))
        return list(range(want_int(args[0], "range"), want_int(args[1], "range")))

    def find_member(name, same):
        def member_fn(args):
            arity(name, args, 2, 3)
            needle, lst = args[0], args[1]
            if not isinstance(lst, list):
                raise LispError(f"{name}: expected a list")
            test = same
            if len(args) == 3:
                test = lambda a, b: truthy(interp.call(args[2], [a, b]))
            for i, item in enumerate(lst):
                if test(needle, item):
                    return lst[i:]
            return False

        return member_fn

    put("memq")(find_member("memq", lambda a, b: a is b))
    put("memv")(find_member("memv", eqv))
    put("member")(find_member("member", equal))

    def find_assoc(name, same):
        def assoc_fn(args):
            arity(name, args, 2)
            key, alist = args
            if not isinstance(alist, list):
                raise LispError(f"{name}: expected an association list")
            for entry in alist:
                if isinstance(entry, list) and entry and same(key, entry[0]):
                    return entry
            return False

        return assoc_fn

    put("assq")(find_assoc("assq", lambda a, b: a is b))
    put("assv")(find_assoc("assv", eqv))
    put("assoc")(find_assoc("assoc", equal))

    # -- higher-order helpers ---------------------------------------------

    @put("apply")
    def _apply(args):
        arity("apply", args, 2, None)
        proc = args[0]
        flat = list(args[1:-1])
        tail_args = args[-1]
        if not isinstance(tail_args, list):
            raise LispError("apply: last argument must be a list")
        return interp.call(proc, flat + tail_args)

    @put("map")
    def _map(args):
        arity("map", args, 2, None)
        proc = args[0]
        lists = args[1:]
        if not all(isinstance(a, list) for a in lists):
            raise LispError("map: all arguments after the procedure must be lists")
        return [
            interp.call(proc, list(values))
            for values in zip(*lists)
        ]

    @put("for-each")
    def _for_each(args):
        arity("for-each", args, 2, None)
        proc = args[0]
        lists = args[1:]
        if not all(isinstance(a, list) for a in lists):
            raise LispError("for-each: all arguments after the procedure must be lists")
        for values in zip(*lists):
            interp.call(proc, list(values))
        return VOID

    @put("filter")
    def _filter(args):
        arity("filter", args, 2)
        proc, lst = args
        if not isinstance(lst, list):
            raise LispError("filter: expected a list")
        return [x for x in lst if truthy(interp.call(proc, [x]))]

    @put("foldl")
    def _foldl(args):
        arity("foldl", args, 3)
        proc, acc, lst = args
        if not isinstance(lst, list):
            raise LispError("foldl: expected a list")
        for x in lst:
            acc = interp.call(proc, [x, acc])
        return acc

    @put("foldr")
    def _foldr(args):
        arity("foldr", args, 3)
        proc, acc, lst = args
        if not isinstance(lst, list):
            raise LispError("foldr: expected a list")
        for x in reversed(lst):
            acc = interp.call(proc, [x, acc])
        return acc

    @put("sort")
    def _sort(args):
        arity("sort", args, 2)
        lst, less = args
        if not isinstance(lst, list):
            raise LispError("sort: expected a list")

        def merge(left, right):
            out = []
            i = j = 0
            while i < len(left) and j < len(right):
                if truthy(interp.call(less, [right[j], left[i]])):
                    out.append(right[j])
                    j += 1
                else:
                    out.append(left[i])
                    i += 1
            out.extend(left[i:])
            out.extend(right[j:])
            return out

        def msort(items):
            if len(items) <= 1:
                return items
            mid = len(items) // 2
            return merge(msort(items[:mid]), msort(items[mid:]))

        return msort(list(lst))

    @put("delete")
    def _delete(args):
        arity("delete", args, 2)
        needle, lst = args
        return [x for x in lst if not equal(needle, x)]

    # -- strings and symbols ----------------------------------------------

    @put("string-append")
    def _string_append(args):
        if not all(isinstance(a, str) for a in args):
            raise LispError("string-append: all arguments must be strings")
        return "".join(args)

    @put("string")
    def _string(args):
        return "".join(display_str(a) for a in args)

    @put("string-length")
    def _string_length(args):
        arity("string-length", args, 1)
        if not isinstance(args[0], str):
            raise LispError("string-length: expected a string")
        return len(args[0])

    @put("string-ref")
    def _string_ref(args):
        arity("string-ref", args, 2)
        s, i = args
        if not isinstance(s, str):
            raise LispError("string-ref: expected a string")
        return s[want_int(i, "string-ref")]

    @put("substring")
    def _substring(args):
        arity("substring", args, 2, 3)
        s = args[0]
        if not isinstance(s, str):
            raise LispError("substring: expected a string")
        start = want_int(args[1], "substring")
        end = want_int(args[2], "substring") if len(args) == 3 else len(s)
        return s[start:end]

    @put("string->list")
    def _string_to_list(args):
        arity("string->list", args, 1)
        if not isinstance(args[0], str):
            raise LispError("string->list: expected a string")
        return list(args[0])

    @put("list->string")
    def _list_to_string(args):
        arity("list->string", args, 1)
        if not isinstance(args[0], list) or not all(isinstance(c, str) for c in args[0]):
            raise LispError("list->string: expected a list of characters")
        return "".join(args[0])

    @put("string->symbol")
    def _string_to_symbol(args):
        arity("string->symbol", args, 1)
        if not isinstance(args[0], str):
            raise LispError("string->symbol: expected a string")
        return sym(args[0])

    @put("symbol->string")
    def _symbol_to_string(args):
        arity("symbol->string", args, 1)
        if not isinstance(args[0], Symbol):
            raise LispError("symbol->string: expected a symbol")
        return args[0].name

    @put("string->number")
    def _string_to_number(args):
        arity("string->number", args, 1)
        if not isinstance(args[0], str):
            raise LispError("string->number: expected a string")
        try:
            parsed = parse_atom(args[0])
        except Exception:
            return False
        if isinstance(parsed, (int, float)) and not isinstance(parsed, bool):
            return parsed
        return False

    @put("number->string")
    def _number_to_string(args):
        arity("number->string", args, 1)
        return write_str(want_number(args[0], "number->string"))

    @put("string-upcase")
    def _string_upcase(args):
        arity("string-upcase", args, 1)
        return args[0].upper()

    @put("string-downcase")
    def _string_downcase(args):
        arity("string-downcase", args, 1)
        return args[0].lower()

    @put("string-split")
    def _string_split(args):
        arity("string-split", args, 2)
        s, sep = args
        if not isinstance(s, str) or not isinstance(sep, str):
            raise LispError("string-split: expected two strings")
        if sep == "":
            raise LispError("string-split: empty separator")
        return s.split(sep)

    @put("string-join")
    def _string_join(args):
        arity("string-join", args, 1, 2)
        lst = args[0]
        if not isinstance(lst, list):
            raise LispError("string-join: expected a list of strings")
        sep = args[1] if len(args) == 2 else " "
        return sep.join(lst)

    @put("string=?")
    def _string_eq(args):
        arity("string=?", args, 2, None)
        if not all(isinstance(a, str) for a in args):
            raise LispError("string=?: all arguments must be strings")
        return all(a == b for a, b in zip(args, args[1:]))

    @put("string<?")
    def _string_lt(args):
        arity("string<?", args, 2, None)
        if not all(isinstance(a, str) for a in args):
            raise LispError("string<?: all arguments must be strings")
        return all(a < b for a, b in zip(args, args[1:]))

    @put("char->integer")
    def _char_to_integer(args):
        arity("char->integer", args, 1)
        return ord(args[0])

    @put("integer->char")
    def _integer_to_char(args):
        arity("integer->char", args, 1)
        return chr(want_int(args[0], "integer->char"))

    # -- output and control ------------------------------------------------

    @put("display")
    def _display(args):
        arity("display", args, 1)
        interp.out(display_str(args[0]))
        return VOID

    @put("write")
    def _write(args):
        arity("write", args, 1)
        interp.out(write_str(args[0]))
        return VOID

    @put("newline")
    def _newline(args):
        arity("newline", args, 0, 1)
        interp.out("\n")
        return VOID

    @put("error")
    def _error(args):
        arity("error", args, 1, None)
        message = " ".join(display_str(a) for a in args)
        raise LispError(message)

    @put("void")
    def _void(args):
        arity("void", args, 0)
        return VOID

    @put("exit")
    def _exit(args):
        arity("exit", args, 0, 1)
        raise SystemExit(args[0] if args else 0)

    @put("help")
    def _help(args):
        """List builtins, or those matching a substring."""
        arity("help", args, 0, 1)
        names = sorted(
            name
            for name, value in interp.global_env.vars.items()
            if isinstance(value, (Builtin, Macro))
        )
        if args:
            needle = display_str(args[0])
            names = [name for name in names if needle in name]
        if not names:
            interp.out("no matching names\n")
        else:
            interp.out(" ".join(names) + "\n")
        return VOID

    @put("gensym")
    def _gensym(args):
        arity("gensym", args, 0, 1)
        interp.gensym_counter += 1
        prefix = args[0].name if args and isinstance(args[0], Symbol) else "g"
        return sym(f"%{prefix}{interp.gensym_counter}")

    @put("eval")
    def _eval(args):
        arity("eval", args, 1)
        return interp.eval(args[0], interp.global_env)

    @put("read")
    def _read(args):
        arity("read", args, 1)
        if not isinstance(args[0], str):
            raise LispError("read: expected a string")
        return read_one(args[0])

    @put("load")
    def _load(args):
        arity("load", args, 1)
        if not isinstance(args[0], str):
            raise LispError("load: expected a file name string")
        return interp.load(args[0])

    @put("call/cc")
    @put("call-with-current-continuation")
    def _call_cc(args):
        arity("call/cc", args, 1)
        tag = object()

        def escape(values):
            arity("continuation", values, 1)
            raise Escape(tag, values[0])

        try:
            return interp.call(args[0], [Builtin("continuation", lambda _i, v: escape(v))])
        except Escape as esc:
            if esc.tag is tag:
                return esc.value
            raise

    @put("catch")
    def _catch(args):
        """(catch thunk handler) -> value, calling (handler message) on LispError."""
        arity("catch", args, 2)
        try:
            return interp.call(args[0], [])
        except LispError as exc:
            return interp.call(args[1], [exc.message])

    @put("raise")
    def _raise(args):
        arity("raise", args, 1)
        raise LispError(display_str(args[0]))

    @put("clock")
    def _clock(args):
        import time

        arity("clock", args, 0)
        return time.perf_counter()


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------


PRELUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prelude.lisp")


def run_source(source, out=None, prelude=True):
    interp = Interp(out=out)
    if prelude and os.path.exists(PRELUDE):
        interp.load(PRELUDE)
    interp.run(source)
    return interp


def main(argv):
    args = argv[1:]
    interp = Interp()
    if os.path.exists(PRELUDE):
        interp.load(PRELUDE)

    if args:
        for path in args:
            interp.load(path)
        return 0

    banner = "tiny scheme -- (exit) to leave, (help) for a list of builtins"
    print(banner)
    buffer: list[str] = []
    while True:
        prompt = "> " if not buffer else ".. "
        try:
            line = input(prompt)
        except EOFError:
            print()
            return 0
        buffer.append(line)
        source = "\n".join(buffer)
        try:
            forms = read(source)
        except LispError as exc:
            if "unexpected end" in exc.message or "missing closing" in exc.message:
                continue
            print("reader error:", exc.message)
            buffer.clear()
            continue
        buffer.clear()
        for form in forms:
            try:
                value = interp.eval(form)
                if value is not VOID:
                    print(write_str(value))
            except LispError as exc:
                print("error:", exc)
            except RecursionError:
                print("error: recursion too deep (use tail calls or raise the limit)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
