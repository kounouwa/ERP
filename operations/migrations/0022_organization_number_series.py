from django.db import migrations

from operations.business_numbers import initialize_organization


def remove_organization_series(apps, schema_editor):
    from operations.business_numbers import ORG_SERIES

    alias = schema_editor.connection.alias
    for name in ('BusinessNumberReservation', 'BusinessNumberSequence'):
        apps.get_model('operations', name).objects.using(alias).filter(prefix__in=ORG_SERIES).delete()


class Migration(migrations.Migration):
    dependencies = [('operations', '0021_descending_business_numbers')]
    operations = [migrations.RunPython(initialize_organization, remove_organization_series)]
