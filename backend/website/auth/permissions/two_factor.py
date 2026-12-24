from website.core.errors import TwoFactorRequiredError


def require_two_factor(user, code=None, recovery_code=None):
    """Require a fresh code for an account with two-factor authentication enabled."""
    # Import here because two_factor_service also loads the permissions package.
    from website.services import two_factor_service

    if not two_factor_service.is_enabled(user):
        return
    if not (code or recovery_code):
        raise TwoFactorRequiredError()
    two_factor_service.verify_user_code(user, code=code, recovery_code=recovery_code)


def require_temporary_token_two_factor(request, code=None, recovery_code=None):
    if getattr(request.auth, "is_temporary", False):
        require_two_factor(request.user, code=code, recovery_code=recovery_code)
