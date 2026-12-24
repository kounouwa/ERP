"""Issue ascending business numbers without changing the model primary keys."""

import re

from django.db.models import Q

APP = 'operations'
SERIES = {'PRJ': ('Project', 'code', 'project'), 'ALLOC': ('Allocation', 'reference', 'allocation')}
ORG_SERIES = {
    'COM': ('Company', 'code', ''), 'DEP': ('Department', 'code', ''),
    'POS': ('Position', 'code', ''), 'CC': ('CostCenter', 'code', ''),
    'EXP': ('ExpenseCategory', 'code', ''), 'EMP': ('StaffProfile', 'employee_code', ''),
    'RULE': ('AllocationRule', 'code', 'allocation_rule'),
}
ORGANIZATION_NUMBERS = {
    'project': ('PRJ', 'code'), 'company': ('COM', 'code'), 'department': ('DEP', 'code'),
    'position': ('POS', 'code'), 'cost-center': ('CC', 'code'), 'expense-category': ('EXP', 'code'),
    'staff': ('EMP', 'employeeCode'), 'allocation-rule': ('RULE', 'code'),
}
# A completely empty series starts from 1 and then advances strictly upward.
INITIAL_VALUE = 1
MAX_VALUE = 2 ** 63 - 1


def suffix(value, prefix):
    if not isinstance(value, str):
        return None
    # Item 19 could append a collision suffix to its generated code.
    legacy = re.fullmatch(rf'{prefix}-([0-9]+)(?:-[0-9]+)?', value, re.IGNORECASE | re.ASCII)
    match = legacy
    if not match:
        return None
    number = int(match[1])
    return number if 0 < number <= MAX_VALUE else None


def canonical(value, prefix):
    if isinstance(value, str) and re.fullmatch(rf'{prefix}-[0-9]+(?:-[0-9]+)?', value, re.IGNORECASE | re.ASCII):
        return suffix(value, prefix)
    return None


def historical_numbers(apps, prefix, using):
    model, field, kind = (SERIES | ORG_SERIES)[prefix]
    query = apps.get_model(APP, model).objects.using(using).values_list(field, flat=True)
    yield from query.iterator()
    if kind:
        versions = apps.get_model(APP, 'FinancialVersion').objects.using(using).filter(kind=kind)
        for payload in versions.values_list('payload', flat=True).iterator():
            yield payload.get(field)
    receipts = apps.get_model(APP, 'BusinessSubmission').objects.using(using)
    if prefix == 'ALLOC':
        receipts = receipts.filter(scope__endswith=':allocate')
    else:
        action, payload_field = next((action, payload_field) for action, (series, payload_field)
                                     in ORGANIZATION_NUMBERS.items() if series == prefix)
        receipts = receipts.filter(Q(scope=f'admin:{model.lower()}') | Q(scope=f'organization:{action}') |
                                   Q(scope__startswith=f'organization:{action}:'))
        field = payload_field
    for response in receipts.values_list('response', flat=True).iterator():
        yield response.get(field)


def initial_state(apps, prefix, using):
    maximum = 0
    occupied = set()
    for value in historical_numbers(apps, prefix, using):
        maximum = max(maximum, suffix(value, prefix) or 0)
        number = canonical(value, prefix)
        if number is not None:
            occupied.add(number)
    return maximum, occupied


def initialize_series(apps, schema_editor, series):
    using = schema_editor.connection.alias
    states = apps.get_model(APP, 'BusinessNumberSequence').objects.using(using)
    reservations = apps.get_model(APP, 'BusinessNumberReservation').objects.using(using)
    for prefix in series:
        maximum, occupied = initial_state(apps, prefix, using)
        states.create(prefix=prefix, next_value=maximum)
        reservations.bulk_create([apps.get_model(APP, 'BusinessNumberReservation')(prefix=prefix, value=number)
                                  for number in occupied], batch_size=500)


def initialize(apps, schema_editor):
    initialize_series(apps, schema_editor, SERIES)


def initialize_organization(apps, schema_editor):
    initialize_series(apps, schema_editor, ORG_SERIES)
