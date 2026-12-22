"""The arithmetic in a technique's card (docs/design/11-craft.md, Techniques): `{=...}` in its
strings, such as `{=pos(at, 'f:-3')}` or `{=1 + amount * k / n}`.

An expression is parsed and walked here, node by node, over the names it is given and the
functions among them; it is never run as Python, so a card from anyone can do no more than
work out numbers and times, and no more of that than `WORK`: a small card cannot keep the
machine busy or fill its memory. A string that is one hole becomes the value itself (a number
stays a number); a hole inside a longer string is written into it. An object's field whose
hole comes to None is left out. In a list, an item with `if` is left out when that is false,
and {"repeat": "k", "times": N, "items": [...]} stands for its items N times over, `k`
counting from 0."""
from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any

HOLE = re.compile(r"\{=([^{}]*)\}")
LONGEST = 500  # letters in one expression; the longest in lungecuta's own cards has 177
DEEPEST = 60  # expressions inside one another
WORK = 1_000_000  # what one `fill` may make, each value, letter and list item counting one
_NUMBERS = {ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
            ast.Mod: operator.mod, ast.Pow: lambda a, b: float(a) ** float(b)}
_COMPARES = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
             ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class _Work:
    """How much of `WORK` is left to one `fill`."""

    def __init__(self) -> None:
        self.left = WORK

    def take(self, amount: int) -> None:
        self.left -= amount
        assert self.left >= 0, f"the card asks for more working out than a card may (over {WORK} values, letters and items)"


def _value(node: ast.AST, names: dict[str, Any], text: str, work: _Work, depth: int = 0) -> Any:
    """An expression's value, counted and within what a card may hold."""
    assert depth < DEEPEST, f"{{={text[:60]}...}}: more than {DEEPEST} expressions inside one another"
    work.take(1)
    value = _worked(node, names, text, work, depth)
    if isinstance(value, (str, list)):
        work.take(len(value))
    elif _number(value):
        assert math.isfinite(value) and abs(value) < 2 ** 63, f"{{={text}}}: the number is too large"
    else:
        assert value is None or isinstance(value, (bool, dict)), f"{{={text}}}: {type(value).__name__} is no value a card can have"
    return value


def _worked(node: ast.AST, names: dict[str, Any], text: str, work: _Work, depth: int) -> Any:
    of = lambda part: _value(part, names, text, work, depth + 1)
    match node:
        case ast.Constant(value=value) if value is None or isinstance(value, (bool, int, float, str)):
            return value
        case ast.Name(id=name):
            assert name in names, f"{{={text}}}: no {name!r}; there is {', '.join(sorted(names))}"
            return names[name]
        case ast.List(elts=parts) | ast.Tuple(elts=parts):
            return [of(part) for part in parts]
        case ast.UnaryOp(op=ast.USub(), operand=part):
            value = of(part)
            assert _number(value), f"{{={text}}}: {value!r} is not a number"
            return -value
        case ast.UnaryOp(op=ast.Not(), operand=part):
            return not of(part)
        case ast.BinOp(left=left, op=ast.Add(), right=right):
            a, b = of(left), of(right)
            assert (_number(a) and _number(b)) or (type(a) is type(b) and isinstance(a, (str, list))), f"{{={text}}}: {a!r} + {b!r}"
            work.take(0 if _number(a) else len(a) + len(b))  # before it is made
            return a + b
        case ast.BinOp(left=left, op=op, right=right) if type(op) in _NUMBERS:
            a, b = of(left), of(right)
            assert _number(a) and _number(b), f"{{={text}}}: {a!r} and {b!r} are not both numbers"
            return _NUMBERS[type(op)](a, b)
        case ast.BoolOp(op=ast.And(), values=parts):
            return all(of(part) for part in parts)
        case ast.BoolOp(op=ast.Or(), values=parts):
            return any(of(part) for part in parts)
        case ast.Compare(left=left, ops=[op], comparators=[right]) if type(op) in _COMPARES:
            return _COMPARES[type(op)](of(left), of(right))
        case ast.IfExp(test=test, body=body, orelse=other):
            return of(body) if of(test) else of(other)
        case ast.Subscript(value=held, slice=ast.Slice(lower=low, upper=high, step=None)):
            return of(held)[None if low is None else of(low):None if high is None else of(high)]
        case ast.Subscript(value=held, slice=index):
            return of(held)[of(index)]
        case ast.Call(func=ast.Name(id=name), args=parts, keywords=[]):
            assert callable(names.get(name)), f"{{={text}}}: no function {name!r}"
            return names[name](*[of(part) for part in parts])
    raise AssertionError(f"{{={text}}}: {ast.unparse(node)} is not arithmetic a card may hold")


def evaluate(text: str, names: dict[str, Any], work: _Work | None = None) -> Any:
    """An expression's value; a number to six decimals, whole ones as they are."""
    assert len(text) <= LONGEST, f"{{={text[:60]}...}}: {len(text)} letters in one expression, over {LONGEST}: put parts of it in `let`"
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError as error:
        raise AssertionError(f"{{={text}}} is not an expression: {error.msg}") from error
    try:
        return neat(_value(tree.body, names, text, work or _Work()))
    except (ArithmeticError, LookupError, TypeError, ValueError) as error:  # said with the expression it is from
        raise AssertionError(f"{{={text}}}: {type(error).__name__}: {error}") from error


def summed(numbers: list[Any]) -> float:
    """The sum of a list of numbers, as a card may ask for it."""
    assert isinstance(numbers, list) and all(map(_number, numbers)), f"sum takes one list of numbers, not {numbers!r}"
    return sum(numbers)


def joined(parts: list[Any], by: str) -> str:
    """Texts put end to end with `by` between them, no longer than a card may make."""
    assert isinstance(parts, list) and all(isinstance(part, str) for part in (*parts, by)), "join takes a list of texts, and a text"
    assert sum(map(len, parts)) + len(by) * len(parts) <= WORK, f"join: a text of over {WORK} letters"
    return by.join(parts)


def rounded(number: float, digits: int | None = None) -> float:
    """A number to so many decimals, or to a whole one."""
    assert _number(number) and (digits is None or (isinstance(digits, int) and 0 <= digits <= 12)), (
        f"round takes a number and 0 to 12 decimals, not {number!r} and {digits!r}")
    return round(number, digits)


def neat(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6)
    return [neat(item) for item in value] if isinstance(value, list) else value


def _written(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.5f}".rstrip("0").rstrip(".")
    assert isinstance(value, (str, int)) and not isinstance(value, bool), f"{value!r} has no place inside a text"
    return str(value)


def fill(value: Any, names: dict[str, Any], work: _Work | None = None) -> Any:
    """`value` (a string, a list or an object, nested) with its expressions worked out."""
    work = work or _Work()
    if isinstance(value, str):
        whole = HOLE.fullmatch(value)
        return evaluate(whole[1], names, work) if whole else HOLE.sub(
            lambda hole: _written(evaluate(hole[1], names, work)), value)
    if isinstance(value, list):
        return [made for item in value for made in _items(item, names, work)]
    if isinstance(value, dict):
        filled = {key: fill(item, names, work) for key, item in value.items()}
        return {key: made for key, made in filled.items() if made is not None or value[key] is None}
    return value


def _items(item: Any, names: dict[str, Any], work: _Work) -> list[Any]:
    work.take(1)
    if isinstance(item, dict) and "if" in item:
        if not fill(item["if"], names, work):
            return []
        item = {key: part for key, part in item.items() if key != "if"}
    if isinstance(item, dict) and "repeat" in item:
        assert set(item) == {"repeat", "times", "items"}, f"a repeat has repeat, times and items, not {sorted(item)}"
        times = fill(item["times"], names, work)
        assert isinstance(times, int) and 0 <= times <= 10_000, f"repeated {times!r} times"
        return [made for k in range(times) for part in item["items"] for made in _items(part, names | {item["repeat"]: k}, work)]
    return [fill(item, names, work)]


def used(value: Any) -> set[str]:
    """The names the expressions in `value` use."""
    if isinstance(value, str):
        return {node.id for hole in HOLE.finditer(value) for node in ast.walk(ast.parse(hole[1].strip(), mode="eval"))
                if isinstance(node, ast.Name)}
    parts = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return set().union(*map(used, parts)) if parts else set()
