import json
import logging
import ssl
from datetime import datetime, UTC
from threading import Lock
from typing import Optional
from urllib.parse import urlparse, parse_qs

import httpx
from httpx import Response

from website.discord.constants import ERROR_UNKNOWN_WEBHOOK, ERROR_UNKNOWN_CHANNEL
from website.constants import DISCORD_BASE_URL, cache
from website.core.errors import DiscordError, CannotProcessDiscordRequestError, NoAvailableDiscordCredentialError, DiscordErrorMaxRetries, DiscordTextError, BadRequestError
from website.discord.CredentialState import CredentialState
from website.discord.metrics import DiscordMetrics
from website.discord.UserState import UserState
from website.models import Bot, Webhook, DiscordAttachmentMixin
from website.queries.selectors import query_attachments
from website.services import cache_service


logger = logging.getLogger("Discord")
logger.setLevel(logging.INFO)

if not logger.hasHandlers():
    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    ch.setFormatter(formatter)
    logger.addHandler(ch)
class RawDiscordAPI:
    def __init__(self, timeout: float = 10.0):
        self.base_url = DISCORD_BASE_URL
        self.client = httpx.Client(timeout=timeout, verify=ssl.create_default_context())

    def request(self, method: str, path: str, token: Optional[str] = None, params: dict = None, json: dict = None, files: dict = None, headers: dict = None) -> httpx.Response:
        if headers is None:
            headers = {}

        if token:
            headers["Authorization"] = f"Bot {token}"

        url = f"{self.base_url}{path}"

        return DiscordMetrics.request("bot", self.client.request,
            method=method,
            url=url,
            params=params,
            json=json,
            files=files,
            headers=headers,
        )


class DiscordManager:
    MAX_RETRIES = 5

    def __init__(self):
        self._raw = RawDiscordAPI()
        self._users: dict[int, UserState] = {}
        self._lock = Lock()

    def get_user_state(self, user) -> UserState:
        state = self._users.get(user.id)
        if state:
            return state

        with self._lock:
            if user.id not in self._users:
                self._users[user.id] = UserState(user)
            return self._users[user.id]

    def remove_user_state(self, user) -> None:
        with self._lock:
            self._users.pop(user.id, None)

    def _post_request_check(self, state: UserState, credential: CredentialState, response):
        if response.is_success:
            return

        status = response.status_code

        try:
            data = response.json()
        except Exception:
            data = {}

        discord_code = data.get("code")
        if status == 401:
            state.block_credential(credential, None, "unauthorized", discord_code)
            DiscordMetrics.CREDENTIAL_BLOCKS.labels(credential.credential_type, "unauthorized").inc()
            return

        if status == 403:
            state.block_credential(credential, None, "forbidden", discord_code)
            DiscordMetrics.CREDENTIAL_BLOCKS.labels(credential.credential_type, "forbidden").inc()
            return

        if status == 404:
            if discord_code in (ERROR_UNKNOWN_WEBHOOK, ERROR_UNKNOWN_CHANNEL):
                state.block_credential(credential, None, "notFound", discord_code)
                DiscordMetrics.CREDENTIAL_BLOCKS.labels(credential.credential_type, "not_found").inc()
            return

        if status == 429:
            is_global = data.get("global", False)
            if is_global:
                state.block_credential(credential, None, "cloudflareGlobalLimit", discord_code)
                DiscordMetrics.CREDENTIAL_BLOCKS.labels(credential.credential_type, "global_rate_limit").inc()
                return

    def execute_bot_once(self, user, method: str, url: str, bot: Optional[Bot] = None, json=None, params=None, files=None):
        state = self.get_user_state(user)
        credential = DiscordMetrics.acquire("bot", state.acquire_token, bot)

        headers = {}
        if credential.credential_type == "bot":
            headers["Authorization"] = f"Bot {credential.secret}"

        try:
            response = self._raw.request(
                method=method,
                path=url,
                headers=headers,
                json=json,
                params=params,
                files=files,
            )
            self._post_request_check(state, credential, response)

            # todo fix this to ensure its ALWAYS called
            state.update_from_headers(credential, response.headers)

            if response.is_error:
                raise DiscordError(response)

        finally:
            state.release(credential)

        return response

    def execute_bot_with_retries(self, user, method: str, url: str, bot: Optional[Bot] = None, json=None, params=None, files=None):
        errors = []
        discord_attempts = 0
        unavailable_attempts = 0

        while discord_attempts < self.MAX_RETRIES:
            try:
                response = self.execute_bot_once(user, method, url, bot=bot, json=json, params=params, files=files)
            except DiscordError as exc:
                discord_attempts += 1
                if exc.status in (429, 500, 502, 503):
                    errors.append(exc)
                    DiscordMetrics.sleep("bot", "rate_limit" if exc.status == 429 else "server_error", exc.retry_after)
                    continue
                else:
                    raise exc
            except NoAvailableDiscordCredentialError as exc:
                if exc.retry_after is None:
                    unavailable_attempts += 1
                    errors.append(exc)
                    if unavailable_attempts >= self.MAX_RETRIES:
                        raise DiscordErrorMaxRetries(errors)
                    delay = min(2 ** unavailable_attempts, 5)
                else:
                    delay = exc.retry_after
                DiscordMetrics.sleep("bot", "credential_unavailable", max(delay, 0.1))
                continue

            if response.is_success:
                return response

            discord_attempts += 1
            errors.append(DiscordError(response))

        raise DiscordErrorMaxRetries(errors)

    def execute_webhook_once(self, user, method: str, path: str, webhook: Optional[Webhook] = None, json=None, params=None, files=None):
        state = self.get_user_state(user)
        credential = DiscordMetrics.acquire("webhook", state.acquire_webhook, webhook)

        url = f"{credential.secret}{path}"

        try:
            response = DiscordMetrics.request("webhook", self._raw.client.request,
                method=method,
                url=url,
                json=json,
                params=params,
                files=files,
            )
            self._post_request_check(state, credential, response)
            state.update_from_headers(credential, response.headers)

            if response.is_error:
                raise DiscordError(response)

        finally:
            state.release(credential)

        return response

    def execute_webhook_with_retries(self, user, method: str, path: str, webhook: Optional[Webhook] = None, json=None, params=None, files=None):
        errors = []
        discord_attempts = 0
        unavailable_attempts = 0

        while discord_attempts < self.MAX_RETRIES:
            try:
                response = self.execute_webhook_once(user, method, path=path, webhook=webhook, json=json, params=params, files=files)
            except DiscordError as exc:
                discord_attempts += 1
                if exc.status in (429, 500, 502, 503):
                    errors.append(exc)
                    DiscordMetrics.sleep("webhook", "rate_limit" if exc.status == 429 else "server_error", exc.retry_after)
                    continue
                else:
                    raise exc
            except NoAvailableDiscordCredentialError as exc:
                if exc.retry_after is None:
                    unavailable_attempts += 1
                    errors.append(exc)
                    if unavailable_attempts >= self.MAX_RETRIES:
                        raise DiscordErrorMaxRetries(errors)
                    delay = min(2 ** unavailable_attempts, 10)
                else:
                    delay = exc.retry_after
                DiscordMetrics.sleep("webhook", "credential_unavailable", max(delay, 0.1))
                continue
            except CannotProcessDiscordRequestError as exc:
                discord_attempts += 1
                errors.append(exc)
                DiscordMetrics.sleep("webhook", "cannot_process", min(2 ** discord_attempts, 10))
                continue

            if response.is_success:
                return response

            discord_attempts += 1
            errors.append(DiscordError(response))

        raise DiscordErrorMaxRetries(errors)


class DiscordService:
    def __init__(self, base_url: str = DISCORD_BASE_URL):
        self.manager = DiscordManager()
        self.base_url = base_url

    # -------------------------
    # Internal helpers
    # -------------------------
    def remove_user_state(self, user):
        self.manager.remove_user_state(user)

    def get_author(self, message_id):
        attachments = query_attachments(message_id=message_id)
        if attachments:
            return attachments[0].author
        raise DiscordTextError(f"Unable to find author associated with message ID={message_id}", 404)

    def get_user_state(self, user) -> UserState:
        return self.manager.get_user_state(user)

    def _get_channel_id_for_message(self, message_id: str) -> str:
        attachments = query_attachments(message_id=message_id)
        if attachments:
            return attachments[0].channel.discord_id
        raise DiscordTextError(f"Unable to find channel id associated with message ID={message_id}", 404)

    def _calculate_expiry(self, message: dict) -> float:
        try:
            url = message["attachments"][0]["url"]
            parsed_url = urlparse(url)
            query_params = parse_qs(parsed_url.query)
            ex_param = query_params.get("ex", [None])[0]
            if ex_param is None:
                raise ValueError("The 'ex' parameter is missing in the URL")
            expiry_timestamp = int(ex_param, 16)
            expiry_datetime = datetime.fromtimestamp(expiry_timestamp, UTC)
            current_datetime = datetime.now(UTC)
            ttl_seconds = (expiry_datetime - current_datetime).total_seconds()
            return max(ttl_seconds, 0)
        except (KeyError, IndexError, ValueError):
            return 60 * 60 * 24

    def _discord_path(self, path: str) -> str:
        # append / if needed
        return path if path.startswith("/") else f"/{path}"

    # -------------------------
    # Core Discord operations (bot)
    # -------------------------

    def get_message(self, user, channel_id: str, message_id: str, retries: bool = True) -> dict:
        key = cache_service.get_discord_message_key(message_id)
        cached = cache.get(key)
        metric_context = DiscordMetrics._cache_result.get()
        if metric_context is not None:
            metric_context["result"] = "hit" if cached else "miss"
            DiscordMetrics.FILE_URL_CACHE.labels(metric_context["result"]).inc()
        if cached:
            return cached

        path = self._discord_path(f"/channels/{channel_id}/messages/{message_id}")
        if retries:
            response = self.manager.execute_bot_with_retries(user, "GET", path)
        else:
            response = self.manager.execute_bot_once(user, "GET", path)
        message = response.json()
        key = cache_service.get_discord_message_key(message["id"])
        cache.set(key, message, timeout=self._calculate_expiry(message))
        return message

    def delete_message(self, user, channel_id, message_id: str) -> Response:
        path = self._discord_path(f"/channels/{channel_id}/messages/{message_id}")
        return self.manager.execute_bot_with_retries(user, "DELETE", path)

    def bulk_delete_messages(self, user, channel_id, message_ids: list[str]) -> Response:
        path = self._discord_path(f"/channels/{channel_id}/messages/bulk-delete")
        payload = {"messages": message_ids}
        return self.manager.execute_bot_with_retries(user, "POST", path, json=payload)

    def get_file_url(self, user, message_id: str, attachment_id: str, channel_id: str, retries: bool = True) -> str:
        with DiscordMetrics.file_url_resolution():
            return self._resolve_file_url(user, message_id, attachment_id, channel_id, retries)

    def _resolve_file_url(self, user, message_id, attachment_id, channel_id, retries):
        message = self.get_message(user, channel_id, message_id, retries)
        for attachment in message.get("attachments", []):
            if attachment.get("id") == attachment_id:
                return attachment.get("url")
        raise BadRequestError(f"File with attachment_id={attachment_id} not found in message_id={message_id}")

    def get_attachment_url(self, user, resource: DiscordAttachmentMixin, retries: bool = False) -> str:
        return self.get_file_url(user, resource.message_id, resource.attachment_id, resource.channel.discord_id, retries=retries)

    # -------------------------
    # Attachment editing
    # -------------------------
    def edit_attachments_webhook(self, user, webhook: Webhook, message_id: str, attachment_ids_to_keep: list[str]) -> httpx.Response:
        payload = {"attachments": [{"id": a_id} for a_id in attachment_ids_to_keep]}
        path = self._discord_path(f"/messages/{message_id}")
        return self.manager.execute_webhook_with_retries(user, "PATCH", path, webhook, json=payload)

    def send_files_webhook(self, user, files: list[tuple[str, bytes]]) -> dict:
        multipart = []
        payload = {"attachments": []}

        for i, (name, data) in enumerate(files):
            multipart.append(("files[%d]" % i, (name, data)))
            payload["attachments"].append({"id": i, "filename": name})

        resp = self.manager.execute_webhook_with_retries(user, "POST", "?wait=true", json={"payload_json": json.dumps(payload)}, files=multipart)

        return resp.json()

    # -------------------------
    # Fetch / pagination
    # -------------------------

    def fetch_messages(self, user, channel_id: str, limit: int = 100):
        path = self._discord_path(f"/channels/{channel_id}/messages")
        params = {"limit": int(limit)}

        while True:
            response = self.manager.execute_bot_with_retries(user, "GET", path, params=params)
            batch = response.json()
            if not batch:
                break
            yield batch
            params["before"] = batch[-1]["id"]

    def fetch_all_messages(self, user, channel_id: str, limit: int = 100):
        for batch in self.fetch_messages(user, channel_id, limit=limit):
            for msg in batch:
                yield msg


discord = DiscordService()
