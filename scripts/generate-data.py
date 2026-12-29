"""Generate synthetic stock data.

Demand and supplier delay are random. If demand is more than the available stock
before the delivery arrives, the item is labelled high risk.
"""

import csv
from pathlib import Path
import random

ROWS = 800
FIELDS = [
    "item_id", "stock_on_hand", "avg_daily_sales", "sales_variability",
    "supplier_lead_days", "open_order_qty", "supplier_on_time_rate", "risk",
]


def make_item(rng, number):
    sales = round(rng.uniform(3, 80), 1)
    variability = round(rng.uniform(0.05, 0.6), 2)
    lead_days = rng.randint(2, 21)
    on_time = round(rng.uniform(0.6, 0.99), 2)
    stock = int(sales * lead_days * rng.uniform(0.4, 2.6))
    order = int(sales * lead_days * rng.uniform(0.2, 0.8)) if rng.random() < 0.35 else 0

    arrives_on_time = rng.random() < on_time
    waiting_days = lead_days if arrives_on_time else lead_days + rng.randint(1, 6)
    spread = sales * variability * waiting_days ** 0.5
    demand = max(0, rng.gauss(sales * waiting_days, spread * 1.5))
    available = stock + (order if arrives_on_time else 0)
    risk = "high" if demand > available else "low"
    return [f"ITEM-{number:04d}", stock, sales, variability, lead_days, order, on_time, risk]


def main():
    rng = random.Random(2026)
    path = Path(__file__).resolve().parents[1] / "data/stock_items.csv"
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(make_item(rng, number) for number in range(1, ROWS + 1))
    print(f"Wrote {ROWS} rows to {path}")


if __name__ == "__main__":
    main()
