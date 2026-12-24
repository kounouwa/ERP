import re
from dataclasses import dataclass

from django.apps import apps
from django.db import IntegrityError, transaction


@dataclass(frozen=True)
class NumberRule:
    key: str
    prefix: str
    width: int
    model: str
    field: str


NUMBER_RULES = {
    "company": NumberRule("company", "CO-", 4, "Company", "code"),
    "department": NumberRule("department", "DP-", 4, "Department", "code"),
    "position": NumberRule("position", "PS-", 4, "Position", "code"),
    "cost-center": NumberRule("cost-center", "CC-", 4, "CostCenter", "code"),
    "expense-category": NumberRule("expense-category", "EC-", 4, "ExpenseCategory", "code"),
    "staff": NumberRule("staff", "EMP-", 4, "StaffProfile", "employee_code"),
    "project": NumberRule("project", "PRJ-", 4, "Project", "code"),
    "allocation-rule": NumberRule("allocation-rule", "AR-", 4, "AllocationRule", "code"),
    "allocation": NumberRule("allocation", "AL-", 6, "Allocation", "reference"),
}


def format_number(key, value):
    rule = NUMBER_RULES[key]
    return f"{rule.prefix}{value:0{rule.width}d}"


def _existing_model():
    from .models import NumberSequence
    return NumberSequence


def _locked_sequence(key):
    NumberSequence = _existing_model()
    if not NumberSequence.objects.filter(key=key).exists():
        try:
            with transaction.atomic():
                NumberSequence.objects.create(key=key, value=0)
        except IntegrityError:
            pass
    return NumberSequence.objects.select_for_update().get(key=key)


def _code_in_use(key, candidate):
    rule = NUMBER_RULES[key]
    return apps.get_model("operations", rule.model).objects.filter(**{rule.field: candidate}).exists()


def _next_available(key, start):
    rule = NUMBER_RULES[key]
    value = max(int(start), 0)
    while True:
        value += 1
        candidate = format_number(key, value)
        if not _code_in_use(key, candidate):
            return value, candidate


def next_number(key):
    """Allocate the next zero-padded code and persist its sequence atomically."""
    rule = NUMBER_RULES[key]
    with transaction.atomic():
        sequence = _locked_sequence(key)
        highest = sequence.value
        # Existing records may have been created by imports or tests with an
        # explicit code. Skip those values so a generated code never collides.
        for code in apps.get_model("operations", rule.model).objects.filter(
                **{rule.field + "__startswith": rule.prefix}).order_by().values_list(rule.field, flat=True):
            match = re.fullmatch(re.escape(rule.prefix) + r"(\d+)", str(code))
            if match:
                highest = max(highest, int(match.group(1)))
        value, candidate = _next_available(key, highest)
        if value > sequence.value:
            sequence.value = value
            sequence.save(update_fields=("value",))
        return candidate


def sync_number(key, code):
    """Keep the sequence ahead when an importer or test supplies a code explicitly."""
    rule = NUMBER_RULES[key]
    match = re.fullmatch(re.escape(rule.prefix) + r"(\d+)", str(code or ""))
    if not match:
        return
    value = int(match.group(1))
    with transaction.atomic():
        sequence = _locked_sequence(key)
        if value > sequence.value:
            sequence.value = value
            sequence.save(update_fields=("value",))
