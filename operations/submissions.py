"""Persist successful submission results in the same transaction as their writes."""

from hashlib import sha256
import json
from uuid import UUID

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.http import JsonResponse

from .business_numbers import INITIAL_VALUE, canonical, initial_state, suffix
from .models import BusinessNumberReservation, BusinessNumberSequence, BusinessSubmission
from .business_numbers import MAX_VALUE


class NumberUnavailable(ValueError):
    pass


def claim(user, scope, key, payload):
    fingerprint = sha256(json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    # Serialize concurrent submissions for the same account before the
    # insert-or-get. Without this row lock MySQL can deadlock two fresh
    # get_or_create() calls on the unique (user, scope, key) index.
    get_user_model().objects.select_for_update().filter(pk=user.pk).first()
    receipt, created = BusinessSubmission.objects.select_for_update().get_or_create(
        user=user, scope=scope, key=key, defaults={'fingerprint': fingerprint})
    return receipt, created, receipt.fingerprint == fingerprint


def lock_sequence(prefix):
    states = BusinessNumberSequence.objects.select_for_update()
    state = states.filter(pk=prefix).first()
    if state is not None:
        return state
    maximum, occupied = initial_state(apps, prefix, connection.alias)
    state, created = states.get_or_create(prefix=prefix, defaults={'next_value': maximum})
    if created:
        BusinessNumberReservation.objects.bulk_create([
            BusinessNumberReservation(prefix=prefix, value=number) for number in occupied])
    return state


def next_number(model, field, prefix):
    state = lock_sequence(prefix)
    if state.started:
        if state.next_value >= MAX_VALUE:
            raise NumberUnavailable(f'{prefix} 编号已用尽，请联系管理员。')
        value = state.next_value + 1
    else:
        observed, occupied = initial_state(apps, prefix, connection.alias)
        reserved = set(BusinessNumberReservation.objects.filter(prefix=prefix).values_list('value', flat=True))
        BusinessNumberReservation.objects.bulk_create([
            BusinessNumberReservation(prefix=prefix, value=number) for number in sorted(occupied - reserved)
        ], batch_size=500)
        highest = max(state.next_value, observed, max(occupied, default=0))
        value = highest + 1 if highest else INITIAL_VALUE
    if value > MAX_VALUE:
        raise NumberUnavailable(f'{prefix} 编号已用尽，请联系管理员。')
    while value:
        if value > MAX_VALUE:
            raise NumberUnavailable(f'{prefix} 编号已用尽，请联系管理员。')
        number = f'{prefix}-{value}'
        used = BusinessNumberReservation.objects.filter(prefix=prefix, value=value).exists()
        if not used and not model.objects.filter(**{f'{field}__iexact': number}).exists():
            BusinessNumberReservation.objects.create(prefix=prefix, value=value)
            state.next_value = value
            state.started = True
            state.save(update_fields=('next_value', 'started'))
            return number
        value += 1
    raise NumberUnavailable(f'{prefix} 编号已用尽，请联系管理员。')


def reserve_explicit(model, field, prefix, value):
    numeric_suffix = suffix(value, prefix)
    if numeric_suffix is None:
        return
    state = lock_sequence(prefix)
    if not state.started and numeric_suffix > state.next_value:
        state.next_value = numeric_suffix
        state.save(update_fields=('next_value',))
    number = canonical(value, prefix)
    if number is None:
        return
    _, created = BusinessNumberReservation.objects.get_or_create(prefix=prefix, value=number)
    if not created and not model.objects.filter(**{f'{field}__iexact': value}).exists():
        raise NumberUnavailable('此编号曾经发放，不能重新使用。')


def write_with_number(data, action, field, model, prefix, *, auto, model_field):
    if field is None:
        return action(data)
    try:
        if auto and not data.get(field):
            if prefix == 'EMP':
                lock_sequence(prefix)
                user_id = data.get('user')
                if type(user_id) is int:
                    data[field] = model.objects.filter(user_id=user_id).values_list(model_field, flat=True).first()
            if not data.get(field):
                data[field] = next_number(model, model_field, prefix)
        else:
            reserve_explicit(model, model_field, prefix, str(data.get(field, '')).strip())
    except NumberUnavailable as exc:
        return JsonResponse({'error': str(exc)}, status=409)
    return action(data)


def submit(user, scope, data, action, *, number_field=None, number_model=None, prefix=None, model_field=None):
    model_field = model_field or number_field
    key = data.get('submissionId')
    if key is None:
        with transaction.atomic():
            response = write_with_number(data, action, number_field, number_model, prefix, auto=False, model_field=model_field)
            if response.status_code >= 400:
                transaction.set_rollback(True)
            return response
    try:
        key = UUID(key)
        if key.version != 4:
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        return JsonResponse({'error': '提交标识无效。'}, status=422)

    payload = {name: value for name, value in data.items() if name != 'submissionId'}
    with transaction.atomic():
        receipt, created, matches = claim(user, scope, key, payload)
        if not created:
            if not matches:
                return JsonResponse({'error': '该提交标识已用于其他内容。'}, status=409)
            return JsonResponse({**receipt.response, 'replayed': True}, status=receipt.status)

        response = write_with_number(payload, action, number_field, number_model, prefix, auto=True, model_field=model_field)
        if response.status_code >= 400:
            transaction.set_rollback(True)
            return response
        receipt.response = json.loads(response.content)
        if number_field:
            receipt.response[number_field] = payload[number_field]
        receipt.status = response.status_code
        receipt.save(update_fields=('response', 'status'))
        return JsonResponse(receipt.response, status=receipt.status)
