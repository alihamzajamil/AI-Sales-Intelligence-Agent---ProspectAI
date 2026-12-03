"""Evaluation harness mechanics, with scripted models. These check the measuring
instrument, not the AI: results from scripted answers say nothing about real quality."""

import json
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.ai.errors import LLMUnavailableError
from app.ai.provider import CompletionRequest
from app.ai.structured import StructuredLLM
from app.core.config import Settings
from app.db.seed.catalog import DEFAULT_PLAYBOOK, DEFAULT_SCORING_CONFIG, PRODUCT_DESCRIPTION
from app.models import SalesPlaybook
from app.schemas.scoring import ScoringConfig
from evaluation.dataset import EvalDataset, load_dataset
from evaluation.report import render_markdown
from evaluation.run import _strategies
from evaluation.suites.outreach import run_outreach_suite
from evaluation.suites.scoring import run_scoring_suite
from tests.fakes import SchemaRoutedProvider
from tests.outreach_helpers import draft_json
from tests.scoring_helpers import assessment_json

DATASET = Path(__file__).resolve().parents[3] / "datasets" / "leads.json"
CONFIG = ScoringConfig.model_validate(DEFAULT_SCORING_CONFIG)


@pytest.fixture(scope="module")
def dataset() -> EvalDataset:
    full, _ = load_dataset(DATASET)
    return full.model_copy(update={"items": full.items[:12]})


@pytest.fixture
def configured(settings: Settings) -> Settings:
    return settings.model_copy(update={"llm_api_key": SecretStr("k"), "llm_max_repair_attempts": 0})


async def test_rules_baseline_runs_without_a_provider(
    dataset: EvalDataset, settings: Settings
) -> None:
    results = await run_scoring_suite(
        dataset,
        strategies=["rules", "ai", "hybrid"],
        llm=StructuredLLM(None, settings),
        product_description=PRODUCT_DESCRIPTION,
        config=CONFIG,
    )

    rules, ai, hybrid = results
    assert rules.status == "completed" and rules.metrics["scored_items"] == 12
    cm = rules.metrics["classification"]["confusion"]
    assert cm["tp"] + cm["fp"] + cm["tn"] + cm["fn"] == 12
    # Without a provider the AI strategies are reported as not run, never estimated.
    assert (ai.status, hybrid.status) == ("not_run", "not_run")
    assert ai.items == [] and ai.metrics == {}


async def test_hybrid_fallbacks_are_excluded_from_hybrid_metrics(
    dataset: EvalDataset, configured: Settings
) -> None:
    calls = {"n": 0}

    def sometimes_down(_: CompletionRequest) -> str | Exception:
        calls["n"] += 1
        return (
            LLMUnavailableError("down")
            if calls["n"] % 3 == 0
            else assessment_json("strong", "strong")
        )

    provider = SchemaRoutedProvider({"LeadAssessment": sometimes_down})
    (hybrid,) = await run_scoring_suite(
        dataset,
        strategies=["hybrid"],
        llm=StructuredLLM(provider, configured),
        product_description=PRODUCT_DESCRIPTION,
        config=CONFIG,
        concurrency=1,
    )

    assert hybrid.metrics["excluded_items"] == 4
    assert hybrid.metrics["scored_items"] == 8
    assert hybrid.metrics["excluded_reasons"] == ["ai_fallback:llm_unavailable"]
    assert hybrid.metrics["total_input_tokens"] == 8 * 500


async def test_ai_only_errors_are_excluded_not_counted_as_negatives(
    dataset: EvalDataset, configured: Settings
) -> None:
    provider = SchemaRoutedProvider({"HolisticScore": lambda _: LLMUnavailableError("down")})
    (ai,) = await run_scoring_suite(
        dataset,
        strategies=["ai"],
        llm=StructuredLLM(provider, configured),
        product_description=PRODUCT_DESCRIPTION,
        config=CONFIG,
    )
    assert ai.metrics == {"scored_items": 0}


async def test_outreach_suite_combines_grounding_and_judge(
    dataset: EvalDataset, configured: Settings
) -> None:
    judge = json.dumps(
        {
            "personalization_relevance": 4,
            "factual_consistency": 5,
            "completeness": 4,
            "tone_consistency": 3,
        }
    )
    provider = SchemaRoutedProvider(
        {"DraftOutput": lambda _: draft_json(), "JudgeScores": lambda _: judge}
    )

    result = await run_outreach_suite(
        dataset,
        llm=StructuredLLM(provider, configured),
        playbook=SalesPlaybook(**DEFAULT_PLAYBOOK, is_default=True),
        sample=3,
    )

    qualified = sum(i.label.qualified for i in dataset.items)
    assert result.status == "completed"
    assert result.metrics["drafts"] == min(3, qualified)  # only qualified leads get drafts
    assert result.metrics["llm_judge"]["factual_consistency"] == 5.0
    # The scripted email cites the "invoice volume doubled" fact, so it is grounded exactly
    # for the leads whose description really says that, and ungrounded for the others.
    targets = [i for i in dataset.items if i.label.qualified][:3]
    supported = [
        i
        for i in targets
        if "Invoice volume has roughly doubled since 2024" in i.company.description
    ]
    assert result.metrics["deterministic"]["grounded_rate"] == len(supported) / len(targets)


async def test_outreach_suite_does_not_run_without_a_provider(
    dataset: EvalDataset, settings: Settings
) -> None:
    result = await run_outreach_suite(
        dataset,
        llm=StructuredLLM(None, settings),
        playbook=SalesPlaybook(**DEFAULT_PLAYBOOK),
        sample=3,
    )
    assert result.status == "not_run" and result.drafts == []


def test_unknown_strategies_are_rejected() -> None:
    assert _strategies("rules, hybrid") == ["rules", "hybrid"]
    with pytest.raises(SystemExit, match="hybird"):
        _strategies("rules,hybird")


def test_report_shows_not_run_suites_without_numbers() -> None:
    report = {
        "meta": {
            "generated_at": "2026-12-02T00:00:00+00:00",
            "model": None,
            "scoring_prompt_version": "v1",
        },
        "dataset": {
            "name": "d",
            "version": "1",
            "items": 1,
            "qualified": 1,
            "sha256": "x",
            "labelling_rule": "rule",
        },
        "suites": {
            "scoring": [
                {"strategy": "ai", "status": "not_run", "reason": "No AI provider", "metrics": {}}
            ],
            "outreach": {"status": "not_run", "reason": "No AI provider", "metrics": {}},
            "agent": None,
        },
    }

    markdown = render_markdown(report)

    assert "| ai | not run: No AI provider |" in markdown
    assert "**Not run:** No AI provider" in markdown
    assert "Not requested in this run." in markdown
    assert "%" not in markdown.split("## Lead scoring")[1].split("## Outreach")[0].replace(
        "95%", ""
    )
