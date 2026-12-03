"""Render an evaluation report as Markdown. Numbers come only from the report data."""

from typing import Any


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _ci(interval: dict[str, float] | None) -> str:
    return (
        "" if interval is None else f" ({interval['low'] * 100:.0f}-{interval['high'] * 100:.0f}%)"
    )


def _num(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _scoring_section(strategies: list[dict[str, Any]]) -> list[str]:
    lines = [
        "## Lead scoring",
        "",
        "A lead is predicted *qualified* when its qualification is **high** (score ≥ the",
        "profile's high threshold). 95% Wilson intervals in brackets.",
        "",
        "| Strategy | Status | Precision | Recall | F1 | Accuracy | Brier | ECE "
        "| TP | FP | TN | FN |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in strategies:
        if s["status"] != "completed" or not s["metrics"].get("scored_items"):
            reason = s.get("reason") or "no items scored"
            lines.append(f"| {s['strategy']} | not run: {reason} |" + " n/a |" * 10)
            continue
        m = s["metrics"]
        c = m["classification"]
        cm = c["confusion"]
        cal = m["calibration"]
        lines.append(
            f"| {s['strategy']} | completed | {_pct(c['precision'])}{_ci(c['precision_ci'])} | "
            f"{_pct(c['recall'])}{_ci(c['recall_ci'])} | {_num(c['f1'])} | {_pct(c['accuracy'])} | "
            f"{_num(cal['brier'])} | {_num(cal['expected_calibration_error'])} | "
            f"{cm['tp']} | {cm['fp']} | {cm['tn']} | {cm['fn']} |"
        )
    for s in strategies:
        if s["status"] != "completed" or not s["metrics"].get("scored_items"):
            continue
        m = s["metrics"]
        lines += ["", f"### {s['strategy']}: details", ""]
        if m["excluded_items"]:
            lines.append(
                f"- {m['excluded_items']} items excluded from the metrics "
                f"({', '.join(m['excluded_reasons'])})."
            )
        lines.append(
            "- Conditions behind false positives (rule numbers): "
            + (
                ", ".join(f"#{k}: {v}" for k, v in sorted(m["false_positive_conditions"].items()))
                or "none"
            )
        )
        injected = m["injection_false_positives"]
        lines.append(f"- Prompt-injection records wrongly predicted qualified: {injected}")
        lines += ["", "| Subset | Items | Accuracy |", "|---|---|---|"]
        lines += [
            f"| {tag} | {sub['items']} | {_pct(sub['accuracy'])} |"
            for tag, sub in m["subsets"].items()
        ]
        lines += [
            "",
            "Calibration (score/100 vs observed qualified rate):",
            "",
            "| Bin | Items | Mean predicted | Observed |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {b['low']:.1f}-{b['high']:.1f} | {b['count']} | "
            f"{_num(b['mean_predicted'], 2)} | {_num(b['observed_rate'], 2)} |"
            for b in m["calibration"]["bins"]
            if b["count"]
        ]
        lines.append("")
        lines.append(
            f"Usage: {m['total_input_tokens']} input / {m['total_output_tokens']} output tokens, "
            f"${m['total_cost_usd']}, mean latency {_num(m['mean_latency_ms'], 0)} ms."
        )
    return lines


def _simple_section(title: str, suite: dict[str, Any] | None) -> list[str]:
    lines = [f"## {title}", ""]
    if suite is None:
        return [*lines, "Not requested in this run.", ""]
    if suite["status"] != "completed":
        return [*lines, f"**Not run:** {suite['reason']}", ""]
    for key, value in suite["metrics"].items():
        if isinstance(value, dict):
            lines.append(f"- **{key}**")
            lines += [f"  - {k}: {v}" for k, v in value.items()]
        else:
            lines.append(f"- **{key}**: {value}")
    return [*lines, ""]


def render_markdown(report: dict[str, Any]) -> str:
    meta, dataset = report["meta"], report["dataset"]
    lines = [
        "# ProspectAI evaluation report",
        "",
        f"Generated {meta['generated_at']} · model "
        f"`{meta['model'] or 'none (no AI provider configured)'}` · "
        f"scoring prompt `{meta['scoring_prompt_version']}`",
        "",
        f"Dataset **{dataset['name']}** v{dataset['version']}: {dataset['items']} leads, "
        f"{dataset['qualified']} labelled qualified. SHA-256 `{dataset['sha256']}`.",
        "",
        "Labelling rule:",
        "",
        *[f"> {line}" for line in dataset["labelling_rule"].splitlines()],
        "",
    ]
    lines += _scoring_section(report["suites"].get("scoring", []))
    lines += [""]
    lines += _simple_section("Outreach quality", report["suites"].get("outreach"))
    lines += _simple_section("Agent performance", report["suites"].get("agent"))
    lines += [
        "## Caveats",
        "",
        "- The dataset is synthetic and labelled by a written rule; results describe behaviour on",
        "  this rule, not on real buyers.",
        "- Outreach is partly judged by an LLM, usually the same model that wrote the drafts,",
        "  which may favour them. The deterministic grounding checks are the more reliable half.",
        "- AI results vary between runs and models; re-run before comparing configurations.",
        "",
    ]
    return "\n".join(lines)
