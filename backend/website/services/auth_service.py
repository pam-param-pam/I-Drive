import datetime
import json
import time
import uuid

from django.contrib.auth import authenticate
from django.contrib.auth import user_logged_in, user_logged_out
from django.contrib.auth.models import User
from django.db import transaction

from website.auth.permissions.network import ip_is_allowed
from website.auth.utils import _trusted_client_ip
from website.config import REGISTRATION_ENABLED, TOKEN_EXPIRY_DAYS
from website.constants import cache, QR_CODE_SESSION_EXPIRY, EventCode
from website.core.Serializers import DeviceTokenSerializer
from website.core.http.context import RequestContext
from website.core.errors import ResourceNotFoundError, BadRequestError, ResourcePermissionError, UsernameTakenError
from website.core.helpers import get_ip, validate_value
from website.core.http.utils import get_device_metadata
from website.core.validators.GeneralChecks import NotEmpty
from website.models import PerDeviceToken, UserPerms, UserSettings, DiscordSettings
from website.models.other_models import NotificationType, NotificationKind
from website.auth.permissions import UserPrincipal
from website.services import cache_service, folder_service, user_service
from website.websockets.utils import send_event, send_channels_message



def _create_token_internal(user: User, device_info: dict) -> tuple[str, PerDeviceToken]:
    raw_token, token_instance = PerDeviceToken.objects.create_token(
        user=user,
        device_name=device_info["device_name"],
        device_id=device_info["device_id"],
        expires=datetime.timedelta(days=TOKEN_EXPIRY_DAYS),
        ip_address=device_info["ip"],
        user_agent=device_info["user_agent"],
        country=device_info["country"],
        city=device_info["city"],
        device_type=device_info["device_type"]
    )

    return raw_token, token_instance


def _create_token(request, user: User) -> tuple[str, PerDeviceToken]:
    """Injects device metadata and creates a new token for it"""
    metadata = get_device_metadata(request)
    return _create_token_internal(user, metadata)


def authenticate_qr_session(user: User, session_id, long_lived: bool = False) -> None:
    key = cache_service.get_qr_session_key(session_id)
    session_json = cache.get(key)

    if not session_json:
        raise ResourceNotFoundError("Invalid or expired session")

    session_data = json.loads(session_json)

    desktop_user = user
    token_expiry = datetime.timedelta(days=TOKEN_EXPIRY_DAYS) if long_lived else datetime.timedelta(seconds=QR_CODE_SHORT_TOKEN_EXPIRY)
    raw_token, token_obj = _create_token_internal(desktop_user, session_data, token_expiry)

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

def login_device(request, username: str, password: str, send_notification: bool = True) -> tuple[str, PerDeviceToken]:
    username = validate_value(username, str, checks=[NotEmpty])
    password = validate_value(password, str, checks=[NotEmpty])

    user = authenticate(request, username=username, password=password)
    if not user:
        raise BadRequestError('Invalid credentials')

    raw_token, token_obj = _create_token(request, user)

    user_logged_in.send(sender=user.__class__, request=request, user=user)
    device_data = DeviceTokenSerializer.serialize_object(token_obj)

    send_event(RequestContext.from_user(user.id), None, EventCode.NEW_DEVICE_LOG_IN, device_data)
    if send_notification:
        user_service.create_notification(user, NotificationType.IMPORTANT, NotificationKind.NEW_DEVICE_LOGIN, data=device_data)
    return raw_token, token_obj

def logout_all_devices_for_user(request, user, ignore_device_id: str = None) -> None:
    for device in PerDeviceToken.objects.filter(user=user):
        if device.device_id == ignore_device_id:
            continue
        logout_device(request, user, device.device_id)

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

    create_new_user(username, password, is_superuser=False)
    return login_device(request, username, password, send_notification=False)

def change_password(request, principal: UserPrincipal, current_password: str, new_password: str) -> None:
    current_password = validate_value(current_password, str, checks=[NotEmpty])
    new_password = validate_value(new_password, str, checks=[NotEmpty])

    user = user_service.authorize_user(principal, "change_password", allow_global_lock=True)
    if not user.check_password(current_password):
        raise ResourcePermissionError("Password is incorrect!")

    user.set_password(new_password)
    user.save()

    logout_all_devices_for_user(request, user, ignore_device_id=principal.device_id)
    user_service.create_notification(user, NotificationType.IMPORTANT, NotificationKind.GENERAL, "notifications.accountPasswordChangedTitle", "notifications.accountPasswordChangedMessage")


def create_new_user(username: str, password: str, is_superuser: bool):
    with transaction.atomic():
        user = User.objects.create_user(username=username, password=password, is_superuser=is_superuser,
                                        is_staff=is_superuser)
        UserPerms._create_user_perms(user=user)
        UserSettings._create_user_settings(user=user)
        folder_service.FolderService.create_user_root(user)
        DiscordSettings._create_user_discord_settings(user=user)
    return user
