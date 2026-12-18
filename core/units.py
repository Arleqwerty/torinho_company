from decimal import Decimal

CONVERSION_TO_BASE = {
    ("g", "kg"): Decimal("0.001"),
    ("kg", "g"): Decimal("1000"),
    ("ml", "l"): Decimal("0.001"),
    ("l", "ml"): Decimal("1000"),
}


def convert_unit(quantity: Decimal, from_unit: str, to_unit: str) -> Decimal:
    """Convierte cantidades entre unidades compatibles (g <-> kg, ml <-> l)."""
    qty = Decimal(str(quantity))
    if from_unit == to_unit:
        return qty
    factor = CONVERSION_TO_BASE.get((from_unit, to_unit))
    if factor is None:
        raise ValueError(f"No se puede convertir de '{from_unit}' a '{to_unit}'.")
    return (qty * factor).quantize(Decimal("0.0001"))
