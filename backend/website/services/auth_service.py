import datetime
import json
import logging
import time
import uuid

from django.contrib.auth import authenticate
from django.contrib.auth import user_logged_in, user_logged_out
from django.contrib.auth.models import User
from django.db import transaction

from website.auth.permissions.network import ip_is_allowed
from website.auth.utils import _trusted_client_ip
from website.config import REGISTRATION_ENABLED, TOKEN_EXPIRY_DAYS
from website.constants import cache, QR_CODE_SESSION_EXPIRY, QR_CODE_SHORT_TOKEN_EXPIRY, EventCode
from website.core.Serializers import DeviceTokenSerializer
from website.core.http.context import RequestContext
from website.core.errors import ResourceNotFoundError, InvalidCredentialsError, ResourcePermissionError, UsernameTakenError
from website.core.helpers import get_ip, validate_value
from website.core.http.utils import get_device_metadata
from website.core.validators.GeneralChecks import NotEmpty
from website.models import PerDeviceToken, UserPerms, UserSettings, DiscordSettings
from website.models.other_models import NotificationType, NotificationKind
from website.auth.permissions import UserPrincipal, require_two_factor, require_temporary_token_two_factor
from website.services import cache_service, folder_service, two_factor_service, user_service
from website.websockets.utils import send_event, send_channels_message


logger = logging.getLogger(__name__)


def _create_token_internal(user: User, device_info: dict, expires: datetime.timedelta | None = None, login_method: PerDeviceToken.LoginMethod = PerDeviceToken.LoginMethod.PASSWORD, is_temporary: bool = False) -> tuple[str, PerDeviceToken]:
    raw_token, token_instance = PerDeviceToken.objects.create_token(
        user=user,
        device_name=device_info["device_name"],
        device_id=device_info["device_id"],
        expires=expires or datetime.timedelta(days=TOKEN_EXPIRY_DAYS),
        ip_address=device_info["ip"],
        user_agent=device_info["user_agent"],
        country=device_info["country"],
        city=device_info["city"],
        device_type=device_info["device_type"],
        login_method=login_method,
        is_temporary=is_temporary,
    )

    return raw_token, token_instance


def complete_device_login(request, user: User, device_info: dict, send_notification: bool = True, expires: datetime.timedelta | None = None, login_method: PerDeviceToken.LoginMethod = PerDeviceToken.LoginMethod.PASSWORD, is_temporary: bool = False) -> tuple[str, PerDeviceToken]:
    raw_token, token_obj = _create_token_internal(
        user,
        device_info,
        expires=expires,
        login_method=login_method,
        is_temporary=is_temporary,
    )

    def announce_login():
        user_logged_in.send(sender=user.__class__, request=request, user=user)
        device_data = DeviceTokenSerializer.serialize_object(token_obj)
        send_event(RequestContext.from_user(user.id), None, EventCode.NEW_DEVICE_LOG_IN, device_data)
        if send_notification:
            user_service.create_notification(user, NotificationType.IMPORTANT, NotificationKind.NEW_DEVICE_LOGIN, data=device_data)

    transaction.on_commit(announce_login)
    return raw_token, token_obj


def authenticate_qr_session(request, session_id, long_lived: bool = False, code: str | None = None, recovery_code: str | None = None) -> None:
    key = cache_service.get_qr_session_key(session_id)
    session_json = cache.get(key)

    if not session_json:
        raise ResourceNotFoundError("Invalid or expired session")

    session_data = json.loads(session_json)
    require_temporary_token_two_factor(request, code=code, recovery_code=recovery_code)

    token_expiry = datetime.timedelta(days=TOKEN_EXPIRY_DAYS) if long_lived else datetime.timedelta(seconds=QR_CODE_SHORT_TOKEN_EXPIRY)
    raw_token, token_obj = complete_device_login(
        request,
        request.user,
        session_data,
        expires=token_expiry,
        login_method=PerDeviceToken.LoginMethod.QR,
        is_temporary=not long_lived,
    )

    cache.delete(key)

    auth_data = {"auth_token": raw_token, "device_id": token_obj.device_id}

    send_channels_message(
        'qrcode',
        {
            'type': 'approve_session',
            'session_id': session_id,
            'message': auth_data
        }
    )

def cancel_pending_qr_session(session_id: str) -> None:
    key = cache_service.get_qr_session_key(session_id)
    session_json = cache.get(key)

    if not session_json:
        raise ResourceNotFoundError("Invalid or expired session")

    send_channels_message(
        'qrcode',
        {
            'type': 'cancel_pending_session',
            'session_id': session_id,
        }
    )

def get_qr_session_device_info(user: User, session_id: str) -> dict:
    key = cache_service.get_qr_session_key(session_id)
    session_json = cache.get(key)

    if not session_json:
        raise ResourceNotFoundError("Invalid or expired session")

    session_data = json.loads(session_json)

    # send info that the session is now in pending state
    send_channels_message(
        'qrcode',
        {
            'type': 'pending_session',
            'session_id': session_id,
            'username': user.username
        }
    )
    return session_data

def create_qr_session(request) -> tuple[str, int]:
    ip, _ = get_ip(request)
    metadata = get_device_metadata(request)

    ip_key = cache_service.get_qr_ip_key(ip)
    existing_session_id = cache.get(ip_key)
    if existing_session_id:
        session_key = cache_service.get_qr_session_key(existing_session_id)
        cache.delete(session_key)

    # Create new session
    session_id = str(uuid.uuid4())
    expire_at = int(time.time()) + QR_CODE_SESSION_EXPIRY

    session_data = {
        **metadata,
        "authenticated": False,
        "expire_at": expire_at,
        "ip": ip,
    }
    session_key = cache_service.get_qr_session_key(session_id)
    cache.set(session_key, json.dumps(session_data), timeout=QR_CODE_SESSION_EXPIRY)

    ip_key = cache_service.get_qr_ip_key(ip)
    cache.set(ip_key, session_id, timeout=QR_CODE_SESSION_EXPIRY)

    return session_id, expire_at


def _revoke_device(user: User, device_id: str) -> None:
    # prevent races to delete
    with transaction.atomic():
        token = (
            PerDeviceToken.objects
            .select_for_update()
            .filter(user=user, device_id=device_id)
            .first()
        )
        if not token:
            return

        token.delete()


def _logout_websockets(user: User, device_id: str = None) -> None:
    """Sends a closing event on websocket and then closes it. If device_id is None, it closes every websocket for user"""
    context = RequestContext.from_user(user.id)
    if device_id:
        context.device_id = device_id

    send_event(context, None, EventCode.FORCE_LOGOUT)
    send_channels_message(
        'user',
        {
            "type": "logout",
            "context": context.__json__(),
            "device_id": device_id,
        }
    )

def login_device(request, username: str, password: str, code=None, send_notification: bool = True) -> tuple[str, PerDeviceToken] | dict:
    username = validate_value(username, str, checks=[NotEmpty])
    password = validate_value(password, str, checks=[NotEmpty])

    user = authenticate(request, username=username, password=password)
    if not user:
        raise InvalidCredentialsError('Invalid credentials')

    if two_factor_service.is_enabled(user):
        if not code:
            return {"two_factor_required": True}
        require_two_factor(user, code=code)

    return complete_device_login(request, user, get_device_metadata(request), send_notification=send_notification)

def logout_all_devices_for_user(request, user, ignore_device_id: str = None, code=None) -> None:
    require_temporary_token_two_factor(request, code=code)
    with transaction.atomic():
        devices = PerDeviceToken.objects.filter(user=user)
        if ignore_device_id:
            devices = devices.exclude(device_id=ignore_device_id)
            device_ids = list(devices.values_list("device_id", flat=True))
        else:
            device_ids = None
        deleted_count, _ = devices.delete()

        if deleted_count:
            def announce_logout():
                try:
                    if device_ids is None:
                        _logout_websockets(user)
                    else:
                        for device_id in device_ids:
                            try:
                                _logout_websockets(user, device_id)
                            except Exception:
                                logger.exception("Failed to close websocket for device %s", device_id)
                except Exception:
                    logger.exception("Failed to close websockets for user %s", user.pk)
                try:
                    user_logged_out.send(sender=user.__class__, request=request, user=user)
                except Exception:
                    logger.exception("Failed to send logout signal for user %s", user.pk)

            transaction.on_commit(announce_logout)


def revoke_device_for_user(request, user: User, device_id: str, code=None) -> None:
    if device_id != request.auth.device_id:
        require_temporary_token_two_factor(request, code=code)
    logout_device(request, user, device_id)


def logout_device(request, user: User, device_id: str) -> None:
    _logout_websockets(user=user, device_id=device_id)
    _revoke_device(user, device_id)
    user_logged_out.send(sender=user.__class__, request=request, user=user)


def register_user(request, username: str, password: str) -> tuple[str, PerDeviceToken]:
    if REGISTRATION_ENABLED == "disabled":
        raise ResourcePermissionError("Registration is disabled.")

    if REGISTRATION_ENABLED == "enabled_ip_allowed_only" and not ip_is_allowed(_trusted_client_ip(request)):
        raise ResourcePermissionError("IP validation failed. Must be private or allowed.")

    username = validate_value(username, str, checks=[NotEmpty])
    password = validate_value(password, str, checks=[NotEmpty])

    if User.objects.filter(username=username):
        raise UsernameTakenError()

    user = create_new_user(username, password, is_superuser=False)
    return complete_device_login(request, user, get_device_metadata(request), send_notification=False)

def change_password(request, principal: UserPrincipal, current_password: str, new_password: str, code=None) -> None:
    current_password = validate_value(current_password, str, checks=[NotEmpty])
    new_password = validate_value(new_password, str, checks=[NotEmpty])

    user = user_service.authorize_user(principal, "change_password", allow_global_lock=True)
    if not user.check_password(current_password):
        raise ResourcePermissionError("Password is incorrect!")

    with transaction.atomic():
        require_two_factor(user, code=code)
        user.set_password(new_password)
        user.save()

    logout_all_devices_for_user(request, user, ignore_device_id=principal.device_id)
    user_service.create_notification(user, NotificationType.IMPORTANT, NotificationKind.GENERAL, "notifications.accountPasswordChangedTitle", "notifications.accountPasswordChangedMessage")


def create_new_user(username: str, password: str, is_superuser: bool):
    with transaction.atomic():
        user = User.objects.create_user(username=username, password=password, is_superuser=is_superuser, is_staff=is_superuser)
        UserPerms._create_user_perms(user=user)
        UserSettings._create_user_settings(user=user)
        folder_service.FolderService.create_user_root(user)
        DiscordSettings._create_user_discord_settings(user=user)

    return user
