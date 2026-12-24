from getpass import getpass
from secrets import token_urlsafe

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operations.locking import serialize_sqlite_write
from operations.models import Role, StaffProfile
from operations.submissions import NumberUnavailable, next_number


class Command(BaseCommand):
    help = "Create one named ERP role account, or rotate its password explicitly."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("role", choices=Role.values)
        parser.add_argument("department")
        parser.add_argument("--name", default="")
        parser.add_argument("--generate", action="store_true")
        parser.add_argument("--rotate", action="store_true")

    @serialize_sqlite_write
    @transaction.atomic
    def handle(self, **options):
        users = get_user_model()
        username = options["username"].strip()
        department = options["department"].strip()
        if not username or len(username) > 150 or not department or len(department) > 80 or len(options["name"]) > 150:
            raise CommandError("Invalid username, name or department.")
        user = users.objects.select_for_update().filter(username=username).first()
        rotating = options["rotate"]
        if user and (not rotating or user.is_superuser or user.is_staff):
            raise CommandError("Existing user protected. Use --rotate only for an existing ERP role account.")
        if rotating and (not user or not StaffProfile.objects.filter(
            user=user, role=options["role"], department=department
        ).exists()):
            raise CommandError("No existing role account with the supplied role and department.")
        password = token_urlsafe(24) if options["generate"] else getpass("New ERP account password: ")
        if not options["generate"] and password != getpass("Confirm new password: "):
            raise CommandError("Passwords do not match.")
        if not user:
            user = users(username=username, first_name=options["name"])
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        user.set_password(password)
        user.save()
        if not rotating:
            try:
                number = next_number(StaffProfile, 'employee_code', 'EMP')
            except NumberUnavailable as exc:
                raise CommandError(str(exc)) from exc
            StaffProfile.objects.create(user=user, role=options["role"], department=department, employee_code=number)
        if options["generate"]:
            transaction.on_commit(lambda: self.stdout.write(f"{username}: {password}"))
        else:
            self.stdout.write(f"{username}: password saved")
