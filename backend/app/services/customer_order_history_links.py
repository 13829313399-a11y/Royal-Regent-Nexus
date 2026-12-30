"""Read a small set of same-order links written by the unified Excel exporter.

Do not run Excel expressions. Unknown, cyclic, stale or cross-order links stay
unresolved, so the normal uncached-formula check still prevents confirmation.
"""
from collections import Counter
from decimal import Decimal, DecimalException, ROUND_CEILING, ROUND_HALF_UP
import re

from openpyxl.utils import column_index_from_string


class ExportLinks:
    def __init__(self, book, plans, customer):
        self.customer = customer
        self.rows = {}
        self.fields = {}
        self.rates = {}
        self.counts = Counter()
        if ('生成说明' not in book.sheetnames and customer != 'seasons') or any(p.native for p in plans):
            return
        if sum(p.rows * len(p.fields) for p in plans) > 2_000_000:
            return
        for plan in plans:
            title = plan.title
            fields = plan.fields
            if any(fields.count(k) != 1 for k in ('reference_no', 'contract_no', 'po_no', 'product_no', 'customer_name', 'quantity')):
                continue
            self.fields[title] = fields
            for n, row in enumerate(book[title].iter_rows(max_row=plan.rows, max_col=len(fields)), 1):
                if n == 1 and len(row) >= 16:
                    self.rates[title] = row[15].value
                if n <= plan.header:
                    continue
                sku = row[fields.index('product_no')]
                if sku.value not in (None, '') and sku.data_type not in ('f', 'e'):
                    self.rows[title, n] = tuple(c.value if c.data_type != 'e' else ValueError for c in row)

                    try:
                        self.counts[title, self._identity(title, n)] += 1
                    except ValueError:
                        pass  # A formula cannot supply the evidence for its own identity.

    def _field(self, title, row, field):
        index = self.fields[title].index(field)
        value = self.rows[title, row][index]
        if value is ValueError or str(value).startswith('='):
            raise ValueError
        return str(value or '').strip().casefold()

    def _identity(self, title, n):
        return tuple(self._field(title, n, field) for field in
                     ('reference_no', 'contract_no', 'po_no', 'product_no', 'customer_name'))

    def _same_order(self, a, b, field, depth):
        identity = self._identity(*a)
        if not identity[0] or not identity[3] or identity != self._identity(*b):
            return False
        if field not in ('unit_price_hkd', 'unit_price_usd', 'amount_hkd', 'amount_usd', 'unit_price_cny'):
            return True
        # A linked value must never bypass the price checks for repeated
        # deliveries. Casdon can have a separate Free Samples line. Its order
        # quantity link must point back to the precise ITEM row.
        if self.counts[b[0], identity] != 1:
            if self.customer != 'casdon' or a[0] != 'ITEM表' or b[0] != '接单表':
                return False
            ref = f"'ITEM表'!K{a[1]}"
            if self.rows[b][9] != f'=IF(LEN({ref})=0,"",{ref})':
                return False
        def read(key, name):
            return self._read(*key, self.fields[key[0]].index(name), depth + 1)
        for name in ('quantity', 'units_per_carton', 'received_date', 'requested_ship_date'):
            if name not in self.fields[a[0]] or name not in self.fields[b[0]]:
                continue
            left, right = read(a, name), read(b, name)
            if left != right:
                return False
        return True

    def fill(self, title, n, cells, caches, raw, text):
        done = set()
        if (title, n) not in self.rows:
            return done
        for i, c in enumerate(cells):
            if c.data_type != 'f' or caches[i].value is not None or not self.fields[title][i]:
                continue
            try:
                raw[i] = text(self._read(title, n, i, 0))
            except (ValueError, KeyError, IndexError, TypeError, DecimalException):
                continue
            done.add(i)
        return done

    def _read(self, title, n, i, depth):
        value = self.rows[title, n][i]
        if depth > 5 or value is ValueError or hasattr(value, 'text'):
            raise ValueError
        if not isinstance(value, str) or not value.startswith('='):
            return value
        formula = value.replace('$', '')
        field = self.fields[title][i]

        def local(col):
            return self._read(title, n, column_index_from_string(col) - 1, depth + 1)

        match = re.fullmatch(r'''(?:=IF\(LEN\((.+)\)=0,"",\1\)|=(.+))''', formula)
        if match:
            ref = match[1] or match[2]
            addr = re.fullmatch(r"('[^']+'|ITEM表|接单表)!([A-Z]{1,3})([1-9]\d{0,4})", ref)
            if addr:
                dest = (addr[1].strip("'"), int(addr[3]))
                col = column_index_from_string(addr[2]) - 1
                if field and self.fields[dest[0]][col] == field and self._same_order((title, n), dest, field, depth):
                    result = self._read(*dest, col, depth + 1)
                    if result is None and not match[1]:
                        raise ValueError
                    return result
        if (self.customer == 'zuru' and title == 'ITEM表' and field == 'carton_count'
                and self.fields[title][10:12] == ['quantity', 'units_per_carton']
                and formula == f'=CEILING(K{n}/L{n},1)'):
            qty, pack = Decimal(str(local('K'))), Decimal(str(local('L')))
            if not qty.is_finite() or not pack.is_finite() or min(qty, pack) <= 0:
                raise ValueError
            return (qty / pack).to_integral_value(rounding=ROUND_CEILING)
        if field == 'carton_count' and formula == f'=K{n}/L{n}':
            return Decimal(str(local('K'))) / Decimal(str(local('L')))
        if self.customer == 'seasons' and field == 'carton_count' and title == 'ITEM表':
            pack = re.fullmatch(r'\d+P/([1-9]\d{0,4})', str(local('L')))
            if pack and formula == f'=K{n}/{pack[1]}':
                return Decimal(str(local('K'))) / Decimal(pack[1])
        if self.customer == 'seasons' and field == 'quantity' and title == 'ITEM表':
            part = re.fullmatch(r'=K([1-9]\d{0,4})/([1-9]\d{0,3})\*([1-9]\d{0,3})', formula)
            if part:
                parent = (title, int(part[1]))
                if (4 <= parent[1] < n and self._field(title, n, 'order_type') == '正式po'
                        and self._field(title, n, 'po_no') and self._field(*parent, 'product_no').endswith('混装')
                        and all(self._field(*parent, k) == self._field(title, n, k)
                                for k in ('order_type', 'contract_no', 'reference_no', 'po_no', 'customer_name'))):
                    total = Decimal(str(self.rows[parent][10]))
                    if total > 0:
                        return total * int(part[3]) / int(part[2])
        if title not in ('接单表', '正单评审表'):
            raise ValueError
        for unit, col, operator in [('unit_price_hkd', 'P', '*'), ('unit_price_usd', 'N', '/')]:
            if field == unit and formula == f'=IF(OR(LEN({col}{n})=0,NOT(ISNUMBER(P1)),P1<=0),"",{col}{n}{operator}P1)':
                price = local(col)
                if price in (None, ''):
                    return None
                rate = self.rates[title]
                if not isinstance(rate, (float, int)) or rate <= 0:
                    raise ValueError
                x, y = Decimal(str(price)), Decimal(str(rate))
                return x * y if operator == '*' else x / y
        if (field == 'amount_hkd' and self.customer == 'casdon'
                and formula == f'=IF(OR(LEN(Q{n})=0,NOT(ISNUMBER(P1)),P1<=0),"",ROUND(Q{n}*P1,2))'):
            amount, rate = local('Q'), self.rates[title]
            if isinstance(rate, (float, int)) and rate > 0 and isinstance(amount, (float, int)):
                return (Decimal(str(amount)) * Decimal(str(rate))).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        for amount, col in [('amount_hkd', 'N'), ('amount_usd', 'P')]:
            if field == amount and formula == f'=IF(OR(LEN(J{n})=0,LEN({col}{n})=0),"",ROUND(J{n}*{col}{n},2))':
                qty, price = local('J'), local(col)
                if qty in (None, '') or price in (None, ''):
                    return None
                return (Decimal(str(qty)) * Decimal(str(price))).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        raise ValueError
