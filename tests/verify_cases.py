"""Deterministic verification test proving anomalies match expected business cases."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from analyzer import analyze_sales, load_and_validate_csv


def main() -> None:
    csv_path = Path(__file__).resolve().parent.parent / "data" / "sales.csv"
    rows = load_and_validate_csv(csv_path)
    report = analyze_sales(rows, drr_threshold_pct=15.0, stock_days_threshold=7.0, orders_drop_pct=30.0)

    found = {(s["sku"], s["code"]) for s in report["signals"]}

    expected = {
        ("HOME-102", "STOCKOUT_RISK"),  # 40 stock / ~25 orders/day = ~1.6 days
        ("HOME-107", "STOCKOUT_RISK"),  # 13 stock / ~14.3 orders/day = ~0.9 days
        ("HOME-103", "DRR_HIGH"),       # 3900 / 12600 = 31.0%
        ("HOME-106", "DRR_HIGH"),       # 5100 / 14400 = 35.4%
        ("HOME-112", "DRR_HIGH"),       # 3000 / 13800 = 21.7%
        ("HOME-104", "ORDERS_DROP"),    # 9 vs avg 21.5 (-58.1%)
        ("HOME-106", "ORDERS_DROP"),    # 16 vs avg 29.0 (-44.8%)
        ("HOME-110", "ORDERS_DROP"),    # 7 vs avg 15.5 (-54.8%)
    }

    # Control SKUs must stay clean (zero false positives)
    healthy_skus = {"HOME-101", "HOME-105", "HOME-108", "HOME-109", "HOME-111"}
    false_positives = {sku for sku, _ in found if sku in healthy_skus}

    assert found == expected, f"Mismatch!\nExpected: {sorted(expected)}\nGot:      {sorted(found)}"
    assert not false_positives, f"Unexpected signals for healthy SKUs: {false_positives}"

    print(f"[PASS] Verified all {len(expected)} expected signals and 0 false positives across {len(healthy_skus)} healthy SKUs.")


if __name__ == "__main__":
    main()
