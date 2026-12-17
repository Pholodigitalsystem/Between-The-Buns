"""Form errors as short sentences for the screen, e.g. "Enter a valid email address"."""

NAMES = {"d100": "$100", "d50": "$50", "d20": "$20", "d10": "$10", "d5": "$5", "d2": "$2",
         "d1": "$1", "d025": "25¢", "d010": "10¢", "d005": "5¢", "opening_float": "Float",
         "cash_sales": "Cash sales", "qty": "Quantity", "unit_cost": "Unit cost",
         "safe_deposit_amount": "Safe deposit amount", "location_id": "Location"}


def _field(loc) -> str:
    parts = [str(p) for p in loc if not isinstance(p, int) and p not in ("body",)]
    name = parts[-1] if parts else "value"
    return NAMES.get(name, name.replace("_", " ").capitalize())


def friendly(errors) -> str:
    msgs = []
    for e in errors:
        t, msg = e.get("type", ""), str(e.get("msg", "")).removeprefix("Value error, ")
        field = _field(e.get("loc", ()))
        if t == "missing":
            msg = f"{field} is required"
        elif t in ("greater_than_equal", "greater_than", "less_than_equal", "less_than",
                   "float_parsing", "int_parsing", "int_from_float", "float_type", "int_type"):
            msg = f"{field}: {msg[0].lower() + msg[1:]}" if msg else field
        elif t in ("literal_error", "enum"):
            msg = f"{field}: choose one of the options"
        elif t in ("date_from_datetime_parsing", "date_parsing", "date_type"):
            msg = f"{field}: enter a valid date"
        msgs.append(msg)
    return "; ".join(dict.fromkeys(msgs))
