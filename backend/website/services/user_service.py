from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from website.config import MAX_NUMBER_OF_CHANNELS
from website.constants import EncryptionMethod, EventCode, ClientsideDecryptionMethod, MAX_CONCURRENT_UPLOAD_REQUESTS
from website.core.http.context import RequestContext
from website.core.errors import BadRequestError, MalformedDatabaseState, ResourceNotFoundError, ResourcePermissionError
from website.core.helpers import validate_key, validate_value, validate_ids_as_list
from website.discord.Discord import discord
from website.discord.DiscordHelper import DiscordHelperService
from website.models import UserSettings, UserPerms, DiscordSettings, Webhook, Channel, Bot, File
from website.models.mixin_models import ItemState
from website.models.other_models import Notification, NotificationType, NotificationKind
from website.auth.permissions import UserPrincipal
from website.queries.selectors import query_attachments
from website.websockets.utils import send_event


def _authorized_user(principal: UserPrincipal, *capabilities: str, allow_global_lock=False) -> User:
    if not isinstance(principal, UserPrincipal):
        raise TypeError("User access requires a user principal")
    user = User.objects.filter(id=principal.user_id).first()
    if user is None:
        raise ResourceNotFoundError()
    perms = UserPerms.objects.filter(user_id=user.id).first()
    if perms is None:
        raise MalformedDatabaseState("User permissions are missing")
    if perms.globalLock and not allow_global_lock:
        raise ResourcePermissionError("Account is locked")
    if not perms.admin and not all(getattr(perms, capability) for capability in capabilities):
        raise ResourcePermissionError("Account capability is missing")
    return user


def authorize_user(principal: UserPrincipal, *capabilities: str, allow_global_lock=False) -> User:
    return _authorized_user(principal, *capabilities, allow_global_lock=allow_global_lock)


def update_user_settings(principal: UserPrincipal, data: dict) -> UserSettings:
    user = _authorized_user(principal, "settings_modify")
    settings = UserSettings.objects.get(user=user)

    locale = validate_key(data, "locale", str, default=None)
    date_format = validate_key(data, "dateFormat", bool, default=None)
    popup_preview = validate_key(data, "popupPreview", bool, default=None)
    item_info_shortcut = validate_key(data, "itemInfoShortcut", bool, default=None)
    hide_locked_folders = validate_key(data, "hideLockedFolders", bool, default=None)
    concurrent_upload_requests = validate_key(data, "concurrentUploadRequests", int, default=None)
    view_mode = validate_key(data, "viewMode", str, default=None)
    sorting_by = validate_key(data, "sortingBy", str, default=None)
    sort_by_asc = validate_key(data, "sortByAsc", bool, default=None)
    subfolders_in_shares = validate_key(data, "subfoldersInShares", bool, default=None)
    keep_creation_timestamp = validate_key(data, "keepCreationTimestamp", bool, default=None)
    encryption_method = validate_key(data, "encryptionMethod", int, default=None)
    end_to_end_encryption = validate_key(data, "endToEndEncryption", bool, default=None)
    theme = validate_key(data, "theme", str, default=None)
    clientside_decryption_method = validate_key(data, "clientsideDecryptionMethod", int, default=None)

    # ---- ENUM / VALUE VALIDATION ----
    if locale:
        if locale not in ["pl", "en", "uwu"]:
            raise BadRequestError("Invalid locale")
        settings.locale = locale

    if view_mode:
        if view_mode not in ["list", "height grid", "width grid"]:
            raise BadRequestError("Invalid view mode")
        settings.view_mode = view_mode

    if sorting_by:
        if sorting_by not in ["name", "size", "created"]:
            raise BadRequestError("Invalid sorting")
        settings.sorting_by = sorting_by

    if theme:
        if theme not in ["dark", "light"]:
            raise BadRequestError("Invalid theme")
        settings.theme = theme

    if encryption_method is not None:
        try:
            EncryptionMethod(encryption_method)
        except ValueError as exception:
            raise BadRequestError("Invalid encryption method") from exception
        settings.encryption_method = encryption_method

    if clientside_decryption_method is not None:
        try:
            ClientsideDecryptionMethod(clientside_decryption_method)
        except ValueError as exception:
            raise BadRequestError("Invalid clientside decryption method") from exception
        settings.clientside_decryption_method = clientside_decryption_method

    if end_to_end_encryption is not None:
        settings.end_to_end_encryption = end_to_end_encryption
    if settings.end_to_end_encryption and settings.encryption_method == EncryptionMethod.Not_Encrypted.value:
        raise BadRequestError("End to end encryption requires normal file encryption")

    # ---- SIMPLE ASSIGNMENTS ----

    if date_format is not None:
        settings.date_format = date_format
    if popup_preview is not None:
        settings.popup_preview = popup_preview
    if item_info_shortcut is not None:
        settings.item_info_shortcut = item_info_shortcut
    if hide_locked_folders is not None:
        settings.hide_locked_folders = hide_locked_folders
    if sort_by_asc is not None:
        settings.sort_by_asc = sort_by_asc
    if subfolders_in_shares is not None:
        settings.subfolders_in_shares = subfolders_in_shares
    if keep_creation_timestamp is not None:
        settings.keep_creation_timestamp = keep_creation_timestamp
    if concurrent_upload_requests is not None:
        if isinstance(concurrent_upload_requests, bool) or not 1 <= concurrent_upload_requests <= MAX_CONCURRENT_UPLOAD_REQUESTS:
            raise BadRequestError(f"Concurrent upload requests must be between 1 and {MAX_CONCURRENT_UPLOAD_REQUESTS}")
        settings.concurrent_upload_requests = concurrent_upload_requests

    settings.save()
    return settings

def create_new_channel_and_webhooks(principal: UserPrincipal) -> tuple[Channel, list[Webhook]]:
    user = _authorized_user(principal, "discord_modify")
    with transaction.atomic():
        settings = DiscordSettings.objects.select_for_update(nowait=True).get(user=user)

        if not settings.auto_setup_complete:
            raise BadRequestError("Run auto setup first!")

        primary_bot = Bot.objects.filter(owner=user, primary=True).first()
        if not primary_bot:
            raise BadRequestError("No primary bot found.")

        bot_token = primary_bot.token
        guild_id = settings.guild_id
        role_id = settings.role_id
        category_id = settings.category_id

        channels_num = Channel.objects.filter(owner=user).count()
        if channels_num >= MAX_NUMBER_OF_CHANNELS:
            raise BadRequestError("Reached max number of webhooks and channels")

        rb, channel, webhooks = DiscordHelperService(bot_token).create_channel_with_webhooks(guild_id, role_id, category_id, channels_num+1)

        channel_obj = None
        webhook_objs = []
        try:
            channel_obj = Channel.objects.create(discord_id=channel.id, name=channel.name, owner=user, guild_id=guild_id)

            for webhook in webhooks:
                webhook_obj = Webhook.objects.create(discord_id=webhook.id, url=webhook.url, name=webhook.name, owner=user, guild_id=guild_id, channel_id=webhook.channel_id)
                webhook_objs.append(webhook_obj)
        except Exception:
            rb.rollback()
            raise

    return channel_obj, webhook_objs

def delete_webhook(principal: UserPrincipal, webhook_id: str) -> None:
    user = _authorized_user(principal, "discord_modify")
    with transaction.atomic():
        webhook = Webhook.objects.select_for_update().get(discord_id=webhook_id, owner=user)
        if query_attachments(author_id=webhook.discord_id):
            raise BadRequestError("Cannot remove webhook. There are files associated with this webhook")

        primary_bot = Bot.objects.filter(owner=user, primary=True).first()
        if not primary_bot:
            raise BadRequestError("No primary bot found")

        webhooks_num = Webhook.objects.filter(channel=webhook.channel).count()
        webhooks_channel = webhook.channel

        if webhooks_num == 1:
            error = DiscordHelperService(primary_bot.token).delete_channel(webhooks_channel.discord_id)
            if error:
                raise BadRequestError(error)

            webhooks_channel.delete()

        webhook.delete()

    discord.remove_user_state(user)


def add_bot(principal: UserPrincipal, token: str) -> Bot:
    user = _authorized_user(principal, "discord_modify")
    if Bot.objects.filter(token=token, owner=user).exists():
        raise BadRequestError("Bot with this token already exists!")

    settings = DiscordSettings.objects.get(user=user)

    primary_bot = Bot.objects.filter(owner=user, primary=True).first()
    if not primary_bot:
        raise BadRequestError("No primary bot found.")

    info = DiscordHelperService(primary_bot.token).add_bot(settings.guild_id, settings.role_id, token)
    try:
        bot = Bot.objects.create(
            token=token,
            discord_id=info.id,
            name=info.name,
            owner=user,
        )
    except IntegrityError:
        if Bot.objects.filter(discord_id=info.id).exists():
            raise BadRequestError("This Discord bot is already registered.") from None
        raise

    discord.remove_user_state(user)
    return bot

def delete_bot(principal: UserPrincipal, bot_id: str) -> None:
    user = _authorized_user(principal, "discord_modify")
    primary_bot = Bot.objects.filter(owner=user, primary=True).first()
    if not primary_bot:
        raise BadRequestError("No primary bot found.")

    settings = DiscordSettings.objects.get(user=user)
    bot_token = primary_bot.token
    guild_id = settings.guild_id
    role_id = settings.role_id

    try:
        bot = Bot.objects.get(discord_id=bot_id, owner=user)
    except Bot.DoesNotExist:
        raise BadRequestError("Bot with this token doesn't exists!")

    if bot.primary:
        raise BadRequestError("Cannot remove primary bot.")

    DiscordHelperService(bot_token).delete_bot(bot_id=bot_id, guild_id=guild_id, role_id=role_id)

    bot.delete()
    discord.remove_user_state(user)

def reenable_credential(principal: UserPrincipal, credential_id: str) -> None:
    user = _authorized_user(principal, "discord_modify")
    state = discord.get_user_state(user)
    credential = state.get_credential_from_id(credential_id)
    if not credential:
        raise BadRequestError(f"Credential with id={credential_id} not found.")

    if not credential.blocked_until:
        raise BadRequestError("Credential is not blocked")

    state.unblock_credential(credential)

def auto_setup_discord_settings(principal: UserPrincipal, guild_id: str, bot_token: str, attachment_name: str) -> None:
    user = _authorized_user(principal, "discord_modify")
    with transaction.atomic():
        settings = DiscordSettings.objects.select_for_update(nowait=True).get(user=user)

        if settings.auto_setup_complete:
            raise BadRequestError("Auto setup was already done")

        result = DiscordHelperService(bot_token).setup(guild_id)
        try:
            settings.guild_id = guild_id
            settings.role_id = result.role_id
            settings.category_id = result.category_id
            settings.attachment_name = attachment_name

            Bot.objects.create(token=bot_token, discord_id=result.bot_id, name=result.bot_name, owner=user, primary=True)

            for channel in result.channels:
                Channel.objects.create(discord_id=channel.id, name=channel.name, owner=user, guild_id=guild_id)

            for webhook in result.webhooks:
                Webhook.objects.create(discord_id=webhook.id, url=webhook.url, name=webhook.name, owner=user, guild_id=guild_id, channel_id=webhook.channel_id)

            settings.auto_setup_complete = True
            settings.save()
        except Exception:
            result.rollbackState.rollback()
            raise

    discord.remove_user_state(user)


def change_attachment_name(principal: UserPrincipal, new_attachment_name: str):
    user = _authorized_user(principal, "discord_modify")
    settings = DiscordSettings.objects.get(user=user)
    if not settings.auto_setup_complete:
        raise BadRequestError("Do auto setup first!")

    discord_settings = DiscordSettings.objects.get(user=user)
    discord_settings.attachment_name = new_attachment_name
    discord_settings.save()

def reset_discord_settings(principal: UserPrincipal) -> str:
    user = _authorized_user(principal, "discord_modify")
    if File.objects.filter(owner=user, state__in=[ItemState.ACTIVE]).exists():
        raise BadRequestError("Cannot reset discord settings. Remove all files first")

    discord_settings = DiscordSettings.objects.get(user=user)
    if not discord_settings.auto_setup_complete:
        raise BadRequestError("Run auto complete first")

    bots = Bot.objects.filter(owner=user)
    primary_bot = bots.filter(primary=True).first()
    if not primary_bot:
        raise BadRequestError("No bot found, please remove state manually via admin page")

    errors = DiscordHelperService(primary_bot.token).remove_all(user=user)
    error_string = ", ".join(e for e in errors if e)

    Webhook.objects.filter(owner=user).delete()

    Channel.objects.filter(owner=user).delete()

    Bot.objects.filter(owner=user).delete()

    # Delete and recreate settings
    discord_settings.delete()
    DiscordSettings.objects.create(user=user)

    discord.remove_user_state(user)

    return error_string

def create_notification(user: User, notification_type: NotificationType, notification_kind: NotificationKind, title: str = None, message: str = None, data: dict = None) -> Notification:
    if notification_kind != NotificationKind.GENERAL and (title or message):
        raise ValueError("title and message allowed only for NotificationKind = GENERAL")

    if not data:
        data = {}

    notification = Notification.objects.create(owner=user, type=notification_type, kind=notification_kind, title=title, message=message, data=data)
    transaction.on_commit(lambda: send_notifications_update(user))
    return notification


def set_notifications_read_status(principal: UserPrincipal, notification_ids: list[str], read=True):
    user = _authorized_user(principal, "read")
    validate_value(read, bool)
    validate_ids_as_list(notification_ids, max_length=100)

    notifications = []
    for notification_id in notification_ids:
        notification = Notification.objects.get(owner=user, id=notification_id)
        notifications.append(notification)

    for notif in notifications:
        if read:
            notif.mark_as_read()
        else:
            notif.mark_as_unread()

    send_notifications_update(user)

def send_notifications_update(user):
    unread_notifications = Notification.objects.filter(owner=user, is_deleted=False, is_read=False).exclude(type=NotificationType.INFO).count()
    send_event(RequestContext.from_user(user.id), None, EventCode.NOTIFICATIONS_UPDATE, {"unreadNotifications": unread_notifications})
