import ast
import logging

from sportorg.common.otime import OTime
from typing import Optional

from sportorg.models.memory import RaceType, Result
from sportorg.models.result.result_calculation import (
    RaceCalculationContext,
    ResultCalculation,
)
from sportorg.models.start.relay import get_team_result


# A score formula is a competition setting, and a race file is a document that
# travels between organizers. `eval` of that setting turned any shared race file
# into code execution on the machine that opened it, so the formula is compiled as
# an expression and only arithmetic over its two inputs is allowed.
_BINARY_OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a**b,
}
_UNARY_OPS = {ast.UAdd: lambda a: +a, ast.USub: lambda a: -a}
_COMPARE_OPS = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
}
_MAX_EXPONENT = 64


def _evaluate(node: ast.AST, names: dict) -> object:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body, names)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("formula constants must be numbers")
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ValueError(f"unknown name in formula: {node.id}")
        return names[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_evaluate(node.operand, names))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
        left = _evaluate(node.left, names)
        right = _evaluate(node.right, names)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ValueError(f"exponent above {_MAX_EXPONENT}")
        return _BINARY_OPS[type(node.op)](left, right)
    if isinstance(node, ast.Compare) and all(
        type(op) in _COMPARE_OPS for op in node.ops
    ):
        values = [_evaluate(node.left, names)]
        values += [_evaluate(comp, names) for comp in node.comparators]
        return all(
            _COMPARE_OPS[type(op)](values[i], values[i + 1])
            for i, op in enumerate(node.ops)
        )
    if isinstance(node, ast.IfExp):
        if _evaluate(node.test, names):
            return _evaluate(node.body, names)
        return _evaluate(node.orelse, names)
    if isinstance(node, ast.BoolOp):
        value = _evaluate(node.values[0], names)
        for item in node.values[1:]:
            if isinstance(node.op, ast.And) and not value:
                return value
            if isinstance(node.op, ast.Or) and value:
                return value
            value = _evaluate(item, names)
        return value
    raise ValueError(f"unsupported formula element: {type(node).__name__}")


def safe_eval_formula(formula: str, names: dict) -> object:
    """Evaluate an arithmetic score formula without executing code.

    The formula may use arithmetic, including exponentiation capped at 64, comparisons,
    conditional expressions and boolean operators, over numbers and the two names
    `leader` and `time`, which are millisecond integers. Anything else — a call, an
    attribute, a subscript, a comprehension, an import — raises ValueError, and a
    formula that does not parse raises SyntaxError; the caller already treats either
    as a wrong formula. Formulas that called builtins (`min`, `max`, `abs`, `round`)
    were valid under eval and are refused here; that trade is recorded in the pull
    request.
    """
    tree = ast.parse(str(formula), mode="eval")
    return _evaluate(tree, names)


class ScoreCalculation:
    def __init__(self, r, shared: Optional[RaceCalculationContext] = None):
        self.race = r
        self._calculation = ResultCalculation(r, shared)
        self._leader_times = shared._group_leader_times if shared is not None else {}
        self.formula = None
        self.wrong_formula = False
        if self.race.get_setting("scores_mode", "off") == "formula":
            self.formula = str(self.race.get_setting("scores_formula", "0"))

    def get_scores_by_formula(self, leader, time):
        if self.formula and not self.wrong_formula:
            try:
                value = safe_eval_formula(
                    self.formula, {"leader": leader, "time": time}
                )
                return max(value, 0)
            except Exception as e:
                logging.error(str(e))
                self.wrong_formula = True
        return 0

    def calculate_scores(self):
        for i in self.race.results:
            self.calculate_scores_result(i)

    def calculate_scores_result(self, result):
        if isinstance(result, Result) and result.person and result.person.group:
            place = int(result.place)
            if self.race.get_type(
                result.person.group
            ) == RaceType.RELAY and get_team_result(result.person) == OTime(0):
                place = 0
            if place > 0:
                scores_type = self.race.get_setting("scores_mode", "off")
                if scores_type == "array":
                    scores_array = str(
                        self.race.get_setting("scores_array", "0")
                    ).split(",")
                    if len(scores_array):
                        if place > len(scores_array):
                            if scores_array[-1].isdigit():
                                result.scores = int(scores_array[-1])
                        else:
                            if scores_array[place - 1].isdigit():
                                result.scores = int(scores_array[place - 1])
                    else:
                        result.scores = 0
                elif scores_type == "formula":
                    if self.race.get_type(result.person.group) == RaceType.RELAY:
                        time_value = get_team_result(result.person).to_msec()
                    else:
                        time_value = result.get_result_otime().to_msec()
                    leader_time = self.get_leader_time(result)
                    if leader_time:
                        leader_time_value = leader_time.to_msec()
                    else:
                        leader_time_value = 1000
                    result.scores = self.get_scores_by_formula(
                        leader_time_value, time_value
                    )
            else:
                result.scores = 0

    def get_leader_time(self, result):
        # find leader time in group
        if result and isinstance(result, Result):
            if result.person and result.person.group:
                group = result.person.group
                if group in self._leader_times:
                    return self._leader_times[group]
                results = self._calculation.get_group_finishes(group)
                best_time = None
                for cur_result in results:
                    if not cur_result.is_status_ok():
                        continue
                    if self.race.get_type(group) == RaceType.RELAY:
                        cur_time = get_team_result(cur_result.person)
                    else:
                        cur_time = cur_result.get_result_otime()
                    if not best_time or cur_time < best_time:
                        if cur_time > OTime(0):
                            best_time = cur_time
                self._leader_times[group] = best_time
                return best_time
        return None

    def get_group_team_results(self, group, team):
        ret = []
        for result in self.race.results:
            if result.person and result.person.group == group:
                if result.person.organization == team:
                    ret.append(result)
        return ret

    def get_group_region_results(self, group, region):
        ret = []
        for result in self.race.results:
            if result.person and result.person.group == group:
                if (
                    self.get_region_for_organization(result.person.organization)
                    == region
                ):
                    ret.append(result)
        return ret

    @staticmethod
    def get_region_for_organization(org):
        if org and org.region:
            return org.region
        return None

    def get_all_regions(self):
        ret = []
        for i in self.race.organizations:
            region = self.get_region_for_organization(i)
            if region and region not in ret:
                ret.append(region)
        return ret
