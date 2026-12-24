import json
import logging
import math
import time
from typing import Optional, Dict, Any

from django_redis import get_redis_connection

from website.core.errors import BadRequestError, DiscordBlockError, NoAvailableDiscordCredentialError
from website.core.helpers import normalize_blocked_until
from website.discord.CredentialState import CredentialState, CredentialType
from website.discord.utils import decode_redis_hash
from website.models import DiscordSettings, Webhook, Bot, Channel


logger = logging.getLogger("Discord")


class UserState:
    """
    Redis-backed replacement for the original in-memory UserState.

    Persistent/static user snapshot:
      - guild_id
      - channels
      - max_concurrent_per_token
      - mapping of credentials

    Mutable runtime state in Redis per credential:
      - requests_remaining
      - reset_timestamp
      - in_flight
      - blocked_until
      - block_reason
      - discord_error_code

    Global mutable runtime state in Redis:
      - _blocked_until
    """

    REDIS_PREFIX = "discord_user_state"
    INITIALIZED_FIELD = "initialized"

    def __init__(self, user, max_concurrent_per_token: int = 10):
        self.user = user
        self.max_concurrent_per_token = max_concurrent_per_token
        self._redis = get_redis_connection()
        self._initialize()

    def _user_key(self) -> str:
        return f"{self.REDIS_PREFIX}:user:{self.user.id}"

    def _meta_key(self) -> str:
        return f"{self._user_key()}:meta"

    def _initialization_lock_key(self) -> str:
        return f"{self._user_key()}:initialization_lock"

    def _channels_key(self) -> str:
        return f"{self._user_key()}:channels"

    def _credentials_set_key(self) -> str:
        return f"{self._user_key()}:credentials"

    def _credentials_by_secret_key(self) -> str:
        return f"{self._user_key()}:credentials_by_secret"

    def _credential_key(self, secret: str) -> str:
        return f"{self._user_key()}:credential:{secret}"

    # ------------------------------------------------------------------
    # Lua scripts
    # ------------------------------------------------------------------

    @property
    def _acquire_script(self):
        return self._redis.register_script("""
            local now = tonumber(ARGV[1])
            local max_concurrent = tonumber(ARGV[2])
            local requested_type = ARGV[3]
            local requested_secret = ARGV[4]
            
            local global_blocked_until_raw = redis.call('HGET', KEYS[1], 'blocked_until')
            if global_blocked_until_raw and global_blocked_until_raw ~= '' then
                local global_blocked_until
                if global_blocked_until_raw == 'inf' then
                    global_blocked_until = math.huge
                else
                    global_blocked_until = tonumber(global_blocked_until_raw)
                end
            
                if global_blocked_until and now < global_blocked_until then
                    return cjson.encode({ ok = false, code = 'GLOBAL_BLOCK', retry_after = global_blocked_until - now })
                else
                    redis.call('HDEL', KEYS[1], 'blocked_until')
                end
            end
            
            if requested_secret ~= '' then
                local credential_key = redis.call('HGET', KEYS[2], requested_secret)
                if not credential_key then
                    return cjson.encode({ ok = false, code = 'NOT_FOUND' })
                end
            
                local ctype = redis.call('HGET', credential_key, 'credential_type')
                if requested_type ~= '' and ctype ~= requested_type then
                    return cjson.encode({ ok = false, code = 'TYPE_MISMATCH' })
                end
            
                local blocked_until_raw = redis.call('HGET', credential_key, 'blocked_until')
                if blocked_until_raw and blocked_until_raw ~= '' then
                    local blocked_until
                    if blocked_until_raw == 'inf' then
                        blocked_until = math.huge
                    else
                        blocked_until = tonumber(blocked_until_raw)
                    end
            
                    if blocked_until and now < blocked_until then
                        return cjson.encode({ ok = false, code = 'CREDENTIAL_BLOCKED' })
                    end
                end
            
                local reset_ts_raw = redis.call('HGET', credential_key, 'reset_timestamp')
                if reset_ts_raw and reset_ts_raw ~= '' then
                    local reset_ts = tonumber(reset_ts_raw)
                    if reset_ts and now >= reset_ts then
                        local rate_limit = tonumber(redis.call('HGET', credential_key, 'rate_limit') or '5')
                        redis.call('HSET', credential_key, 'requests_remaining', rate_limit)
                        redis.call('HSET', credential_key, 'reset_timestamp', '')
                    end
                end
            
                local requests_remaining = tonumber(redis.call('HGET', credential_key, 'requests_remaining') or '0')
                local in_flight = tonumber(redis.call('HGET', credential_key, 'in_flight') or '0')
            
                -- requests_remaining excludes requests already reserved by this
                -- allocator. Add in_flight back to obtain the current window's
                -- total usable budget, then cap concurrency by that budget.
                local effective_max_concurrent = math.min(max_concurrent, requests_remaining + in_flight)
                if requests_remaining > 0 and in_flight < effective_max_concurrent then
                    redis.call('HINCRBY', credential_key, 'requests_remaining', -1)
                    redis.call('HINCRBY', credential_key, 'in_flight', 1)
                    return cjson.encode({ ok = true, credential_key = credential_key })
                end
            
                return cjson.encode({ ok = false, code = 'UNAVAILABLE' })
            end
            
            local credentials = redis.call('SMEMBERS', KEYS[3])
            for _, credential_key in ipairs(credentials) do
                local ctype = redis.call('HGET', credential_key, 'credential_type')
            
                if requested_type == '' or ctype == requested_type then
                    local blocked_until_raw = redis.call('HGET', credential_key, 'blocked_until')
            
                    local blocked = false
                    if blocked_until_raw and blocked_until_raw ~= '' then
                        local blocked_until
                        if blocked_until_raw == 'inf' then
                            blocked_until = math.huge
                        else
                            blocked_until = tonumber(blocked_until_raw)
                        end
            
                        if blocked_until and now < blocked_until then
                            blocked = true
                        end
                    end
            
                    if not blocked then
                        local reset_ts_raw = redis.call('HGET', credential_key, 'reset_timestamp')
                        if reset_ts_raw and reset_ts_raw ~= '' then
                            local reset_ts = tonumber(reset_ts_raw)
                            if reset_ts and now >= reset_ts then
                                local rate_limit = tonumber(redis.call('HGET', credential_key, 'rate_limit') or '5')
                                redis.call('HSET', credential_key, 'requests_remaining', rate_limit)
                                redis.call('HSET', credential_key, 'reset_timestamp', '')
                            end
                        end
            
                        local requests_remaining = tonumber(redis.call('HGET', credential_key, 'requests_remaining') or '0')
                        local in_flight = tonumber(redis.call('HGET', credential_key, 'in_flight') or '0')
            
                        local effective_max_concurrent = math.min(max_concurrent, requests_remaining + in_flight)
                        if requests_remaining > 0 and in_flight < effective_max_concurrent then
                            redis.call('HINCRBY', credential_key, 'requests_remaining', -1)
                            redis.call('HINCRBY', credential_key, 'in_flight', 1)
                            return cjson.encode({ ok = true, credential_key = credential_key })
                        end
                    end
                end
            end
            
            return cjson.encode({ ok = false, code = 'NO_CREDENTIALS' })
            """)

    @property
    def _release_script(self):
        return self._redis.register_script("""
            local in_flight = tonumber(redis.call('HGET', KEYS[1], 'in_flight') or '0')
            if in_flight > 0 then
                redis.call('HINCRBY', KEYS[1], 'in_flight', -1)
            end
            return 1
            """)

    @property
    def _available_credential_count_script(self):
        return self._redis.register_script("""
            local now = tonumber(ARGV[1])
            local max_concurrent = tonumber(ARGV[2])
            local requested_type = ARGV[3]

            local global_blocked_until_raw = redis.call('HGET', KEYS[1], 'blocked_until')
            if global_blocked_until_raw and global_blocked_until_raw ~= '' then
                local global_blocked_until
                if global_blocked_until_raw == 'inf' then
                    global_blocked_until = math.huge
                else
                    global_blocked_until = tonumber(global_blocked_until_raw)
                end

                if global_blocked_until and now < global_blocked_until then
                    return 0
                end
                redis.call('HDEL', KEYS[1], 'blocked_until')
            end

            local available = 0
            local credentials = redis.call('SMEMBERS', KEYS[2])
            for _, credential_key in ipairs(credentials) do
                if redis.call('HGET', credential_key, 'credential_type') == requested_type then
                    local blocked = false
                    local blocked_until_raw = redis.call('HGET', credential_key, 'blocked_until')
                    if blocked_until_raw and blocked_until_raw ~= '' then
                        local blocked_until
                        if blocked_until_raw == 'inf' then
                            blocked_until = math.huge
                        else
                            blocked_until = tonumber(blocked_until_raw)
                        end
                        blocked = blocked_until and now < blocked_until
                    end

                    if not blocked then
                        local reset_ts_raw = redis.call('HGET', credential_key, 'reset_timestamp')
                        if reset_ts_raw and reset_ts_raw ~= '' then
                            local reset_ts = tonumber(reset_ts_raw)
                            if reset_ts and now >= reset_ts then
                                local rate_limit = tonumber(redis.call('HGET', credential_key, 'rate_limit') or '5')
                                redis.call('HSET', credential_key, 'requests_remaining', rate_limit)
                                redis.call('HSET', credential_key, 'reset_timestamp', '')
                            end
                        end

                        local requests_remaining = tonumber(redis.call('HGET', credential_key, 'requests_remaining') or '0')
                        local in_flight = tonumber(redis.call('HGET', credential_key, 'in_flight') or '0')
                        local effective_max_concurrent = math.min(max_concurrent, requests_remaining + in_flight)
                        if requests_remaining > 0 and in_flight < effective_max_concurrent then
                            available = available + 1
                        end
                    end
                end
            end

            return available
            """)

    @property
    def _block_credential_script(self):
        return self._redis.register_script("""
            local retry_after = ARGV[1]
            local reason = ARGV[2]
            local discord_error_code = ARGV[3]
            local now = tonumber(ARGV[4])

            local blocked_until = 'inf'
            if retry_after ~= '' then
                blocked_until = tostring(now + tonumber(retry_after))
            end

            redis.call('HSET', KEYS[1],
                'blocked_until', blocked_until,
                'block_reason', reason,
                'discord_error_code', discord_error_code
            )

            return 1
            """)

    @property
    def _unblock_credential_script(self):
        return self._redis.register_script("""
            redis.call('HSET', KEYS[1],
                'blocked_until', '',
                'block_reason', '',
                'discord_error_code', ''
            )
            return 1
            """)

    @property
    def _update_from_headers_script(self):
        return self._redis.register_script("""
            local remaining = ARGV[1]
            local reset = ARGV[2]
            local rate_limit = ARGV[3]
            local now = tonumber(ARGV[4])

            -- Ignore a late response from a window which has already expired.
            if reset ~= '' and tonumber(reset) <= now then
                return 1
            end

            if rate_limit ~= '' then
                local current_limit = tonumber(redis.call('HGET', KEYS[1], 'rate_limit'))
                local reported_limit = tonumber(rate_limit)
                if not current_limit or reported_limit < current_limit then
                    redis.call('HSET', KEYS[1], 'rate_limit', reported_limit)
                end
            end

             -- The allocator reserved one local request slot before sending.
             -- Some Discord responses (notably missing-message 404s) provide no
             -- usable rate-limit window. Return that slot on completion so the
             -- credential cannot become permanently exhausted without a reset.
             if remaining == '' and reset == '' then
                 local current_limit = tonumber(redis.call('HGET', KEYS[1], 'rate_limit') or '5')
                 local current_remaining = tonumber(redis.call('HGET', KEYS[1], 'requests_remaining') or '0')
                 redis.call('HSET', KEYS[1], 'requests_remaining', math.min(current_limit, current_remaining + 1))
                 return 1
             end

            if remaining ~= '' then
                local current_remaining = tonumber(redis.call('HGET', KEYS[1], 'requests_remaining') or remaining)
                -- Concurrent responses can arrive out of order. Never let an
                -- older, larger header restore locally reserved request slots.
                redis.call('HSET', KEYS[1], 'requests_remaining', math.min(current_remaining, tonumber(remaining)))
            end

            if reset ~= '' then
                local current_reset = tonumber(redis.call('HGET', KEYS[1], 'reset_timestamp'))
                if not current_reset or tonumber(reset) > current_reset then
                    redis.call('HSET', KEYS[1], 'reset_timestamp', reset)
                end
            end

            return 1
            """)

    # ------------------------------------------------------------------
    # Public serialization
    # ------------------------------------------------------------------

    def _ensure_initialized(self):
        if self._redis.hexists(self._meta_key(), self.INITIALIZED_FIELD):
            return

        with self._redis.lock(self._initialization_lock_key(), timeout=30, blocking_timeout=30):
            if not self._redis.hexists(self._meta_key(), self.INITIALIZED_FIELD):
                logger.warning(
                    "Redis state missing for user %s; rebuilding with defaults",
                    self.user.id,
                )
                self._initialize()

    def to_dict(self) -> Dict[str, Any]:
        self._ensure_initialized()
        meta = decode_redis_hash(self._redis.hgetall(self._meta_key()))
        credential_keys = [
            k.decode() if isinstance(k, bytes) else k
            for k in self._redis.smembers(self._credentials_set_key())
        ]

        bots = []
        webhooks = []

        for credential_key in credential_keys:
            state = CredentialState.from_redis_hash(self._redis.hgetall(credential_key))
            if state.credential_type == "bot":
                bots.append(state.to_dict())
            elif state.credential_type == "webhook":
                webhooks.append(state.to_dict())

        channels = [
            c.decode() if isinstance(c, bytes) else c
            for c in self._redis.lrange(self._channels_key(), 0, -1)
        ]

        blocked_until_raw = meta.get("blocked_until")
        if blocked_until_raw == "inf":
            blocked_until = float("inf")
        elif blocked_until_raw in (None, "", "None"):
            blocked_until = None
        else:
            blocked_until = float(blocked_until_raw)

        return {
            "user_id": self.user.id,
            "guild_id": meta.get("guild_id"),
            "channels": channels,
            "max_concurrent_per_token": int(meta.get("max_concurrent_per_token", self.max_concurrent_per_token)),
            "available_bot_count": self.get_available_credential_count("bot"),
            "available_webhook_count": self.get_available_credential_count("webhook"),
            "_blocked_until": normalize_blocked_until(blocked_until),
            "bots": bots,
            "webhooks": webhooks,
        }

    # ------------------------------------------------------------------
    # Initialization from Django DB into Redis
    # ------------------------------------------------------------------

    def _initialize(self):
        settings = DiscordSettings.objects.get(user=self.user)
        bots = Bot.objects.filter(owner=self.user)
        webhooks = Webhook.objects.filter(owner=self.user)
        channels = Channel.objects.filter(owner=self.user)

        if not settings.auto_setup_complete:
            raise BadRequestError("No discord settings. Perform auto complete")

        pipe = self._redis.pipeline()

        pipe.delete(self._meta_key())
        pipe.delete(self._channels_key())
        pipe.delete(self._credentials_by_secret_key())

        existing = self._redis.smembers(self._credentials_set_key())
        if existing:
            pipe.delete(*existing)

        pipe.delete(self._credentials_set_key())

        pipe.hset(self._meta_key(), mapping={
            self.INITIALIZED_FIELD: 1,
            "guild_id": settings.guild_id,
            "max_concurrent_per_token": self.max_concurrent_per_token,
            "blocked_until": "",
        })

        channel_ids = [c.discord_id for c in channels]
        if channel_ids:
            pipe.rpush(self._channels_key(), *channel_ids)

        states = [CredentialState.new_bot(bot) for bot in bots]
        states.extend(CredentialState.new_webhook(webhook) for webhook in webhooks)

        for state in states:
            credential_key = self._credential_key(state.secret)
            pipe.hset(credential_key, mapping=state.to_redis_hash())
            pipe.hset(self._credentials_by_secret_key(), state.secret, credential_key)
            pipe.sadd(self._credentials_set_key(), credential_key)

        pipe.execute()

    # ------------------------------------------------------------------
    # Global block
    # ------------------------------------------------------------------

    def ensure_not_blocked(self):
        self._ensure_initialized()
        blocked_until_raw = self._redis.hget(self._meta_key(), "blocked_until")
        if blocked_until_raw in (None, "", "None"):
            return

        if blocked_until_raw == "inf":
            remaining = float("inf")
            raise DiscordBlockError("Discord temporarily blocked us :(", retry_after=remaining)

        blocked_until = float(blocked_until_raw)
        now = time.time()

        if now < blocked_until:
            remaining = blocked_until - now
            raise DiscordBlockError("Discord temporarily blocked us :(", retry_after=remaining)

        self._redis.hset(self._meta_key(), "blocked_until", "")

    # ------------------------------------------------------------------
    # Acquire
    # ------------------------------------------------------------------

    def _acquire(self, credential_type: Optional[CredentialType] = None, secret: Optional[str] = None) -> CredentialState:
        self._ensure_initialized()
        result_raw = self._acquire_script(
            keys=[self._meta_key(), self._credentials_by_secret_key(), self._credentials_set_key()],
            args=[time.time(), self.max_concurrent_per_token, credential_type or "", secret or ""],
        )

        result = json.loads(result_raw)

        if result["ok"]:
            return CredentialState.from_redis_hash(self._redis.hgetall(result["credential_key"]))

        code = result["code"]

        if code == "GLOBAL_BLOCK":
            raise DiscordBlockError("Discord temporarily blocked us :(", retry_after=result["retry_after"])
        if code == "NOT_FOUND":
            raise BadRequestError("Requested credential not found")
        if code == "TYPE_MISMATCH":
            raise BadRequestError("Credential type mismatch")
        if code == "CREDENTIAL_BLOCKED":
            raise BadRequestError("Credential is temporarily blocked")
        if code == "UNAVAILABLE":
            raise NoAvailableDiscordCredentialError(
                "Credential currently unavailable",
                retry_after=self._credential_retry_after(credential_type, secret),
            )
        if code == "NO_CREDENTIALS":
            raise NoAvailableDiscordCredentialError(
                "No credentials available right now",
                retry_after=self._credential_retry_after(credential_type, secret),
            )

        raise RuntimeError(f"Unexpected acquire error: {code}")

    def _credential_retry_after(self, credential_type: Optional[CredentialType], secret: Optional[str] = None):
        """Return the nearest time a matching credential may become available."""
        now = time.time()
        waits = []
        for credential in self.get_all_credentials().values():
            if credential_type and credential.credential_type != credential_type:
                continue
            if secret and credential.secret != secret:
                continue
            if credential.blocked_until is not None:
                if not math.isinf(credential.blocked_until) and credential.blocked_until > now:
                    waits.append(credential.blocked_until - now)
                continue
            if (credential.requests_remaining <= 0 and credential.reset_timestamp is not None
                    and credential.reset_timestamp > now):
                waits.append(credential.reset_timestamp - now)
            elif credential.in_flight > 0:
                waits.append(0.1)
        return min(waits) if waits else None

    def acquire_token(self, bot: Optional["Bot"] = None) -> CredentialState:
        secret = bot.token if bot else None
        return self._acquire("bot", secret)

    def acquire_webhook(self, webhook: Optional["Webhook"] = None) -> CredentialState:
        secret = webhook.url if webhook else None
        return self._acquire("webhook", secret)

    def get_available_credential_count(self, credential_type: CredentialType) -> int:
        if credential_type not in ("bot", "webhook"):
            raise ValueError("credential_type must be 'bot' or 'webhook'")
        self._ensure_initialized()
        return int(self._available_credential_count_script(
            keys=[self._meta_key(), self._credentials_set_key()],
            args=[time.time(), self.max_concurrent_per_token, credential_type],
        ))

    # ------------------------------------------------------------------
    # Release
    # ------------------------------------------------------------------
    def release(self, credential: CredentialState):
        self._ensure_initialized()
        self._release_script(keys=[self._credential_key(credential.secret)], args=[])

    # ------------------------------------------------------------------
    # Block / unblock credential
    # ------------------------------------------------------------------

    def block_credential(self, credential: CredentialState, retry_after_seconds: Optional[float], reason: str, discord_error_code: int):
        self._ensure_initialized()
        self._block_credential_script(
            keys=[self._credential_key(credential.secret)],
            args=[
                "" if retry_after_seconds is None else float(retry_after_seconds),
                reason or "",
                "" if discord_error_code is None else int(discord_error_code),
                float(time.time()),
            ]
        )

    def unblock_credential(self, credential: CredentialState):
        self._ensure_initialized()
        self._unblock_credential_script(keys=[self._credential_key(credential.secret)], args=[])

    # ------------------------------------------------------------------
    # Lookup by discord credential id
    # ------------------------------------------------------------------

    def get_credential_from_id(self, credential_id: str) -> Optional[CredentialState]:
        self._ensure_initialized()
        credential_keys = [
            k.decode() if isinstance(k, bytes) else k
            for k in self._redis.smembers(self._credentials_set_key())
        ]

        for credential_key in credential_keys:
            data = decode_redis_hash(self._redis.hgetall(credential_key))

            if data.get("discord_id") == credential_id:
                return CredentialState.from_redis_hash(data)

        return None

    # ------------------------------------------------------------------
    # Update from headers
    # ------------------------------------------------------------------

    def update_from_headers(self, credential: CredentialState, headers: dict):
        self._ensure_initialized()
        remaining = headers.get("X-RateLimit-Remaining")
        rate_limit = headers.get("X-RateLimit-Limit")
        reset_after = headers.get("X-RateLimit-Reset-After")
        now = time.time()

        if reset_after is not None:
            reset = now + float(reset_after)
        else:
            reset = headers.get("X-RateLimit-Reset")

        self._update_from_headers_script(
            keys=[self._credential_key(credential.secret)],
            args=[
                "" if remaining is None else int(remaining),
                "" if reset is None else float(reset),
                "" if rate_limit is None else int(rate_limit),
                now,
            ],
        )

    def get_all_credentials(self) -> Dict[str, CredentialState]:
        self._ensure_initialized()
        result = {}

        for k in self._redis.smembers(self._credentials_set_key()):
            key = k.decode() if isinstance(k, bytes) else k
            data = self._redis.hgetall(key)
            c = CredentialState.from_redis_hash(data)
            result[c.secret] = c

        return result
