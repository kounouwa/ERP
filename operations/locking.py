from functools import wraps
from threading import RLock

from django.db import connection

from .models import Project


_sqlite_write_lock = RLock()


def lock_project(project_id):
    if connection.vendor == "sqlite":
        table = connection.ops.quote_name(Project._meta.db_table)
        with connection.cursor() as cursor:
            cursor.execute(f"UPDATE {table} SET id = id WHERE id = %s", [project_id])
    return Project.objects.select_for_update().get(pk=project_id)


def serialize_sqlite_write(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if connection.vendor == "sqlite":
            with _sqlite_write_lock:
                return function(*args, **kwargs)
        return function(*args, **kwargs)
    return wrapped
