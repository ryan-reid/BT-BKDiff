"""Evaluator for D2 calc (BBE) expressions, ported from the game's compiler.

This follows D2MOO ``Fog/src/Calc.cpp`` (``DATATBLS_CompileExpression`` and
``DATATBLS_CalcEvaluateExpression``): a shunting-yard compiler with the game's
own operator precedence table and a stack evaluator. Copying the game matters
because the mod's data relies on its quirks:

- ``c ? a : b + n`` is ``(c ? a : b) + n``: a pending ``?`` is resolved as soon
  as a lower operator arrives (Cleave's arc is 360 at level 20, not 240).
- An unclosed ``(`` stays in the compiled formula as a stray node, and the
  evaluator stops at it and returns the top of the stack, so
  ``ln34+(skill('Leap'.blvl)*par8`` is only ``Leap * par8`` (Leap Attack).
- An unclosed function call is never applied: ``min(5,1+x/5`` is ``1+x/5``
  (Fire Ball, Holy Bolt and Glacial Spike counts are not capped at 5).
- A formula that fails to compile (a ``)`` with nothing open, too few values
  for an operator) is 0, and so is a division by zero.

Two deliberate differences: decimal constants (and "[-4]", one negative
constant) are accepted, because the
skill service substitutes computed values (e.g. HitShift-scaled damage) into
the text before evaluating it; and evaluation carries on after a ``? :``.
D2MOO's evaluator returns right after the first ternary, but the D2R tooltip
for Cleave (360) shows the game does not.
"""
from __future__ import annotations

from typing import List, Optional, Tuple, Union

Number = Union[int, float]

# FOGASTType values (Fog/include/Calc.h).
_NONE = 0
_CALLBACK = 1
_PAREN_OPEN = 2
_SEPARATOR = 3
_LT, _GT, _LE, _GE, _EQ, _NE = 10, 11, 12, 13, 14, 15
_ADD, _SUB, _MUL, _DIV, _POW, _NEG = 16, 17, 18, 19, 20, 21
_TERNARY, _TERNARY_COLON = 22, 23

# aASTOperatorPrecedence: a pending operator is emitted when PREC[pending] >= new.
_PREC = {
    _NONE: _TERNARY_COLON, _CALLBACK: _CALLBACK, _PAREN_OPEN: _PAREN_OPEN, _SEPARATOR: _SEPARATOR,
    _LT: _NE, _GT: _NE, _LE: _NE, _GE: _NE, _EQ: _NE, _NE: _NE,
    _ADD: _SUB, _SUB: _SUB, _MUL: _DIV, _DIV: _DIV, _POW: _POW, _NEG: _NEG,
    _TERNARY: _TERNARY, _TERNARY_COLON: _NONE,
}
_BINARY = {_LT, _GT, _LE, _GE, _EQ, _NE, _ADD, _SUB, _MUL, _DIV, _POW}
# Functions left once the skill service has substituted skill()/miss()/stat().
_FUNCTIONS = {"min": 2, "max": 2}
_SIMPLE_TOKENS = {"*": _MUL, "/": _DIV, "+": _ADD, "^": _POW, "?": _TERNARY, ":": _TERNARY_COLON, ",": _SEPARATOR}


class _CompileError(Exception):
    pass


def _param_count(node: int, fn: Optional[str]) -> int:
    if node == _CALLBACK:
        return _FUNCTIONS.get(fn or "", 2)
    if node in _BINARY:
        return 2
    if node == _NEG:
        return 1
    if node == _TERNARY:
        return 3
    return 0


def _tokens(text: str):
    """Yield (kind, value): 'num', 'fn', 'op', '(' or ')'. Raises ValueError on
    anything the game would not parse (unknown names must be substituted first)."""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace() or ch == '"':
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            j = i
            while j < n and text[j].isdigit():
                j += 1
            if j < n and text[j] == "." and j + 1 < n and text[j + 1].isdigit():
                j += 1
                while j < n and text[j].isdigit():
                    j += 1
                yield "num", float(text[i:j])
            else:
                yield "num", int(text[i:j])
            i = j
            continue
        if ch == "[":
            # A substituted value: one constant, even when negative (see skills._atom).
            j = text.index("]", i)
            raw = text[i + 1:j].strip()
            yield "num", float(raw) if "." in raw else int(raw)
            i = j + 1
            continue
        if ch.isalpha():
            j = i
            while j < n and text[j].isalnum():
                j += 1
            name = text[i:j].lower()
            k = j
            while k < n and text[k].isspace():
                k += 1
            if k < n and text[k] == "(" and name in _FUNCTIONS:
                yield "fn", name
                i = k + 1
                continue
            raise ValueError(f"Unresolved identifier in calc: {text[i:j]!r}")
        two = text[i:i + 2]
        if two in ("<=", ">=", "==", "!="):
            yield "op", {"<=": _LE, ">=": _GE, "==": _EQ, "!=": _NE}[two]
            i += 2
            continue
        if ch in "<>":
            yield "op", _LT if ch == "<" else _GT
        elif ch in _SIMPLE_TOKENS:
            yield "op", _SIMPLE_TOKENS[ch]
        elif ch == "-":
            yield "op", "-"
        elif ch in "()":
            yield ch, None
        else:
            raise ValueError(f"Unsupported character in calc: {ch!r}")
        i += 1


def _compile(text: str) -> List[Tuple[int, object]]:
    """DATATBLS_CompileExpression: returns the postfix program, or raises _CompileError."""
    out: List[Tuple[int, object]] = []
    ops: List[Tuple[int, Optional[str]]] = []
    pending = 0  # nPendingParameters: values the emitted program leaves on the stack

    def emit(node: int, fn: Optional[str]) -> None:
        nonlocal pending
        need = _param_count(node, fn)
        if pending < need:
            raise _CompileError
        out.append((node, fn))
        pending += 1 - need

    def handle(new: int) -> None:
        while ops:
            prev, fn = ops[-1]
            if prev == _CALLBACK or new == _CALLBACK or prev >= _TERNARY_COLON or _PREC[prev] < new:
                break
            emit(prev, fn)
            ops.pop()
        if new in (_TERNARY_COLON, _SEPARATOR):
            return
        if new == _NONE:
            if not out:
                raise _CompileError
            out.append((_NONE, None))
            return
        ops.append((new, None))

    has_value = False  # bPendingValue: decides binary minus vs negation
    for kind, value in _tokens(text):
        if kind == "num":
            out.append((-1, value))
            pending += 1
            has_value = True
        elif kind == "fn":
            ops.append((_CALLBACK, value))
            has_value = True
        elif kind == "(":
            ops.append((_PAREN_OPEN, None))
        elif kind == ")":
            if not ops:
                raise _CompileError
            while True:
                prev, fn = ops[-1]
                if prev == _PAREN_OPEN:
                    ops.pop()
                    break
                emit(prev, fn)
                if prev == _CALLBACK:
                    ops.pop()
                    break
                ops.pop()
                if not ops:
                    raise _CompileError
        else:
            if value == "-":
                handle(_SUB if has_value else _NEG)
            else:
                handle(value)
            # The game only clears bPendingValue for arithmetic and comparison operators.
            if value not in (_TERNARY, _TERNARY_COLON, _SEPARATOR):
                has_value = False
    handle(_NONE)
    return out


def _divide(left: Number, right: Number) -> Number:
    if right == 0:
        return 0
    if isinstance(left, int) and isinstance(right, int):
        return int(left / right)  # C integer division truncates toward zero
    return left / right


def _apply(node: int, left: Number, right: Number) -> Number:
    if node == _ADD:
        return left + right
    if node == _SUB:
        return left - right
    if node == _MUL:
        return left * right
    if node == _DIV:
        return _divide(left, right)
    if node == _POW:
        if right <= 0:
            return 1
        result = left
        for _ in range(int(right) - 1):
            result *= left
        return result
    return int({
        _LT: left < right, _GT: left > right, _LE: left <= right,
        _GE: left >= right, _EQ: left == right, _NE: left != right,
    }[node])


def _run(program: List[Tuple[int, object]]) -> Number:
    """DATATBLS_CalcEvaluateExpression."""
    stack: List[Number] = []

    def pop() -> Number:
        return stack.pop() if stack else 0

    for node, value in program:
        if node == -1:
            stack.append(value)  # type: ignore[arg-type]
        elif node in _BINARY:
            right = pop()
            stack.append(_apply(node, pop(), right))
        elif node == _NEG:
            stack.append(-pop())
        elif node == _TERNARY:
            if_false, if_true, cond = pop(), pop(), pop()
            stack.append(if_true if cond else if_false)
        elif node == _CALLBACK:
            count = _FUNCTIONS.get(str(value), 2)
            args = [pop() for _ in range(count)][::-1]
            stack.append(min(args) if value == "min" else max(args))
        else:
            # AST_None ends the program; any other node (a stray "(") also
            # stops evaluation and returns the top of the stack.
            return pop()
    return 0


def const_text(value: object) -> str:
    """Text for a value substituted into a formula before :func:`eval_d2_calc`.

    In the game an identifier is one token, so a negative value is written "[-4]"
    to stay one constant (``max(ln12, 5)`` with ln12 = -4 is 5, not a compile
    error), and floats are written without an exponent but with their decimal point.
    """
    if isinstance(value, float):
        # Keep the decimal point: a float must stay a float (no integer division).
        text = format(value, ".6f").rstrip("0")
        text = text + "0" if text.endswith(".") else text
    else:
        text = str(value).strip()
    if text.startswith("-") and text[1:].replace(".", "", 1).isdigit():
        return f"[{text}]"
    return text


def effective_formula(text: str) -> str:
    """The part of a formula with unclosed brackets that the game evaluates.

    Evaluation stops at the last unclosed bracket and returns the value after it
    (for an unclosed function call, its last argument), so
    ``ln34+(skill('Leap'.blvl)*par8`` is ``skill('Leap'.blvl)*par8`` and
    ``min(5,1+x/5`` is ``1+x/5``. Balanced formulas are returned unchanged.
    """
    expr = str(text or "")
    open_stack: List[Tuple[int, int]] = []  # (index after the bracket, index after its last comma)
    quoted = False
    for i, ch in enumerate(expr):
        if ch == "'":
            quoted = not quoted
        elif quoted:
            continue
        elif ch == "(":
            open_stack.append((i + 1, i + 1))
        elif ch == ")" and open_stack:
            open_stack.pop()
        elif ch == "," and open_stack:
            open_stack[-1] = (open_stack[-1][0], i + 1)
    if not open_stack:
        return expr
    return expr[open_stack[-1][1]:].strip()


def eval_d2_calc(expr: str) -> Number:
    """Evaluate a D2 calc expression the way the game does.

    Identifiers must already be substituted with numbers; only ``min``/``max``
    calls remain. Integer division truncates toward zero and comparisons are
    0/1. Raises ValueError for text the game's tokenizer would not read.
    """
    try:
        program = _compile(str(expr))
    except _CompileError:
        return 0
    return _run(program)


def try_eval_d2_calc(expr: str) -> Optional[float]:
    """:func:`eval_d2_calc` as a float, or ``None`` when the expression can't be read or
    does not compile (the game would show 0; callers use None to show nothing)."""
    try:
        return float(_run(_compile(str(expr))))
    except (_CompileError, ValueError, TypeError, RecursionError):
        return None
