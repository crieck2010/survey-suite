"""Linear unit validation and exact-rational conversion (Decision D5, RULED 2026-12-20).

Default for new projects is International Foot (`ift`, exact `0.3048 m`).
U.S. Survey Foot (`sft`, exact `1200/3937 m`) is retained strictly for legacy records.
Bare `"ft"` is rejected at every boundary with `SurveyInputError("UNIT_TAG_REQUIRED")`.
"""

from __future__ import annotations

from decimal import Decimal, getcontext
from fractions import Fraction

from survey_agent.errors import SurveyInputError

# Exact definitions per NIST/NOAA (85 FR 62698)
IFT_TO_METERS: Fraction = Fraction(3048, 10000)       # 0.3048 m exact
SFT_TO_METERS: Fraction = Fraction(1200, 3937)        # 1200/3937 m exact
M_TO_METERS: Fraction = Fraction(1, 1)                # 1 m exact

ALLOWED_LINEAR_UNITS: frozenset[str] = frozenset({"ift", "sft", "m"})

_TO_METERS: dict[str, Fraction] = {
    "ift": IFT_TO_METERS,
    "sft": SFT_TO_METERS,
    "m": M_TO_METERS,
}


def validate_linear_unit(unit: str | None, *, phase: str = "F1") -> str:
    """Validate an explicit linear unit tag (`"ift"`, `"sft"`, or `"m"`).

    Rejects `None`, empty strings, bare `"ft"`, and unknown unit strings with
    `SurveyInputError(code="UNIT_TAG_REQUIRED")`.
    """
    if not isinstance(unit, str):
        raise SurveyInputError(
            code="UNIT_TAG_REQUIRED",
            phase=phase,
            what_happened=f"Missing linear unit tag (got {type(unit).__name__}).",
            why_it_matters=(
                "Silent foot defaults risk a 2 ppm error between International Foot "
                "(ift) and legacy U.S. Survey Foot (sft)."
            ),
            recommended_action='Specify one of "ift", "sft", or "m" explicitly.',
        )
    normalized = unit.strip().lower()
    if normalized not in ALLOWED_LINEAR_UNITS:
        raise SurveyInputError(
            code="UNIT_TAG_REQUIRED",
            phase=phase,
            what_happened=f'Invalid or ambiguous linear unit tag "{unit}".',
            why_it_matters=(
                'Bare "ft" and unrecognized unit tags can cause a 2 ppm horizontal '
                "error across state plane coordinates (Decision D5 / 85 FR 62698)."
            ),
            recommended_action='Replace with an explicit tag: "ift", "sft", or "m".',
        )
    return normalized


def convert_linear(
    value: str | int | Decimal | Fraction,
    from_unit: str,
    to_unit: str,
    *,
    phase: str = "F1",
    decimal_places: int | None = None,
) -> Fraction | str:
    """Convert a linear measurement exactly between `ift`, `sft`, and `m`.

    Accepts exact inputs (`str`, `int`, `Decimal`, `Fraction`) to avoid binary
    floating-point rounding drift. Returns an exact `Fraction` when
    `decimal_places` is `None`, or a fixed-decimal string rounded half-up to
    `decimal_places` digits when specified.
    """
    src = validate_linear_unit(from_unit, phase=phase)
    dst = validate_linear_unit(to_unit, phase=phase)

    if isinstance(value, float):
        raise SurveyInputError(
            code="UNIT_TAG_REQUIRED",
            phase=phase,
            what_happened="Float input rejected in exact linear conversion.",
            why_it_matters=(
                "Binary floats can introduce representation error in evidentiary "
                "distance conversions."
            ),
            recommended_action="Pass a decimal string, int, Decimal, or Fraction.",
        )

    frac_val = Fraction(value)
    exact_result = frac_val * _TO_METERS[src] / _TO_METERS[dst]
    if decimal_places is None:
        return exact_result

    getcontext().prec = max(50, decimal_places + 25)
    dec_val = Decimal(exact_result.numerator) / Decimal(exact_result.denominator)
    quant = Decimal(10) ** (-decimal_places)
    return str(dec_val.quantize(quant))


def adapt_legacy_unit(unit: str | None, *, phase: str = "F1") -> str:
    """Explicit legacy adapter mapping `"ftUS"` to canonical `"sft"` (Decision D29).

    Bare `"ft"` and any other ambiguous or unknown unit string are still
    rejected with `SurveyInputError(code="UNIT_TAG_REQUIRED")`. Canonical
    tokens (`"ift"`, `"sft"`, `"m"`) pass through unchanged.
    """
    if isinstance(unit, str) and unit.strip().lower() == "ftus":
        return "sft"
    return validate_linear_unit(unit, phase=phase)
