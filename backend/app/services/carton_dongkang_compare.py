"""Read-only delivery-note comparison. Never use deductions as receipt prices."""
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException


def _money(value):
    return None if value is None else format(value, ".2f")


def _number(value):
    # Do not trim leading zeroes, punctuation or suffixes used to distinguish deliveries.
    return value.strip().upper()


def compare_statements(workspace, statements):
    external = {}
    files = []
    for i, (filename, statement) in enumerate(statements):
        for item in statement["rows"]:
            key = _number(item["document_no"])
            if key in external:
                previous = external[key]
                raise HTTPException(422, f"送货单 {key} 重复：第 {previous['file'] + 1} 份第 {previous['row']} 行和"
                                    f"第 {i + 1} 份第 {item['row']} 行。请核实是否为同一份账单的不同版本，分开核对。")
            external[key] = dict(item, file=i)
        files.append(dict(filename=filename, count=len(statement["rows"]), sheet=statement["sheet"],
                          gross=statement["gross"], net=statement["net"], deductions=statement["deductions"]))

    receipts = defaultdict(list)
    for line in workspace["lines"]:
        if line["kind"] == "RECEIPT":
            receipts[_number(line["document_no"])].append(line)
    result = []
    for number in sorted(set(external) | set(receipts)):
        bill = external.get(number)
        lines = receipts.get(number, [])
        pending = any(line["amount"] is None for line in lines)
        amount = None if pending or not lines else sum(Decimal(line["amount"]) for line in lines)
        delta = Decimal(bill["amount"]) - amount if bill and amount is not None else None
        issues = list(dict.fromkeys(issue for line in lines for issue in line["issues"]))
        if not lines:
            status = "NO_RECEIPT"
        elif not bill:
            status = "NO_BILL"
        elif pending:
            status = "UNPRICED"
        elif issues:
            status = "REVIEW"
        elif delta:
            status = "DIFFERENT"
        else:
            status = "MATCH"
        result.append(dict(number=(bill or lines[0])["document_no"], bill=bill,
                           sources=[line["source_key"] for line in lines],
                           accepted=sorted({line["acceptance_date"] for line in lines if line["acceptance_date"]}),
                           amount=_money(amount), difference=_money(delta), status=status, issues=issues))

    gross = sum(Decimal(s["gross"]) for s in files)
    net = sum(Decimal(s["net"]) for s in files)
    # Use the exact entitlement period and amounts of the live ledger, not visible customer filters.
    inbound = workspace["totals"]["inbound"]
    return dict(factory_id=workspace["factory_id"], currency=workspace["currency"], period=workspace["period"],
                source_fingerprint=workspace["source_fingerprint"], files=files, rows=result,
                gross=_money(gross), net=_money(net), deducted=_money(gross - net), inbound=inbound,
                difference=None if inbound is None else _money(gross - Decimal(inbound)))
