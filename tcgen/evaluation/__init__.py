"""Deterministic evaluation of generated test cases against verified datasets."""

from tcgen.evaluation.engine import EvaluationResult, evaluate_cases

__all__ = ["EvaluationResult", "evaluate_cases"]
