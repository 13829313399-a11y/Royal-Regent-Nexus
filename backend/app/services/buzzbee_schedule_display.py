"""Evaluate arithmetic confined to one worksheet row; delegate other formulas to Excel."""
import ast
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import operator
import re

OPERATORS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul, ast.Div:operator.truediv}


def display_values(row, columns, original):
    formulas = {k:v for k,v in row.cells.items() if v["t"] == "f"}
    if original:
        return {k:v["c"] for k,v in formulas.items() if "c" in v}
    fields = {c["letter"]:c["key"] for c in columns}
    resolved = {}
    def arithmetic(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int,float):
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub,ast.UAdd)):
            value = arithmetic(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](arithmetic(node.left), arithmetic(node.right))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            args = [arithmetic(arg) for arg in node.args]
            name = node.func.id
            if name == "CEILING" and len(args) == 2 and args[0] >= 0 and args[1] > 0:
                return (args[0] / args[1]).to_integral_value(rounding=ROUND_CEILING) * args[1]
            if name == "ROUND" and len(args) == 2 and args[1] == int(args[1]) and abs(args[1]) <= 12:
                return args[0].quantize(Decimal(1).scaleb(-int(args[1])), rounding=ROUND_HALF_UP)
            if args and name in ("SUM", "MIN", "MAX"):
                return {"SUM":sum, "MIN":min, "MAX":max}[name](args)
        raise ValueError()
    def number(field, visiting):
        if field in resolved:
            return resolved[field]
        if len(visiting) > 8 or field in visiting:
            raise ValueError()
        value = row.cells.get(field, {"t":"n","v":"0"})
        text = value["v"]
        if value["t"] == "f":
            expr = text[1:].replace("$","").upper()
            if len(expr) > 140 or not re.fullmatch(r"[A-Z0-9.,+*/() -]+",expr):
                raise ValueError()
            def repl(match):
                if int(match[2]) != row.position:
                    raise ValueError()
                return "(" + format(number(fields[match[1]], visiting | {field}), "f") + ")"
            expr = re.sub(r"([A-Z]+)([1-9][0-9]*)",repl,expr)
            value_num = arithmetic(ast.parse(expr.strip(), mode="eval").body)
        else:
            value_num = Decimal(text or "0")
        if not value_num.is_finite() or abs(value_num.adjusted()) > 50:
            raise ValueError()
        resolved[field] = value_num
        return value_num
    shown = {}
    for field in formulas:
        try:
            n = number(field,set())
            shown[field] = format(round(n, 6).normalize(), "f")
        except (ArithmeticError, ValueError, KeyError, SyntaxError, RecursionError):
            # The actual formula remains visible and is recalculated by Excel on opening.
            pass
    return shown
