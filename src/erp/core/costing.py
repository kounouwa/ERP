from decimal import Decimal, ROUND_HALF_UP


def labor_cost(hours, hourly_rate):
    """Return approved hours times the applicable rate, rounded to cents."""
    amount = Decimal(str(hours)) * Decimal(str(hourly_rate))
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def budget_variance(actual, budget):
    actual = Decimal(str(actual))
    budget = Decimal(str(budget))
    if budget == 0:
        return {"amount": actual, "rate": None, "no_budget_baseline": True}
    return {
        "amount": (actual - budget).quantize(Decimal("0.01")),
        "rate": (actual - budget) / budget,
        "no_budget_baseline": False,
    }
