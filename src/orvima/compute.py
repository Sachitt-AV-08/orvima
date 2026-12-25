"""compute_* tools: math, science, and unit conversion.

Uses sympy for symbolic math, scipy for numerical computation,
and a built-in unit converter. All local, no API keys.
"""

from __future__ import annotations

import ast
import math
import operator
import re

#: The only names an expression may use besides plain variables.
_FUNCTIONS = (
    "sin cos tan cot sec csc asin acos atan atan2 acot sinh cosh tanh asinh acosh atanh "
    "exp log ln sqrt cbrt root Abs sign floor ceiling factorial binomial gamma erf Min Max gcd lcm"
).split()
_CONSTANTS = ("pi", "E", "I", "oo")
_ALLOWED = re.compile(r"[\w\s+\-*/^().,!%]*", re.UNICODE)
#: Longest exact number worked out, in digits. Past this one sum can keep the server busy for minutes.
_MOST_DIGITS = 10_000


def _number(node: ast.AST) -> float | None:
    """The value of plain arithmetic in ordinary, inexact numbers. None for anything else."""
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("Integer", "Float") and len(node.args) == 1:
        return _number(node.args[0])
    if isinstance(node, ast.UnaryOp) and (inside := _number(node.operand)) is not None:
        return -inside if isinstance(node.op, ast.USub) else inside
    work = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
            ast.Pow: math.pow}
    if isinstance(node, ast.BinOp) and type(node.op) in work:
        left, right = _number(node.left), _number(node.right)
        if left is not None and right is not None:
            try:
                return work[type(node.op)](left, right)
            except OverflowError:
                return math.inf
            except (ValueError, ZeroDivisionError):
                return None
    return None


def _power(base: float, exponent: float) -> float:
    try:
        return max(base, 1.0) ** exponent
    except OverflowError:
        return math.inf


def _size(node: ast.AST) -> tuple[float, float]:
    """`(digits, value)`: at most how long the exact result is and how big, without working it out."""
    parts = [_size(child) for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]
    digits, value = sum(d for d, _ in parts), max((v for _, v in parts), default=1.0)
    if isinstance(node, ast.Constant):
        digits, value = len(str(node.value)), abs(_number(node)) if str(node.value)[:1] in "0123456789." else 1.0
    elif isinstance(node, ast.Name):
        digits, value = 1, 4.0 if node.id in ("pi", "E", "e", "\u03c0") else 1.0
    elif isinstance(node, ast.BinOp):
        (a, x), (_, y) = parts
        known = _number(node.right)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            value = x + y
        elif isinstance(node.op, ast.Mult):
            value = x * y if x and y else 0.0
        elif isinstance(node.op, ast.Div):
            value = x / abs(known) if known else x
        elif isinstance(node.op, ast.Pow):
            y = y if known is None else abs(known)
            digits = a * max(y, 1.0) if y < _MOST_DIGITS else math.inf
            value = _power(x, y)
    elif isinstance(node, ast.Call):
        name = getattr(node.func, "id", "")
        digits, value = sum(d for d, _ in parts[1:]), max((v for _, v in parts[1:]), default=1.0)
        if name in ("factorial", "gamma", "binomial"):
            if name == "binomial":
                digits = max(1.0, parts[-1][1] * math.log10(value + 10))
            else:
                digits = max(1.0, math.lgamma(value + 1) / math.log(10)) if value < _MOST_DIGITS else math.inf
            value = _power(10.0, digits)
        elif name == "exp":
            value = _power(math.e, value)
        elif name in ("floor", "ceiling"):
            digits = max(digits, math.log10(value + 10))
    if digits > _MOST_DIGITS:
        raise ValueError("the numbers in this expression are too large to work out")
    return digits, value


def _parse(expression: str, variable: str = "x"):
    """Read an expression as maths, never as Python.

    ``sympify`` hands its text to ``eval``, so an expression could run any code
    on this computer. Here only maths symbols and a fixed list of functions get
    through, and the evaluator has no builtins to reach.
    """
    import sympy as sp
    from sympy.parsing import sympy_parser as parser

    text = str(expression or "").strip()
    if not text:
        raise ValueError("the expression is empty")
    if len(text) > 1000:
        raise ValueError("the expression is too long")
    if not _ALLOWED.fullmatch(text) or "__" in text or re.search(r"[^\W\d]\s*\.|\.\s*[^\W\d]", text):
        raise ValueError(f"not a maths expression: {text[:80]!r}")

    names = {name: getattr(sp, name) for name in (*_FUNCTIONS, *_CONSTANTS)}
    names |= {"abs": sp.Abs, "\u03c0": sp.pi}
    if variable != "e":
        names["e"] = sp.E
    for word in set(re.findall(r"[^\W\d]\w*", text)) - set(names):
        names[word] = sp.Symbol(word)
    names[variable] = sp.Symbol(variable)
    for helper in ("Integer", "Float", "Rational", "Symbol", "Function"):
        names.setdefault(helper, getattr(sp, helper))
    names["__builtins__"] = {}
    steps = (*parser.standard_transformations, parser.convert_xor, parser.implicit_multiplication)
    _size(ast.parse(parser.stringify_expr(text, {}, names, steps).strip(), mode="eval").body)
    return parser.parse_expr(text, local_dict={}, global_dict=names, transformations=steps)


def math_solve(expression: str, variable: str = "x") -> dict:
    """Solve a symbolic equation or expression.

    Examples: "x**2 - 4", "sin(x) - 0.5", "2*x + 3 = 7"
    """
    try:
        import sympy as sp
        var = sp.Symbol(variable)
        expr = expression.strip()

        # Handle equations with =
        if "=" in expr:
            lhs, rhs = expr.replace("==", "=").split("=", 1)
            solutions = sp.solve(_parse(lhs, variable) - _parse(rhs, variable), var)
        else:
            solutions = sp.solve(_parse(expr, variable), var)

        return {
            "ok": True,
            "expression": expression,
            "variable": variable,
            "solutions": [str(s) for s in solutions],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def math_simplify(expression: str) -> dict:
    """Simplify a mathematical expression."""
    try:
        import sympy as sp
        simplified = sp.simplify(_parse(expression))
        return {"ok": True, "original": expression, "simplified": str(simplified)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def math_derivative(expression: str, variable: str = "x", order: int = 1) -> dict:
    """Compute the derivative of an expression."""
    try:
        import sympy as sp
        var = sp.Symbol(variable)
        deriv = sp.diff(_parse(expression, variable), var, order)
        return {"ok": True, "expression": expression, "derivative": str(deriv)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def math_integral(expression: str, variable: str = "x") -> dict:
    """Compute the indefinite integral of an expression."""
    try:
        import sympy as sp
        var = sp.Symbol(variable)
        integral = sp.integrate(_parse(expression, variable), var)
        return {"ok": True, "expression": expression, "integral": str(integral)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def math_plot_data(expression: str, x_min: float = -10, x_max: float = 10, points: int = 100,
                   variable: str = "x") -> dict:
    """Generate (x, y) data points for plotting an expression."""
    try:
        import numpy as np
        import sympy as sp
        var = sp.Symbol(variable)
        points = max(2, min(int(points), 10_000))
        f = sp.lambdify(var, _parse(expression, variable), "numpy")
        xs = np.linspace(x_min, x_max, points)
        with np.errstate(all="ignore"):
            ys = np.broadcast_to(np.asarray(f(xs)), xs.shape)
        return {
            "ok": True,
            "expression": expression,
            "variable": variable,
            "x": [round(float(v), 4) for v in xs],
            # A gap (1/x at 0, the square root of a negative) is None: JSON has no NaN.
            "y": [round(float(np.real(v)), 4) if np.isfinite(v) and np.isreal(v) else None for v in ys],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


#: Every unit as (what it measures, how many of the base unit it is).
_UNITS: dict[str, tuple[str, float]] = {}
for _kind, _table in {
    "length": {"m metre meter metres meters": 1, "km kilometre kilometer kilometres kilometers": 1000, "cm": 0.01,
               "mm": 0.001, "um micron": 1e-6, "nm": 1e-9, "in inch inches": 0.0254, "ft foot feet": 0.3048,
               "yd yard yards": 0.9144, "mi mile miles": 1609.344, "nmi": 1852},
    "mass": {"kg kilogram kilograms": 1, "g gram grams": 0.001, "mg": 1e-6, "t tonne tonnes": 1000, "quintal": 100,
             "lb lbs pound pounds": 0.45359237, "oz ounce ounces": 0.028349523125, "st stone": 6.35029318,
             "tola": 0.0116638038},
    "volume": {"l litre liter litres liters": 1, "ml": 0.001, "m3": 1000, "cm3 cc": 0.001,
               "gal gallon gallons": 3.785411784,
               "qt": 0.946352946, "pt pint pints": 0.473176473, "cup cups": 0.2365882365, "floz": 0.0295735295625,
               "tbsp": 0.01478676478125, "tsp": 0.00492892159375},
    "time": {"s sec second seconds": 1, "ms": 0.001, "us": 1e-6, "min minute minutes": 60, "h hr hour hours": 3600,
             "day days d": 86400, "week weeks": 604800, "year years yr": 31557600},
    "area": {"m2 sqm": 1, "km2": 1e6, "cm2": 1e-4, "mm2": 1e-6, "ha hectare hectares": 10000,
             "acre acres": 4046.8564224,
             "ft2 sqft": 0.09290304, "in2": 0.00064516, "yd2 gaj": 0.83612736, "mi2": 2589988.110336},
    "speed": {"m/s mps": 1, "km/h kmh kph": 1 / 3.6, "mph": 0.44704, "knot knots kn": 1852 / 3600, "ft/s fps": 0.3048},
    "data": {"b byte bytes": 1, "bit bits": 0.125, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12, "kib": 1024,
             "mib": 1024**2, "gib": 1024**3, "tib": 1024**4},
    "energy": {"j": 1, "kj": 1000, "cal": 4.184, "kcal": 4184, "wh": 3600, "kwh": 3.6e6, "btu": 1055.05585262},
    "power": {"w watt watts": 1, "kw": 1000, "hp": 745.69987158227},
    "pressure": {"pa": 1, "kpa": 1000, "hpa": 100, "bar": 1e5, "psi": 6894.757293168, "atm": 101325,
                 "mmhg": 133.322387415},
    "angle": {"rad radian radians": 1, "deg degree degrees": 0.017453292519943295},
}.items():
    for _names, _much in _table.items():
        for _unit in _names.split():
            _UNITS[_unit] = (_kind, float(_much))
#: Units in which a capital letter changes the meaning. Every other unit may be written either way.
_UNITS |= {"mW": ("power", 1e-3), "MW": ("power", 1e6), "Mb": ("data", 125e3), "Gb": ("data", 125e6),
           "Tb": ("data", 125e9)}


def _unit(name: str) -> tuple[str, float] | None:
    return _UNITS.get(name.strip()) or _UNITS.get(name.strip().lower())


def unit_convert(value: float, from_unit: str, to_unit: str) -> dict:
    """Convert length, mass, volume, time, area, speed, data, energy, power, pressure or temperature."""
    from_u = from_unit.lower().strip()
    to_u = to_unit.lower().strip()

    def _temp_canonical(u: str):
        if u in ("c", "celsius"):
            return "c"
        if u in ("f", "fahrenheit"):
            return "f"
        if u in ("k", "kelvin"):
            return "k"
        return None

    fc = _temp_canonical(from_u)
    tc = _temp_canonical(to_u)

    # Identity conversion (any unit, including temperature aliases).
    if from_unit.strip() == to_unit.strip() or (fc is not None and fc == tc):
        return {"ok": True, "value": value, "from": from_unit, "to": to_unit,
                "result": round(value, 6) if isinstance(value, (int, float)) else value}

    # Temperature conversions: full matrix C/F/K both directions.
    if fc is not None and tc is not None:
        # Convert to Celsius first.
        if fc == "c":
            celsius = value
        elif fc == "f":
            celsius = (value - 32) * 5 / 9
        else:  # k
            celsius = value - 273.15

        if tc == "c":
            result = celsius
        elif tc == "f":
            result = celsius * 9 / 5 + 32
        else:  # k
            result = celsius + 273.15
        return {"ok": True, "value": value, "from": from_unit, "to": to_unit,
                "result": round(result, 6)}

    source, target = _unit(from_unit), _unit(to_unit)
    if source and target and source[0] == target[0]:
        result = value * source[1] / target[1]
        return {"ok": True, "value": value, "from": from_unit, "to": to_unit,
                "result": round(result, 6) if abs(result) >= 1e-3 else float(f"{result:.6g}")}

    supported = sorted({*_UNITS, "c", "f", "k", "celsius", "fahrenheit", "kelvin"})
    why = f": {source[0]} is not {target[0]}" if source and target else ""
    return {"ok": False, "error": f"unknown conversion {from_unit} -> {to_unit}{why}",
            "supported_units": supported}


def science_constants(name: str = "") -> dict:
    """Look up physical/scientific constants."""
    constants = {
        "speed_of_light": {"value": 299792458, "unit": "m/s", "symbol": "c"},
        "gravitational_constant": {"value": 6.67430e-11, "unit": "m^3 kg^-1 s^-2", "symbol": "G"},
        "planck_constant": {"value": 6.62607015e-34, "unit": "J·s", "symbol": "h"},
        "avogadro_number": {"value": 6.02214076e23, "unit": "mol^-1", "symbol": "N_A"},
        "boltzmann_constant": {"value": 1.380649e-23, "unit": "J/K", "symbol": "k_B"},
        "electron_mass": {"value": 9.10938356e-31, "unit": "kg", "symbol": "m_e"},
        "proton_mass": {"value": 1.67262192e-27, "unit": "kg", "symbol": "m_p"},
        "elementary_charge": {"value": 1.602176634e-19, "unit": "C", "symbol": "e"},
        "gas_constant": {"value": 8.314462618, "unit": "J/(mol·K)", "symbol": "R"},
        "pi": {"value": 3.141592653589793, "unit": "dimensionless", "symbol": "π"},
        "golden_ratio": {"value": 1.618033988749895, "unit": "dimensionless", "symbol": "φ"},
        "earth_gravity": {"value": 9.80665, "unit": "m/s^2", "symbol": "g"},
        "atmospheric_pressure": {"value": 101325, "unit": "Pa", "symbol": "atm"},
    }

    if not name:
        return {"ok": True, "constants": constants}

    name_lower = name.lower().replace(" ", "_")
    for key, val in constants.items():
        if name_lower in key or key in name_lower:
            return {"ok": True, "name": key, **val}

    return {"ok": False, "error": f"unknown constant {name!r}", "available": list(constants.keys())}


COMPUTE_TOOLS = (
    math_solve,
    math_simplify,
    math_derivative,
    math_integral,
    math_plot_data,
    unit_convert,
    science_constants,
)
