"""Shared evaluator for D2 skill/skilldesc calc expressions."""
from __future__ import annotations

import ast
from typing import Optional, Union


def eval_d2_calc(expr: str) -> Union[int, float]:
    """Safely evaluate a D2 calc expression like the game's calc engine.

    Integer division truncates toward zero, and comparisons used as numbers
    count as 0/1 (``(lvl>5)*10``). Floats only appear when an input is already
    fractional (e.g. HitShift-scaled damage). Raises on unsupported syntax.
    """
    node = ast.parse(expr.strip(), mode="eval")

    def _num(val: Union[int, float, bool]) -> Union[int, float]:
        return int(val) if isinstance(val, bool) else val

    def _ev(n: ast.AST) -> Union[int, float, bool]:
        if isinstance(n, ast.Expression):
            return _ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.UnaryOp):
            val = _num(_ev(n.operand))
            if isinstance(n.op, ast.UAdd):
                return +val
            if isinstance(n.op, ast.USub):
                return -val
            raise ValueError(f"Unsupported unary op: {type(n.op).__name__}")
        if isinstance(n, ast.BinOp):
            left = _num(_ev(n.left))
            right = _num(_ev(n.right))
            if isinstance(n.op, ast.Add):
                return left + right
            if isinstance(n.op, ast.Sub):
                return left - right
            if isinstance(n.op, ast.Mult):
                return left * right
            if isinstance(n.op, ast.Div):
                if right == 0:
                    raise ZeroDivisionError
                if isinstance(left, int) and isinstance(right, int):
                    return int(left / right)
                return left / right
            raise ValueError(f"Unsupported binary op: {type(n.op).__name__}")
        if isinstance(n, ast.IfExp):
            return _ev(n.body) if _ev(n.test) else _ev(n.orelse)
        if isinstance(n, ast.Compare):
            left = _ev(n.left)
            for op, comparator in zip(n.ops, n.comparators):
                right = _ev(comparator)
                if isinstance(op, ast.Lt):
                    ok = left < right
                elif isinstance(op, ast.LtE):
                    ok = left <= right
                elif isinstance(op, ast.Gt):
                    ok = left > right
                elif isinstance(op, ast.GtE):
                    ok = left >= right
                elif isinstance(op, ast.Eq):
                    ok = left == right
                elif isinstance(op, ast.NotEq):
                    ok = left != right
                else:
                    raise ValueError(f"Unsupported comparator: {type(op).__name__}")
                if not ok:
                    return False
                left = right
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            args = [_ev(a) for a in n.args]
            if n.func.id == "min":
                return min(*args) if len(args) > 1 else min(args[0])
            if n.func.id == "max":
                return max(*args) if len(args) > 1 else max(args[0])
            if n.func.id == "float" and len(args) == 1:
                return float(args[0])
            if n.func.id == "int" and len(args) == 1:
                return int(args[0])
            raise ValueError(f"Unsupported call: {n.func.id}")
        raise ValueError(f"Unsupported AST node: {type(n).__name__}")

    result = _ev(node)
    if isinstance(result, bool):
        return int(result)
    return result


def try_eval_d2_calc(expr: str) -> Optional[float]:
    """:func:`eval_d2_calc` as a float, or ``None`` when the expression can't be evaluated."""
    try:
        return float(eval_d2_calc(expr))
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError, RecursionError):
        return None
