from django.db import migrations


def preserve_unstarted_watermarks(apps, schema_editor):
    """Keep a prepared high-water mark even before the first number is issued.

    Version 0021/0022 initialized ``next_value`` from history and allowed a
    series to be prepared with a higher value while ``started`` was still
    false. Version 0023 only copied reservation rows back into started series,
    so an unstarted prepared watermark could be lost. The ascending service
    already treats ``next_value`` as the last issued/prepared number and issues
    ``next_value + 1``; no data rewrite is needed here.
    """
    # Data is intentionally left untouched: next_number() now uses
    # max(state.next_value, observed, reserved) for unstarted series. This
    # migration records the compatibility boundary and keeps future schema
    # upgrades deterministic without rewriting existing business records.
    return


class Migration(migrations.Migration):
    dependencies = [('operations', '0027_finalaccountdraft_withdraw_reason_and_more')]
    operations = [migrations.RunPython(preserve_unstarted_watermarks, migrations.RunPython.noop)]
