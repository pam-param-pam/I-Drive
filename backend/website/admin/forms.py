from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError

from website.core.errors import BadRequestError
from website.services.two_factor_service import verify_admin_login


class IDriveAdminAuthenticationForm(AdminAuthenticationForm):
    authentication_code = forms.CharField(
        label="Authenticator or recovery code",
        required=False,
        max_length=32,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "text"}),
    )

    def clean(self):
        cleaned_data = super().clean()
        try:
            verified_at = verify_admin_login(self.request, self.get_user(), cleaned_data.get("authentication_code"))
        except BadRequestError as exc:
            raise ValidationError(str(exc), code="invalid_2fa") from exc
        self.request._idrive_admin_2fa_verified_at = verified_at
        return cleaned_data
