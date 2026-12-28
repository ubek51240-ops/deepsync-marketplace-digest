"""LLM-powered Russian morning digest generator with strict numeric grounding."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict


PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "morning_digest_prompt.md"


def format_deterministic_digest(report: Dict) -> str:
    """Fallback grounded summary that uses only verified Python-calculated metrics."""
    kpi = report["store_kpis"]
    signals = report["signals"]
    latest_date = report["latest_date"]

    lines = [
        f"☀️ Утренняя сводка магазина за {latest_date}",
        (
            f"Итого: {kpi['orders']} зак. | "
            f"Выручка: {kpi['revenue']:,.0f} ₽ | "
            f"Реклама: {kpi['ad_spend']:,.0f} ₽ (ДРР {kpi['drr_pct']:.1f}%)"
        ).replace(",", " "),
        "",
    ]

    if not signals:
        lines.append("✅ Критичных аномалий не обнаружено. Все SKU в пределах заданных порогов.")
        return "\n".join(lines)

    lines.append(f"⚠️ Найдено сигналов: {len(signals)} (проверено {report['sku_count']} SKU)")
    lines.append("")

    for idx, sig in enumerate(signals, start=1):
        icon = "🔴" if sig["severity"] == "critical" else "🟡"
        lines.append(
            f"{idx}. {icon} {sig['sku']} — {sig['product_name']}\n"
            f"   • {sig['metric_label']}: {sig['metric_value']}\n"
            f"   • Причина: {sig['reason']}\n"
            f"   • Действие: {sig['recommended_action']}"
        )

    lines.append("")
    lines.append("ℹ️ Расчёт выполнен детерминированно по CSV (без выдуманных цифр).")
    return "\n".join(lines)


def _passes_grounding_check(text: str, report: Dict) -> bool:
    """Basic anti-hallucination guard: every SKU code mentioned must exist in the report."""
    valid_skus = {m["sku"] for m in report["sku_metrics"]}
    mentioned_skus = set(re.findall(r"\bHOME-\d+\b", text))
    return mentioned_skus.issubset(valid_skus)


def build_morning_digest(report: Dict) -> tuple[str, str]:
    """Return (digest_text, mode) where mode is 'llm' or 'deterministic_fallback'."""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini").strip()

    if not api_key:
        return format_deterministic_digest(report), "deterministic_fallback"

    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    "Сформируй короткую утреннюю сводку для Telegram строго по следующему JSON:\n"
                    + json.dumps(report, ensure_ascii=False, indent=2)
                ),
            },
        ],
    }

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"].strip()
        if text and _passes_grounding_check(text, report):
            return text, "llm"
        return format_deterministic_digest(report), "deterministic_fallback_guard_triggered"
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError) as exc:
        print(f"[WARN] LLM call failed ({exc}); using deterministic fallback.")
        return format_deterministic_digest(report), "deterministic_fallback"
