"""A small HScript / Haxe-subset interpreter, so mod .hxc scripts can run inside the Python engine.

Supported: classes (extends a host base), var/final/function, params with defaults, type
annotations (skipped), if/else, for (a in x), for (a...b), for (k => v in map), while, do/while,
switch/case/default, try/catch/throw, return/break/continue, lambdas (function(...) / (a) -> e),
arrays, maps [k => v], anonymous objects, string interpolation ('${x}' and '$x'), ternary, ??,
?., ++/--, compound assignment, `new`, `cast`, #if/#else/#end (the #if branch is used).

Anything the engine has no equivalent for (FlxTween, shaders, sound...) resolves to GHOST, a
null-like object that swallows reads, calls and writes, so scripts keep running.
"""
from __future__ import annotations

import math
import random
import re

MAX_STEPS = 400_000


class HScriptError(Exception):
    pass


# ---------------------------------------------------------------------------------------------
# GHOST: stands in for every API we do not implement
# ---------------------------------------------------------------------------------------------
class _Ghost:
    __slots__ = ()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return GHOST

    def __setattr__(self, name, value):
        pass

    def __call__(self, *a, **k):
        return GHOST

    def __bool__(self):
        return False

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0

    def __getitem__(self, k):
        return GHOST

    def __setitem__(self, k, v):
        pass

    def __repr__(self):
        return "null"

    def __int__(self):
        return 0

    def __float__(self):
        return 0.0

    def _op(self, *a):
        return GHOST

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _op
    __truediv__ = __rtruediv__ = __mod__ = __rmod__ = __neg__ = _op

    def __eq__(self, o):
        return o is self or o is None

    def __hash__(self):
        return 0

    def __lt__(self, o):
        return False

    __le__ = __gt__ = __ge__ = __lt__


GHOST = _Ghost()
_MISSING = object()


class HxMap(dict):
    """Haxe Map."""


class HxObj(dict):
    """Anonymous object {a: 1}."""


def hx_str(v) -> str:
    if v is None or v is GHOST:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, list):
        return "[" + ",".join(hx_str(x) for x in v) + "]"
    return str(v)


# ---------------------------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------------------------
_TOKEN = re.compile(
    r"""
    (?P<ws>\s+|//[^\n]*|/\*.*?\*/)
  | (?P<num>0[xX][0-9a-fA-F]+|\d+\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+|\d+\.(?![.\w])|\d+|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<id>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<str>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
  | (?P<op>\.\.\.|\?\?=|<<=|>>=|=>|->|\?\?|\?\.|\+\+|--|<<|>>|==|!=|<=|>=|&&|\|\||\+=|-=|\*=|/=|%=|&=|\|=|\^=|[-+*/%=<>!&|^~?:;,.(){}\[\]@])
    """,
    re.X | re.S,
)
_ESC = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"', "$": "$", "0": "\0"}


def _preprocess(src: str) -> str:
    """#if/#elseif/#else/#end: keep the first (#if) branch, drop the rest."""
    out, stack = [], []  # stack of 'keep' booleans
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("#if"):
            stack.append(True)
            out.append("")
        elif s.startswith("#elseif") or s.startswith("#else"):
            if stack:
                stack[-1] = False
            out.append("")
        elif s.startswith("#end"):
            if stack:
                stack.pop()
            out.append("")
        else:
            out.append(line if all(stack) else "")
    return "\n".join(out)


def _split_interp(body: str):
    parts, buf, i = [], [], 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            buf.append(_ESC.get(body[i + 1], body[i + 1]))
            i += 2
        elif c == "$" and i + 1 < len(body) and body[i + 1] == "$":
            buf.append("$")
            i += 2
        elif c == "$" and i + 1 < len(body) and body[i + 1] == "{":
            depth, j = 1, i + 2
            while j < len(body) and depth:
                depth += (body[j] == "{") - (body[j] == "}")
                j += 1
            if buf:
                parts.append(("lit", "".join(buf)))
                buf = []
            parts.append(("src", body[i + 2:j - 1]))
            i = j
        elif c == "$" and i + 1 < len(body) and (body[i + 1].isalpha() or body[i + 1] == "_"):
            m = re.match(r"[A-Za-z_]\w*", body[i + 1:])
            if buf:
                parts.append(("lit", "".join(buf)))
                buf = []
            parts.append(("src", m.group(0)))
            i += 1 + len(m.group(0))
        else:
            buf.append(c)
            i += 1
    if buf:
        parts.append(("lit", "".join(buf)))
    return parts


def tokenize(src: str):
    src = _preprocess(src)
    toks, pos, line = [], 0, 1
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m:
            raise HScriptError(f"line {line}: unexpected character {src[pos]!r}")
        kind, text = m.lastgroup, m.group(0)
        if kind == "num":
            toks.append(("num", int(text, 16) if text[:2].lower() == "0x"
                         else float(text) if re.search(r"[.eE]", text) else int(text), line))
        elif kind == "id":
            toks.append(("id", text, line))
        elif kind == "str":
            body = text[1:-1]
            if text[0] == "'" and "$" in body:
                toks.append(("istr", _split_interp(body), line))
            else:
                toks.append(("str", re.sub(r"\\(.)", lambda mm: _ESC.get(mm.group(1), mm.group(1)), body), line))
        elif kind == "op":
            toks.append(("op", text, line))
        line += text.count("\n")
        pos = m.end()
    toks.append(("eof", None, line))
    return toks


# ---------------------------------------------------------------------------------------------
# Parser -> tuple AST
# ---------------------------------------------------------------------------------------------
_BIN = {"...": 1, "??": 2, "||": 3, "&&": 4, "==": 5, "!=": 5, "<": 5, ">": 5, "<=": 5, ">=": 5,
        "|": 6, "^": 7, "&": 8, "<<": 9, ">>": 9, "+": 10, "-": 10, "*": 11, "/": 11, "%": 11}
_ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", "??="}
_MODS = {"public", "private", "static", "override", "inline", "final", "extern", "dynamic", "macro"}


class Parser:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    # -- helpers
    def peek(self, o=0):
        return self.t[min(self.i + o, len(self.t) - 1)]

    def is_(self, val, o=0):
        t = self.peek(o)
        return t[0] in ("op", "id") and t[1] == val

    def accept(self, val):
        if self.is_(val):
            self.i += 1
            return True
        return False

    def eat(self, val):
        if not self.accept(val):
            t = self.peek()
            raise HScriptError(f"line {t[2]}: expected {val!r}, found {t[1]!r}")

    def ident(self):
        t = self.peek()
        if t[0] != "id":
            raise HScriptError(f"line {t[2]}: expected a name, found {t[1]!r}")
        self.i += 1
        return t[1]

    def skip_meta(self):
        while self.is_("@"):
            self.i += 1
            self.accept(":")
            self.ident()
            if self.is_("("):
                self.skip_balanced("(", ")")

    def skip_balanced(self, open_, close):
        depth = 0
        while True:
            t = self.peek()
            if t[0] == "eof":
                return
            if t[0] == "op" and t[1] == open_:
                depth += 1
            elif t[0] == "op" and t[1] == close:
                depth -= 1
                if depth == 0:
                    self.i += 1
                    return
            self.i += 1

    def skip_generics(self):
        depth = 0
        while True:
            t = self.peek()
            if t[0] == "eof":
                return
            if t[0] == "op":
                depth += (t[1] == "<") - (t[1] == ">") - 2 * (t[1] == ">>")
            self.i += 1
            if depth <= 0:
                return

    def skip_type(self):
        self.accept("?")
        if self.is_("("):
            self.skip_balanced("(", ")")
        elif self.is_("{"):
            self.skip_balanced("{", "}")
        else:
            self.ident()
            while self.accept("."):
                self.ident()
            if self.is_("<"):
                self.skip_generics()
        if self.accept("->"):
            self.skip_type()

    # -- program
    def program(self):
        classes, top = [], []
        while self.peek()[0] != "eof":
            self.skip_meta()
            if self.is_("import") or self.is_("using") or self.is_("package"):
                while not self.accept(";"):
                    self.i += 1
            elif self._class_ahead():
                classes.append(self.class_decl())
            else:
                top.append(self.stmt())
        return classes, top

    def _class_ahead(self):
        j = 0
        while self.peek(j)[0] == "id" and self.peek(j)[1] in _MODS:
            j += 1
        return self.is_("class", j)

    def class_decl(self):
        while self.peek()[1] in _MODS:
            self.i += 1
        self.eat("class")
        name = self.ident()
        if self.is_("<"):
            self.skip_generics()
        base = None
        while self.is_("extends") or self.is_("implements"):
            kw = self.ident()
            parts = [self.ident()]
            while self.accept("."):
                parts.append(self.ident())
            if self.is_("<"):
                self.skip_generics()
            if kw == "extends":
                base = parts[-1]
        self.eat("{")
        members = []
        while not self.accept("}"):
            self.skip_meta()
            while self.peek()[0] == "id" and self.peek()[1] in _MODS:
                self.i += 1
            if self.is_("var") or self.is_("final"):
                self.i += 1
                fname = self.ident()
                if self.is_("("):
                    self.skip_balanced("(", ")")
                if self.accept(":"):
                    self.skip_type()
                init = self.expr() if self.accept("=") else None
                self.accept(";")
                members.append(("field", fname, init))
            elif self.is_("function"):
                self.i += 1
                members.append(("method",) + self.func_rest())
            else:
                t = self.peek()
                raise HScriptError(f"line {t[2]}: unexpected {t[1]!r} in class body")
        return ("class", name, base, members)

    def params(self):
        self.eat("(")
        out = []
        while not self.accept(")"):
            self.accept("?")
            self.accept("...")
            name = self.ident()
            if self.accept(":"):
                self.skip_type()
            default = self.expr() if self.accept("=") else None
            out.append((name, default))
            self.accept(",")
        return out

    def func_rest(self):
        """After `function`: [name] [<T>] (params) [:Ret] body  ->  (name, params, body)."""
        name = self.ident() if self.peek()[0] == "id" and not self.is_("(") else None
        if self.is_("<"):
            self.skip_generics()
        params = self.params()
        if self.accept(":"):
            self.skip_type()
        body = self.stmt() if self.is_("{") else self.expr_stmt_body()
        return name, params, body

    def expr_stmt_body(self):
        e = self.stmt()
        return e

    # -- statements
    def block(self):
        self.eat("{")
        out = []
        while not self.accept("}"):
            if self.peek()[0] == "eof":
                raise HScriptError("unterminated block")
            out.append(self.stmt())
        return ("block", out)

    def stmt(self):
        t = self.peek()
        if t[0] == "op" and t[1] == "{":
            return self.block()
        if t[0] == "op" and t[1] == ";":
            self.i += 1
            return ("block", [])
        if t[0] == "op" and t[1] == "@":
            self.skip_meta()
            return self.stmt()
        if t[0] == "id":
            k = t[1]
            if k in ("var", "final"):
                self.i += 1
                decls = []
                while True:
                    name = self.ident()
                    if self.accept(":"):
                        self.skip_type()
                    decls.append((name, self.expr() if self.accept("=") else None))
                    if not self.accept(","):
                        break
                self.accept(";")
                return ("var", decls)
            if k == "if":
                self.i += 1
                self.eat("(")
                c = self.expr()
                self.eat(")")
                a = self.stmt()
                b = self.stmt() if self.accept("else") else None
                return ("if", c, a, b)
            if k == "for":
                self.i += 1
                self.eat("(")
                v = self.ident()
                v2 = self.ident() if self.accept("=>") else None
                self.eat("in")
                it = self.expr()
                self.eat(")")
                return ("for", v, v2, it, self.stmt())
            if k == "while":
                self.i += 1
                self.eat("(")
                c = self.expr()
                self.eat(")")
                return ("while", c, self.stmt())
            if k == "do":
                self.i += 1
                body = self.stmt()
                self.eat("while")
                self.eat("(")
                c = self.expr()
                self.eat(")")
                self.accept(";")
                return ("dowhile", body, c)
            if k == "switch":
                return self.switch()
            if k == "return":
                self.i += 1
                if self.is_(";") or self.is_("}"):
                    self.accept(";")
                    return ("ret", None)
                e = self.expr()
                self.accept(";")
                return ("ret", e)
            if k in ("break", "continue"):
                self.i += 1
                self.accept(";")
                return (k,)
            if k == "throw":
                self.i += 1
                e = self.expr()
                self.accept(";")
                return ("throw", e)
            if k == "try":
                self.i += 1
                body = self.stmt()
                var, handler = None, None
                if self.accept("catch"):
                    self.eat("(")
                    var = self.ident()
                    if self.accept(":"):
                        self.skip_type()
                    self.eat(")")
                    handler = self.stmt()
                return ("try", body, var, handler)
            if k == "function" and self.peek(1)[0] == "id":
                self.i += 1
                name, params, body = self.func_rest()
                return ("var", [(name, ("lambda", params, body))])
        e = self.expr()
        self.accept(";")
        return ("expr", e)

    def switch(self):
        self.i += 1
        self.eat("(")
        subject = self.expr()
        self.eat(")")
        self.eat("{")
        cases, default = [], None
        while not self.accept("}"):
            if self.accept("default"):
                self.eat(":")
                default = self._case_body()
            else:
                self.eat("case")
                pats = [self.binary(7)]
                while self.accept(",") or self.accept("|"):
                    pats.append(self.binary(7))
                self.eat(":")
                cases.append((pats, self._case_body()))
        return ("switch", subject, cases, default)

    def _case_body(self):
        out = []
        while not (self.is_("case") or self.is_("default") or self.is_("}")):
            out.append(self.stmt())
        return ("block", out)

    # -- expressions
    def expr(self):
        left = self.ternary()
        t = self.peek()
        if t[0] == "op" and t[1] in _ASSIGN:
            self.i += 1
            return ("assign", t[1], left, self.expr())
        return left

    def ternary(self):
        c = self.binary(0)
        if self.accept("?"):
            a = self.expr()
            self.eat(":")
            return ("tern", c, a, self.expr())
        return c

    def binary(self, min_prec):
        left = self.unary()
        while True:
            t = self.peek()
            prec = _BIN.get(t[1]) if t[0] == "op" else None
            if prec is None or prec < min_prec:
                return left
            self.i += 1
            right = self.binary(prec + 1)
            left = ("range", left, right) if t[1] == "..." else ("bin", t[1], left, right)

    def unary(self):
        t = self.peek()
        if t[0] == "op" and t[1] in ("-", "!", "~", "+"):
            self.i += 1
            return ("un", t[1], self.unary())
        if t[0] == "op" and t[1] in ("++", "--"):
            self.i += 1
            return ("pre", t[1], self.unary())
        if t[0] == "id" and t[1] == "new":
            self.i += 1
            parts = [self.ident()]
            while self.accept("."):
                parts.append(self.ident())
            if self.is_("<"):
                self.skip_generics()
            args = self.call_args() if self.is_("(") else []
            return self.postfix(("new", parts[-1], args))
        if t[0] == "id" and t[1] == "cast":
            self.i += 1
            self.eat("(")
            e = self.expr()
            if self.accept(","):
                self.skip_type()
            self.eat(")")
            return self.postfix(e)
        if t[0] == "id" and t[1] == "untyped":
            self.i += 1
            return self.unary()
        return self.postfix(self.primary())

    def call_args(self):
        self.eat("(")
        args = []
        while not self.accept(")"):
            args.append(self.expr())
            self.accept(",")
        return args

    def postfix(self, e):
        while True:
            t = self.peek()
            if t[0] != "op":
                return e
            if t[1] in (".", "?."):
                self.i += 1
                e = ("field", e, self.ident(), t[1] == "?.")
            elif t[1] == "(":
                e = ("call", e, self.call_args())
            elif t[1] == "[":
                self.i += 1
                idx = self.expr()
                self.eat("]")
                e = ("index", e, idx)
            elif t[1] in ("++", "--"):
                self.i += 1
                e = ("post", t[1], e)
            else:
                return e

    def _lambda_ahead(self):
        depth, j = 0, 0
        while True:
            t = self.peek(j)
            if t[0] == "eof":
                return False
            if t[0] == "op" and t[1] == "(":
                depth += 1
            elif t[0] == "op" and t[1] == ")":
                depth -= 1
                if depth == 0:
                    return self.is_("->", j + 1)
            j += 1

    def primary(self):
        t = self.peek()
        k, v = t[0], t[1]
        if k == "num":
            self.i += 1
            return ("num", v)
        if k == "str":
            self.i += 1
            return ("str", v)
        if k == "istr":
            self.i += 1
            parts = []
            for kind, text in v:
                parts.append(text if kind == "lit" else Parser(tokenize(text)).expr())
            return ("interp", parts)
        if k == "id":
            if v in ("true", "false", "null"):
                self.i += 1
                return ("lit", {"true": True, "false": False, "null": None}[v])
            if v == "function":
                self.i += 1
                _, params, body = self.func_rest()
                return ("lambda", params, body)
            if self.is_("->", 1):
                self.i += 2
                return ("lambda", [(v, None)], self.lambda_body())
            self.i += 1
            return ("id", v)
        if k == "op":
            if v == "(":
                if self._lambda_ahead():
                    params = self.params()
                    self.eat("->")
                    return ("lambda", params, self.lambda_body())
                self.i += 1
                e = self.expr()
                if self.accept(":"):
                    self.skip_type()
                self.eat(")")
                return e
            if v == "[":
                self.i += 1
                if self.is_("for"):
                    self.i += 1
                    self.eat("(")
                    var = self.ident()
                    self.eat("in")
                    it = self.expr()
                    self.eat(")")
                    body = self.expr()
                    self.eat("]")
                    return ("comp", var, it, body)
                items, pairs = [], []
                while not self.accept("]"):
                    a = self.expr()
                    if self.accept("=>"):
                        pairs.append((a, self.expr()))
                    else:
                        items.append(a)
                    self.accept(",")
                return ("map", pairs) if pairs else ("arr", items)
            if v == "{":
                self.i += 1
                pairs = []
                while not self.accept("}"):
                    kt = self.peek()
                    self.i += 1
                    self.eat(":")
                    pairs.append((str(kt[1]), self.expr()))
                    self.accept(",")
                return ("obj", pairs)
        raise HScriptError(f"line {t[2]}: unexpected {v!r}")

    def lambda_body(self):
        return self.stmt() if self.is_("{") else ("ret", self.expr())


# ---------------------------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------------------------
class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Thrown(Exception):
    def __init__(self, value):
        self.value = value


class Env:
    __slots__ = ("vars", "parent")

    def __init__(self, parent=None):
        self.vars, self.parent = {}, parent

    def find(self, name):
        e = self
        while e is not None:
            if name in e.vars:
                return e
            e = e.parent
        return None


class _MathLib:
    PI = math.pi
    POSITIVE_INFINITY = float("inf")
    NEGATIVE_INFINITY = float("-inf")
    NaN = float("nan")
    floor = staticmethod(lambda x: int(math.floor(x)))
    ceil = staticmethod(lambda x: int(math.ceil(x)))
    round = staticmethod(lambda x: int(math.floor(x + 0.5)))
    abs = staticmethod(abs)
    min = staticmethod(min)
    max = staticmethod(max)
    sin = staticmethod(math.sin)
    cos = staticmethod(math.cos)
    tan = staticmethod(math.tan)
    atan = staticmethod(math.atan)
    atan2 = staticmethod(math.atan2)
    sqrt = staticmethod(math.sqrt)
    pow = staticmethod(math.pow)
    exp = staticmethod(math.exp)
    log = staticmethod(math.log)
    random = staticmethod(random.random)
    isNaN = staticmethod(lambda x: isinstance(x, float) and math.isnan(x))


class _StdLib:
    @staticmethod
    def int(x):
        try:
            return int(x)
        except (TypeError, ValueError, OverflowError):
            return 0

    @staticmethod
    def parseInt(s):
        m = re.match(r"\s*[-+]?\d+", str(s))
        return int(m.group(0)) if m else None

    @staticmethod
    def parseFloat(s):
        m = re.match(r"\s*[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(s))
        return float(m.group(0)) if m else float("nan")

    string = staticmethod(hx_str)
    random = staticmethod(lambda n: random.randrange(int(n)) if n and n > 0 else 0)
    isOfType = staticmethod(lambda v, t: False)


class Func:
    def __init__(self, interp, params, body, env):
        self.interp, self.params, self.body, self.env = interp, params, body, env

    def __call__(self, *args):
        env = Env(self.env)
        for i, (name, default) in enumerate(self.params):
            env.vars[name] = (args[i] if i < len(args)
                              else self.interp.ev(default, self.env) if default is not None else None)
        try:
            self.interp.ev(self.body, env)
        except _Return as r:
            return r.value
        return None


def real_attr(base, name):
    return name in getattr(base, "__dict__", {}) or hasattr(type(base), name)


class ScriptObject:
    """Instance of a script class; `base` is the host object it 'extends' (e.g. the stage)."""

    def __init__(self, cls_name, base):
        self.cls_name, self.base = cls_name, base
        self.fields, self.methods = {}, {}

    def lookup(self, name):
        if name in self.fields:
            return self.fields[name]
        if name in self.methods:
            return self.methods[name]
        if self.base is not None and real_attr(self.base, name):
            return getattr(self.base, name)
        return _MISSING

    def get(self, name):
        v = self.lookup(name)
        if v is not _MISSING:
            return v
        return getattr(self.base, name, GHOST) if self.base is not None else GHOST

    def set(self, name, value):
        if name not in self.fields and self.base is not None and real_attr(self.base, name):
            try:
                setattr(self.base, name, value)
                return
            except AttributeError:
                pass
        self.fields[name] = value

    def has(self, name):
        return name in self.methods

    def call(self, name, *args):
        fn = self.methods.get(name)
        return fn(*args) if fn else None


class Program:
    def __init__(self, classes, top, interp):
        self.classes, self.top, self.interp = classes, top, interp

    def class_names(self):
        return [c[1] for c in self.classes]

    def instantiate(self, base=None, class_name=None):
        """Build the (first, or named) script class around `base` and run its constructor."""
        cls = next((c for c in self.classes if class_name in (None, c[1])), None)
        if cls is None:
            raise HScriptError("no class found in script")
        interp = self.interp
        obj = ScriptObject(cls[1], base)
        env = Env(interp.globals_env)
        env.vars["this"] = obj
        for m in cls[3]:
            if m[0] == "method":
                obj.methods[m[1]] = Func(interp, m[2], m[3], env)
        for m in cls[3]:
            if m[0] == "field":
                obj.fields[m[1]] = interp.ev(m[2], env) if m[2] is not None else None
        interp.current = obj
        if "new" in obj.methods:
            obj.methods["new"]()
        return obj


class HScript:
    def __init__(self, extra_globals: dict | None = None):
        self.globals_env = Env()
        g = self.globals_env.vars
        g.update({"Math": _MathLib, "Std": _StdLib, "trace": lambda *a: None, "null": None})
        g.update(extra_globals or {})
        self.steps = 0
        self.current = None
        self._dispatch = {name[4:]: getattr(self, name) for name in dir(self) if name.startswith("_ev_")}

    def compile(self, src: str) -> Program:
        classes, top = Parser(tokenize(src)).program()
        return Program(classes, top, self)

    # -- evaluation core
    def ev(self, node, env):
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise HScriptError("script ran too long (infinite loop?)")
        return self._dispatch[node[0]](node, env)

    def _ev_num(self, n, env): return n[1]
    def _ev_str(self, n, env): return n[1]
    def _ev_lit(self, n, env): return n[1]

    def _ev_interp(self, n, env):
        return "".join(p if isinstance(p, str) else hx_str(self.ev(p, env)) for p in n[1])

    def _ev_id(self, n, env):
        name = n[1]
        e = env.find(name)
        if e is not None:
            return e.vars[name]
        this = env.find("this")
        if this is not None:
            v = this.vars["this"].lookup(name)
            if v is not _MISSING:
                return v
        if name in self.globals_env.vars:
            return self.globals_env.vars[name]
        return GHOST

    def _ev_arr(self, n, env): return [self.ev(x, env) for x in n[1]]
    def _ev_map(self, n, env): return HxMap((self.ev(k, env), self.ev(v, env)) for k, v in n[1])
    def _ev_obj(self, n, env): return HxObj((k, self.ev(v, env)) for k, v in n[1])

    def _ev_comp(self, n, env):
        out = []
        for item in self._iter(self.ev(n[2], env)):
            e = Env(env)
            e.vars[n[1]] = item
            out.append(self.ev(n[3], e))
        return out

    def _ev_lambda(self, n, env): return Func(self, n[1], n[2], env)

    def _ev_range(self, n, env):
        a, b = self.ev(n[1], env), self.ev(n[2], env)
        try:
            return range(int(a), int(b))
        except (TypeError, ValueError):
            return range(0)

    def _ev_tern(self, n, env): return self.ev(n[2], env) if self.ev(n[1], env) else self.ev(n[3], env)

    def _ev_new(self, n, env):
        ctor = self._ev_id(("id", n[1]), env)
        args = [self.ev(a, env) for a in n[2]]
        if n[1] == "Array":
            return []
        if n[1] in ("Map", "StringMap", "IntMap"):
            return HxMap()
        return ctor(*args) if callable(ctor) else GHOST

    def _ev_un(self, n, env):
        v = self.ev(n[2], env)
        op = n[1]
        try:
            return -v if op == "-" else (not v) if op == "!" else ~int(v) if op == "~" else +v
        except TypeError:
            return GHOST

    def _ev_bin(self, n, env):
        op = n[1]
        if op == "&&":
            return bool(self.ev(n[2], env)) and bool(self.ev(n[3], env))
        if op == "||":
            return bool(self.ev(n[2], env)) or bool(self.ev(n[3], env))
        if op == "??":
            a = self.ev(n[2], env)
            return a if a is not None and a is not GHOST else self.ev(n[3], env)
        return self.binop(op, self.ev(n[2], env), self.ev(n[3], env))

    def binop(self, op, a, b):
        try:
            if op == "+":
                if isinstance(a, str) or isinstance(b, str):
                    return hx_str(a) + hx_str(b)
                return a + b
            if op == "-": return a - b
            if op == "*": return a * b
            if op == "/":
                try:
                    return a / b
                except ZeroDivisionError:
                    return float("inf")
            if op == "%":
                if isinstance(a, int) and isinstance(b, int) and b:
                    return int(math.fmod(a, b))
                return math.fmod(a, b) if b else float("nan")
            if op == "==": return a == b
            if op == "!=": return a != b
            if op == "<": return a < b
            if op == ">": return a > b
            if op == "<=": return a <= b
            if op == ">=": return a >= b
            if op == "&": return int(a) & int(b)
            if op == "|": return int(a) | int(b)
            if op == "^": return int(a) ^ int(b)
            if op == "<<": return int(a) << int(b)
            if op == ">>": return int(a) >> int(b)
        except TypeError:
            return GHOST if op in "+-*/%" else False
        raise HScriptError(f"unknown operator {op}")

    # -- member access
    def get_member(self, obj, name):
        if obj is None or obj is GHOST:
            return GHOST
        if isinstance(obj, ScriptObject):
            return obj.get(name)
        if isinstance(obj, str):
            return self._str_member(obj, name)
        if isinstance(obj, (list, range)):
            return self._list_member(obj, name)
        if isinstance(obj, HxMap):
            return self._map_member(obj, name)
        if isinstance(obj, dict):
            return obj.get(name, GHOST)
        return getattr(obj, name, GHOST)

    def set_member(self, obj, name, value):
        if obj is None or obj is GHOST:
            return
        if isinstance(obj, ScriptObject):
            obj.set(name, value)
        elif isinstance(obj, dict):
            obj[name] = value
        else:
            try:
                setattr(obj, name, value)
            except (AttributeError, TypeError):
                pass

    @staticmethod
    def _str_member(s, name):
        if name == "length": return len(s)
        table = {
            "toUpperCase": lambda: s.upper(), "toLowerCase": lambda: s.lower(),
            "charAt": lambda i: s[i] if 0 <= i < len(s) else "",
            "charCodeAt": lambda i: ord(s[i]) if 0 <= i < len(s) else None,
            "indexOf": lambda t, start=0: s.find(t, start), "lastIndexOf": lambda t: s.rfind(t),
            "substr": lambda p, n=None: s[p:] if n is None else s[p:p + n],
            "substring": lambda a, b=None: s[a:] if b is None else s[min(a, b):max(a, b)],
            "split": lambda d: s.split(d) if d else list(s), "toString": lambda: s,
        }
        return table.get(name, GHOST)

    @staticmethod
    def _list_member(lst, name):
        if name == "length": return len(lst)
        if isinstance(lst, range): lst = list(lst)

        def push(x): lst.append(x); return len(lst)
        def insert(i, x): lst.insert(i, x)
        def remove(x):
            if x in lst: lst.remove(x); return True
            return False
        def sort(f): lst.sort(key=__import__("functools").cmp_to_key(lambda a, b: f(a, b)))
        def splice(p, n): out = lst[p:p + n]; del lst[p:p + n]; return out
        table = {
            "push": push, "pop": lambda: lst.pop() if lst else None,
            "shift": lambda: lst.pop(0) if lst else None, "unshift": lambda x: lst.insert(0, x),
            "insert": insert, "remove": remove, "indexOf": lambda x: lst.index(x) if x in lst else -1,
            "contains": lambda x: x in lst, "join": lambda sep="": sep.join(hx_str(x) for x in lst),
            "concat": lambda o: lst + list(o), "slice": lambda a, b=None: lst[a:b],
            "splice": splice, "reverse": lambda: lst.reverse(), "sort": sort, "copy": lambda: list(lst),
            "map": lambda f: [f(x) for x in lst], "filter": lambda f: [x for x in lst if f(x)],
            "iterator": lambda: list(lst),
        }
        return table.get(name, GHOST)

    @staticmethod
    def _map_member(m, name):
        table = {
            "exists": lambda k: k in m, "get": lambda k: m.get(k), "set": lambda k, v: m.__setitem__(k, v),
            "remove": lambda k: m.pop(k, None) is not None, "keys": lambda: list(m.keys()),
            "iterator": lambda: list(m.values()), "clear": lambda: m.clear(),
        }
        return table.get(name, GHOST)

    def _ev_field(self, n, env):
        if n[1] == ("id", "super"):
            this = env.find("this")
            base = this.vars["this"].base if this else None
            return getattr(base, n[2], None) or (lambda *a: None)
        obj = self.ev(n[1], env)
        if n[3] and (obj is None or obj is GHOST):
            return None
        return self.get_member(obj, n[2])

    def _ev_index(self, n, env):
        obj, idx = self.ev(n[1], env), self.ev(n[2], env)
        try:
            if isinstance(obj, (list, str, range)):
                return obj[int(idx)]
            if isinstance(obj, dict):
                return obj.get(idx)
            return obj[idx]
        except (IndexError, KeyError, TypeError, ValueError):
            return None

    def _ev_call(self, n, env):
        fn_node, args = n[1], [self.ev(a, env) for a in n[2]]
        if fn_node == ("id", "super"):  # super('stageId') in the constructor
            this = env.find("this")
            if this:
                obj = this.vars["this"]
                ctor = getattr(obj.base, "on_super", None) if obj.base is not None else None
                if ctor:
                    ctor(*args)
            return None
        fn = self.ev(fn_node, env)
        if fn is None or fn is GHOST:
            return GHOST
        if not callable(fn):
            raise HScriptError(f"tried to call a non-function ({hx_str(fn)})")
        try:
            return fn(*args)
        except (_Return, _Break, _Continue, _Thrown, HScriptError):
            raise
        except TypeError:
            return GHOST  # wrong argument count on a host API: ignore like an unsupported call

    # -- assignment
    def assign_to(self, target, value, env):
        k = target[0]
        if k == "id":
            name = target[1]
            e = env.find(name)
            if e is not None:
                e.vars[name] = value
                return
            this = env.find("this")
            if this is not None:
                obj = this.vars["this"]
                if obj.lookup(name) is not _MISSING or name not in self.globals_env.vars:
                    obj.set(name, value)
                    return
            self.globals_env.vars[name] = value
        elif k == "field":
            self.set_member(self.ev(target[1], env), target[2], value)
        elif k == "index":
            obj, idx = self.ev(target[1], env), self.ev(target[2], env)
            try:
                if isinstance(obj, list):
                    i = int(idx)
                    while len(obj) <= i:
                        obj.append(None)
                    obj[i] = value
                elif isinstance(obj, dict):
                    obj[idx] = value
                else:
                    obj[idx] = value
            except (TypeError, ValueError, IndexError):
                pass
        else:
            raise HScriptError("cannot assign to this expression")

    def _ev_assign(self, n, env):
        op, target = n[1], n[2]
        value = self.ev(n[3], env)
        if op != "=":
            cur = self.ev(target, env)
            if op == "??=":
                if cur is not None and cur is not GHOST:
                    return cur
            else:
                value = self.binop(op[:-1], cur, value)
        self.assign_to(target, value, env)
        return value

    def _ev_pre(self, n, env):
        v = self.binop("+" if n[1] == "++" else "-", self.ev(n[2], env), 1)
        self.assign_to(n[2], v, env)
        return v

    def _ev_post(self, n, env):
        old = self.ev(n[2], env)
        self.assign_to(n[2], self.binop("+" if n[1] == "++" else "-", old, 1), env)
        return old

    # -- statements
    def _ev_block(self, n, env):
        e = Env(env)
        for s in n[1]:
            self.ev(s, e)

    def _ev_expr(self, n, env):
        self.ev(n[1], env)

    def _ev_var(self, n, env):
        for name, init in n[1]:
            env.vars[name] = self.ev(init, env) if init is not None else None

    def _ev_if(self, n, env):
        if self.ev(n[1], env):
            self.ev(n[2], env)
        elif n[3] is not None:
            self.ev(n[3], env)

    @staticmethod
    def _iter(v):
        if isinstance(v, HxMap):
            return list(v.values())
        if isinstance(v, (list, range, tuple)):
            return list(v)
        if isinstance(v, str):
            return list(v)
        try:
            return list(v)
        except TypeError:
            return []

    def _ev_for(self, n, env):
        _, var, var2, it_node, body = n
        coll = self.ev(it_node, env)
        items = list(coll.items()) if var2 and isinstance(coll, dict) else self._iter(coll)
        for item in items:
            e = Env(env)
            if var2 and isinstance(coll, dict):
                e.vars[var], e.vars[var2] = item
            else:
                e.vars[var] = item
            try:
                self.ev(body, e)
            except _Break:
                break
            except _Continue:
                continue

    def _ev_while(self, n, env):
        while self.ev(n[1], env):
            try:
                self.ev(n[2], env)
            except _Break:
                break
            except _Continue:
                continue

    def _ev_dowhile(self, n, env):
        while True:
            try:
                self.ev(n[1], env)
            except _Break:
                break
            except _Continue:
                pass
            if not self.ev(n[2], env):
                break

    def _ev_switch(self, n, env):
        subject = self.ev(n[1], env)
        for pats, body in n[2]:
            for p in pats:
                if p == ("id", "_") or self.ev(p, env) == subject:
                    return self.ev(body, env)
        if n[3] is not None:
            self.ev(n[3], env)

    def _ev_ret(self, n, env): raise _Return(self.ev(n[1], env) if n[1] is not None else None)
    def _ev_break(self, n, env): raise _Break()
    def _ev_continue(self, n, env): raise _Continue()
    def _ev_throw(self, n, env): raise _Thrown(self.ev(n[1], env))

    def _ev_try(self, n, env):
        try:
            self.ev(n[1], env)
        except (_Thrown, HScriptError, ZeroDivisionError) as e:
            if n[3] is not None:
                scope = Env(env)
                if n[2]:
                    scope.vars[n[2]] = e.value if isinstance(e, _Thrown) else str(e)
                self.ev(n[3], scope)
