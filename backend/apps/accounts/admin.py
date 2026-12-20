from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User

@admin.register(User)
class StoreUserAdmin(UserAdmin):
    ordering = ["phone"]
    list_display = ["phone", "email", "first_name", "last_name", "role", "is_active", "is_staff"]
    fieldsets = (
        (None, {"fields": ("phone", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "email", "referral_code")}),
        ("Permissions", {"fields": ("role", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("phone", "email", "first_name", "last_name", "password1", "password2", "is_staff", "is_superuser")}),)
    search_fields = ["phone", "email", "first_name", "last_name"]
