"""Run the evaluation suites and write a report.

Usage:
    python -m evaluation.run --dataset datasets/leads.json
    python -m evaluation.run --dataset datasets/leads.json --suite scoring --strategies rules

Suites that need an AI provider report "not run" when LLM_API_KEY isn't set; nothing is
estimated or filled in. Results are written to evaluation/results/ (latest.md and
latest.json, plus a timestamped copy) and stored in the database unless --no-db is given.
"""

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic_core import to_jsonable_python

from app.ai.provider import OpenAICompatibleProvider
from app.ai.structured import StructuredLLM
from app.core.config import get_settings
from app.db.seed.catalog import DEFAULT_PLAYBOOK, DEFAULT_SCORING_CONFIG, PRODUCT_DESCRIPTION
from app.db.session import create_engine, create_session_factory
from app.models import SalesPlaybook
from app.schemas.scoring import ScoringConfig
from app.services.scoring.ai_assessment import PROMPT_VERSION
from evaluation.dataset import load_dataset
from evaluation.persistence import persist
from evaluation.report import render_markdown
from evaluation.suites.agent import AgentResult, prepare_eval_database, run_agent_suite
from evaluation.suites.outreach import OutreachResult, run_outreach_suite
from evaluation.suites.scoring import (
    STRATEGY_METHODS,
    Strategy,
    StrategyResult,
    run_scoring_suite,
)

RESULTS_DIR = Path(__file__).resolve().parent / "results"
SUITES = ("scoring", "outreach", "agent")


def _strategies(value: str) -> list[Strategy]:
    """Parse --strategies, rejecting typos instead of silently running nothing."""
    chosen: list[Strategy] = []
    for name in (part.strip() for part in value.split(",") if part.strip()):
        if name not in STRATEGY_METHODS:
            raise SystemExit(
                f"Unknown strategy '{name}'; choose from {', '.join(STRATEGY_METHODS)}"
            )
        chosen.append(name)
    return chosen


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate ProspectAI's AI features.")
    parser.add_argument("--dataset", type=Path, default=Path("datasets/leads.json"))
    parser.add_argument("--suite", choices=[*SUITES, "all"], default="all")
    parser.add_argument(
        "--strategies", default="rules,ai,hybrid", help="comma-separated scoring strategies"
    )
    parser.add_argument(
        "--outreach-sample", type=int, default=15, help="qualified leads to draft for"
    )
    parser.add_argument("--concurrency", type=int, default=4, help="parallel model calls")
    parser.add_argument("--output-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--no-db", action="store_true", help="don't store results in the database")
    return parser.parse_args(argv)


async def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    settings = get_settings()
    dataset, sha256 = load_dataset(args.dataset)
    provider = OpenAICompatibleProvider(settings) if settings.llm_configured else None
    # No per-user rate limiter: the evaluation runs offline, outside any user's budget.
    llm = StructuredLLM(provider, settings)
    config = ScoringConfig.model_validate(DEFAULT_SCORING_CONFIG)
    suites = SUITES if args.suite == "all" else (args.suite,)
    started = datetime.now(UTC)

    scoring: list[StrategyResult] = []
    outreach: OutreachResult | None = None
    agent: AgentResult | None = None
    try:
        if "scoring" in suites:
            scoring = await run_scoring_suite(
                dataset,
                strategies=_strategies(args.strategies),
                llm=llm,
                product_description=PRODUCT_DESCRIPTION,
                config=config,
                concurrency=args.concurrency,
            )
        if "outreach" in suites:
            outreach = await run_outreach_suite(
                dataset,
                llm=llm,
                playbook=SalesPlaybook(**DEFAULT_PLAYBOOK, is_default=True),
                sample=args.outreach_sample,
                concurrency=args.concurrency,
            )
        if "agent" in suites:
            if provider is None:
                agent = AgentResult("not_run", reason="No AI provider configured (LLM_API_KEY).")
            else:
                url = await prepare_eval_database(settings)
                eval_settings = settings.model_copy(update={"database_url": url})
                engine = create_engine(eval_settings)
                try:
                    agent = await run_agent_suite(
                        create_session_factory(engine), eval_settings, provider
                    )
                finally:
                    await engine.dispose()
    finally:
        if provider is not None:
            await provider.aclose()
    finished = datetime.now(UTC)

    dataset_meta = {
        "name": dataset.name,
        "version": dataset.version,
        "path": str(args.dataset),
        "sha256": sha256,
        "items": len(dataset.items),
        "qualified": sum(i.label.qualified for i in dataset.items),
        "labelling_rule": dataset.labelling_rule,
    }
    run_config = {
        "model": settings.llm_model if provider else None,
        "embedding_model": settings.embedding_model if provider else None,
        "scoring_prompt_version": PROMPT_VERSION,
        "weights": config.weights.model_dump(),
        "thresholds": config.thresholds.model_dump(),
    }
    report: dict[str, Any] = {
        "meta": {"generated_at": finished.isoformat(timespec="seconds"), **run_config},
        "dataset": dataset_meta,
        "suites": {
            "scoring": [asdict(s) for s in scoring] if "scoring" in suites else [],
            "outreach": asdict(outreach) if outreach else None,
            "agent": asdict(agent) if agent else None,
        },
    }
    if not args.no_db:
        engine = create_engine(settings)
        try:
            async with create_session_factory(engine)() as session:
                report["meta"]["stored_run_ids"] = await persist(
                    session,
                    dataset_meta=dataset_meta,
                    config=run_config,
                    started_at=started,
                    finished_at=finished,
                    scoring=scoring,
                    outreach=outreach,
                    agent=agent,
                )
        finally:
            await engine.dispose()
    return report


def write_report(report: dict[str, Any], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    data = json.dumps(to_jsonable_python(report), indent=2) + "\n"
    markdown = render_markdown(json.loads(data))
    stamp = report["meta"]["generated_at"].replace(":", "").replace("-", "")
    history = output_dir / "runs" / stamp
    history.mkdir(parents=True, exist_ok=True)
    for directory, prefix in ((output_dir, "latest"), (history, "report")):
        (directory / f"{prefix}.json").write_text(data)
        (directory / f"{prefix}.md").write_text(markdown)
    return output_dir / "latest.md"


def _summary(report: dict[str, Any]) -> str:
    lines = []
    for s in report["suites"]["scoring"]:
        if s["status"] == "completed" and s["metrics"].get("scored_items"):
            c = s["metrics"]["classification"]
            lines.append(
                f"scoring/{s['strategy']:<6} precision={c['precision']} "
                f"recall={c['recall']} f1={c['f1']}"
            )
        else:
            lines.append(f"scoring/{s['strategy']:<6} not run: {s.get('reason')}")
    for name in ("outreach", "agent"):
        suite = report["suites"][name]
        if suite is not None:
            lines.append(
                f"{name:<14} {suite['status']}"
                + (f": {suite['reason']}" if suite.get("reason") else "")
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    report = asyncio.run(evaluate(args))
    path = write_report(report, args.output_dir)
    print(_summary(report))
    print(f"Report: {path}")
    sys.exit(0)


if __name__ == "__main__":
    main()
