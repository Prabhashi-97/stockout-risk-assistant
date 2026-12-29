"""Input checks and features used by train, evaluate and serve."""

import math

# field: (min, max)
FIELDS = {
    "stock_on_hand": (0, 1_000_000),
    "avg_daily_sales": (0.1, 100_000),
    "sales_variability": (0, 5),
    "supplier_lead_days": (1, 365),
    "open_order_qty": (0, 1_000_000),
    "supplier_on_time_rate": (0, 1),
}


def clean_item(item):
    if not isinstance(item, dict):
        raise ValueError("item must be a JSON object")
    values = {}
    for name, (low, high) in FIELDS.items():
        value = item.get(name)
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{name} must be a number")
        if not low <= value <= high:
            raise ValueError(f"{name} must be between {low} and {high}")
        values[name] = float(value)
    return values


def build_features(values):
    expected_demand = values["avg_daily_sales"] * values["supplier_lead_days"]
    return [
        math.log((values["stock_on_hand"] + 1) / expected_demand),
        values["open_order_qty"] / expected_demand,
        values["sales_variability"],
        values["supplier_lead_days"],
        values["supplier_on_time_rate"],
    ]
