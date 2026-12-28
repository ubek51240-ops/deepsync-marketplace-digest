"""Entry point: CSV -> deterministic analysis -> JSON report -> digest -> Telegram."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from analyzer import analyze_sales, load_and_validate_csv
from llm_summarizer import build_morning_digest
from telegram_sender import send_telegram_message

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Marketplace Morning Digest AI Assistant")
    parser.add_argument("--csv", default="data/sales.csv", help="Path to marketplace sales CSV")
    parser.add_argument("--out-dir", default="reports", help="Directory to store JSON/TXT reports")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate report and print digest without sending to Telegram",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    csv_path = Path(args.csv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    drr_threshold = float(os.getenv("DRR_THRESHOLD_PCT", "15.0"))
    stock_days_threshold = float(os.getenv("STOCK_DAYS_THRESHOLD", "7.0"))
    orders_drop_pct = float(os.getenv("ORDERS_DROP_PCT", "30.0"))

    rows = load_and_validate_csv(csv_path)
    report = analyze_sales(
        rows,
        drr_threshold_pct=drr_threshold,
        stock_days_threshold=stock_days_threshold,
        orders_drop_pct=orders_drop_pct,
    )

    digest_text, mode = build_morning_digest(report)
    report["digest_mode"] = mode

    date_tag = report["latest_date"]
    json_path = out_dir / f"analysis_{date_tag}.json"
    txt_path = out_dir / f"digest_{date_tag}.txt"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    txt_path.write_text(digest_text, encoding="utf-8")

    print(f"[OK] Analyzed {report['sku_count']} SKUs for {date_tag} -> {report['signals_count']} signals.")
    print(f"[OK] Saved JSON report: {json_path}")
    print(f"[OK] Saved Telegram digest ({mode}): {txt_path}\n")
    print(digest_text)

    if args.dry_run:
        print("\n[INFO] --dry-run enabled: Telegram send skipped.")
        return

    send_telegram_message(digest_text)
    print("\n[OK] Morning digest sent to Telegram successfully.")


if __name__ == "__main__":
    main()
