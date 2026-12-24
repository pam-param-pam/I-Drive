import base64
import hashlib
import hmac
from functools import wraps
import re
import secrets
import struct
import time
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import Throttled

from website.auth.permissions import require_two_factor
from website.constants import cache
from website.core.errors import BadRequestError, ResourcePermissionError, TwoFactorConfigurationError, TwoFactorRequiredError, InvalidTwoFactorCodeError
from website.models import UserPerms, UserTwoFactor, TwoFactorRecoveryCode
from website.models.other_models import NotificationKind, NotificationType
from website.services import user_service

TOTP_STEP = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1
RECOVERY_CODE_COUNT = 6
INVALID_CODE_LIMIT = 5
INVALID_CODE_WINDOW_SECONDS = 60
LEGACY_RECOVERY_CODE = re.compile(r"[0-9A-Fa-f]{10}\Z")
RECOVERY_CODE = re.compile(r"[0-9A-Fa-f]{32}\Z")


def _notify_security_change(user, title, message):
    user_service.create_notification(user, NotificationType.IMPORTANT, NotificationKind.GENERAL, title, message)


def _fernet():
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)


def _encrypt_secret(secret):
    return _fernet().encrypt(secret.encode())


def _decrypt_secret(value):
    try:
        return _fernet().decrypt(bytes(value)).decode()
    except (InvalidToken, ValueError, TypeError) as exc:
        raise TwoFactorConfigurationError("Two-factor configuration is invalid") from exc


def _new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _totp(secret, counter):
    padded = secret + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % (10 ** TOTP_DIGITS):0{TOTP_DIGITS}d}"


def _code_value(code):
    if not isinstance(code, str) or not code.isdigit() or len(code) != TOTP_DIGITS:
        raise InvalidTwoFactorCodeError("Invalid authentication code")
    return code


def _limit_invalid_codes(verify):
    @wraps(verify)
    def wrapped(request_or_user, *args, **kwargs):
        user = getattr(request_or_user, "user", request_or_user)
        key = f"two_factor:invalid:{user.pk}"
        if (cache.get(key) or 0) >= INVALID_CODE_LIMIT:
            raise Throttled(wait=INVALID_CODE_WINDOW_SECONDS)
        try:
            return verify(request_or_user, *args, **kwargs)
        except InvalidTwoFactorCodeError:
            cache.add(key, 0, timeout=INVALID_CODE_WINDOW_SECONDS)
            cache.incr(key)
            raise

    return wrapped


def _verify_totp_locked(two_factor, code):
    code = _code_value(code)
    secret = _decrypt_secret(two_factor.secret_encrypted)
    now_step = int(time.time() // TOTP_STEP)
    for step in range(now_step - TOTP_WINDOW, now_step + TOTP_WINDOW + 1):
        if hmac.compare_digest(_totp(secret, step), code):
            if two_factor.last_used_time_step is not None and step <= two_factor.last_used_time_step:
                return False
            two_factor.last_used_time_step = step
            two_factor.save(update_fields=["last_used_time_step", "updated_at"])
            return True
    return False


def get_two_factor(user):
    return UserTwoFactor.objects.filter(user=user).first()


def is_enabled(user):
    row = get_two_factor(user)
    return bool(row and row.enabled and row.secret_encrypted)


def status(user):
    return {"enabled": is_enabled(user)}


def _require_normal_token(request):
    if getattr(request.auth, "is_temporary", False):
        raise ResourcePermissionError("A temporary token cannot perform this security-sensitive action")


def _require_password(user, password):
    if not isinstance(password, str) or not password or not user.check_password(password):
        raise ResourcePermissionError("Password is incorrect")


def _require_two_factor_modify_permission(user):
    allowed = UserPerms.objects.filter(user=user).values_list("two_factor_modify", flat=True).first()
    if allowed is not True:
        raise ResourcePermissionError("Two-factor authentication changes are disabled for this account")


def begin_enrollment(request, current_password):
    _require_normal_token(request)
    _require_two_factor_modify_permission(request.user)
    _require_password(request.user, current_password)
    if is_enabled(request.user):
        raise BadRequestError("Two-factor authentication is already enabled")
    secret = _new_secret()
    UserTwoFactor.objects.update_or_create(
        user=request.user,
        defaults={
            "enabled": False,
            "secret_encrypted": _encrypt_secret(secret),
            "confirmed_at": None,
            "last_used_time_step": None,
            "enrollment_expires_at": timezone.now() + timedelta(minutes=10),
        },
    )
    issuer = getattr(settings, "TOTP_ISSUER", "iDrive")
    label = f"{issuer}:{request.user.username}"
    uri = f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30"
    return {"otpauth_uri": uri, "secret": secret}


def _generate_recovery_codes(user):
    TwoFactorRecoveryCode.objects.filter(user=user).delete()
    codes = [secrets.token_hex(16).upper() for _ in range(RECOVERY_CODE_COUNT)]
    TwoFactorRecoveryCode.objects.bulk_create([
        TwoFactorRecoveryCode(user=user, code_hash=make_password(code), code_lookup=_recovery_lookup(code)) for code in codes
    ])
    return codes


def _recovery_lookup(code):
    return hmac.new(settings.SECRET_KEY.encode(), b"2fa-recovery-lookup:" + code.upper().encode(), hashlib.sha256).hexdigest()


@_limit_invalid_codes
def confirm_enrollment(request, code):
    _require_normal_token(request)
    _require_two_factor_modify_permission(request.user)
    with transaction.atomic():
        row = UserTwoFactor.objects.select_for_update().filter(user=request.user).first()
        if not row or row.enabled or not row.secret_encrypted or not row.enrollment_expires_at or row.enrollment_expires_at <= timezone.now():
            raise BadRequestError("No active two-factor enrollment")
        if not _verify_totp_locked(row, code):
            raise InvalidTwoFactorCodeError("Invalid authentication code")
        row.enabled = True
        row.confirmed_at = timezone.now()
        row.enrollment_expires_at = None
        row.save(update_fields=["enabled", "confirmed_at", "enrollment_expires_at", "updated_at"])
        codes = _generate_recovery_codes(request.user)
        _notify_security_change(request.user, "notifications.twoFactorEnabledTitle", "notifications.twoFactorEnabledMessage")
        return codes


def _consume_recovery_code(user, code):
    if not isinstance(code, str):
        return False
    if RECOVERY_CODE.fullmatch(code):
        row = TwoFactorRecoveryCode.objects.select_for_update().filter(
            user=user, code_lookup=_recovery_lookup(code), used_at__isnull=True,
        ).first()
        if row and check_password(code.upper(), row.code_hash):
            row.used_at = timezone.now()
            row.save(update_fields=["used_at"])
            return True
        return False
    if not LEGACY_RECOVERY_CODE.fullmatch(code):
        return False
    for row in TwoFactorRecoveryCode.objects.select_for_update().filter(user=user, code_lookup__isnull=True, used_at__isnull=True):
        if check_password(code.upper(), row.code_hash):
            row.used_at = timezone.now()
            row.save(update_fields=["used_at"])
            return True
    return False


@_limit_invalid_codes
def verify_user_code(user, code=None, recovery_code=None):
    with transaction.atomic():
        row = UserTwoFactor.objects.select_for_update().filter(user=user, enabled=True).first()
        if not row:
            return True
        candidate = recovery_code or code
        valid = False
        if recovery_code or (isinstance(candidate, str) and (RECOVERY_CODE.fullmatch(candidate) or LEGACY_RECOVERY_CODE.fullmatch(candidate))):
            valid = _consume_recovery_code(user, candidate)
        else:
            if isinstance(candidate, str) and len(candidate) == TOTP_DIGITS and candidate.isdigit():
                valid = _verify_totp_locked(row, candidate)
        if not valid:
            raise InvalidTwoFactorCodeError("Invalid authentication code")
        return True


ADMIN_VERIFIED_USER_KEY = "idrive_admin_2fa_user"
ADMIN_VERIFIED_AT_KEY = "idrive_admin_2fa_confirmed_at"


def verify_admin_login(request, user, code):
    row = get_two_factor(user)
    if not row or not row.enabled:
        return None
    if not row.secret_encrypted or not row.confirmed_at:
        raise BadRequestError("Two-factor authentication is unavailable")

    require_two_factor(user, code=code)
    return row.confirmed_at.isoformat()


def admin_session_is_verified(request):
    row = get_two_factor(request.user)
    if not row or not row.enabled:
        return True
    return bool(
        row.secret_encrypted and row.confirmed_at
        and request.session.get(ADMIN_VERIFIED_USER_KEY) == request.user.pk
        and request.session.get(ADMIN_VERIFIED_AT_KEY) == row.confirmed_at.isoformat()
    )


def disable(request, current_password, code=None, recovery_code=None):
    _require_normal_token(request)
    _require_two_factor_modify_permission(request.user)
    _require_password(request.user, current_password)
    if not (code or recovery_code):
        raise TwoFactorRequiredError()
    with transaction.atomic():
        require_two_factor(request.user, code=code, recovery_code=recovery_code)
        UserTwoFactor.objects.filter(user=request.user).update(
            enabled=False, secret_encrypted=None, confirmed_at=None, last_used_time_step=None, enrollment_expires_at=None
        )
        TwoFactorRecoveryCode.objects.filter(user=request.user).delete()
        _notify_security_change(request.user, "notifications.twoFactorDisabledTitle", "notifications.twoFactorDisabledMessage")
