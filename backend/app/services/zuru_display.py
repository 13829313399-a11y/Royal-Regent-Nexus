"""Huaxing SLT displays have one billed line and two non-billable rows."""

import re
from decimal import Decimal, ROUND_HALF_UP

from .zuru_original import key, numeric


def display_line(details, columns, total):
    """Prove a single complete display order before changing its unit of measure."""
    if len(details) != 3:
        return None
    parent, product, packing = (cells for _, cells in details)

    def field(cells, label):
        return key(cells.get(columns.get(label)))

    line = field(parent, 'LINE')
    sku = field(parent, 'SKU')
    base = re.fullmatch(r'(\d+)SLT', sku)
    if not base or any(field(child, 'LINE') != line for child in (product, packing)):
        return None

    def require(condition):
        if not condition:
            raise ValueError(f'Line {line} 展示架、成品、包装或合计不一致，请核对原单，未自动折算或入账')

    require(re.fullmatch(re.escape(sku) + r'-S\d+', field(parent, 'SKU-SPEC')))
    require(field(product, 'SKU') == base[1] and field(product, 'SKU-SPEC') == base[1] + '-PRODUCT')
    require(field(packing, 'SKU') == field(packing, 'SKU-SPEC') == sku + '-P1')
    barcode = field(parent, 'INDIVIDUALBARCODE')
    require(re.fullmatch(r'(?:[0-9]{8}|[0-9]{12,14})', barcode) and barcode.strip('0')
            and barcode == field(product, 'INDIVIDUALBARCODE'))
    require(field(packing, 'INDIVIDUALBARCODE') in ('', barcode))
    for child in (product, packing):
        for label in ('CRD', 'DELIVERYDATE', 'CUSTOMERPO', 'SHIPTYPE'):
            require(field(child, label) in ('', field(parent, label)))
        for label in ('PRICEUSD', 'TOTALUSD', 'TOTALCTNS', 'OUTER', 'INNER'):
            require(numeric(field(child, label), label, optional=True) in (None, 0))

    packs = re.findall(r'(?<![\d.])(\d+)PCS/DISPLAY', field(parent, 'NAME'))
    require(len(packs) == 1 and 'PCS/DISPLAY/SLIPSHEET' in field(parent, 'NAME'))
    require('SLIPSHEETDISPLAY' in field(packing, 'NAME')
            and re.findall(r'(?<![\d.])(\d+)PCS/DISPLAY', field(packing, 'NAME')) == packs)
    units = numeric(packs[0], '每架件数', integer=True, positive=True)

    def count(cells, label='QTYPCS'):
        return numeric(field(cells, label), label, integer=True, positive=True)

    displays = count(parent)
    pieces = count(product)
    require(count(parent, 'OUTER') == 1 and count(parent, 'TOTALCTNS') == displays)
    require(pieces == displays * units and count(packing) == displays)
    require(count(total) == count(total, 'TOTALCTNS') == displays)

    def usd(cells, label):
        raw = field(cells, label).replace(',', '')
        require(re.fullmatch(r'\d{1,10}(?:\.\d{1,6})?', raw))
        return Decimal(raw)

    price = usd(parent, 'PRICEUSD')
    amount = usd(parent, 'TOTALUSD')
    require(price > 0 and (price * displays).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
            == amount == usd(total, 'TOTALUSD'))
    per_piece = price / units
    require(per_piece == per_piece.quantize(Decimal('.000001')))
    note = (f'原单 {displays} 架，每架 {units} 件，USD {price:f}/架，合计 USD {amount:f}。'
            f'折合 {pieces} 件，USD {per_piece:f}/件。成品和包装明细不另计。')
    return dict(qty=pieces, outer=units, boxes=displays, price=format(per_piece, 'f'), special_pack=True,
                display_note=note, display_price=format(price, 'f'), display_count=displays)
