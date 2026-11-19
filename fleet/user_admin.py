from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from .models import SecurityProfile
from .security import audit

User = get_user_model()
ROLE_CHOICES = [*SecurityProfile.FleetRole.choices, ("administrator", "Administrator")]


class CreateFleetUserForm(UserCreationForm):
    role = forms.ChoiceField(choices=ROLE_CHOICES, label="Permission role")

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already in use.")
        return username


class FleetPermissionsForm(forms.Form):
    role = forms.ChoiceField(choices=ROLE_CHOICES, label="Permission role")
    is_active = forms.BooleanField(required=False, label="Account active")


def save_role(user, role):
    user.is_superuser = role == "administrator"
    user.save(update_fields=["is_superuser", "is_active"])
    SecurityProfile.objects.update_or_create(
        user=user, defaults={"fleet_role": "" if user.is_superuser else role},
    )


@transaction.atomic
def users(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    form = CreateFleetUserForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        role = form.cleaned_data["role"]
        save_role(user, role)
        audit(request, "Create user", user, new={"username": user.username, "role": role})
        messages.success(request, f"Created user {user.username}.")
        return redirect("users")

    accounts = User.objects.select_related("securityprofile").order_by("username")
    return render(request, "users.html", {"title": "Users & permissions", "page": "users",
                                          "form": form, "accounts": accounts})


@transaction.atomic
def edit_user(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    account = get_object_or_404(User.objects.select_related("securityprofile"), pk=pk)
    current_role = "administrator" if account.is_superuser else getattr(
        getattr(account, "securityprofile", None), "fleet_role", "",
    )
    initial = {"role": current_role, "is_active": account.is_active}
    form = FleetPermissionsForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST":
        if account.pk == request.user.pk:
            raise PermissionDenied
        if form.is_valid():
            account.is_active = form.cleaned_data["is_active"]
            role = form.cleaned_data["role"]
            save_role(account, role)
            audit(request, "Change user permissions", account, old=initial,
                  new={"role": role, "is_active": account.is_active})
            messages.success(request, f"Updated permissions for {account.username}.")
            return redirect("users")
    return render(request, "users.html", {"title": "Edit user permissions", "page": "users",
                                          "form": form, "account": account})
