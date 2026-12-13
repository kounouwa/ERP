from django.contrib import admin

from .models import ContactSubmission


@admin.register(ContactSubmission)
class ContactSubmissionAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "name", "email", "organization", "status", "created_at")
    list_display_links = ("id", "subject")
    list_filter = ("status", "created_at")
    search_fields = ("subject", "name", "email", "organization")
    readonly_fields = ("name", "email", "phone", "organization", "subject", "message", "created_at", "updated_at")
    list_per_page = 30

    def has_add_permission(self, request):
        return False
