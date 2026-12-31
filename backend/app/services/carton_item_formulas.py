"""Bounded numeric subset for uncached ITEM quantities. No expression execution."""
import ast
import re

from openpyxl.utils import get_column_letter

LIMIT = 10 ** 14


def _integer(value):
    if type(value) in (int, float) and abs(value) < LIMIT and value == int(value):
        return int(value)
    raise ValueError


def quantity_value(column, number, get_cell, work):
    """Only integers, same-column arithmetic and small, fully numeric SUM ranges."""
    letter = get_column_letter(column)
    values = {}

    def spend():
        work[0] -= 1
        if work[0] < 0:
            raise ValueError

    def visit(node, depth):
        spend()
        if depth > 48:
            raise ValueError
        if isinstance(node, ast.Constant):
            return _integer(node.value)
        if isinstance(node, ast.Name) and re.fullmatch(letter + r"[1-9][0-9]{0,5}", node.id):
            return value(int(node.id[len(letter):]), depth + 1)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            n = visit(node.operand, depth + 1)
            return -n if isinstance(node.op, ast.USub) else n
        if isinstance(node, ast.BinOp):
            a, b = visit(node.left, depth + 1), visit(node.right, depth + 1)
            if isinstance(node.op, ast.Add):
                return _integer(a + b)
            if isinstance(node.op, ast.Sub):
                return _integer(a - b)
            if isinstance(node.op, ast.Mult):
                return _integer(a * b)
            if isinstance(node.op, ast.Div) and b and a % b == 0:
                return a // b
        raise ValueError

    def value(row, depth):
        spend()
        if depth > 48 or len(values) >= 128:
            raise ValueError
        if row in values:
            return _integer(values[row])
        values[row] = None
        cell = get_cell(row)
        if cell is None:
            raise ValueError
        raw = cell.value
        if cell.data_type == "n":
            result = _integer(raw)
        elif cell.data_type == "f" and isinstance(raw, str) and raw.startswith("=") and len(raw) <= 180:
            expr = raw[1:].strip()
            match = re.fullmatch(rf"SUM\({letter}([1-9]\d{{0,5}}):{letter}([1-9]\d{{0,5}})\)", expr)
            if match and 0 <= int(match[2]) - int(match[1]) < 100:
                result = 0
                for n in range(int(match[1]), int(match[2]) + 1):
                    result = _integer(result + value(n, depth + 1))
            elif (re.fullmatch(r"[0-9A-Z()+*/ -]+", expr) and "**" not in expr and "//" not in expr
                  and not re.search(r"0[XBO]|[0-9]E", expr)):
                result = visit(ast.parse(expr, mode="eval").body, depth + 1)
            else:
                raise ValueError
        else:
            raise ValueError
        values[row] = result
        return result

    try:
        return value(number, 0)
    except (ValueError, SyntaxError, RecursionError):
        return None
