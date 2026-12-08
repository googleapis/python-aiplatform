# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Shared routing-token expiry and refresh-coalescing helpers for Sandboxes."""

import asyncio
import base64
import collections
import json
import logging
import math
import threading
import time
from typing import Any, Awaitable, Callable, Optional
import weakref

_DEFAULT_LEEWAY_SECONDS = 300
_REFRESH_COOLDOWN_SECONDS = 30.0
_REFRESH_CACHE_MAX_SIZE = 256
_NON_WEAKREF_LOOP_CACHE_MAX_SIZE = 64

_refresh_locks_guard = threading.Lock()
_refresh_state_by_owner: Any = weakref.WeakKeyDictionary()


def refresh_state_owner_for(module_instance: object) -> object:
    """Returns the shared state owner (api_client when available, else self)."""
    try:
        api_client = module_instance._api_client  # type: ignore[attr-defined]
    except AttributeError:
        return module_instance
    return api_client if api_client is not None else module_instance


def _get_refresh_state(
    owner: object, *, create: bool = False
) -> Optional[dict[str, Any]]:
    """Returns refresh state for owner, or None when absent and create is False."""
    try:
        state = _refresh_state_by_owner.get(owner)
        if state is None and create:
            state = {}
            _refresh_state_by_owner[owner] = state
        return state
    except TypeError:
        try:
            owner_dict = vars(owner)
        except TypeError:
            return None
        state = owner_dict.get("_sandbox_refresh_state")
        if state is None and create:
            state = {}
            owner_dict["_sandbox_refresh_state"] = state
        return state


def get_sync_lock(owner: object, sandbox_name: str) -> threading.Lock:
    """Returns a per-sandbox sync lock scoped to owner."""
    with _refresh_locks_guard:
        state = _get_refresh_state(owner, create=True)
        if state is None:
            return threading.Lock()
        locks = state.setdefault("sync_locks", weakref.WeakValueDictionary())
        lock = locks.get(sandbox_name)
        if lock is None:
            lock = threading.Lock()
            locks[sandbox_name] = lock
        return lock


def get_async_lock(
    owner: object, sandbox_name: str, loop: Optional[Any] = None
) -> asyncio.Lock:
    """Returns a per-(loop, sandbox) asyncio.Lock scoped to owner.

    Uses asyncio.get_running_loop() when loop is None.
    """
    running_loop = asyncio.get_running_loop() if loop is None else loop
    with _refresh_locks_guard:
        state = _get_refresh_state(owner, create=True)
        if state is None:
            return asyncio.Lock()
        loop_locks = state.setdefault("async_locks", weakref.WeakKeyDictionary())
        try:
            locks = loop_locks.get(running_loop)
            if locks is None:
                locks = weakref.WeakValueDictionary()
                loop_locks[running_loop] = locks
        except TypeError:
            # Fallback for event loops that do not support weak references (e.g.
            # uvloop.Loop): key by id(loop) and prune closed loops to stay bounded.
            fallback = state.setdefault("async_locks_by_id", collections.OrderedDict())
            loop_id = id(running_loop)
            stale_ids = [
                lid
                for lid, (stored_loop, _) in fallback.items()
                if stored_loop.is_closed()
            ]
            for lid in stale_ids:
                del fallback[lid]
            entry = fallback.get(loop_id)
            if entry is not None and entry[0] is running_loop:
                locks = entry[1]
                fallback.move_to_end(loop_id)
            else:
                locks = weakref.WeakValueDictionary()
                fallback[loop_id] = (running_loop, locks)
                fallback.move_to_end(loop_id)
                while len(fallback) > _NON_WEAKREF_LOOP_CACHE_MAX_SIZE:
                    fallback.popitem(last=False)
        lock = locks.get(sandbox_name)
        if lock is None:
            lock = asyncio.Lock()
            locks[sandbox_name] = lock
        return lock


def get_cached_refresh_for(
    owner: object,
    sandbox_name: str,
    *,
    require_endpoint: bool = True,
) -> Optional[tuple[Optional[float], Any, float]]:
    """Returns (fetched_at, connection_info, failure_until) or None if uncached."""
    cache_key = (sandbox_name, require_endpoint)
    with _refresh_locks_guard:
        state = _get_refresh_state(owner)
        if state is None:
            return None
        cache = state.get("cache")
        if cache is None:
            return None
        entry = cache.get(cache_key)
        if entry is not None:
            cache.move_to_end(cache_key)
        return entry


def record_refresh_result_for(
    owner: object,
    sandbox_name: str,
    connection_info: Any,
    *,
    require_endpoint: bool = True,
    now_monotonic: Optional[float] = None,
    record_failure: Optional[bool] = None,
) -> None:
    """Records a refresh result in the bounded per-owner cache.

    Uses time.monotonic() when now_monotonic is None; treats connection_info
    being None as a failed refresh when record_failure is None.
    """
    cache_key = (sandbox_name, require_endpoint)
    timestamp = time.monotonic() if now_monotonic is None else now_monotonic
    is_failure = connection_info is None if record_failure is None else record_failure
    with _refresh_locks_guard:
        state = _get_refresh_state(owner, create=True)
        if state is None:
            return
        cache = state.setdefault("cache", collections.OrderedDict())
        prior = cache.get(cache_key)
        prior_fetched_at = prior[0] if prior is not None else None
        prior_info = prior[1] if prior is not None else None
        if is_failure:
            # Preserve prior fetched_at and connection_info so a transient failure
            # never stamps an older cached token as freshly fetched.
            fetched_at = prior_fetched_at
            stored_info = prior_info
            failure_until = timestamp + _REFRESH_COOLDOWN_SECONDS
        elif (
            prior_info is not None
            and prior_info.routing_token
            and connection_info is not None
            and connection_info.routing_token
            and not is_token_not_older(
                connection_info.routing_token, prior_info.routing_token
            )
        ):
            fetched_at = prior_fetched_at
            stored_info = prior_info
            failure_until = 0.0
        else:
            fetched_at = timestamp
            stored_info = connection_info
            failure_until = 0.0
        cache[cache_key] = (fetched_at, stored_info, failure_until)
        cache.move_to_end(cache_key)
        while len(cache) > _REFRESH_CACHE_MAX_SIZE:
            cache.popitem(last=False)


def is_finite_number(value: object) -> bool:
    """Returns True when value is a finite int/float (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def parse_routing_token_claims(
    routing_token: Optional[str],
) -> Optional[tuple[float, Optional[float]]]:
    """Extracts (exp, iat) from a JWT payload, or None for non-JWT/malformed input."""
    if not isinstance(routing_token, str) or not routing_token:
        return None
    parts = routing_token.split(".")
    if len(parts) != 3:
        return None
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + padding)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not is_finite_number(exp):
        return None
    iat = payload.get("iat")
    parsed_iat = float(iat) if is_finite_number(iat) else None
    return float(exp), parsed_iat


def is_routing_token_expiring(
    routing_token: Optional[str],
    leeway_seconds: int = _DEFAULT_LEEWAY_SECONDS,
) -> bool:
    """Returns True if routing_token is a JWT expiring within leeway_seconds.

    Returns False when routing_token is None or not a parseable JWT.
    """
    claims = parse_routing_token_claims(routing_token)
    if claims is None:
        return False
    exp, iat = claims
    effective_leeway = float(leeway_seconds)
    if iat is not None and exp > iat:
        effective_leeway = min(effective_leeway, (exp - iat) / 2.0)
    return time.time() >= exp - effective_leeway


def is_token_not_older(
    candidate_token: Optional[str],
    baseline_token: Optional[str],
) -> bool:
    """Returns True unless candidate_token is strictly older than baseline_token.

    Returns True when baseline_token is None or non-JWT; returns False when
    candidate_token is None or non-JWT against a valid JWT baseline.
    """
    baseline_claims = parse_routing_token_claims(baseline_token)
    if baseline_claims is None:
        return True
    candidate_claims = parse_routing_token_claims(candidate_token)
    if candidate_claims is None:
        return False
    cand_exp, cand_iat = candidate_claims
    base_exp, base_iat = baseline_claims
    # When both tokens carry iat, compare iat first so a freshly minted shorter-TTL
    # token (e.g. 12h -> 1h rollout) is accepted and an older-iat token is rejected.
    if cand_iat is not None and base_iat is not None and cand_iat != base_iat:
        return cand_iat > base_iat
    return cand_exp >= base_exp


def should_retry_401(
    refreshed_info: Any,
    previous_token: str,
) -> bool:
    """Returns True when a 401 refresh yielded a distinct non-older token."""
    return (
        refreshed_info is not None
        and bool(refreshed_info.routing_token)
        and refreshed_info.routing_token != previous_token
        and is_token_not_older(refreshed_info.routing_token, previous_token)
    )


def has_valid_endpoint(
    connection_info: Any,
    require_endpoint: bool = True,
) -> bool:
    """Returns True when connection_info has a usable data-plane endpoint."""
    if not connection_info:
        return False
    if not require_endpoint:
        return True
    return bool(
        connection_info.load_balancer_hostname or connection_info.load_balancer_ip
    )


def extract_refreshed_connection_info(
    refreshed: Any,
    *,
    require_endpoint: bool = True,
) -> Any:
    """Extracts connection_info from a get() response, or None if unusable."""
    if (
        refreshed is None
        or refreshed.connection_info is None
        or not refreshed.connection_info.routing_token
        or not has_valid_endpoint(
            refreshed.connection_info, require_endpoint=require_endpoint
        )
    ):
        return None
    return refreshed.connection_info


def write_back_connection_info(
    sandbox_environment: Any,
    connection_info: Any,
    *,
    logger: logging.Logger,
    warn_on_error: bool = True,
) -> None:
    """Best-effort in-place update of sandbox_environment.connection_info."""
    try:
        sandbox_environment.connection_info = connection_info
    except (AttributeError, TypeError, ValueError) as exc:
        log_fn = logger.warning if warn_on_error else logger.debug
        log_fn(
            "Unable to update sandbox_environment.connection_info in place (%s);"
            " using refreshed routing token for this request only.",
            type(exc).__name__,
        )


def _reuse_rotated_connection_info(
    sandbox_environment: Any,
    previous_token: Optional[str],
    cached_entry: Optional[tuple[Optional[float], Any, float]],
    now_monotonic: float,
    *,
    logger: logging.Logger,
    require_endpoint: bool = True,
) -> tuple[bool, Any, bool]:
    """Checks cache and handle before calling get().

    Returns ``(handled, connection_info, suppress_401_retry)``;
    ``connection_info`` is ``None`` when cooldown suppresses a refresh RPC or no
    cached/handle token is reusable.
    """
    current_info = sandbox_environment.connection_info
    current_token = current_info.routing_token if current_info else None
    in_failure_cooldown = cached_entry is not None and now_monotonic < cached_entry[2]
    within_success_cooldown = (
        cached_entry is not None
        and cached_entry[0] is not None
        and (now_monotonic - cached_entry[0]) < _REFRESH_COOLDOWN_SECONDS
    )
    if cached_entry is not None and not in_failure_cooldown:
        _, cached_info, _ = cached_entry
        cached_token = cached_info.routing_token if cached_info else None
        if (
            cached_info is not None
            and cached_token
            and has_valid_endpoint(cached_info, require_endpoint=require_endpoint)
        ):
            token_fresh = not is_routing_token_expiring(cached_token)
            if previous_token is not None:
                if (
                    cached_token != previous_token
                    and token_fresh
                    and is_token_not_older(cached_token, previous_token)
                    and is_token_not_older(cached_token, current_token)
                ):
                    write_back_connection_info(
                        sandbox_environment,
                        cached_info,
                        logger=logger,
                        warn_on_error=False,
                    )
                    return True, cached_info, True
            elif (token_fresh or within_success_cooldown) and is_token_not_older(
                cached_token, current_token
            ):
                write_back_connection_info(
                    sandbox_environment,
                    cached_info,
                    logger=logger,
                    warn_on_error=False,
                )
                # Reusing an older cached token (outside the short cooldown window) did
                # not execute a fresh get() RPC; allow reactive 401 refresh if revoked.
                return True, cached_info, within_success_cooldown
    if (
        current_info
        and current_token
        and has_valid_endpoint(current_info, require_endpoint=require_endpoint)
    ):
        if previous_token is not None:
            if (
                current_token != previous_token
                and not is_routing_token_expiring(current_token)
                and is_token_not_older(current_token, previous_token)
            ):
                return True, current_info, True
        elif not is_routing_token_expiring(current_token):
            return True, current_info, False
    if in_failure_cooldown:
        return True, None, True
    if within_success_cooldown:
        cached_info = cached_entry[1] if cached_entry is not None else None
        cached_token = cached_info.routing_token if cached_info else None
        if previous_token is None or cached_token == previous_token:
            return True, None, True
    return False, None, False


def _finalize_refreshed_connection_info(
    *,
    owner: object,
    sandbox_environment: Any,
    sandbox_name: str,
    refreshed: Any,
    previous_token: Optional[str],
    require_endpoint: bool,
    now_monotonic: float,
    logger: logging.Logger,
) -> Any:
    """Validates, caches, and writes back a get() response, or returns None."""
    refreshed_info = extract_refreshed_connection_info(
        refreshed, require_endpoint=require_endpoint
    )
    current_info = sandbox_environment.connection_info
    current_token = current_info.routing_token if current_info else None
    if refreshed_info is None:
        record_refresh_result_for(
            owner,
            sandbox_name,
            None,
            require_endpoint=require_endpoint,
            now_monotonic=now_monotonic,
            record_failure=True,
        )
        return None
    if previous_token is not None and not is_token_not_older(
        refreshed_info.routing_token, previous_token
    ):
        record_refresh_result_for(
            owner,
            sandbox_name,
            None,
            require_endpoint=require_endpoint,
            now_monotonic=now_monotonic,
            record_failure=True,
        )
        return None
    if not is_token_not_older(refreshed_info.routing_token, current_token):
        # The handle already moved to a fresher token; do not enter failure
        # cooldown so subsequent legitimate refreshes are not suppressed.
        return None
    record_refresh_result_for(
        owner,
        sandbox_name,
        refreshed_info,
        require_endpoint=require_endpoint,
        now_monotonic=now_monotonic,
        record_failure=False,
    )
    write_back_connection_info(sandbox_environment, refreshed_info, logger=logger)
    return refreshed_info


def refresh_routing_token(
    *,
    owner: object,
    sandbox_environment: Any,
    get_fn: Callable[..., Any],
    logger: logging.Logger,
    previous_token: Optional[str] = None,
    require_endpoint: bool = True,
) -> tuple[Any, bool]:
    """Refreshes routing token synchronously.

    Returns ``(connection_info, suppress_401_retry)``; ``connection_info`` is
    ``None`` when the refresh cannot run, fails, or is suppressed by cooldown.
    """
    if not isinstance(sandbox_environment.name, str) or not sandbox_environment.name:
        return None, False
    sandbox_name = sandbox_environment.name
    lock = get_sync_lock(owner, sandbox_name)
    with lock:
        handled, reused_info, suppress_401 = _reuse_rotated_connection_info(
            sandbox_environment,
            previous_token,
            get_cached_refresh_for(
                owner, sandbox_name, require_endpoint=require_endpoint
            ),
            time.monotonic(),
            logger=logger,
            require_endpoint=require_endpoint,
        )
        if handled:
            return reused_info, suppress_401
        try:
            refreshed = get_fn(name=sandbox_name)
        except Exception as exc:
            logger.warning(
                "Failed to refresh sandbox routing token for %s (%s)",
                sandbox_name,
                type(exc).__name__,
            )
            record_refresh_result_for(
                owner,
                sandbox_name,
                None,
                require_endpoint=require_endpoint,
                record_failure=True,
            )
            return None, True
        finalized = _finalize_refreshed_connection_info(
            owner=owner,
            sandbox_environment=sandbox_environment,
            sandbox_name=sandbox_name,
            refreshed=refreshed,
            previous_token=previous_token,
            require_endpoint=require_endpoint,
            now_monotonic=time.monotonic(),
            logger=logger,
        )
        return finalized, True


async def refresh_routing_token_async(
    *,
    owner: object,
    sandbox_environment: Any,
    get_fn: Callable[..., Awaitable[Any]],
    logger: logging.Logger,
    previous_token: Optional[str] = None,
    require_endpoint: bool = True,
) -> tuple[Any, bool]:
    """Refreshes routing token asynchronously.

    Returns ``(connection_info, suppress_401_retry)``; ``connection_info`` is
    ``None`` when the refresh cannot run, fails, or is suppressed by cooldown.
    """
    if not isinstance(sandbox_environment.name, str) or not sandbox_environment.name:
        return None, False
    sandbox_name = sandbox_environment.name
    lock = get_async_lock(owner, sandbox_name)
    async with lock:
        handled, reused_info, suppress_401 = _reuse_rotated_connection_info(
            sandbox_environment,
            previous_token,
            get_cached_refresh_for(
                owner, sandbox_name, require_endpoint=require_endpoint
            ),
            time.monotonic(),
            logger=logger,
            require_endpoint=require_endpoint,
        )
        if handled:
            return reused_info, suppress_401
        try:
            refreshed = await get_fn(name=sandbox_name)
        except Exception as exc:
            logger.warning(
                "Failed to refresh sandbox routing token for %s (%s)",
                sandbox_name,
                type(exc).__name__,
            )
            record_refresh_result_for(
                owner,
                sandbox_name,
                None,
                require_endpoint=require_endpoint,
                record_failure=True,
            )
            return None, True
        finalized = _finalize_refreshed_connection_info(
            owner=owner,
            sandbox_environment=sandbox_environment,
            sandbox_name=sandbox_name,
            refreshed=refreshed,
            previous_token=previous_token,
            require_endpoint=require_endpoint,
            now_monotonic=time.monotonic(),
            logger=logger,
        )
        return finalized, True
