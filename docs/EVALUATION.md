# Phase 3 evaluation framework

The bundled `data/evaluation/phase3_v1.json` dataset is a manually authored
evaluation fixture. It contains requirements from banking, e-commerce,
authentication, student management, healthcare, and booking systems, including
functional, non-functional, positive, negative, boundary, edge, and ambiguous
examples. Expected cases were written from the requirement statements and
reviewed by a human; generator or AI output is never used to create ground truth.

The evaluator matches cases only within the same requirement ID. It then uses
deterministic token overlap across title, steps, and expected result, plus category
and outcome-polarity bonuses. A score of 0.35 or higher is a match. This is an
explainable lexical intent heuristic, not a claim of human-level semantic
understanding. Repeated exact `(requirement_id, steps, test_data)` signatures are
reported as redundant.

Metrics are calculated as follows:

- Precision = true positives / generated cases.
- Recall = true positives / verified expected cases.
- F1 = harmonic mean of precision and recall; zero when both denominators are zero.
- Requirement coverage = requirements with a matched case / dataset requirements.
- Duplicate rate = redundant exact cases / generated cases.
- Category coverage = matched expected cases in each category / expected cases in that category.

The API evaluates the deterministic algorithmic generator against the approved
dataset. Results are stored in the separate SQLite `evaluation_runs` table and are
scoped to the authenticated user. They do not modify `projects` or production
test-case data. Scores describe this fixture and should not be presented as
production accuracy without a larger independently reviewed dataset.

Run the tests with:

```powershell
python -m pytest tests/test_evaluation.py -v
python -m pytest -v
```
