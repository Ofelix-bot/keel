"""Deterministic order sizing for the entry gate (PRD STR-13).

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
Every limit is read from ``data/config.json`` and ``data/operator.json``.
Prices are ``Decimal`` and cent rounding is exact.

Library use::

    from sizing import load_config, load_operator, size_order

    result = size_order(
        config=load_config("data/config.json"),
        operator=load_operator("data/operator.json"),
        size_tier="NORMAL",
        intent_id="2026-11-20-US.SPY-BUY-1",
        symbol="US.SPY",
        ask="100.30", or_high="100.00", or_mid="99.60",
        nav="100000", nav_day_start="100000",
        gross_used="0", open_risk_usd="0", approved_risk_usd="0",
    )
    result.order  # approved_order per PRD Section 11, or None

Command line::

    python scripts/sizing.py --input order.json \
        [--config data/config.json] [--operator data/operator.json]

The command exits 0 for both ``APPROVE`` and ``SIZE_TOO_SMALL`` results, and
non-zero for unreadable or invalid input.

``binding_constraint`` is one of the Section 12 rule names ``POSITION_CAP``,
``RISK_PER_TRADE``, ``GROSS_EXPOSURE``, ``DAILY_BUDGET``, or ``OBSERVE`` when
the rollout stage or size tier forces one share.

The stop price is computed as ``entry_limit - clamp(entry_limit - or_mid,
entry_limit * stop_dist_min, entry_limit * stop_dist_max)`` before cent
rounding, so a half-cent midpoint cannot lose its tie to a division.

Rulings recorded by the Risk Manager on 2026-11-17:

1. ``size_tier = OBSERVE`` uses the ``REDUCED`` row for the minimum-position
   test; the quantity is then one share.
2. ``round_cent`` is ROUND_HALF_UP; ``floor_cent`` stays a floor; the
   opening-range midpoint is used unrounded.
3. ``binding_constraint`` is ``POSITION_CAP``, ``RISK_PER_TRADE``,
   ``GROSS_EXPOSURE``, ``DAILY_BUDGET``, or ``OBSERVE``; ties follow the
   formula order.
4. A zero risk per share is invalid input here. The gate must fail only that
   candidate (``G11``) and continue the round.
5. The command-line contract in this docstring is approved.
6. This module writes no decision-log lines; the gate writes them.
"""

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal(0)
ONE = Decimal(1)
_TIER_RANK = {"NORMAL": 0, "REDUCED": 1, "OBSERVE": 2}
_ROLLOUT_STAGES = ("OBSERVE", "FULL")
_STOP_MODES = ("SYNTHETIC", "NATIVE")
_SIZE_FLOORS = ("NORMAL", "REDUCED")

_INPUT_FIELDS = (
    "intent_id",
    "symbol",
    "ask",
    "or_high",
    "or_mid",
    "nav",
    "nav_day_start",
    "gross_used",
    "open_risk_usd",
    "approved_risk_usd",
    "size_tier",
)
_OPTIONAL_INPUT_FIELDS = ("day_pnl_usd",)


class SizingError(ValueError):
    """The input or a data file is invalid, so no order was produced."""


@dataclass(frozen=True)
class SizingResult:
    status: str
    order: dict | None
    entry_limit: Decimal
    stop_dist: Decimal
    stop_price: Decimal
    r_per_share: Decimal
    worst_case_loss_usd: Decimal
    qty_formula: int
    q_cap: Decimal
    q_risk: Decimal
    q_gross: Decimal
    q_budget: Decimal
    effective_tier: str
    binding_constraint: str


def _decimal(value, name, *, positive=False, non_negative=False):
    if isinstance(value, bool):
        raise SizingError(f"{name} must be a number")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, str):
        try:
            number = Decimal(value)
        except InvalidOperation as exc:
            raise SizingError(f"{name} is not a number") from exc
    elif isinstance(value, float):
        number = Decimal(str(value))
    else:
        raise SizingError(f"{name} must be a number")
    if not number.is_finite():
        raise SizingError(f"{name} must be finite")
    if positive and number <= ZERO:
        raise SizingError(f"{name} must be greater than zero")
    if non_negative and number < ZERO:
        raise SizingError(f"{name} must not be negative")
    return number


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise SizingError(f"{name} must be non-empty text")
    return value


def _mapping(value, name):
    if not isinstance(value, dict):
        raise SizingError(f"{name} must be an object")
    return value


def _field(mapping, key, context):
    if key not in mapping:
        raise SizingError(f"{context}.{key} is missing")
    return mapping[key]


def _enum(mapping, key, allowed, context):
    value = _text(_field(mapping, key, context), f"{context}.{key}")
    if value not in allowed:
        raise SizingError(f"{context}.{key} must be one of: " + ", ".join(allowed))
    return value


def _threshold(config, key, *, positive=False, non_negative=False):
    return _decimal(
        _field(config, key, "config"),
        f"config.{key}",
        positive=positive,
        non_negative=non_negative,
    )


def _limits(config, tier):
    limits = _mapping(_field(config, "limits", "config"), "config.limits")
    row = _mapping(_field(limits, tier, "config.limits"), f"config.limits.{tier}")
    cap_pct = _decimal(
        _field(row, "cap_pct", f"config.limits.{tier}"),
        f"config.limits.{tier}.cap_pct",
        positive=True,
    )
    risk_pct = _decimal(
        _field(row, "risk_pct", f"config.limits.{tier}"),
        f"config.limits.{tier}.risk_pct",
        positive=True,
    )
    return cap_pct, risk_pct


def floor_cent(value):
    """Round a price down to the cent."""
    return _decimal(value, "price").quantize(CENT, rounding=ROUND_FLOOR)


def round_cent(value):
    """Round a price to the nearest cent, halves up (PRD Section 3)."""
    return _decimal(value, "price").quantize(CENT, rounding=ROUND_HALF_UP)


def worst_case_loss_from_pnl(open_risk_usd, day_pnl_usd):
    """Loss the day would show if every open stop were hit now (PRD 7.2).

    ``day_pnl_usd`` is the actual signed NAV change since the day start. A
    caller that caps the sizing NAV at ``capital_base_usd`` must pass it
    separately, or realised losses disappear from the day budget.
    """
    open_risk_usd = _decimal(open_risk_usd, "open_risk_usd", non_negative=True)
    day_pnl_usd = _decimal(day_pnl_usd, "day_pnl_usd")
    loss = open_risk_usd - day_pnl_usd
    return loss if loss > ZERO else ZERO


def worst_case_loss_usd(nav, nav_day_start, open_risk_usd):
    """Loss the day would show if every open stop were hit now (PRD 7.2)."""
    nav = _decimal(nav, "nav", positive=True)
    nav_day_start = _decimal(nav_day_start, "nav_day_start", positive=True)
    return worst_case_loss_from_pnl(open_risk_usd, nav - nav_day_start)


def _effective_tier(size_tier, size_floor):
    if size_tier not in _TIER_RANK:
        raise SizingError("size_tier must be one of: " + ", ".join(_TIER_RANK))
    if size_floor not in _SIZE_FLOORS:
        raise SizingError("operator.size_floor must be one of: " + ", ".join(_SIZE_FLOORS))
    if _TIER_RANK[size_tier] >= _TIER_RANK[size_floor]:
        return size_tier
    return size_floor


def size_order(
    *,
    config,
    operator,
    size_tier,
    intent_id,
    symbol,
    ask,
    or_high,
    or_mid,
    nav,
    nav_day_start,
    gross_used,
    open_risk_usd,
    approved_risk_usd,
    day_pnl_usd=None,
):
    """Size one entry exactly as STR-13 specifies.

    Returns a ``SizingResult``. ``order`` is an ``approved_order`` object (PRD
    Section 11) on approval and ``None`` when the result is ``SIZE_TOO_SMALL``.
    Raises ``SizingError`` for invalid input. When ``day_pnl_usd`` is given it
    replaces ``nav - nav_day_start`` in the day-loss term, which a caller must
    do whenever it caps ``nav`` at the base.
    """
    config = _mapping(config, "config")
    operator = _mapping(operator, "operator")

    rollout_stage = _enum(operator, "rollout_stage", _ROLLOUT_STAGES, "operator")
    stop_mode = _enum(operator, "stop_mode", _STOP_MODES, "operator")
    size_floor = _enum(operator, "size_floor", _SIZE_FLOORS, "operator")
    account_profile = _text(
        _field(operator, "account_profile", "operator"), "operator.account_profile"
    )
    accounts = _mapping(_field(config, "accounts", "config"), "config.accounts")
    account_id = _text(
        _field(accounts, account_profile, "config.accounts"),
        f"config.accounts.{account_profile}",
    )

    symbol = _text(symbol, "symbol")
    intent_id = _text(intent_id, "intent_id")
    ask = _decimal(ask, "ask", positive=True)
    or_high = _decimal(or_high, "or_high", positive=True)
    or_mid = _decimal(or_mid, "or_mid", positive=True)
    nav = _decimal(nav, "nav", positive=True)
    nav_day_start = _decimal(nav_day_start, "nav_day_start", positive=True)
    gross_used = _decimal(gross_used, "gross_used", non_negative=True)
    open_risk_usd = _decimal(open_risk_usd, "open_risk_usd", non_negative=True)
    approved_risk_usd = _decimal(
        approved_risk_usd, "approved_risk_usd", non_negative=True
    )

    entry_buffer_pct = _threshold(config, "entry_buffer_pct", non_negative=True)
    max_chase_pct = _threshold(config, "max_chase_pct", non_negative=True)
    stop_dist_min = _threshold(config, "stop_dist_min", positive=True)
    stop_dist_max = _threshold(config, "stop_dist_max", positive=True)
    min_position_pct = _threshold(config, "min_position_pct", positive=True)
    max_gross_exposure_pct = _threshold(config, "max_gross_exposure_pct", positive=True)
    daily_loss_limit_pct = _threshold(config, "daily_loss_limit_pct", positive=True)
    synthetic_cap_multiplier = _threshold(
        config, "synthetic_cap_multiplier", positive=True
    )
    if stop_dist_max < stop_dist_min:
        raise SizingError("config.stop_dist_max must not be below config.stop_dist_min")

    entry_limit = floor_cent(
        min(ask * (ONE + entry_buffer_pct), or_high * (ONE + max_chase_pct))
    )
    if entry_limit <= ZERO:
        raise SizingError("entry limit rounds below one cent")

    distance = entry_limit - or_mid
    distance_min = entry_limit * stop_dist_min
    distance_max = entry_limit * stop_dist_max
    if distance < distance_min:
        clamped_distance = distance_min
    elif distance > distance_max:
        clamped_distance = distance_max
    else:
        clamped_distance = distance

    stop_dist = clamped_distance / entry_limit
    stop_price = round_cent(entry_limit - clamped_distance)
    if stop_price >= entry_limit:
        raise SizingError("stop price is not below the entry limit")
    r_per_share = entry_limit - stop_price

    effective_tier = _effective_tier(size_tier, size_floor)
    # config.json has no OBSERVE limits row; the strictest defined set is used
    # for the minimum-position test that precedes the one-share override.
    limit_tier = "REDUCED" if effective_tier == "OBSERVE" else effective_tier
    cap_pct, risk_pct = _limits(config, limit_tier)
    if stop_mode == "SYNTHETIC":
        cap_pct = cap_pct * synthetic_cap_multiplier

    q_cap = nav * cap_pct / entry_limit
    q_risk = nav * risk_pct / r_per_share
    q_gross = (nav * max_gross_exposure_pct - gross_used) / entry_limit
    worst_case = (
        worst_case_loss_usd(nav, nav_day_start, open_risk_usd)
        if day_pnl_usd is None
        else worst_case_loss_from_pnl(open_risk_usd, day_pnl_usd)
    )
    q_budget = (
        nav_day_start * daily_loss_limit_pct - worst_case - approved_risk_usd
    ) / r_per_share

    binding, lowest = min(
        (
            ("POSITION_CAP", q_cap),
            ("RISK_PER_TRADE", q_risk),
            ("GROSS_EXPOSURE", q_gross),
            ("DAILY_BUDGET", q_budget),
        ),
        key=lambda item: item[1],
    )
    qty_formula = int(lowest.to_integral_value(rounding=ROUND_FLOOR))

    if Decimal(qty_formula) * entry_limit < nav * min_position_pct:
        return SizingResult(
            status="SIZE_TOO_SMALL",
            order=None,
            entry_limit=entry_limit,
            stop_dist=stop_dist,
            stop_price=stop_price,
            r_per_share=r_per_share,
            worst_case_loss_usd=worst_case,
            qty_formula=qty_formula,
            q_cap=q_cap,
            q_risk=q_risk,
            q_gross=q_gross,
            q_budget=q_budget,
            effective_tier=effective_tier,
            binding_constraint=binding,
        )

    if rollout_stage == "OBSERVE" or size_tier == "OBSERVE":
        qty = 1
        binding = "OBSERVE"
    else:
        qty = qty_formula

    notional = Decimal(qty) * entry_limit
    risk_usd = Decimal(qty) * r_per_share
    order = {
        "account_id": account_id,
        "symbol": symbol,
        "side": "BUY",
        "type": "LIMIT",
        "qty": qty,
        "limit": float(entry_limit),
        "stop_price": float(stop_price),
        "intent_id": intent_id,
        "r_per_share": float(r_per_share),
        "risk_usd": float(risk_usd),
        "notional": float(notional),
        "binding_constraint": binding,
    }
    return SizingResult(
        status="APPROVE",
        order=order,
        entry_limit=entry_limit,
        stop_dist=stop_dist,
        stop_price=stop_price,
        r_per_share=r_per_share,
        worst_case_loss_usd=worst_case,
        qty_formula=qty_formula,
        q_cap=q_cap,
        q_risk=q_risk,
        q_gross=q_gross,
        q_budget=q_budget,
        effective_tier=effective_tier,
        binding_constraint=binding,
    )


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle, parse_float=Decimal)
    except OSError as exc:
        raise SizingError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SizingError(f"invalid JSON in {path}: {exc}") from exc


def load_config(path):
    data = _load_json(path)
    return _mapping(data, f"config file {path}")


def load_operator(path):
    data = _load_json(path)
    return _mapping(data, f"operator file {path}")


def load_input(path):
    data = _load_json(path)
    data = _mapping(data, f"input file {path}")
    missing = [name for name in _INPUT_FIELDS if name not in data]
    if missing:
        raise SizingError("input is missing: " + ", ".join(missing))
    unknown = sorted(set(data) - set(_INPUT_FIELDS) - set(_OPTIONAL_INPUT_FIELDS))
    if unknown:
        raise SizingError("input has unknown fields: " + ", ".join(unknown))
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="Size one entry order (PRD STR-13).")
    parser.add_argument("--input", required=True, help="order input JSON file")
    parser.add_argument("--config", default="data/config.json", help="config JSON file")
    parser.add_argument(
        "--operator", default="data/operator.json", help="operator JSON file"
    )

    try:
        args = parser.parse_args(argv)
        config = load_config(args.config)
        operator = load_operator(args.operator)
        payload = load_input(args.input)
        result = size_order(config=config, operator=operator, **payload)
    except (SizingError, OSError) as exc:
        print(f"sizing: {exc}", file=sys.stderr)
        return 2

    json.dump(
        {"result": result.status, "approved_order": result.order},
        sys.stdout,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
