"""Score formulas are data from a race file; they must not be code.

A race file is shared between organizers, and the score formula is a setting
inside it. Evaluated with `eval`, that setting ran any Python the file carried.
These tests pin the arithmetic surface that remains and the call site that has
to use it.
"""
import pytest

from sportorg.models.result.score_calculation import ScoreCalculation, safe_eval_formula


class _Race:
    """The two settings `ScoreCalculation` reads, and nothing else."""

    def __init__(self, formula):
        self._settings = {"scores_mode": "formula", "scores_formula": formula}

    def get_setting(self, key, default=None):
        return self._settings.get(key, default)


def _calculation(formula):
    return ScoreCalculation(_Race(formula))


def test_arithmetic_formula_matches_the_default_shape():
    result = safe_eval_formula(
        "200 - 100 * time / leader", {"leader": 1000, "time": 500}
    )
    assert result == 150.0


def test_exponentiation_and_unary_minus_are_allowed():
    assert safe_eval_formula("-time + 2 ** 3", {"leader": 10, "time": 4}) == 4


def test_code_execution_is_refused():
    with pytest.raises(ValueError):
        safe_eval_formula("__import__('os').system('true')", {"leader": 1, "time": 1})


def test_attribute_access_is_refused():
    with pytest.raises(ValueError):
        safe_eval_formula("time.__class__", {"leader": 1, "time": 1})


def test_unknown_name_is_refused():
    with pytest.raises(ValueError):
        safe_eval_formula("leader + secret", {"leader": 1, "time": 1})


def test_comprehension_is_refused():
    with pytest.raises(ValueError):
        safe_eval_formula("[x for x in (1, 2)]", {"leader": 1, "time": 1})


def test_conditional_and_comparison_formulas_still_work():
    names = {"leader": 1000, "time": 500}
    assert safe_eval_formula("0 if time > leader else 100", names) == 100
    assert safe_eval_formula("100 if time <= leader and leader else 0", names) == 100


def test_the_exponent_is_capped():
    with pytest.raises(ValueError):
        safe_eval_formula("2 ** 1000000", {"leader": 1, "time": 1})


def test_a_hostile_formula_scores_zero_and_latches_the_failure():
    calculation = _calculation("__import__('os').system('true')")

    assert calculation.get_scores_by_formula(1000, 500) == 0
    assert calculation.wrong_formula is True


def test_a_legitimate_formula_still_scores_through_the_call_site():
    calculation = _calculation("200 - 100 * time / leader")

    assert calculation.get_scores_by_formula(1000, 500) == 150.0
    assert calculation.wrong_formula is False
