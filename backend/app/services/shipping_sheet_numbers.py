import math

from app.services.xls_formula import XlsFormula


CUBIC_FEET_PER_CBM = 35.34


def normalize_shipment_volume(line: dict) -> dict:
    """Normalize whole cartons before converting a source volume or applying its ft³ rate."""
    line = normalize_shipment_line(line)
    cartons = line['cartons']
    total = shipping_number(line.get('cbm'))
    cubic_feet = shipping_number(line.get('cartonVolume'))
    if cubic_feet is None:
        rate = total / cartons if total is not None and cartons else shipping_number(line.get('cbmPerCarton'))
        if rate is None:
            return line
        cubic_feet = rate * CUBIC_FEET_PER_CBM
    rate = cubic_feet / CUBIC_FEET_PER_CBM
    line.update(cartonVolume=cubic_feet, cbm=cartons * rate if cartons is not None else None)
    if 'cbmPerCarton' in line:
        line['cbmPerCarton'] = rate
    return line


def cbm_formula(cartons: str, volume: str, divisor=CUBIC_FEET_PER_CBM) -> str:
    return f'IF(OR({cartons}="",{volume}=""),"",{cartons}*({volume}/{divisor}))'


def xls_cbm(line: dict, row: int, cartons_column: str):
    # The original printed templates have no rate column. T holds the editable ft³ rate.
    if line.get('cartonVolume') is None and line.get('cbm') is not None:
        return line['cbm']
    return XlsFormula(cbm_formula(f'{cartons_column}{row + 1}', f'T{row + 1}'), line.get('cbm'), '0.00')


def shipping_number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _whole_number(number: float | None) -> int | None:
    if number is None:
        return None
    lower = math.floor(number)
    return lower + int(number - lower >= 0.5)


def w217_weight(cartons: float | None, rate: float | None) -> int | None:
    if cartons is None or rate is None:
        return None
    product = shipping_number(cartons * rate)
    # Match the twelve-place rounding in W217's Excel formula before rounding to kilograms.
    return _whole_number(round(product, 12)) if product is not None else None


def normalize_shipment_line(line: dict) -> dict:
    """Return the whole carton count and weights used in a shipment sheet."""
    original_cartons = shipping_number(line.get('cartons'))
    cartons = _whole_number(original_cartons)

    def weight(key: str, rate_key: str) -> int | None:
        value = shipping_number(line.get(key))
        rate = shipping_number(line.get(rate_key))
        if cartons is not None and rate is not None and (cartons != original_cartons or value is None):
            value = shipping_number(cartons * rate)
        return _whole_number(value)

    return {
        **line,
        'cartons': cartons,
        'grossWeight': weight('grossWeight', 'grossPerCarton'),
        'netWeight': weight('netWeight', 'netPerCarton'),
    }
