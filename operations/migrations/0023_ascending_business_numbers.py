from django.db import migrations


def normalize_sequences(apps, schema_editor):
    """Preserve every descending reservation and set up upward issuance.

    Version 0021/0022 stored the last issued number in ``next_value`` and
    decremented it. The ascending service uses the same field as the highest
    issued watermark and adds one for the next candidate. A started series is
    therefore already in the right state. Unstarted series are recomputed from
    their live records and recorded reservations in the service.
    """
    using = schema_editor.connection.alias
    states = apps.get_model('operations', 'BusinessNumberSequence').objects.using(using)
    reservations = apps.get_model('operations', 'BusinessNumberReservation').objects.using(using)
    for state in states.iterator():
        highest = reservations.filter(prefix=state.prefix).values_list('value', flat=True)
        top = max((value for value in highest if value is not None), default=0)
        if top > state.next_value:
            state.next_value = top
            state.save(update_fields=('next_value',))


class Migration(migrations.Migration):
    dependencies = [('operations', '0022_organization_number_series')]
    operations = [migrations.RunPython(normalize_sequences, migrations.RunPython.noop)]
