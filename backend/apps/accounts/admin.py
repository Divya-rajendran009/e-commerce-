from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from rest_framework.exceptions import ValidationError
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
    actions = ["erase_customer_account"]

    @admin.action(description="Erase customer account (on the customer's request, cannot be undone)", permissions=["delete"])
    def erase_customer_account(self, request, queryset):
        """Same erasure as self-service deletion, for customers who forgot the password needed to confirm it."""
        from .deletion import delete_customer_account
        if queryset.count() != 1:
            self.message_user(request, "Select exactly one customer to erase.", messages.ERROR)
            return
        customer = queryset.get()
        phone = customer.phone
        try:
            delete_customer_account(customer)
        except ValidationError as error:
            self.message_user(request, str(error.detail["detail"]), messages.ERROR)
            return
        self.message_user(request, f"The account for {phone} was erased.", messages.SUCCESS)
