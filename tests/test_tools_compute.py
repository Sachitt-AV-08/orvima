"""compute_*: an expression is maths and never code, and every answer is one JSON can carry."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from orvima import compute

TOOLS = (
    compute.math_solve,
    compute.math_simplify,
    compute.math_derivative,
    compute.math_integral,
    compute.math_plot_data,
)

ATTACKS = [
    "__import__('os').system('echo hi')",
    "__import__(os)",
    "().__class__.__bases__",
    "x.__class__",
    "x.real",
    "x .real",
    "x. real",
    "sin.__globals__",
    "lambda: 5",
    "lambda x: x",
    "'text'",
    '"text"',
    "f'{x}'",
    "[1, 2]",
    "[x for x in (1, 2)]",
    "{1: 2}",
    "x; y",
    "x := 5",
    "`x`",
    "x\\ny",
    "@x",
    "open('stolen.txt', 'w')",
    "exec('x')",
    "9^99999",
    "9**99999",
    "9**(99999)",
    "9^9^9",
    "9**(9**9)",
    "99999!",
    "factorial(99999)",
    "x" * 1001,
    "",
    "   ",
]


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.__name__)
@pytest.mark.parametrize("attack", ATTACKS)
def test_code_and_giant_numbers_are_refused(tool, attack, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    result = tool(attack)
    assert result["ok"] is False
    assert result["error"]
    assert list(tmp_path.iterdir()) == [], "the expression touched the disk"


def test_a_refused_expression_never_reaches_the_evaluator(monkeypatch):
    from sympy.parsing import sympy_parser

    def evaluated(*_a, **_k):
        raise AssertionError("the text was handed to the evaluator")

    monkeypatch.setattr(sympy_parser, "parse_expr", evaluated)
    for attack in ATTACKS:
        with pytest.raises(ValueError):
            compute._parse(attack)


def test_an_equation_is_checked_on_both_sides():
    for attack in ("x = __import__('os')", "().__class__ = x", "x = 9^99999", "x = y = 2", "x ="):
        assert compute.math_solve(attack)["ok"] is False


def test_names_of_python_functions_are_only_letters(capsys):
    """`print` is not something to call here: it is a variable called print."""
    for name in ("print", "exec", "eval", "open", "input", "globals", "breakpoint"):
        assert compute.math_simplify(f"{name}(1)") == {"ok": True, "original": f"{name}(1)", "simplified": name}
    assert capsys.readouterr().out == ""


def test_the_variable_name_cannot_reach_code_either():
    for name in ("__import__", "__builtins__", "sin", "Symbol", "x); print(1"):
        assert compute.math_solve("2x + 3 = 7", variable=name)["ok"] in (True, False)
    assert compute.math_solve("2x + 3 = 7", variable="x")["solutions"] == ["2"]


@pytest.mark.parametrize("attack", ["x1._eval_subs(x1, 2)", "x1._eval_evalf(5)", "x1._assumptions"])
def test_attributes_that_start_with_an_underscore_are_refused(attack):
    """`x.real` is refused, so `x1._real` must be: it runs a method inside the maths library."""
    with pytest.raises(ValueError):
        compute._parse(attack)


@pytest.mark.parametrize(
    "text", ["2^(5!)", "9^9999 % 7", "1000!/999!", "x^(1/(2+1))", "10^(3/0.5)", "2^(10/x)", "exp(9999)"]
)
def test_big_numbers_that_are_no_trouble_are_worked_out(text):
    assert compute.math_simplify(text)["ok"] is True


@pytest.mark.parametrize(
    "bomb",
    ["(9^9999)^9999", "factorial(9999*9999)", "gamma(99999999)", "9^(1/0.0000001)", "(3000!)!", "2^1e9",
     "binomial(99999999, 49999999)", "floor(exp(99999999))"],
)
def test_a_giant_number_in_disguise_does_not_hang_the_server(bomb):
    """In a process of its own, so that the test can stop what the tool cannot."""
    code = "import sys; from orvima import compute; print(compute.math_simplify(sys.argv[1])['ok'])"
    try:
        done = subprocess.run([sys.executable, "-c", code, bomb], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        pytest.fail(f"{bomb} was still being worked out after 10 seconds")
    assert done.stdout.strip() == "False"


@pytest.mark.parametrize(
    ("text", "variable", "answers"),
    [
        ("2x + 3 = 7", "x", {"2"}),
        ("2x + 3 == 7", "x", {"2"}),
        ("2(x + 1) = 6", "x", {"2"}),
        ("(x + 1)(x - 1)", "x", {"-1", "1"}),
        ("x^2 - 4", "x", {"-2", "2"}),
        ("x**2 = 9", "x", {"-3", "3"}),
        ("sqrt(x) = 3", "x", {"9"}),
        ("ln(x) = 1", "x", {"E"}),
        ("e^x = 1", "x", {"0"}),
        ("log(x, 2) = 3", "x", {"8"}),
        ("α^2 = 9", "α", {"-3", "3"}),
        ("2θ = 8", "θ", {"4"}),
        ("alpha + 2", "alpha", {"-2"}),
        ("theta/2 = pi", "theta", {"2*pi"}),
        ("a*x = b", "x", {"b/a"}),
        ("e + 1 = 3", "e", {"2"}),
    ],
)
def test_maths_as_people_write_it(text, variable, answers):
    result = compute.math_solve(text, variable=variable)
    assert result["ok"] is True, result
    assert set(result["solutions"]) == answers


def test_the_greek_letter_pi_is_the_number_pi():
    assert compute.math_simplify("sin(pi)")["simplified"] == "0"
    assert compute.math_simplify("sin(π)")["simplified"] == "0"


def test_functions_simplify_derive_and_integrate():
    assert compute.math_simplify("sin(x)^2 + cos(x)^2")["simplified"] == "1"
    assert compute.math_simplify("5!")["simplified"] == "120"
    assert compute.math_simplify("2^10 % 7")["simplified"] == "2"
    assert compute.math_derivative("sin(x)")["derivative"] == "cos(x)"
    assert compute.math_derivative("x^3", order=2)["derivative"] == "6*x"
    assert compute.math_derivative("e^t", variable="t")["derivative"] == "exp(t)"
    assert compute.math_integral("2x")["integral"] == "x**2"


@pytest.mark.parametrize("text", ["1/x", "sqrt(x)", "log(x)", "tan(x)", "x^999", "x^x", "5", "I*x", "oo", "1/(x-1)"])
def test_a_plot_is_valid_json(text):
    result = compute.math_plot_data(text, -2, 2, 5)
    assert result["ok"] is True, result
    again = json.loads(json.dumps(result, allow_nan=False))
    assert len(again["x"]) == len(again["y"]) == 5


def test_a_gap_in_a_graph_is_null_and_nothing_else_is():
    assert compute.math_plot_data("1/x", -2, 2, 5)["y"] == [-0.5, -1.0, None, 1.0, 0.5]
    assert compute.math_plot_data("sqrt(x)", -2, 2, 5)["y"] == [None, None, 0.0, 1.0, 1.4142]
    assert compute.math_plot_data("log(x)", 0, 1, 2)["y"] == [None, 0.0]
    assert compute.math_plot_data("3", 0, 1, 3)["y"] == [3.0, 3.0, 3.0]


def test_the_number_of_points_stays_in_bounds():
    assert len(compute.math_plot_data("x", points=0)["x"]) == 2
    assert len(compute.math_plot_data("x", points=10**9)["x"]) == 10_000


PAIRS = [
    (1, "km", "m", 1000),
    (1, "mile", "km", 1.609344),
    (1, "feet", "inches", 12),
    (1, "kg", "lb", 2.204623),
    (1, "tola", "g", 11.663804),
    (1, "quintal", "kg", 100),
    (1, "gallon", "litres", 3.785412),
    (1, "cup", "ml", 236.588236),
    (1, "hour", "minutes", 60),
    (1, "week", "days", 7),
    (1, "acre", "gaj", 4840),
    (1, "ha", "acres", 2.471054),
    (36, "km/h", "m/s", 10),
    (1, "knot", "km/h", 1.852),
    (1, "gb", "mb", 1000),
    (1, "gib", "mib", 1024),
    (1, "byte", "bits", 8),
    (1, "kwh", "kj", 3600),
    (1, "kcal", "j", 4184),
    (1, "hp", "watts", 745.699872),
    (1, "atm", "kpa", 101.325),
    (180, "degrees", "rad", 3.141593),
    (100, "c", "f", 212),
    (0, "celsius", "kelvin", 273.15),
    (0, "k", "fahrenheit", -459.67),
]


@pytest.mark.parametrize(("value", "a", "b", "answer"), PAIRS)
def test_units_both_ways(value, a, b, answer):
    there = compute.unit_convert(value, a, b)
    assert there["ok"] is True, there
    assert there["result"] == pytest.approx(answer, rel=1e-6)
    back = compute.unit_convert(there["result"], b.upper(), f" {a} ")
    assert back["result"] == pytest.approx(value, rel=1e-5, abs=1e-6)


@pytest.mark.parametrize(
    ("a", "b"), [("kg", "m"), ("m", "kg"), ("litre", "m2"), ("c", "m"), ("mb", "km"), ("j", "w"), ("min", "deg")]
)
def test_kinds_that_do_not_mix_are_refused(a, b):
    result = compute.unit_convert(1, a, b)
    assert result["ok"] is False
    assert "result" not in result
    assert a in result["error"] and b in result["error"]
    assert "km" in result["supported_units"]


def test_a_mismatch_says_what_each_unit_measures():
    assert "mass is not length" in compute.unit_convert(1, "kg", "m")["error"]
    assert compute.unit_convert(1, "smoot", "m")["ok"] is False


def test_a_tiny_result_is_not_rounded_to_nothing():
    assert compute.unit_convert(1, "nm", "km")["result"] == pytest.approx(1e-12)
    assert compute.unit_convert(1, "mm2", "km2")["result"] == pytest.approx(1e-12)


@pytest.mark.parametrize(
    ("value", "a", "b", "answer"),
    [(5, "mW", "W", 0.005), (1, "MW", "mW", 1e9), (8, "Mb", "MB", 1)],
)
def test_units_whose_capital_letter_is_the_difference(value, a, b, answer):
    """Milliwatt and megawatt differ only in a capital. A refusal is fine; a wrong number is not."""
    result = compute.unit_convert(value, a, b)
    assert result["ok"] is False or result["result"] == pytest.approx(answer), result
