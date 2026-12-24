from django.conf import settings
from django.contrib import admin
from django.http import HttpResponseNotAllowed, HttpResponseNotFound
from django.urls import path as django_path
from django.urls import include
from django.views.decorators.csrf import csrf_exempt

from .views.authViews import (
    login_per_device_view, logout_per_device_view, register_user_view, get_qr_session_view,
    authenticate_qr_session_view, get_qr_session_device_info_view, cancel_pending_qr_session_view,
    change_password_view, healthcheck_view, list_active_devices_view, logout_all_devices_view,
    revoke_device_view, two_factor_enroll_view,
    two_factor_enroll_confirm_view, two_factor_disable_view,
)
from .views.dataViews import get_folder_info, get_file_info, get_usage, search, \
    get_trash, check_password, fetch_additional_info, get_moments, get_tags, get_subtitles, get_fragment_url_view, get_folder_file_stats, get_folder_hash, get_all_tags, \
    ultra_download_files_metadata, ultra_download_file_fragments_metadata, get_files_media_position
from .views.itemManagmentViews import rename_view, move_items_to_trash_view, move_items_view, \
    delete_view, change_folder_password_view, restore_from_trash_view, create_folder_view, reset_folder_password_view, update_media_position_view, add_tag_view, remove_tag_view, \
    remove_moment_view, \
    add_moment_view, add_subtitle_view, remove_subtitle_view, rename_subtitle_view, create_zip_model_view, delete_thumbnail_view
from .views.shareViews import get_shares, delete_share, update_share_expiry, create_share, view_share, create_share_zip_model, share_get_subtitles, check_share_password, get_share_visits, get_visit_events
from .views.streamViews import serve_thumbnail, stream_file, stream_zip_files, serve_moment, serve_subtitle
from .views.uploadViews import create_file_view, create_or_edit_thumbnail_view, edit_file_view
from .views.userViews import users_me, update_settings, get_discord_settings_view, create_channel_and_webhook_view, delete_webhook_view, add_bot_view, \
    delete_bot_view, update_attachment_name_view, can_upload, discord_settings_start_view, reset_discord_settings_view, \
    reenable_credential_view, get_notifications_view, set_notifications_read_status_view

_route_registry = {}
_registered_routes = set()


def method_dispatcher(route):
    def view(request, *args, **kwargs):
        methods_map = _route_registry.get(route, {})
        handler = methods_map.get(request.method)
        if not handler:
            return HttpResponseNotAllowed(methods_map.keys())

        wrapped_handler = handler
        return wrapped_handler(request, *args, **kwargs)

    return csrf_exempt(view)


def path(route, methods, view_func, **kwargs):
    methods = [m.upper() for m in methods]

    if route not in _route_registry:
        _route_registry[route] = {}

    for method in methods:
        if method in _route_registry[route]:
            raise ValueError(f"Duplicate method {method} for route {route}")
        _route_registry[route][method] = view_func

    if route not in _registered_routes:
        _registered_routes.add(route)
        return django_path(route, method_dispatcher(route), **kwargs)

    return django_path(
        f"__dummy_noop_for_{route}__",
        lambda request, *args, **kwargs: HttpResponseNotFound([]),
    )


urlpatterns = [
    path("files/<file_id>/thumbnail/<thumbnail_id>/stream", ["GET"], serve_thumbnail, name="stream_thumbnail"),
    path("files/<file_id>/moments/<moment_id>/stream", ["GET"], serve_moment, name="stream_moment"),
    path("files/<file_id>/subtitles/<subtitle_id>/stream", ["GET"], serve_subtitle, name="stream_subtitle"),
    path("files/<file_id>/stream", ["GET"], stream_file, name="stream file"),
    path("shares/<share_id>/files/<file_id>/thumbnail/<thumbnail_id>/stream", ["GET"], serve_thumbnail, name="stream_share_thumbnail"),
    path("shares/<share_id>/files/<file_id>/moments/<moment_id>/stream", ["GET"], serve_moment, name="stream_share_moment"),
    path("shares/<share_id>/files/<file_id>/subtitles/<subtitle_id>/stream", ["GET"], serve_subtitle, name="stream_share_subtitle"),
    path("shares/<share_id>/files/<file_id>/stream", ["GET"], stream_file, name="stream_share_file"),

    path("files", ["POST"], create_file_view, name="create file"),
    path("files/media-positions", ["POST"], get_files_media_position, name="returns a media position for many files"),
    path("files/<file_id>", ["PATCH"], edit_file_view, name="edit file"),
    path("files/<file_id>", ["GET"], get_file_info, name="get file info"),
    path("files/<file_id>/thumbnail", ["POST"], create_or_edit_thumbnail_view, name="create or edit thumbnail"),
    path("files/<file_id>/thumbnail", ["DELETE"], delete_thumbnail_view, name="delete a thumbnail"),
    path("files/<file_id>/media-position", ["PUT"], update_media_position_view, name="update media position"),
    path("files/<file_id>/tags", ["POST"], add_tag_view, name="add a tag"),
    path("files/<file_id>/tags", ["GET"], get_tags, name="get file tags"),
    path("files/<file_id>/tags/<tag_id>", ["DELETE"], remove_tag_view, name="remove a tag"),
    path("files/<file_id>/moments", ["GET"], get_moments, name="get a moment"),
    path("files/<file_id>/moments", ["POST"], add_moment_view, name="add a moment"),
    path("files/<file_id>/moments/<moment_id>", ["DELETE"], remove_moment_view, name="remove a moment"),
    path("files/<file_id>/subtitles", ["POST"], add_subtitle_view, name="add subtitle"),
    path("files/<file_id>/subtitles", ["GET"], get_subtitles, name="get file subtitles"),
    path("files/<file_id>/subtitles/<subtitle_id>", ["PATCH"], rename_subtitle_view, name="rename subtitle"),
    path("files/<file_id>/subtitles/<subtitle_id>", ["DELETE"], remove_subtitle_view, name="remove subtitle"),

    path("folders", ["POST"], create_folder_view, name="create folder"),
    path('folders/<folder_id>', ["GET"], get_folder_info, name="get files and folders from a folder id"),
    path('folders/<folder_id>/usage', ["GET"], get_usage, name="get size of all files in that folder to all user's files"),
    path("folders/<folder_id>/password", ["POST"], change_folder_password_view, name="change folder password"),
    path("folders/<folder_id>/password/reset", ["POST"], reset_folder_password_view, name="reset folder's password"),
    path("folders/<folder_id>/stats", ['GET'], get_folder_file_stats, name="get file stats for folder"),
    path("folders/<folder_id>/hash", ['GET'], get_folder_hash, name="get folder hash"),

    path("items/move", ["PATCH"], move_items_view, name="bulk move items"),
    path("items/moveToTrash", ["PATCH"], move_items_to_trash_view, name="bulk move items to trash"),
    path("items/restoreFromTrash", ["PATCH"], restore_from_trash_view, name="move items to trash"),
    path("items/delete", ["POST"], delete_view, name="bulk delete items"),

    path("items/<item_id>/more-info", ["GET"], fetch_additional_info, name="fetch more info about an item"),
    path("files/<item_id>/more-info", ["GET"], fetch_additional_info, name="fetch more info about a file"),
    path("items/<item_id>/rename", ["PATCH"], rename_view, name="rename an item"),
    path("items/<item_id>/password", ['GET'], check_password, name="check password"),

    path("ultraDownload/items/<item_id>", ['GET'], ultra_download_files_metadata, name="returns metadata about files"),
    path("ultraDownload/files/<file_id>", ['GET'], ultra_download_file_fragments_metadata, name="returns metadata about a single file"),
    path("ultraDownload/fragments/<fragment_id>", ['GET'], get_fragment_url_view, name="returns fragment metadata and discord fetch url"),

    path("zip", ["POST"], create_zip_model_view, name="create zip model"),
    path('zip/<zip_id>/stream', ['GET'], stream_zip_files, name="stream_zip"),

    django_path("auth/token/login", login_per_device_view, name="login"),
    django_path("auth/token/logout", logout_per_device_view, name="logout"),
    django_path("auth/register", register_user_view, name="register"),
    django_path("auth/password", change_password_view, name="change password"),
    django_path("auth/2fa/enroll", two_factor_enroll_view, name="two factor enroll"),
    django_path("auth/2fa/enroll/confirm", two_factor_enroll_confirm_view, name="two factor enroll confirm"),
    django_path("auth/2fa/disable", two_factor_disable_view, name="two factor disable"),

    path('auth/qrcode', ['POST'], get_qr_session_view, name='get qr code session'),
    path('auth/qrcode/<session_id>', ['PATCH'], authenticate_qr_session_view, name='authenticate a qr session'),
    path('auth/qrcode/<session_id>', ['GET'], get_qr_session_device_info_view, name='get new device info by session id'),
    path('auth/qrcode/<session_id>', ['DELETE'], cancel_pending_qr_session_view, name='cancel new device pending session'),
    path("auth/devices", ['GET'], list_active_devices_view, name="list active devices"),
    path("auth/devices/logout-all", ['POST'], logout_all_devices_view, name="logouts all devices"),
    path("auth/devices/<device_id>", ['DELETE'], revoke_device_view, name="revoke a device"),

    path('user/me', ['GET'], users_me, name="get current user"),
    path('user/can-upload/<folder_id>', ['GET'], can_upload, name="check if user is allowed to upload"),
    path("user/settings", ['PUT'], update_settings, name="update settings"),

    path("user/discord-settings", ['GET'], get_discord_settings_view, name="get discord settings"),
    path("user/discord-settings", ['PATCH'], update_attachment_name_view, name="update upload destination"),
    path("user/discord-settings", ['DELETE'], reset_discord_settings_view, name="reset discord settings"),
    path("user/discord-settings/setup", ['POST'], discord_settings_start_view, name="do auto setup"),
    path("user/discord-settings/create-webhooks", ['POST'], create_channel_and_webhook_view, name="add a channel and webhooks"),
    path("user/discord-settings/webhooks/<webhook_id>", ['DELETE'], delete_webhook_view, name="delete a webhook"),
    path("user/discord-settings/bots", ['POST'], add_bot_view, name="add a bot"),
    path("user/discord-settings/bots/<bot_id>", ['DELETE'], delete_bot_view, name="delete a bot"),
    path("user/discord-settings/credentials/<credential_id>/enable", ['POST'], reenable_credential_view, name="reenable a credential"),

    path("user/notifications", ['GET'], get_notifications_view, name="get user notifications"),
    path("user/notifications", ['POST'], set_notifications_read_status_view, name="set notifications read status"),
    path("user/trash", ["GET"], get_trash, name="trash"),
    path("user/search", ["POST"], search, name="search"),
    path("user/tags", ["GET"], get_all_tags, name="get tags"),

    path("shares", ['GET'], get_shares, name="get user's shares"),
    path("shares", ['POST'], create_share, name="create share"),
    path("shares/<token>/visits", ['GET'], get_share_visits, name="get share visits"),
    path("shares/<token>/visits/<visit_id>", ['GET'], get_visit_events, name="get access event data"),
    path("shares/<token>", ['DELETE'], delete_share, name="delete share"),
    path("shares/<token>", ['PATCH'], update_share_expiry, name="update share expiry"),
    path('shares/<token>', ['GET'], view_share, name='view_share'),
    path('shares/<token>/folders/<folder_id>', ['GET'], view_share, name='view_share'),
    path("shares/<token>/files/<file_id>/subtitles", ['GET'], share_get_subtitles, name="view share file all subtitles"),
    path("shares/<token>/password", ['GET'], check_share_password, name="check share password"),

    path("shares/<token>/zip", ['POST'], create_share_zip_model, name="create zip for share"),

    django_path('admin', admin.site.urls),
    django_path("", include("django_prometheus.urls")),

    path('healthcheck/', ['GET'], healthcheck_view, name='check health of the backend server'),

    # 80 endpoints
]

if settings.SILK_ENABLED:
    urlpatterns.append(django_path('silk/', include('silk.urls', namespace='silk')))
