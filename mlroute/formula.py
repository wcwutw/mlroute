"""數學題變異：安全地計算公式，並在保持題意合理的範圍內抽新數字。"""
import ast
import operator
import random
import re
from fractions import Fraction

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def evaluate(expr: str, env: dict):
    """只允許四則運算。回傳 (結果, 每個中間步驟)。"""
    steps = []

    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return Fraction(str(n.value))
        if isinstance(n, ast.Name):
            return Fraction(env[n.id])
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -go(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            v = _OPS[type(n.op)](go(n.left), go(n.right))
            steps.append(v)
            return v
        raise ValueError(f"公式含不允許的語法: {type(n).__name__}")
    if len(expr) > 400:
        raise ValueError("公式過長")
    return go(ast.parse(expr, mode="eval")), steps


def extract(text: str, env: dict, answer: int) -> str:
    """從模型輸出中找出公式。容忍 LaTeX 符號與「x = ... = 18」這類寫法；代回原始數字必須等於原答案。"""
    found = re.findall(r'"formula"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    if not found:
        raise ValueError("no JSON with a formula field")
    raw = found[-1].replace("\\\\", "\\")
    for a, b in (("\\times", "*"), ("\\cdot", "*"), ("\\div", "/"), ("×", "*"), ("÷", "/"), ("−", "-"), ("$", ""), ("[", "("), ("]", ")")):
        raw = raw.replace(a, b)
    raw, why = re.sub(r"(?<=\d),(?=\d{3})", "", raw), "empty formula"
    for part in raw.split("="):
        part = part.strip()
        try:
            v = evaluate(part, env)[0]
        except KeyError as e:
            why = f"unknown name {e}; allowed names are {sorted(env)}"
        except (ValueError, SyntaxError, TypeError, ZeroDivisionError) as e:
            why = f"cannot evaluate: {e}"
        else:
            if v != answer:
                why = f"formula gives {float(v):g} but the answer is {answer}"
            elif not used_names(part):
                why = "formula must use the names, not the numbers"
            else:
                return part
    raise ValueError(why)


def used_names(expr: str) -> set:
    return {n.id for n in ast.walk(ast.parse(expr, mode="eval")) if isinstance(n, ast.Name)}


def _shape(steps):
    """每一步的正負與是否為整數，新題必須和原題一致，避免出現負的人數或半顆蛋。"""
    return [((v > 0) - (v < 0), v.denominator == 1) for v in steps]


def vary(expr: str, env: dict, rng: random.Random, percent=(), tries=400):
    base, steps = evaluate(expr, env)
    names = sorted(used_names(expr))
    for _ in range(tries):
        new = dict(env)
        for k in names:
            v = env[k]
            step = next((s for s in (1000, 100, 10, 5) if v % s == 0 and v >= 4 * s), 1)
            lo, hi = max(2, v // 2), max(4, v + v // 2 + 1)
            if k in percent:
                hi = min(hi, 95)
            choices = [x for x in range(lo - lo % step + (step if lo % step else 0), hi + 1, step)] or [v]
            new[k] = rng.choice(choices)
        if len(set(new.values())) < len(new) or all(new[k] == env[k] for k in names):
            continue
        try:
            ans, st = evaluate(expr, new)
        except ZeroDivisionError:
            continue
        if ans.denominator == 1 and ans > 0 and ans != base and _shape(st) == _shape(steps):
            return new, int(ans)
    return None
