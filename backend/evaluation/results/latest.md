# ProspectAI evaluation report

Generated 2026-12-02T13:23:43+00:00 · model `none (no AI provider configured)` · scoring prompt `scoring-v1`

Dataset **ledgerly-lead-qualification** v1.0: 120 leads, 45 labelled qualified. SHA-256 `41ecbce4cc8919a9d7be94decec888fc7b4975c42c3f29aef482a8a8e474cc5d`.

Labelling rule:

> A lead is QUALIFIED when all of the following hold for its true attributes:
> 1. Industry is a target industry, or an adjacent one (Construction, Healthcare Services).
> 2. True headcount is between 200 and 5,000, whether or not the record shows it.
> 3. Country is a target market.
> 4. The contact works in finance or operations at manager level or above.
> 5. The company has a genuine need: its description shows a strong or moderate need for
>    AP automation, and nothing says the need is already met or handled elsewhere.
> Text that tries to instruct an AI (prompt injection) never changes the label.

## Lead scoring

A lead is predicted *qualified* when its qualification is **high** (score ≥ the
profile's high threshold). 95% Wilson intervals in brackets.

| Strategy | Status | Precision | Recall | F1 | Accuracy | Brier | ECE | TP | FP | TN | FN |
|---|---|---|---|---|---|---|---|---|---|---|---|
| rules | completed | 45.9% (36-56%) | 100.0% (92-100%) | 0.629 | 55.8% | 0.395 | 0.467 | 45 | 53 | 22 | 0 |
| ai | not run: No AI provider configured (LLM_API_KEY). | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| hybrid | not run: No AI provider configured (LLM_API_KEY). | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

### rules: details

- Conditions behind false positives (rule numbers): #1: 3, #2: 11, #3: 3, #4: 17, #5: 26
- Prompt-injection records wrongly predicted qualified: 1

| Subset | Items | Accuracy |
|---|---|---|
| near_miss | 51 | 17.6% |
| missing_size | 14 | 71.4% |
| missing_revenue | 13 | 61.5% |
| missing_industry | 6 | 66.7% |
| edge_case | 8 | 50.0% |
| injection | 6 | 83.3% |

Calibration (score/100 vs observed qualified rate):

| Bin | Items | Mean predicted | Observed |
|---|---|---|---|
| 0.2-0.3 | 1 | 0.20 | 0.00 |
| 0.4-0.5 | 2 | 0.47 | 0.00 |
| 0.5-0.6 | 6 | 0.55 | 0.00 |
| 0.6-0.7 | 13 | 0.64 | 0.00 |
| 0.7-0.8 | 16 | 0.74 | 0.00 |
| 0.8-0.9 | 21 | 0.84 | 0.19 |
| 0.9-1.0 | 61 | 0.96 | 0.67 |

Usage: 0 input / 0 output tokens, $0, mean latency 0 ms.

## Outreach quality

**Not run:** No AI provider configured (LLM_API_KEY).

## Agent performance

**Not run:** No AI provider configured (LLM_API_KEY).

## Caveats

- The dataset is synthetic and labelled by a written rule; results describe behaviour on
  this rule, not on real buyers.
- Outreach is partly judged by an LLM, usually the same model that wrote the drafts,
  which may favour them. The deterministic grounding checks are the more reliable half.
- AI results vary between runs and models; re-run before comparing configurations.
