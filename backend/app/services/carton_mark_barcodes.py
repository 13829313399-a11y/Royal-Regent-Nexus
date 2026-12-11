"""Shared GS1 check-digit validation for carton-mark numbers."""
import re

from fastapi import HTTPException


def validate_gtin(value, length):
    if not re.fullmatch(r"[0-9]{"+str(length)+r"}", value):
        raise HTTPException(422, f"条码必须保留完整 {length} 位数字，请核实原稿")
    total=sum(int(n)*(3 if i%2==0 else 1) for i,n in enumerate(reversed(value[:-1])))
    if int(value[-1]) != (-total)%10:
        raise HTTPException(422, "条码校验位错误，请核实原稿；不会自动改写号码")
