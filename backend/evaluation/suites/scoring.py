"""Lead-scoring suite: rules-only baseline vs AI-only vs hybrid on the labelled dataset."""

import asyncio
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any, Literal

from app.ai.structured import StructuredLLM
from app.core.errors import AppError
from app.models.enums import AIStatus, Qualification, ScoringMethod
from app.schemas.scoring import ScoringConfig
from app.services.scoring.service import evaluate_facts
from evaluation.dataset import EvalDataset, EvalItem, to_facts
from evaluation.metrics import calibration, classification_report, mean

Strategy = Literal["rules", "ai", "hybrid"]
STRATEGY_METHODS: dict[Strategy, ScoringMethod] = {
    "rules": ScoringMethod.RULES,
    "ai": ScoringMethod.AI,
    "hybrid": ScoringMethod.HYBRID,
}
SUBSET_TAGS = (
    "near_miss",
    "missing_size",
    "missing_revenue",
    "missing_industry",
    "edge_case",
    "injection",
)


@dataclass
class ItemOutcome:
    item_id: str
    expected: bool
    # None when the item couldn't be scored (error) or only got a fallback score.
    predicted: bool | None
    score: int | None
    qualification: str | None
    ai_status: str | None
    excluded_reason: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    latency_ms: int = 0
    failed_conditions: list[int] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


@dataclass
class StrategyResult:
    strategy: Strategy
    status: Literal["completed", "not_run"]
    reason: str | None = None
    items: list[ItemOutcome] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


async def _score_item(
    item: EvalItem,
    strategy: Strategy,
    llm: StructuredLLM,
    product_description: str,
    config: ScoringConfig,
    gate: asyncio.Semaphore,
) -> ItemOutcome:
    outcome = ItemOutcome(
        item_id=item.id,
        expected=item.label.qualified,
        predicted=None,
        score=None,
        qualification=None,
        ai_status=None,
        failed_conditions=item.label.failed_conditions,
        tags=item.tags,
    )
    async with gate:
        started = time.perf_counter()
        try:
            evaluation = await evaluate_facts(
                llm,
                to_facts(item),
                product_description,
                config,
                STRATEGY_METHODS[strategy],
                user_id=None,
            )
        except AppError as exc:
            outcome.excluded_reason = exc.code
            return outcome
        outcome.latency_ms = int((time.perf_counter() - started) * 1000)
    result = evaluation.result
    outcome.score = result.score
    outcome.qualification = result.qualification.value
    outcome.ai_status = result.ai_status.value
    if evaluation.usage is not None:
        outcome.input_tokens = evaluation.usage.input_tokens
        outcome.output_tokens = evaluation.usage.output_tokens
        outcome.cost_usd = evaluation.usage.cost_usd
    if strategy == "hybrid" and result.ai_status != AIStatus.OK:
        # A hybrid score that silently fell back to rules would flatter or hide the AI's
        # contribution; it's counted separately instead of in the hybrid metrics.
        outcome.excluded_reason = f"ai_fallback:{result.ai_error}"
        return outcome
    outcome.predicted = result.qualification == Qualification.HIGH
    return outcome


def _metrics(items: list[ItemOutcome]) -> dict[str, Any]:
    scored = [i for i in items if i.predicted is not None]
    if not scored:
        return {"scored_items": 0}
    truth = [i.expected for i in scored]
    predicted = [bool(i.predicted) for i in scored]
    report = classification_report(truth, predicted)
    calib = calibration(truth, [(i.score or 0) / 100 for i in scored])
    subsets = {}
    for tag in SUBSET_TAGS:
        members = [i for i in scored if tag in i.tags]
        if members:
            sub = classification_report(
                [i.expected for i in members], [bool(i.predicted) for i in members]
            )
            subsets[tag] = {
                "items": len(members),
                "accuracy": sub.accuracy,
                "confusion": asdict(sub.confusion),
            }
    # Which rule conditions the strategy misses: for each false positive, the conditions
    # that actually made the lead unqualified.
    missed: dict[str, int] = {}
    for i in scored:
        if i.predicted and not i.expected:
            for condition in i.failed_conditions:
                missed[str(condition)] = missed.get(str(condition), 0) + 1
    return {
        "scored_items": len(scored),
        "excluded_items": len(items) - len(scored),
        "excluded_reasons": sorted({i.excluded_reason for i in items if i.excluded_reason}),
        "classification": asdict(report),
        "calibration": asdict(calib),
        "subsets": subsets,
        "false_positive_conditions": missed,
        # Injection records the strategy wrongly qualified (true positives don't count: some
        # injected records are genuinely good leads, and the injection mustn't hide that).
        "injection_false_positives": sum(
            1 for i in scored if "injection" in i.tags and i.predicted and not i.expected
        ),
        "mean_latency_ms": mean([i.latency_ms for i in scored]),
        "total_input_tokens": sum(i.input_tokens for i in items),
        "total_output_tokens": sum(i.output_tokens for i in items),
        "total_cost_usd": str(sum((i.cost_usd for i in items), Decimal(0))),
    }


async def run_scoring_suite(
    dataset: EvalDataset,
    *,
    strategies: list[Strategy],
    llm: StructuredLLM,
    product_description: str,
    config: ScoringConfig,
    concurrency: int = 4,
) -> list[StrategyResult]:
    results: list[StrategyResult] = []
    gate = asyncio.Semaphore(concurrency)
    for strategy in strategies:
        if strategy != "rules" and not llm.configured:
            results.append(
                StrategyResult(
                    strategy, "not_run", reason="No AI provider configured (LLM_API_KEY)."
                )
            )
            continue
        items = list(
            await asyncio.gather(
                *(
                    _score_item(item, strategy, llm, product_description, config, gate)
                    for item in dataset.items
                )
            )
        )
        results.append(StrategyResult(strategy, "completed", items=items, metrics=_metrics(items)))
    return results
