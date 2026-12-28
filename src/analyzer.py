"""Deterministic CSV validator and anomaly detector for marketplace sales."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List


REQUIRED_COLUMNS = {"DATE", "SKU", "ORDERS", "REVENUE", "AD_SPEND", "STOCK"}


@dataclass
class DailyRow:
    date: str
    sku: str
    product_name: str
    orders: int
    revenue: float
    ad_spend: float
    stock: int


@dataclass
class Signal:
    severity: str  # "critical" | "warning"
    code: str      # "STOCKOUT_RISK" | "DRR_HIGH" | "ORDERS_DROP"
    sku: str
    product_name: str
    metric_label: str
    metric_value: str
    reason: str
    recommended_action: str


def load_and_validate_csv(csv_path: Path) -> List[DailyRow]:
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("CSV file is empty or missing header row.")

        headers = {h.strip().upper() for h in reader.fieldnames}
        missing = REQUIRED_COLUMNS - headers
        if missing:
            raise ValueError(f"CSV is missing required columns: {sorted(missing)}")

        rows: List[DailyRow] = []
        for idx, raw in enumerate(reader, start=2):
            norm = {k.strip().upper(): (v or "").strip() for k, v in raw.items()}
            date_str = norm["DATE"]
            datetime.strptime(date_str, "%Y-%m-%d")

            sku = norm["SKU"]
            if not sku:
                raise ValueError(f"Row {idx}: SKU cannot be empty.")

            orders = int(float(norm["ORDERS"]))
            revenue = float(norm["REVENUE"])
            ad_spend = float(norm["AD_SPEND"])
            stock = int(float(norm["STOCK"]))

            if orders < 0 or revenue < 0 or ad_spend < 0 or stock < 0:
                raise ValueError(f"Row {idx} ({sku}): negative values are not allowed.")

            rows.append(
                DailyRow(
                    date=date_str,
                    sku=sku,
                    product_name=norm.get("PRODUCT_NAME") or sku,
                    orders=orders,
                    revenue=revenue,
                    ad_spend=ad_spend,
                    stock=stock,
                )
            )

    if not rows:
        raise ValueError("CSV contains no data rows.")
    return rows


def analyze_sales(
    rows: List[DailyRow],
    drr_threshold_pct: float = 15.0,
    stock_days_threshold: float = 7.0,
    orders_drop_pct: float = 30.0,
) -> Dict:
    """Compute store-level KPIs and deterministic SKU-level anomaly signals."""
    by_sku: Dict[str, List[DailyRow]] = defaultdict(list)
    all_dates = sorted({r.date for r in rows})
    latest_date = all_dates[-1]

    for row in rows:
        by_sku[row.sku].append(row)

    latest_rows = [r for r in rows if r.date == latest_date]
    total_orders = sum(r.orders for r in latest_rows)
    total_revenue = sum(r.revenue for r in latest_rows)
    total_ad_spend = sum(r.ad_spend for r in latest_rows)
    overall_drr = (total_ad_spend / total_revenue * 100.0) if total_revenue > 0 else 0.0

    signals: List[Signal] = []
    sku_metrics: List[Dict] = []

    for sku in sorted(by_sku.keys()):
        series = sorted(by_sku[sku], key=lambda x: x.date)
        latest = series[-1]
        product_name = latest.product_name

        avg_daily_orders = sum(r.orders for r in series) / len(series)
        drr_pct = (latest.ad_spend / latest.revenue * 100.0) if latest.revenue > 0 else 0.0
        days_of_stock = (latest.stock / avg_daily_orders) if avg_daily_orders > 0 else 999.0

        prev_avg_orders = None
        orders_change_pct = None
        if len(series) >= 2:
            prev = series[:-1]
            prev_avg_orders = sum(r.orders for r in prev) / len(prev)
            if prev_avg_orders > 0:
                orders_change_pct = (latest.orders - prev_avg_orders) / prev_avg_orders * 100.0

        sku_metrics.append(
            {
                "sku": sku,
                "product_name": product_name,
                "latest_date": latest.date,
                "orders": latest.orders,
                "revenue": round(latest.revenue, 2),
                "ad_spend": round(latest.ad_spend, 2),
                "stock": latest.stock,
                "drr_pct": round(drr_pct, 1),
                "avg_daily_orders": round(avg_daily_orders, 1),
                "days_of_stock": round(days_of_stock, 1),
                "orders_change_pct": round(orders_change_pct, 1) if orders_change_pct is not None else None,
            }
        )

        # Rule 1: High DRR (advertising eats into margin)
        if drr_pct > drr_threshold_pct:
            severity = "critical" if drr_pct >= drr_threshold_pct + 10 else "warning"
            signals.append(
                Signal(
                    severity=severity,
                    code="DRR_HIGH",
                    sku=sku,
                    product_name=product_name,
                    metric_label="ДРР",
                    metric_value=f"{drr_pct:.1f}%",
                    reason=(
                        f"Расход на рекламу {latest.ad_spend:,.0f} ₽ при выручке {latest.revenue:,.0f} ₽ "
                        f"(порог {drr_threshold_pct:.0f}%)."
                    ).replace(",", " "),
                    recommended_action=(
                        "Снизить ставки на 20–30%, отключить неконвертящие ключи и проверить цену/карточку."
                    ),
                )
            )

        # Rule 2: Stockout risk (< N days of supply at current pace)
        if days_of_stock < stock_days_threshold:
            severity = "critical" if days_of_stock < 3.0 else "warning"
            signals.append(
                Signal(
                    severity=severity,
                    code="STOCKOUT_RISK",
                    sku=sku,
                    product_name=product_name,
                    metric_label="Остаток",
                    metric_value=f"{latest.stock} шт (~{days_of_stock:.1f} дн.)",
                    reason=(
                        f"При среднем темпе {avg_daily_orders:.1f} зак./день товар закончится меньше чем "
                        f"через {stock_days_threshold:.0f} дн."
                    ),
                    recommended_action=(
                        "Срочно оформить поставку/отгрузку и при риске обнуления временно поднять цену или снизить рекламу."
                    ),
                )
            )

        # Rule 3: Sharp drop in orders vs previous days average
        if orders_change_pct is not None and orders_change_pct <= -orders_drop_pct:
            severity = "critical" if orders_change_pct <= -45.0 else "warning"
            signals.append(
                Signal(
                    severity=severity,
                    code="ORDERS_DROP",
                    sku=sku,
                    product_name=product_name,
                    metric_label="Заказы",
                    metric_value=f"{latest.orders} ({orders_change_pct:.1f}%)",
                    reason=(
                        f"Падение относительно среднего за пред. дни ({prev_avg_orders:.1f} зак./день → {latest.orders})."
                    ),
                    recommended_action=(
                        "Проверить позицию в выдаче, цену конкурентов, отзывы за последние 48 ч и остатки по складам."
                    ),
                )
            )

    severity_order = {"critical": 0, "warning": 1}
    signals.sort(key=lambda s: (severity_order.get(s.severity, 9), s.code, s.sku))

    return {
        "latest_date": latest_date,
        "dates": all_dates,
        "sku_count": len(by_sku),
        "thresholds": {
            "drr_threshold_pct": drr_threshold_pct,
            "stock_days_threshold": stock_days_threshold,
            "orders_drop_pct": orders_drop_pct,
        },
        "store_kpis": {
            "orders": total_orders,
            "revenue": round(total_revenue, 2),
            "ad_spend": round(total_ad_spend, 2),
            "drr_pct": round(overall_drr, 1),
        },
        "signals_count": len(signals),
        "signals": [asdict(s) for s in signals],
        "sku_metrics": sku_metrics,
    }
