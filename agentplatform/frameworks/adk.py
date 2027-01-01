# -*- coding: utf-8 -*-
# Copyright 2025 Google LLC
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
import asyncio
from collections.abc import Awaitable, Mapping, Sequence
import concurrent.futures
import contextlib
import enum
import hashlib
import inspect
import ipaddress
import logging
import math
import os
import posixpath
import re
import threading
import time
from typing import (
    Any,
    AsyncIterable,
    Callable,
    Dict,
    List,
    Optional,
    Tuple,
    TYPE_CHECKING,
    Union,
)
import urllib.parse
import warnings
import weakref

import google.auth
from google.auth.transport import mtls
from google.auth.transport import requests as requests_auth

if TYPE_CHECKING:
    try:
        from google.genai import types

        types = types
    except (ImportError, AttributeError):
        types = Any

    try:
        from google.adk.events.event import Event

        Event = Event
    except (ImportError, AttributeError):
        Event = Any

    try:
        from google.adk.apps import App

        App = App
    except (ImportError, AttributeError):
        App = Any

    try:
        from google.adk.agents import BaseAgent

        BaseAgent = BaseAgent
    except (ImportError, AttributeError):
        BaseAgent = Any

    try:
        from google.adk.plugins.base_plugin import BasePlugin

        BasePlugin = BasePlugin
    except (ImportError, AttributeError):
        BasePlugin = Any

    try:
        from google.adk.sessions import BaseSessionService

        BaseSessionService = BaseSessionService
    except (ImportError, AttributeError):
        BaseSessionService = Any

    try:
        from google.adk.artifacts import BaseArtifactService

        BaseArtifactService = BaseArtifactService
    except (ImportError, AttributeError):
        BaseArtifactService = Any

    try:
        from google.adk.memory import BaseMemoryService

        BaseMemoryService = BaseMemoryService
    except (ImportError, AttributeError):
        BaseMemoryService = Any

    try:
        from google.adk.auth.credential_service.base_credential_service import (
            BaseCredentialService,
        )

        BaseCredentialService = BaseCredentialService
    except (ImportError, AttributeError):
        BaseCredentialService = Any

    try:
        from opentelemetry.sdk import trace

        TracerProvider = trace.TracerProvider
        SpanProcessor = trace.SpanProcessor
        SynchronousMultiSpanProcessor = trace.SynchronousMultiSpanProcessor
    except (ImportError, AttributeError):
        TracerProvider = Any
        SpanProcessor = Any
        SynchronousMultiSpanProcessor = Any


_DEFAULT_APP_NAME = "default_app_name"
_DEFAULT_USER_ID = "default-user-id"
_UPSTREAM_SESSION_ID_KEY = "agent_engine:upstream_session_id"
_ARTIFACT_CONTENT_SHA256_METADATA_KEY = "adk_app_content_sha256"
_CUSTOM_METADATA_ERROR_RE = re.compile(r"custom[_\s]+metadata", re.IGNORECASE)
_MAX_UNTAGGED_ARTIFACT_LOADS = 16
_REWIND_TOMBSTONE_MIME_TYPES = (None, "", "application/octet-stream")
_TELEMETRY_API_DISABLED_WARNING = """\
Tracing integration for Agent Engine has migrated to a new API.
The 'telemetry.googleapis.com' has not been enabled in project %s.
**Impact:** Until this API is enabled, telemetry data will not be stored.

**Action:** Please enable the API by visiting https://console.developers.google.com/apis/api/telemetry.googleapis.com/overview?project=%s.

(If you enabled this API recently, you can safely ignore this warning.)
"""

_DEFAULT_TELEMETRY_ENDPOINT = "https://telemetry.googleapis.com/v1/traces"
_DEFAULT_MTLS_TELEMETRY_ENDPOINT = "https://telemetry.mtls.googleapis.com/v1/traces"
# Timeout (in seconds) for the best-effort Telemetry API enablement check. This
# check runs on the agent server's critical startup path, so it must fail fast
# rather than inherit AuthorizedSession's 120s default.
_TELEMETRY_API_CHECK_TIMEOUT_SECONDS = 5.0

_DEFAULT_TELEMETRY_LOGS_ENDPOINT = "https://telemetry.googleapis.com/v1/logs"
_DEFAULT_MTLS_TELEMETRY_LOGS_ENDPOINT = "https://telemetry.mtls.googleapis.com/v1/logs"

_GCP_LOG_NAME = "gcp.log_name"
_EVENT_NAME = "event.name"
_GCP_RESOURCE_TYPE = "gcp.resource_type"
_LOCATION = "location"
_REASONING_ENGINE_ID = "reasoning_engine_id"
_RESOURCE_CONTAINER = "resource_container"
_SERVICE_VERSION = "service.version"

# Cloud Trace Telemetry API rejects span, event, or link attributes whose
# encoded protobuf AnyValue exceeds 64 KiB or whose key exceeds 512 bytes.
# Reserve 64 bytes for outer protobuf framing.
_MAX_SPAN_ATTRIBUTE_VALUE_BYTES = 64 * 1024 - 64
_MAX_SPAN_ATTRIBUTE_KEY_BYTES = 512
# Upper bounds on protobuf framing for a str/bytes array entry and total
# encoded size (including framing) of a scalar array entry.
_ARRAY_ENTRY_FRAMING_BYTES = 8
_MAX_SCALAR_ARRAY_ENTRY_BYTES = 16
_MAX_OTLP_ERROR_BODY_CHARS = 512
_SPAN_TRUNCATION_WARN_INTERVAL_SECONDS = 60.0
_OTEL_FLUSH_TIMEOUT_WARN_INTERVAL_SECONDS = 60.0
_OTEL_FLUSH_TIMEOUT_ENV_VAR = "VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS"
_ALLOW_INSECURE_OTLP_HTTP_ENV_VAR = "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP"
_OTEL_ENDPOINT_ENV_VAR = "OTEL_EXPORTER_OTLP_ENDPOINT"
_OTEL_TRACES_ENDPOINT_ENV_VAR = "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
_OTEL_LOGS_ENDPOINT_ENV_VAR = "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"
_OTEL_METRICS_ENDPOINT_ENV_VAR = "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"
_OTEL_TRACES_EXPORTER_ENV_VAR = "OTEL_TRACES_EXPORTER"
_OTEL_PROTOCOL_ENV_VAR = "OTEL_EXPORTER_OTLP_PROTOCOL"
_OTEL_TRACES_PROTOCOL_ENV_VAR = "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL"
_DEFAULT_MANAGED_OTLP_TIMEOUT_SECONDS = 10
_MAX_LOGGED_ENV_VALUE_CHARS = 64
_MAX_WARNED_INVALID_ENV_CACHE = 64
_MANAGED_TELEMETRY_ENDPOINTS = frozenset(
    {
        _DEFAULT_TELEMETRY_ENDPOINT,
        _DEFAULT_MTLS_TELEMETRY_ENDPOINT,
        _DEFAULT_TELEMETRY_LOGS_ENDPOINT,
        _DEFAULT_MTLS_TELEMETRY_LOGS_ENDPOINT,
    }
)
_MANAGED_OTLP_HEADER_ENV_VARS = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
)
_MANAGED_OTLP_TRANSPORT_ENV_VARS = (
    "OTEL_EXPORTER_OTLP_CERTIFICATE",
    "OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE",
    "OTEL_EXPORTER_OTLP_LOGS_CERTIFICATE",
    "OTEL_EXPORTER_OTLP_CLIENT_KEY",
    "OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY",
    "OTEL_EXPORTER_OTLP_LOGS_CLIENT_KEY",
    "OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE",
    "OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE",
    "OTEL_EXPORTER_OTLP_LOGS_CLIENT_CERTIFICATE",
    "OTEL_PYTHON_EXPORTER_OTLP_HTTP_CREDENTIAL_PROVIDER",
    "OTEL_PYTHON_EXPORTER_OTLP_HTTP_TRACES_CREDENTIAL_PROVIDER",
    "OTEL_PYTHON_EXPORTER_OTLP_HTTP_LOGS_CREDENTIAL_PROVIDER",
)
_OTLP_ENV_LOCK = threading.Lock()
_WARNED_INVALID_ENV_LOCK = threading.Lock()
_WARNED_INVALID_ENV_VALUES: set[tuple[str, str]] = set()
_FLUSH_TIMEOUT_WARN_LOCK = threading.Lock()
_LAST_FLUSH_TIMEOUT_WARN_TIME = float("-inf")
_MAX_FLUSH_TIMEOUT_SECONDS = 3600.0
_CLOSE_LOCKS_GUARD = threading.Lock()


def _reset_module_locks_after_fork() -> None:
    """Reinitializes module-level locks in child processes after fork."""
    # pylint: disable=global-statement
    global _OTLP_ENV_LOCK, _WARNED_INVALID_ENV_LOCK
    global _FLUSH_TIMEOUT_WARN_LOCK, _CLOSE_LOCKS_GUARD
    _OTLP_ENV_LOCK = threading.Lock()
    _WARNED_INVALID_ENV_LOCK = threading.Lock()
    _FLUSH_TIMEOUT_WARN_LOCK = threading.Lock()
    _CLOSE_LOCKS_GUARD = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_module_locks_after_fork)


@contextlib.asynccontextmanager
async def _aclosing(async_iterable: Any):
    """Closes an async iterable/iterator deterministically in-task on exit."""
    iterator = None
    try:
        iterator = aiter(async_iterable)
        yield iterator
    finally:
        aclose = getattr(async_iterable, "aclose", None)
        if (
            not callable(aclose)
            and iterator is not None
            and iterator is not async_iterable
        ):
            aclose = getattr(iterator, "aclose", None)
        if callable(aclose):
            result = aclose()
            if inspect.isawaitable(result):
                await result


def _runner_plugins(runner: Any) -> Tuple[Any, ...]:
    """Returns the tuple of plugin instances registered on `runner`."""
    plugin_manager = getattr(runner, "plugin_manager", None)
    plugins = getattr(plugin_manager, "plugins", None)
    if isinstance(plugins, Sequence) and not isinstance(plugins, (str, bytes)):
        return tuple(plugins)
    return ()


def _shares_closed_resources(
    runner: Any,
    closed_runners: Sequence[Any],
) -> bool:
    """Returns True if `runner` shares agent and plugins with a closed one."""
    agent = getattr(runner, "agent", None)
    if agent is None:
        return False
    plugins = _runner_plugins(runner)
    for closed in closed_runners:
        if getattr(closed, "agent", None) is not agent:
            continue
        closed_plugins = _runner_plugins(closed)
        if len(plugins) == len(closed_plugins) and all(
            p1 is p2 for p1, p2 in zip(plugins, closed_plugins)
        ):
            return True
    return False


class _MtlsEndpoint(enum.Enum):
    """Enum for the mTLS endpoint setting."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


def get_adk_version() -> Optional[str]:
    """Returns the version of the ADK package."""
    try:
        from google.adk import version

        return version.__version__
    except (ImportError, AttributeError):
        return None


def is_version_sufficient(version_to_check: str) -> bool:
    """Compares the existing version of ADK with the required version.

    Args:
        version_to_check: The version string to check.

    Returns:
        True if the existing version is sufficient, False otherwise.
    """
    try:
        from packaging.version import parse

        return parse(get_adk_version()) >= parse(version_to_check)
    except (AttributeError, ImportError):
        return False


class _ArtifactVersion:
    def __init__(self, **kwargs):
        from google.genai import types

        self.version: Optional[Union[int, str]] = kwargs.get("version")
        data = kwargs.get("data")
        self.data: Optional[types.Part] = (
            types.Part.model_validate(data) if isinstance(data, dict) else data
        )

    def dump(self) -> Dict[str, Any]:
        result = {}
        if self.version is not None:
            result["version"] = self.version
        if self.data:
            result["data"] = self.data
        return result


class _Artifact:
    def __init__(self, **kwargs):
        self.file_name: Optional[str] = kwargs.get("file_name")
        self.versions: List[_ArtifactVersion] = kwargs.get("versions")

    def dump(self) -> Dict[str, Any]:
        result = {}
        if self.file_name:
            result["file_name"] = self.file_name
        if self.versions:
            result["versions"] = [version.dump() for version in self.versions]
        return result


def _update_digest_field(hasher: Any, value: Any) -> None:
    """Updates `hasher` with a length-prefixed field value."""
    if value is None:
        hasher.update(b"\x00")
        return
    if isinstance(value, str):
        encoded: Any = value.encode("utf-8")
    elif isinstance(value, (bytes, bytearray, memoryview)):
        encoded = value
    else:
        encoded = str(value).encode("utf-8")
    if isinstance(encoded, memoryview):
        byte_len = encoded.nbytes
    else:
        byte_len = len(encoded)
    hasher.update(b"\x01")
    hasher.update(byte_len.to_bytes(8, "big"))
    hasher.update(encoded)


def _serialize_canonical_json(payload: Any) -> str:
    """Serializes `payload` into deterministic canonical JSON text."""
    import json  # pylint: disable=g-import-not-at-top

    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    except (OverflowError, TypeError, ValueError):
        return repr(payload)


def _update_sibling_part_fields(
    hasher: Any,
    part: Any,
    primary_field: str,
) -> None:
    """Hashes non-None sibling fields on `part` beyond `primary_field`."""
    model_dump = getattr(part, "model_dump", None)
    if not callable(model_dump):
        return
    try:
        extra_fields = model_dump(
            mode="json",
            exclude={primary_field},
            exclude_none=True,
        )
    except (AttributeError, TypeError, ValueError):
        return
    if not isinstance(extra_fields, Mapping) or not extra_fields:
        return
    hasher.update(b"extra\x00")
    _update_digest_field(hasher, _serialize_canonical_json(extra_fields))


def _compute_artifact_digest(part: Any) -> str:
    """Computes a stable SHA-256 hex digest for an artifact `types.Part`."""
    if isinstance(part, Mapping):
        try:
            # pylint: disable-next=g-import-not-at-top
            from google.genai import types

            part = types.Part.model_validate(part)
        except (ImportError, TypeError, ValueError):
            pass

    hasher = hashlib.sha256()
    if part is None:
        hasher.update(b"none\x00")
        return hasher.hexdigest()

    inline_data = getattr(part, "inline_data", None)
    if inline_data is not None:
        hasher.update(b"inline_data\x00")
        mime_type = getattr(inline_data, "mime_type", None) or ""
        display_name = getattr(inline_data, "display_name", None) or ""
        _update_digest_field(hasher, mime_type)
        _update_digest_field(hasher, display_name)
        _update_digest_field(hasher, getattr(inline_data, "data", None))
        _update_sibling_part_fields(hasher, part, "inline_data")
        return hasher.hexdigest()

    text = getattr(part, "text", None)
    if text is not None:
        hasher.update(b"text\x00")
        _update_digest_field(hasher, text)
        _update_sibling_part_fields(hasher, part, "text")
        return hasher.hexdigest()

    file_data = getattr(part, "file_data", None)
    if file_data is not None:
        hasher.update(b"file_data\x00")
        file_uri = getattr(file_data, "file_uri", None) or ""
        mime_type = getattr(file_data, "mime_type", None) or ""
        display_name = getattr(file_data, "display_name", None) or ""
        _update_digest_field(hasher, file_uri)
        _update_digest_field(hasher, mime_type)
        _update_digest_field(hasher, display_name)
        _update_sibling_part_fields(hasher, part, "file_data")
        return hasher.hexdigest()

    hasher.update(b"other\x00")
    payload: Any = part
    model_dump = getattr(part, "model_dump", None)
    if callable(model_dump):
        try:
            payload = model_dump(mode="json", exclude_none=True)
        except (AttributeError, TypeError, ValueError):
            payload = part
    _update_digest_field(hasher, _serialize_canonical_json(payload))
    return hasher.hexdigest()


def _is_version_int(value: Any) -> bool:
    """Returns whether `value` is an integer version number (excluding bool)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_version_int(value: Any) -> Optional[int]:
    """Parses an int (excluding bool) or ASCII decimal-integer string."""
    if _is_version_int(value):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        digits = stripped[1:] if stripped.startswith(("+", "-")) else stripped
        if digits and digits.isascii() and digits.isdigit():
            try:
                return int(stripped)
            except ValueError:
                return None
    return None


def _artifact_version_sort_key(value: Any) -> Tuple[int, int, str]:
    """Returns a total-order sort key placing integer versions numerically."""
    parsed_int = _parse_version_int(value)
    if parsed_int is not None:
        return (0, parsed_int, "")
    if value is not None:
        return (1, 0, str(value))
    return (2, 0, "")


def _sort_artifact_versions(
    versions: Sequence[Any],
) -> List[_ArtifactVersion]:
    """Parses and sorts incoming artifact versions in ascending order."""
    parsed = [
        item if isinstance(item, _ArtifactVersion) else _ArtifactVersion(**item)
        for item in versions
    ]
    if len(parsed) <= 1:
        return parsed
    return sorted(parsed, key=lambda v: _artifact_version_sort_key(v.version))


def _sort_stored_artifact_versions(
    artifact_versions: Sequence[Any],
) -> List[Any]:
    """Sorts stored `ArtifactVersion` entries ascending by version number."""
    if len(artifact_versions) <= 1:
        return list(artifact_versions)

    def _item_key(item: Any) -> Tuple[int, int, str]:
        return _artifact_version_sort_key(getattr(item, "version", None))

    return sorted(artifact_versions, key=_item_key)


def _find_digest_overlap(
    stored_digests: Sequence[Optional[str]],
    incoming_digests: Sequence[str],
) -> int:
    """Returns the largest `k` such that `stored[-k:] == incoming[:k]`."""
    n = len(incoming_digests)
    if not stored_digests or n == 0:
        return 0

    lps = [0] * n
    prefix_len = 0
    for idx in range(1, n):
        cur = incoming_digests[idx]
        while prefix_len > 0 and cur != incoming_digests[prefix_len]:
            prefix_len = lps[prefix_len - 1]
        if cur == incoming_digests[prefix_len]:
            prefix_len += 1
            lps[idx] = prefix_len

    matched = 0
    start = max(0, len(stored_digests) - n)
    for idx in range(start, len(stored_digests)):
        stored_digest = stored_digests[idx]
        if stored_digest is None:
            matched = 0
            continue
        while matched > 0 and stored_digest != incoming_digests[matched]:
            matched = lps[matched - 1]
        if stored_digest == incoming_digests[matched]:
            matched += 1
    return matched


def _supports_custom_metadata(save_artifact_fn: Any) -> bool:
    """Returns whether `save_artifact` accepts a `custom_metadata` kwarg."""
    try:
        signature = inspect.signature(save_artifact_fn)
    except (TypeError, ValueError):
        return False
    for param in signature.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == "custom_metadata" and param.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


async def _call_artifact_service_method(
    artifact_service: Any,
    method_name: str,
    **kwargs: Any,
) -> Tuple[bool, Any]:
    """Safely invokes an optional async method on `artifact_service`."""
    method = getattr(artifact_service, method_name, None)
    if not callable(method):
        return False, None
    try:
        result = method(**kwargs)
        if not inspect.isawaitable(result):
            return False, None
        return True, await result
    except NotImplementedError:
        return False, None


async def _load_version_digests(
    artifact_service: "BaseArtifactService",
    *,
    app_name: Optional[str],
    user_id: Optional[str],
    session_id: str,
    filename: Optional[str],
    version_ids: Sequence[int],
) -> Optional[List[Optional[str]]]:
    """Loads and hashes artifact versions, returning `None` if unavailable."""
    digests: List[Optional[str]] = []
    for version_num in version_ids:
        ok, loaded_part = await _call_artifact_service_method(
            artifact_service,
            "load_artifact",
            app_name=app_name,
            user_id=user_id,
            session_id=session_id,
            filename=filename,
            version=version_num,
        )
        if not ok:
            return None
        if loaded_part is None:
            digests.append(None)
        else:
            digests.append(_compute_artifact_digest(loaded_part))
    return digests


async def _load_stored_artifact_digests(
    artifact_service: "BaseArtifactService",
    *,
    app_name: Optional[str],
    user_id: Optional[str],
    session_id: str,
    filename: Optional[str],
    max_digests: int,
    max_untagged_loads: int = _MAX_UNTAGGED_ARTIFACT_LOADS,
) -> List[Optional[str]]:
    """Returns stored content digests for `filename` in ascending order.

    Prefers request-tagged `custom_metadata` from `list_artifact_versions()`
    to avoid downloading artifact payloads. When tagged entries exist, scans
    backward from the newest version (stopping once `max_digests` digests are
    collected or on a `None` rewind tombstone), keeping untagged agent-authored
    edits ignored while bounding all untagged `load_artifact` calls (tombstone
    probes, pre-upgrade prefix, and legacy fallback) by `max_untagged_loads`.
    Rewind-tombstone detection is best-effort within the `max_untagged_loads`
    window; once exhausted, older tagged entries are still collected without
    further `load_artifact` calls. Metadata-less backends with more than
    `_MAX_UNTAGGED_ARTIFACT_LOADS` (16) cumulative versions or lossy reloads
    (such as dropping `display_name` in `FsspecArtifactService` `file://` or
    custom backends) will not deduplicate cleanly.

    Args:
        artifact_service: The ADK artifact service to query.
        app_name: The application name scoping stored artifacts.
        user_id: The user ID scoping stored artifacts.
        session_id: The session ID scoping stored artifacts.
        filename: The artifact filename to inspect.
        max_digests: Maximum trailing stored digests needed for overlap.
        max_untagged_loads: Maximum untagged `load_artifact` calls allowed.

    Returns:
        A list of stored SHA-256 hex digests (or `None` for tombstones/missing).
    """
    if max_digests <= 0:
        return []

    capped_loads = min(max_untagged_loads, _MAX_UNTAGGED_ARTIFACT_LOADS)
    remaining_loads = max(0, capped_loads)
    untagged_version_ids: Optional[List[int]] = None

    ok, raw_artifact_versions = await _call_artifact_service_method(
        artifact_service,
        "list_artifact_versions",
        app_name=app_name,
        user_id=user_id,
        session_id=session_id,
        filename=filename,
    )
    if ok and isinstance(raw_artifact_versions, (list, tuple)):
        if not raw_artifact_versions:
            return []
        sorted_versions = _sort_stored_artifact_versions(raw_artifact_versions)
        digest_key = _ARTIFACT_CONTENT_SHA256_METADATA_KEY
        digest_key_hyphen = digest_key.replace("_", "-")
        version_ids: List[int] = []
        item_digests: List[Optional[str]] = []
        first_tagged_idx: Optional[int] = None
        for idx, item in enumerate(sorted_versions):
            version_num = _parse_version_int(getattr(item, "version", None))
            if version_num is not None:
                version_ids.append(version_num)
            digest: Optional[str] = None
            custom_metadata = getattr(item, "custom_metadata", None)
            if isinstance(custom_metadata, Mapping):
                raw_digest = custom_metadata.get(digest_key)
                if not (isinstance(raw_digest, str) and raw_digest):
                    raw_digest = custom_metadata.get(digest_key_hyphen)
                if isinstance(raw_digest, str) and raw_digest:
                    digest = raw_digest
                    if first_tagged_idx is None:
                        first_tagged_idx = idx
            item_digests.append(digest)

        if first_tagged_idx is not None:
            reversed_digests: List[Optional[str]] = []
            hit_tombstone = False
            last_idx = len(sorted_versions) - 1
            for idx in range(last_idx, first_tagged_idx - 1, -1):
                digest = item_digests[idx]
                if digest is not None:
                    reversed_digests.append(digest)
                    if len(reversed_digests) >= max_digests:
                        break
                    continue
                # Rewind-tombstone probes are best-effort within
                # `max_untagged_loads`.
                if remaining_loads <= 0:
                    continue
                item = sorted_versions[idx]
                mime_type = getattr(item, "mime_type", None)
                version_num = _parse_version_int(getattr(item, "version", None))
                if (
                    mime_type in _REWIND_TOMBSTONE_MIME_TYPES
                    and version_num is not None
                ):
                    remaining_loads -= 1
                    load_ok, loaded_part = await _call_artifact_service_method(
                        artifact_service,
                        "load_artifact",
                        app_name=app_name,
                        user_id=user_id,
                        session_id=session_id,
                        filename=filename,
                        version=version_num,
                    )
                    if load_ok and loaded_part is None:
                        reversed_digests.append(None)
                        hit_tombstone = True
                        break

            tagged_digests = list(reversed(reversed_digests))
            prefix_needed = max(0, max_digests - len(tagged_digests))
            prefix_budget = min(prefix_needed, remaining_loads)
            if prefix_budget == 0 or first_tagged_idx == 0 or hit_tombstone:
                return tagged_digests

            prefix_version_ids: List[int] = []
            for item in sorted_versions[:first_tagged_idx]:
                version_num = _parse_version_int(getattr(item, "version", None))
                if version_num is not None:
                    prefix_version_ids.append(version_num)
            if not prefix_version_ids:
                return tagged_digests

            prefix_digests = await _load_version_digests(
                artifact_service,
                app_name=app_name,
                user_id=user_id,
                session_id=session_id,
                filename=filename,
                version_ids=prefix_version_ids[-prefix_budget:],
            )
            if prefix_digests is None:
                return tagged_digests
            return prefix_digests + tagged_digests

        untagged_version_ids = version_ids

    if untagged_version_ids is None:
        ok, raw_versions = await _call_artifact_service_method(
            artifact_service,
            "list_versions",
            app_name=app_name,
            user_id=user_id,
            session_id=session_id,
            filename=filename,
        )
        if not ok or not isinstance(raw_versions, (list, tuple)):
            return []
        filtered: List[int] = []
        for raw_version in raw_versions:
            parsed = _parse_version_int(raw_version)
            if parsed is not None:
                filtered.append(parsed)
        untagged_version_ids = sorted(filtered)

    untagged_limit = min(max_digests, remaining_loads)
    if not untagged_version_ids or untagged_limit <= 0:
        return []

    loaded_digests = await _load_version_digests(
        artifact_service,
        app_name=app_name,
        user_id=user_id,
        session_id=session_id,
        filename=filename,
        version_ids=untagged_version_ids[-untagged_limit:],
    )
    return loaded_digests if loaded_digests is not None else []


async def _save_artifact_with_digest(
    artifact_service: "BaseArtifactService",
    *,
    app_name: Optional[str],
    user_id: Optional[str],
    session_id: str,
    filename: Optional[str],
    artifact: Any,
    digest: str,
    supports_custom_metadata: bool,
) -> Tuple[Any, bool]:
    """Saves an artifact with digest metadata when supported by the service."""
    save_kwargs: Dict[str, Any] = {
        "app_name": app_name,
        "user_id": user_id,
        "session_id": session_id,
        "filename": filename,
        "artifact": artifact,
    }
    if supports_custom_metadata:
        metadata = {_ARTIFACT_CONTENT_SHA256_METADATA_KEY: digest}
        try:
            saved_version = await artifact_service.save_artifact(
                **save_kwargs,
                custom_metadata=metadata,
            )
            return saved_version, True
        except (NotImplementedError, TypeError, ValueError) as exc:
            if not _CUSTOM_METADATA_ERROR_RE.search(str(exc)):
                raise
            supports_custom_metadata = False
    saved_version = await artifact_service.save_artifact(**save_kwargs)
    return saved_version, supports_custom_metadata


class _Authorization:
    def __init__(self, **kwargs):
        self.access_token: Optional[str] = kwargs.get("access_token") or kwargs.get(
            "accessToken"
        )


class _StreamRunRequest:
    """Request object for `streaming_agent_run_with_events` method."""

    def __init__(self, **kwargs):
        from google.adk.events.event import Event
        from google.genai import types

        self.message: Optional[types.Content] = kwargs.get("message")
        # The new message to be processed by the agent.

        self.events: Optional[List[Event]] = kwargs.get("events")
        # List of preceding events happened in the same session.

        self.artifacts: Optional[List[_Artifact]] = kwargs.get("artifacts")
        # List of artifacts belonging to the session.

        self.authorizations: Dict[str, _Authorization] = kwargs.get(
            "authorizations", {}
        )
        # The authorizations of the user, keyed by authorization ID.

        if kwargs.get("user_id") is not None:
            self.user_id: Optional[str] = kwargs["user_id"]
        elif kwargs.get("userId") is not None:
            self.user_id = kwargs["userId"]
        elif "user_id" in kwargs or "userId" in kwargs:
            self.user_id = None
        else:
            self.user_id = _DEFAULT_USER_ID
        # The user ID.

        self.session_id: Optional[str] = kwargs.get("session_id") or kwargs.get(
            "sessionId"
        )
        # The session ID.

        self.labels: Optional[Dict[str, str]] = kwargs.get("labels")
        # Per-request user labels (e.g. for billing/attribution) to attach to
        # the RunConfig for this invocation, so they are propagated onto the
        # downstream Vertex API requests.


class _StreamingRunResponse:
    """Response object for `streaming_agent_run_with_events` method.

    It contains the generated events together with the belonging artifacts.
    """

    def __init__(self, **kwargs):
        self.events: Optional[List["Event"]] = kwargs.get("events")
        # List of generated events.
        self.artifacts: Optional[List[_Artifact]] = kwargs.get("artifacts")
        # List of artifacts belonging to the session.
        self.session_id: Optional[str] = kwargs.get("session_id")
        # The session ID.

    def dump(self) -> Dict[str, Any]:
        from agentplatform._genai import _runtimes_utils

        result = {}
        if self.events:
            result["events"] = []
            for event in self.events:
                event_dict = _runtimes_utils.dump_event_for_json(event)
                event_dict["invocation_id"] = event_dict.get("invocation_id", "")
                result["events"].append(event_dict)
        if self.artifacts:
            result["artifacts"] = [artifact.dump() for artifact in self.artifacts]
        if self.session_id:
            result["session_id"] = self.session_id
        return result


def _get_logger():
    """Returns the SDK logger when available, or a stdlib logger."""
    # pylint: disable=g-import-not-at-top
    try:
        from google.cloud.aiplatform import base

        return base.Logger(__name__)
    except ImportError:
        return logging.getLogger(__name__)


def _warn(msg: str):
    # pylint: disable=protected-access
    if not hasattr(_warn, "_LOGGER"):
        logger = _get_logger()
        _warn._LOGGER = logger  # pyright: ignore[reportFunctionMemberAccess]

    _warn._LOGGER.warning(msg)  # pyright: ignore[reportFunctionMemberAccess]


def _info(msg: str):
    # pylint: disable=protected-access
    if not hasattr(_warn, "_LOGGER"):
        logger = _get_logger()
        _warn._LOGGER = logger  # pyright: ignore[reportFunctionMemberAccess]

    _warn._LOGGER.info(msg)  # pyright: ignore[reportFunctionMemberAccess]


def _warn_once_invalid_env(env_var: str, raw_value: str, detail: str) -> None:
    """Logs a truncated warning once per distinct invalid env var value."""
    if len(raw_value) > _MAX_LOGGED_ENV_VALUE_CHARS:
        preview = raw_value[:_MAX_LOGGED_ENV_VALUE_CHARS] + "..."
    else:
        preview = raw_value
    cache_key = (env_var, preview)
    with _WARNED_INVALID_ENV_LOCK:
        if cache_key in _WARNED_INVALID_ENV_VALUES:
            return
        if len(_WARNED_INVALID_ENV_VALUES) >= _MAX_WARNED_INVALID_ENV_CACHE:
            _WARNED_INVALID_ENV_VALUES.clear()
        _WARNED_INVALID_ENV_VALUES.add(cache_key)
    _warn(f"Invalid {env_var}={preview!r}; {detail}")


def _get_otel_flush_timeout_seconds() -> Optional[float]:
    """Returns the per-request OTel flush wait budget in seconds, or None.

    Reads ``VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS``:
      * Unset or empty -> ``None`` (wait for flush to complete, default).
      * ``0`` -> ``0.0`` (skip per-request flush completely).
      * Positive finite float -> max seconds to wait for flush completion.
      * Invalid, negative, NaN, or infinite -> warns and falls back to ``None``.
    """
    raw = os.getenv(_OTEL_FLUSH_TIMEOUT_ENV_VAR)
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw.strip())
    except ValueError:
        _warn_once_invalid_env(
            _OTEL_FLUSH_TIMEOUT_ENV_VAR,
            raw,
            "expected a non-negative number of seconds. Falling back to"
            " default flush behavior.",
        )
        return None
    if not math.isfinite(value) or value < 0:
        _warn_once_invalid_env(
            _OTEL_FLUSH_TIMEOUT_ENV_VAR,
            raw,
            "expected a non-negative finite number of seconds. Falling back to"
            " default flush behavior.",
        )
        return None
    return value


class _InFlightFlush:
    """Tracks one deduplicated background flush and its removable waiters."""

    def __init__(self, future: concurrent.futures.Future[Any]):
        self.future = future
        self._lock = threading.Lock()
        self._done = False
        self._waiters: set[tuple[asyncio.AbstractEventLoop, asyncio.Future[Any]]] = (
            set()
        )
        future.add_done_callback(self._notify_all)

    def _resolve_waiter(
        self,
        waiter: asyncio.Future[Any],
        done_future: concurrent.futures.Future[Any],
    ) -> None:
        """Transfers the completed flush outcome to a single caller waiter."""
        if waiter.done():
            return
        if done_future.cancelled():
            waiter.set_result(None)
            return
        exc = done_future.exception()
        if exc is not None:
            waiter.set_exception(exc)
        else:
            waiter.set_result(done_future.result())

    def _schedule_resolve(
        self,
        loop: asyncio.AbstractEventLoop,
        waiter: asyncio.Future[Any],
        done_future: concurrent.futures.Future[Any],
    ) -> None:
        """Schedules waiter resolution on its loop if still open."""
        if waiter.done() or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._resolve_waiter, waiter, done_future)
        except RuntimeError:
            # The caller's event loop closed before the background flush ended.
            return

    def _notify_all(self, done_future: concurrent.futures.Future[Any]) -> None:
        with self._lock:
            self._done = True
            subscribers = list(self._waiters)
            self._waiters.clear()
        for loop, waiter in subscribers:
            self._schedule_resolve(loop, waiter, done_future)

    def add_waiter(self) -> Awaitable[Any]:
        """Returns an awaitable that unsubscribes on timeout/cancellation."""
        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[Any] = loop.create_future()
        entry = (loop, waiter)
        with self._lock:
            already_done = self._done
            if not already_done:
                self._waiters.add(entry)
        if already_done:
            self._resolve_waiter(waiter, self.future)
            return waiter

        def _unsubscribe(_: asyncio.Future[Any]) -> None:
            with self._lock:
                self._waiters.discard(entry)

        waiter.add_done_callback(_unsubscribe)
        return waiter


class _OtelFlushDispatcher:
    """Dispatches OTel provider force_flush calls with bounded concurrency.

    OpenTelemetry Python's ``BatchProcessor.force_flush(timeout_millis)``
    ignores ``timeout_millis`` and blocks synchronously on export I/O. Running
    each signal on a single-worker executor with in-flight deduplication
    prevents slow exporters from leaking blocked threads under request load.
    """

    def __init__(self, signal_name: str):
        self._signal_name = signal_name
        self._lock = threading.Lock()
        self._executor: Optional[concurrent.futures.ThreadPoolExecutor] = None
        self._active: Dict[int, _InFlightFlush] = {}
        self._pending: Dict[int, _InFlightFlush] = {}
        if hasattr(os, "register_at_fork"):
            weak_reinit = weakref.WeakMethod(self._reinit_after_fork)

            def _after_in_child() -> None:
                reinit = weak_reinit()
                if reinit is not None:
                    reinit()

            os.register_at_fork(after_in_child=_after_in_child)

    def _reinit_after_fork(self) -> None:
        self._lock = threading.Lock()
        self._executor = None
        self._active = {}
        self._pending = {}

    def submit(self, provider: Any) -> _InFlightFlush:
        """Submits a ``force_flush``, coalescing one pending per provider."""
        key = id(provider)
        with self._lock:
            pending = self._pending.get(key)
            if pending is not None:
                return pending
            if self._executor is None:
                self._executor = concurrent.futures.ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix=f"adk-otel-{self._signal_name}-flush",
                )
            slot: List[Optional[_InFlightFlush]] = [None]

            def _run_flush() -> bool:
                with self._lock:
                    current = slot[0]
                    if self._pending.get(key) is current:
                        self._active[key] = current
                        self._pending.pop(key, None)
                try:
                    return bool(provider.force_flush())
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    _warn(
                        f"Failed to force flush {self._signal_name} telemetry:"
                        f" {type(exc).__name__}"
                    )
                    return False
                finally:
                    with self._lock:
                        current = slot[0]
                        if self._active.get(key) is current:
                            self._active.pop(key, None)
                        if self._pending.get(key) is current:
                            self._pending.pop(key, None)

            future = self._executor.submit(_run_flush)
            in_flight = _InFlightFlush(future)
            slot[0] = in_flight
            self._pending[key] = in_flight
            return in_flight


_TRACE_FLUSH_DISPATCHER = _OtelFlushDispatcher("trace")
_LOG_FLUSH_DISPATCHER = _OtelFlushDispatcher("log")


def _warn_flush_timeout(clamped_timeout: float) -> None:
    """Logs a rate-limited warning when an OTel force_flush wait times out."""
    # pylint: disable=global-statement
    global _LAST_FLUSH_TIMEOUT_WARN_TIME
    with _FLUSH_TIMEOUT_WARN_LOCK:
        now = time.monotonic()
        if (
            now - _LAST_FLUSH_TIMEOUT_WARN_TIME
            < _OTEL_FLUSH_TIMEOUT_WARN_INTERVAL_SECONDS
        ):
            return
        _LAST_FLUSH_TIMEOUT_WARN_TIME = now
    _warn(
        f"Timed out waiting {clamped_timeout:g}s for OpenTelemetry"
        " force_flush; continuing response stream while background flush"
        " finishes."
    )


async def _force_flush_otel(tracing_enabled: bool, logging_enabled: bool):
    if not tracing_enabled and not logging_enabled:
        return None

    timeout_seconds = _get_otel_flush_timeout_seconds()
    if timeout_seconds == 0:
        return None

    try:
        import opentelemetry.trace
        import opentelemetry._logs
    except (ImportError, AttributeError):
        _warn(
            "Could not force flush telemetry data. opentelemetry-api is not"
            " installed. Please call  'pip install"
            " google-cloud-aiplatform[agent_engines]'."
        )
        return None

    try:
        import opentelemetry.sdk.trace
        import opentelemetry.sdk._logs
    except (ImportError, AttributeError):
        _warn(
            "Could not force flush telemetry data. opentelemetry-sdk is not"
            " installed. Please call  'pip install"
            " google-cloud-aiplatform[agent_engines]'."
        )
        return None

    waiters: List[Awaitable[Any]] = []

    if tracing_enabled:
        tracer_provider = opentelemetry.trace.get_tracer_provider()
        if isinstance(tracer_provider, opentelemetry.sdk.trace.TracerProvider):
            try:
                waiters.append(
                    _TRACE_FLUSH_DISPATCHER.submit(tracer_provider).add_waiter()
                )
            except RuntimeError as exc:
                _warn(
                    "Failed to schedule trace telemetry force_flush:"
                    f" {type(exc).__name__}"
                )

    if logging_enabled:
        logger_provider = opentelemetry._logs.get_logger_provider()
        if isinstance(logger_provider, opentelemetry.sdk._logs.LoggerProvider):
            try:
                waiters.append(
                    _LOG_FLUSH_DISPATCHER.submit(logger_provider).add_waiter()
                )
            except RuntimeError as exc:
                _warn(
                    "Failed to schedule log telemetry force_flush:"
                    f" {type(exc).__name__}"
                )

    if not waiters:
        return None

    flush_gather = asyncio.gather(*waiters, return_exceptions=True)
    if timeout_seconds is None:
        await flush_gather
        return None

    clamped_timeout = min(timeout_seconds, _MAX_FLUSH_TIMEOUT_SECONDS)
    try:
        await asyncio.wait_for(flush_gather, timeout=clamped_timeout)
    except asyncio.TimeoutError:
        _warn_flush_timeout(clamped_timeout)


def _normalize_otlp_endpoint(endpoint: str) -> str:
    """Normalizes an OTLP endpoint URL for duplicate-endpoint comparison."""
    stripped = endpoint.strip()
    parts = re.split(r"([?#])", stripped, maxsplit=1)
    canonical_raw = parts[0].replace("\\", "/") + "".join(parts[1:])
    try:
        parsed = urllib.parse.urlsplit(canonical_raw)
        port = parsed.port
    except ValueError:
        return stripped.rstrip("/")
    if not parsed.scheme or not parsed.hostname:
        return stripped.rstrip("/")
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower().rstrip(".")
    if not host:
        return stripped.rstrip("/")
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else (80 if scheme == "http" else 0)
    if port is not None and port != default_port:
        host_port = f"{host}:{port}"
    else:
        host_port = host
    if "@" in parsed.netloc:
        userinfo = parsed.netloc.rsplit("@", 1)[0] + "@"
    else:
        userinfo = ""
    path = posixpath.normpath(parsed.path) if parsed.path else ""
    if path.startswith("//"):
        path = "/" + path.lstrip("/")
    normalized_path = "" if path in ("", ".", "/") else path.rstrip("/")
    return urllib.parse.urlunsplit(
        (
            scheme,
            f"{userinfo}{host_port}",
            normalized_path,
            parsed.query,
            parsed.fragment,
        )
    )


def _redact_endpoint_for_log(endpoint: str) -> str:
    """Returns ``scheme://host[:port]`` with credentials and path removed."""
    stripped = endpoint.strip()
    prefix = re.split(r"[?#]", stripped, maxsplit=1)[0]
    if "\\" in prefix or any(
        ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in stripped
    ):
        return "<invalid-endpoint>"
    try:
        parsed = urllib.parse.urlsplit(prefix)
        port = parsed.port
    except ValueError:
        return "<invalid-endpoint>"
    if any(ch.isspace() for ch in parsed.netloc):
        return "<invalid-endpoint>"
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower() if parsed.hostname else ""
    if scheme not in ("http", "https") or not host or ";" in host:
        return "<invalid-endpoint>"
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port is not None else host
    return f"{scheme}://{netloc}"


def _is_loopback_host(host: str) -> bool:
    """Returns True if ``host`` is a loopback hostname or IP address."""
    normalized = host.strip().lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _resolve_custom_otlp_endpoint(
    managed_endpoint: str,
    signal_env_var: str,
    default_path: str,
) -> Optional[str]:
    """Resolves a non-managed OTLP endpoint from env vars, or None.

    Args:
        managed_endpoint: The managed telemetry endpoint for this signal.
        signal_env_var: Signal-specific OTLP endpoint env var name.
        default_path: Signal path appended to ``OTEL_EXPORTER_OTLP_ENDPOINT``.

    Returns:
        The resolved custom endpoint URL, or ``None`` if unset, blank, or
        matching a managed telemetry endpoint.
    """
    signal_endpoint = os.getenv(signal_env_var, "").strip()
    if signal_endpoint:
        effective = signal_endpoint
    else:
        base_endpoint = os.getenv(_OTEL_ENDPOINT_ENV_VAR, "").strip()
        if not base_endpoint:
            return None
        if any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in base_endpoint):
            effective = base_endpoint
        else:
            try:
                parsed = urllib.parse.urlsplit(base_endpoint)
            except ValueError:
                effective = base_endpoint
            else:
                path = f"{parsed.path.rstrip('/')}/{default_path.lstrip('/')}"
                effective = urllib.parse.urlunsplit(
                    (
                        parsed.scheme,
                        parsed.netloc,
                        path,
                        parsed.query,
                        parsed.fragment,
                    )
                )

    managed_endpoints = {_normalize_otlp_endpoint(managed_endpoint)}
    for ep in _MANAGED_TELEMETRY_ENDPOINTS:
        managed_endpoints.add(_normalize_otlp_endpoint(ep))
    if _normalize_otlp_endpoint(effective) in managed_endpoints:
        return None
    return effective


def _has_custom_otlp_endpoint(
    traces_endpoint: str = _DEFAULT_TELEMETRY_ENDPOINT,
    logs_endpoint: str = _DEFAULT_TELEMETRY_LOGS_ENDPOINT,
) -> bool:
    """Returns True if any non-managed OTLP endpoint env var is configured."""
    return (
        _resolve_custom_otlp_endpoint(
            traces_endpoint,
            _OTEL_TRACES_ENDPOINT_ENV_VAR,
            "v1/traces",
        )
        is not None
        or _resolve_custom_otlp_endpoint(
            logs_endpoint,
            _OTEL_LOGS_ENDPOINT_ENV_VAR,
            "v1/logs",
        )
        is not None
        or bool(os.getenv(_OTEL_METRICS_ENDPOINT_ENV_VAR, "").strip())
    )


def _resolve_extra_otlp_traces_endpoint(
    managed_endpoint: str,
) -> Optional[str]:
    """Returns the effective extra OTLP traces endpoint, or None if inactive.

    Checks ``OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`` first, then falls back to
    ``OTEL_EXPORTER_OTLP_ENDPOINT`` (appending ``/v1/traces`` per the OTLP/HTTP
    specification). Honors ``OTEL_TRACES_EXPORTER`` when explicitly set
    (requiring ``otlp`` or ``otlp_proto_http``), validates ``http``/``https``
    scheme and hostname, and skips duplicates of the managed Cloud Trace
    endpoint or unsupported OTLP protocols.

    Args:
        managed_endpoint: The Cloud Trace endpoint configured for the default
            exporter.

    Returns:
        The resolved extra OTLP traces endpoint URL, or ``None`` if no extra
        exporter should be added.
    """
    effective = _resolve_custom_otlp_endpoint(
        managed_endpoint,
        _OTEL_TRACES_ENDPOINT_ENV_VAR,
        "v1/traces",
    )
    if not effective:
        return None
    raw_exporters = os.getenv(_OTEL_TRACES_EXPORTER_ENV_VAR, "").strip()
    explicit_http_exporter = False
    if raw_exporters:
        exporters = {
            item.strip().lower() for item in raw_exporters.split(",") if item.strip()
        }
        if "otlp_proto_http" in exporters:
            explicit_http_exporter = True
        elif "otlp" not in exporters:
            return None
    if not explicit_http_exporter:
        traces_proto = os.getenv(_OTEL_TRACES_PROTOCOL_ENV_VAR, "").strip()
        base_proto = os.getenv(_OTEL_PROTOCOL_ENV_VAR, "").strip()
        proto_var = (
            _OTEL_TRACES_PROTOCOL_ENV_VAR if traces_proto else _OTEL_PROTOCOL_ENV_VAR
        )
        raw_proto = traces_proto or base_proto
        protocol = raw_proto.lower()
        if protocol and protocol != "http/protobuf":
            _warn_once_invalid_env(
                proto_var,
                raw_proto,
                "only 'http/protobuf' is supported for extra OTLP trace"
                " export; ignoring extra OTLP trace endpoint.",
            )
            return None
    if _redact_endpoint_for_log(effective) == "<invalid-endpoint>":
        _warn(
            "Ignoring extra OTLP trace endpoint because URL is invalid or"
            " uses an unsupported scheme (expected http or https)."
        )
        return None
    return effective


def _managed_otlp_tuning_kwargs(isolate_tuning: bool) -> Dict[str, Any]:
    """Returns explicit timeout/compression kwargs when custom OTLP is set."""
    if not isolate_tuning:
        return {}
    kwargs: Dict[str, Any] = {
        "timeout": _DEFAULT_MANAGED_OTLP_TIMEOUT_SECONDS,
    }
    try:
        # pylint: disable=g-import-not-at-top
        import opentelemetry.exporter.otlp.proto.http as otlp_http

        kwargs["compression"] = otlp_http.Compression.NoCompression
    except (ImportError, AttributeError):
        pass
    return kwargs


def _managed_otlp_transport_kwargs(
    exporter_cls: Any,
    session: Any,
) -> Dict[str, Any]:
    """Returns explicit ``_transport`` kwargs when supported by the exporter."""
    if not isinstance(exporter_cls, type):
        return {}
    try:
        params = inspect.signature(exporter_cls.__init__).parameters
    except (TypeError, ValueError):
        return {}
    if "_transport" not in params:
        return {}
    try:
        # pylint: disable=g-import-not-at-top
        from opentelemetry.exporter.http.transport._requests import (
            RequestsHTTPTransport,
        )
    except (ImportError, AttributeError):
        return {}
    verify = getattr(session, "verify", True)
    return {"_transport": RequestsHTTPTransport(verify=verify, session=session)}


@contextlib.contextmanager
def _isolated_managed_otlp_env(headers_only: bool = False):
    """Temporarily hides OTLP header (and fallback transport) env vars.

    When the installed OTel exporter accepts an explicit ``_transport``
    wrapping ``AuthorizedSession``, pass ``headers_only=True`` so only header
    env vars are masked; otherwise also mask TLS and HTTP credential-provider
    env vars. Because ``os.environ`` is process-global, unrelated threads or
    concurrent ``subprocess.Popen()`` calls may briefly observe masked keys as
    unset during exporter construction.

    Args:
        headers_only: When True, mask only OTLP header env vars.

    Yields:
        Control while the managed OTLP exporter is constructed.
    """
    keys = (
        _MANAGED_OTLP_HEADER_ENV_VARS
        if headers_only
        else _MANAGED_OTLP_HEADER_ENV_VARS + _MANAGED_OTLP_TRANSPORT_ENV_VARS
    )
    with _OTLP_ENV_LOCK:
        saved: Dict[str, str] = {}
        for key in keys:
            if key in os.environ:
                saved[key] = os.environ.pop(key)
        try:
            yield
        finally:
            for key, value in saved.items():
                os.environ.setdefault(key, value)


def _disable_exporter_trust_env(exporter: Any) -> bool:
    """Disables ``requests.Session.trust_env`` on an OTLP HTTP exporter.

    Prevents ``HTTP_PROXY``/``ALL_PROXY`` and ``~/.netrc`` from redirecting or
    attaching ambient credentials to plaintext ``http://`` OTLP exports while
    preserving any credential-provider session loaded by OpenTelemetry.

    Args:
        exporter: An ``OTLPSpanExporter`` instance.

    Returns:
        ``True`` if at least one underlying ``requests.Session`` was found and
        updated with ``trust_env = False``, ``False`` otherwise.
    """
    # pylint: disable=g-import-not-at-top,protected-access
    import requests

    client = getattr(exporter, "_client", None)
    transport = getattr(client, "_transport", None)
    sessions = (
        getattr(exporter, "_session", None),
        getattr(transport, "_session", None),
    )
    updated = False
    for session in sessions:
        if isinstance(session, requests.Session):
            session.trust_env = False
            updated = True
    return updated


class _OtlpErrorRedactionFilter(logging.Filter):
    """Replaces Exception log args with class names to avoid URL leaks."""

    _adk_otlp_error_redaction_filter = True

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, BaseException):
            record.msg = type(record.msg).__name__
        if isinstance(record.args, tuple):
            record.args = tuple(
                type(arg).__name__ if isinstance(arg, BaseException) else arg
                for arg in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                k: type(v).__name__ if isinstance(v, BaseException) else v
                for k, v in record.args.items()
            }
        return True


def _install_otlp_error_redaction_filter(exporter: Any) -> None:
    """Installs an idempotent exception-redaction filter on the OTLP logger."""
    # pylint: disable=protected-access
    client = getattr(exporter, "_client", None)
    logger = getattr(client, "_logger", None)
    if not isinstance(logger, logging.Logger):
        module_name = getattr(type(exporter), "__module__", "")
        if not module_name.startswith("opentelemetry."):
            return
        logger = logging.getLogger(module_name)
    with _OTLP_ENV_LOCK:
        if not any(
            getattr(existing, "_adk_otlp_error_redaction_filter", False)
            for existing in logger.filters
        ):
            logger.addFilter(_OtlpErrorRedactionFilter())


def _maybe_add_extra_otlp_span_processor(
    tracer_provider: Any,
    managed_endpoint: str,
) -> None:
    """Registers an additional OTLP BatchSpanProcessor when configured via env.

    Allows users to tee spans to a custom OTLP collector or APM alongside the
    managed Cloud Trace exporter by setting ``OTEL_EXPORTER_OTLP_ENDPOINT`` or
    ``OTEL_EXPORTER_OTLP_TRACES_ENDPOINT``. The additional exporter uses
    standard OpenTelemetry environment configuration (without Google ADC
    ``AuthorizedSession``) so credentials are not sent to third-party
    endpoints, and initialization errors are logged without disrupting the
    managed Cloud Trace exporter.

    Args:
        tracer_provider: The active OpenTelemetry ``TracerProvider``.
        managed_endpoint: The Cloud Trace endpoint configured for the default
            exporter.
    """
    extra_endpoint = _resolve_extra_otlp_traces_endpoint(managed_endpoint)
    if not extra_endpoint:
        return
    safe_endpoint = _redact_endpoint_for_log(extra_endpoint)
    parsed_safe = urllib.parse.urlsplit(safe_endpoint)
    is_insecure_non_loopback_http = (
        parsed_safe.scheme == "http"
        and not _is_loopback_host(parsed_safe.hostname or "")
    )
    if is_insecure_non_loopback_http:
        allow_insecure = (
            os.getenv(_ALLOW_INSECURE_OTLP_HTTP_ENV_VAR, "").strip().lower() == "true"
        )
        if not allow_insecure:
            _warn(
                "Skipping additional OTLP trace exporter for"
                f" {safe_endpoint!r}: plaintext HTTP to a non-loopback host"
                " requires HTTPS by default. Set"
                f" {_ALLOW_INSECURE_OTLP_HTTP_ENV_VAR}=true to allow"
                " unauthenticated plaintext HTTP."
            )
            return
        parsed_raw = urllib.parse.urlsplit(extra_endpoint.strip())
        if "@" in parsed_raw.netloc:
            _warn(
                "Skipping additional OTLP trace exporter for"
                f" {safe_endpoint!r}: refusing to send OTLP credentials or"
                " custom headers over plaintext HTTP to a non-loopback host."
            )
            return

    extra_exporter = None
    extra_processor = None
    try:
        # pylint: disable=g-import-not-at-top
        import opentelemetry.exporter.otlp.proto.http.trace_exporter
        import opentelemetry.sdk.trace.export

        otlp_trace_exporter = opentelemetry.exporter.otlp.proto.http.trace_exporter
        skip_for_auth_env = False
        with _OTLP_ENV_LOCK:
            if is_insecure_non_loopback_http and any(
                os.getenv(env_var, "").strip()
                for env_var in (
                    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
                    "OTEL_EXPORTER_OTLP_HEADERS",
                    "OTEL_PYTHON_EXPORTER_OTLP_HTTP_TRACES_CREDENTIAL_PROVIDER",
                    "OTEL_PYTHON_EXPORTER_OTLP_HTTP_CREDENTIAL_PROVIDER",
                )
            ):
                skip_for_auth_env = True
            else:
                extra_exporter = otlp_trace_exporter.OTLPSpanExporter(
                    endpoint=extra_endpoint,
                )
        if skip_for_auth_env:
            _warn(
                "Skipping additional OTLP trace exporter for"
                f" {safe_endpoint!r}: refusing to send OTLP credentials or"
                " custom headers over plaintext HTTP to a non-loopback host."
            )
            return
        if parsed_safe.scheme == "http":
            if not _disable_exporter_trust_env(extra_exporter):
                shutdown = getattr(extra_exporter, "shutdown", None)
                if callable(shutdown):
                    with contextlib.suppress(Exception):
                        shutdown()
                _warn(
                    "Skipping additional OTLP trace exporter for"
                    f" {safe_endpoint!r}: unable to disable requests"
                    " environment proxy/netrc lookup on plaintext HTTP"
                    " exporter."
                )
                return
        _install_otlp_error_redaction_filter(extra_exporter)
        if is_insecure_non_loopback_http:
            _warn(
                "Additional OTLP trace exporter uses plaintext HTTP to"
                f" non-loopback host {safe_endpoint!r}; consider using HTTPS."
            )
        extra_processor = opentelemetry.sdk.trace.export.BatchSpanProcessor(
            span_exporter=extra_exporter
        )
        tracer_provider.add_span_processor(extra_processor)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        resource = extra_processor if extra_processor is not None else extra_exporter
        shutdown = getattr(resource, "shutdown", None)
        if callable(shutdown):
            with contextlib.suppress(Exception):
                shutdown()
        _warn(
            "Failed to configure additional OTLP trace exporter for"
            f" {safe_endpoint!r}: {type(exc).__name__}"
        )
        return

    _info(f"Configured additional OTLP trace exporter for {safe_endpoint!r}.")


def _default_instrumentor_builder(
    project_id: Optional[str],
    *,
    enable_tracing: bool = False,
    enable_logging: bool = False,
):
    if not enable_tracing and not enable_logging:
        return None

    if project_id is None:
        _warn(
            "telemetry is only supported when project is specified, proceeding with"
            " no telemetry"
        )
        return None

    def _warn_missing_dependency(
        package: str,
        *,
        needed_for_logging: bool = False,
        needed_for_tracing: bool = False,
    ) -> None:
        _warn(
            f"{package} is not installed. Please call 'pip install"
            " google-cloud-aiplatform[agent_engines]'."
        )
        MISSING_TRACE_IMPORT_ERROR_MESSAGE = (
            "proceeding with tracing disabled because not all packages (i.e."
            " `google-cloud-trace`, `opentelemetry-sdk`,"
            " `opentelemetry-exporter-gcp-trace`) for tracing have been installed"
        )
        MISSING_LOGGING_IMPORT_ERROR_MESSAGE = (
            "proceeding with logging disabled because not all packages (i.e."
            " `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`)"
            " for logging have been installed"
        )

        if needed_for_tracing and enable_tracing:
            _warn(MISSING_TRACE_IMPORT_ERROR_MESSAGE)
        if needed_for_logging and enable_logging:
            _warn(MISSING_LOGGING_IMPORT_ERROR_MESSAGE)
        return None

    try:
        import opentelemetry
        import opentelemetry.trace
        import opentelemetry._logs
    except (ImportError, AttributeError):
        return _warn_missing_dependency(
            "opentelemetry-api", needed_for_tracing=True, needed_for_logging=True
        )

    try:
        import opentelemetry.sdk.resources
        import opentelemetry.sdk.trace
        import opentelemetry.sdk.trace.export
        import opentelemetry.sdk._logs
        import opentelemetry.sdk._logs.export
    except (ImportError, AttributeError):
        return _warn_missing_dependency(
            "opentelemetry-sdk", needed_for_tracing=True, needed_for_logging=True
        )

    resource = _create_otel_resource(project_id)

    if enable_tracing:
        try:
            import opentelemetry.exporter.otlp.proto.http.version
            import opentelemetry.exporter.otlp.proto.http.trace_exporter
            import google.auth.transport.requests
        except (ImportError, AttributeError):
            return _warn_missing_dependency(
                "opentelemetry-exporter-otlp-proto-http", needed_for_tracing=True
            )

        import google.auth

        credentials, _ = google.auth.default()
        user_agent = _get_user_agent()

        session = requests_auth.AuthorizedSession(credentials=credentials)
        _register_otlp_error_response_hook(session)

        use_client_cert = _use_client_cert_effective()
        if use_client_cert:
            client_cert_source = (
                mtls.default_client_cert_source()
                if mtls.has_default_client_cert_source()
                else None
            )
            session.configure_mtls_channel()
            endpoint = _get_api_endpoint(client_cert_source)
        else:
            endpoint = _DEFAULT_TELEMETRY_ENDPOINT

        isolate_otlp = _has_custom_otlp_endpoint(traces_endpoint=endpoint)
        span_exporter_cls = (
            opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter
        )
        managed_kwargs = _managed_otlp_tuning_kwargs(isolate_otlp)
        transport_kwargs = _managed_otlp_transport_kwargs(span_exporter_cls, session)
        managed_kwargs.update(transport_kwargs)
        with _isolated_managed_otlp_env(headers_only=bool(transport_kwargs)):
            span_exporter = span_exporter_cls(
                session=session,
                endpoint=endpoint,
                headers={"User-Agent": user_agent},
                **managed_kwargs,
            )
        span_processor = _gcp_batch_span_processor(span_exporter)
        tracer_provider = opentelemetry.trace.get_tracer_provider()
        span_limits = _default_span_limits()
        # Get the appropriate tracer provider:
        # 1. If _TRACER_PROVIDER is already set, use that.
        # 2. Otherwise, if the OTEL_PYTHON_TRACER_PROVIDER environment
        # variable is set, use that.
        # 3. As a final fallback, use _PROXY_TRACER_PROVIDER.
        # If none of the above is set, we log a warning, and
        # create a tracer provider.
        if not tracer_provider:
            _warn(
                "No tracer provider. By default, "
                "we should get one of the following providers: "
                "OTEL_PYTHON_TRACER_PROVIDER, _TRACER_PROVIDER, "
                "or _PROXY_TRACER_PROVIDER."
            )
            tracer_provider = opentelemetry.sdk.trace.TracerProvider(
                resource=resource,
                span_limits=span_limits,
            )
            opentelemetry.trace.set_tracer_provider(tracer_provider)
        # Avoids AttributeError:
        # 'ProxyTracerProvider' and 'NoOpTracerProvider' objects has no
        # attribute 'add_span_processor'.
        from agentplatform._genai import _runtimes_utils

        if _runtimes_utils.is_noop_or_proxy_tracer_provider(tracer_provider):
            tracer_provider = opentelemetry.sdk.trace.TracerProvider(
                resource=resource,
                span_limits=span_limits,
            )
            opentelemetry.trace.set_tracer_provider(tracer_provider)
        # Avoids OpenTelemetry client already exists error.
        _override_active_span_processor(
            tracer_provider,
            opentelemetry.sdk.trace.SynchronousMultiSpanProcessor(),
        )
        tracer_provider.add_span_processor(span_processor)
        _maybe_add_extra_otlp_span_processor(tracer_provider, endpoint)

    if enable_logging:
        try:
            import opentelemetry.exporter.otlp.proto.http._log_exporter
            import google.auth.transport.requests
        except (ImportError, AttributeError):
            return _warn_missing_dependency(
                "opentelemetry-exporter-otlp-proto-http", needed_for_logging=True
            )

        import google.auth

        credentials, _ = google.auth.default()
        session = requests_auth.AuthorizedSession(credentials=credentials)

        if _use_client_cert_effective():
            client_cert_source = (
                mtls.default_client_cert_source()
                if mtls.has_default_client_cert_source()
                else None
            )
            session.configure_mtls_channel()
            endpoint = _get_logs_api_endpoint(client_cert_source)
        else:
            endpoint = _DEFAULT_TELEMETRY_LOGS_ENDPOINT

        # One processor serves stable and experimental semconv. The stdout
        # branch experimental records used to need is gone along with the
        # Cloud Logging exporter.
        logger_provider = opentelemetry.sdk._logs.LoggerProvider(
            resource=_create_otel_resource(project_id)
        )
        isolate_logs_otlp = _has_custom_otlp_endpoint(logs_endpoint=endpoint)
        # pylint: disable=protected-access
        log_exporter_cls = (
            opentelemetry.exporter.otlp.proto.http._log_exporter.OTLPLogExporter
        )
        # pylint: enable=protected-access
        managed_log_kwargs = _managed_otlp_tuning_kwargs(isolate_logs_otlp)
        log_transport_kwargs = _managed_otlp_transport_kwargs(log_exporter_cls, session)
        managed_log_kwargs.update(log_transport_kwargs)
        with _isolated_managed_otlp_env(headers_only=bool(log_transport_kwargs)):
            log_exporter = log_exporter_cls(
                session=session,
                endpoint=endpoint,
                headers={"User-Agent": _get_user_agent()},
                **managed_log_kwargs,
            )
        logger_provider.add_log_record_processor(
            _gcp_batch_log_record_processor(
                log_exporter,
                project_id,
            )
        )

        opentelemetry._logs.set_logger_provider(logger_provider=logger_provider)

    try:
        from opentelemetry.instrumentation import google_genai

        google_genai.GoogleGenAiSdkInstrumentor().instrument()
    except (ImportError, AttributeError):
        _warn(
            "telemetry enabled but proceeding without GenAI instrumentation,"
            " because not all packages (i.e."
            " opentelemetry-instrumentation-google-genai) have been installed"
        )

    return None


def _override_active_span_processor(
    tracer_provider: "TracerProvider",
    active_span_processor: "SynchronousMultiSpanProcessor",
):
    """Overrides the active span processor.

    When working with multiple LangchainAgents in the same environment,
    it's crucial to manage trace exports carefully.
    Each agent needs its own span processor tied to a unique project ID.
    While we add a new span processor for each agent, this can lead to
    unexpected behavior.
    For instance, with two agents linked to different projects, traces from the
    second agent might be sent to both projects.
    To prevent this and guarantee traces go to the correct project, we overwrite
    the active span processor whenever a new LangchainAgent is created.

    Args:
        tracer_provider (TracerProvider):
            The tracer provider to use for the project.
        active_span_processor (SynchronousMultiSpanProcessor):
            The active span processor overrides the tracer provider's
            active span processor.
    """
    if tracer_provider._active_span_processor:
        tracer_provider._active_span_processor.shutdown()
    tracer_provider._active_span_processor = active_span_processor


def _run_coroutine_on_thread(coroutine_fn: Callable[[], Awaitable[Any]]) -> Any:
    """Runs a coroutine to completion on a dedicated worker thread.

    The deprecated synchronous session methods cannot call `asyncio.run`
    directly, because they may be invoked from a thread that already owns a
    running event loop. Any exception raised by the coroutine is re-raised
    here with its original traceback, so the caller sees the underlying
    failure (e.g. a `google.genai.errors.APIError`) instead of a generic
    error.

    Args:
        coroutine_fn (Callable[[], Awaitable[Any]]):
            Required. A zero-argument callable returning the awaitable to run.
            It is called on the worker thread.

    Returns:
        Any: The value returned by the awaitable.
    """
    outcome = {}

    def _asyncio_thread_main():
        try:
            outcome["result"] = asyncio.run(coroutine_fn())
        except BaseException as e:  # pylint: disable=broad-exception-caught
            outcome["error"] = e

    thread = threading.Thread(target=_asyncio_thread_main)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("result")


def _validate_user_id(user_id: Any) -> None:
    """Validates that user_id is a non-empty string."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id must be a non-empty string.")


def _normalize_artifact_version(version: Any) -> Optional[int]:
    """Converts a whole-number artifact version to an int.

    Protobuf Struct deserializes JSON numbers as Python floats (e.g. ``0.0``),
    which breaks ADK artifact services expecting an ``int`` or ``None``.

    Args:
        version: Optional artifact version (int or whole-number float).

    Returns:
        The integer version, or None if version is None.

    Raises:
        ValueError: If version is not None and not a whole number.
    """
    if version is None:
        return None
    if isinstance(version, bool):
        raise ValueError("version must be a whole number.")
    if isinstance(version, int):
        return version
    if isinstance(version, float) and version.is_integer():
        return int(version)
    raise ValueError(f"version must be a whole number, got {version!r}.")


def _validate_run_config(run_config: Optional[Dict[str, Any]]):
    """Validates the run config."""
    from google.adk.agents.run_config import RunConfig

    if run_config is None:
        return None
    elif isinstance(run_config, Dict):
        return RunConfig.model_validate(run_config)
    raise TypeError("run_config must be a dictionary representing a RunConfig object.")


def _warn_if_telemetry_api_disabled():
    """Warns if the Telemetry API is disabled.

    This is a best-effort diagnostic that runs from `set_up()`, on the agent
    server's critical startup path. No failure here (blocked egress, an
    unreachable endpoint, unavailable credentials) may prevent the container
    from starting, so the whole body is non-fatal.
    """
    try:
        credentials, project = google.auth.default()
        session = requests_auth.AuthorizedSession(credentials=credentials)

        use_client_cert = _use_client_cert_effective()
        if use_client_cert:
            client_cert_source = (
                mtls.default_client_cert_source()
                if mtls.has_default_client_cert_source()
                else None
            )
            session.configure_mtls_channel()
            endpoint = _get_api_endpoint(client_cert_source)
        else:
            endpoint = _DEFAULT_TELEMETRY_ENDPOINT
        r = session.post(
            endpoint, data=None, timeout=_TELEMETRY_API_CHECK_TIMEOUT_SECONDS
        )
    except Exception as e:  # pylint: disable=broad-exception-caught
        _warn(f"Could not verify whether the Telemetry API is enabled: {e}")
        return
    if "Telemetry API has not been used in project" in r.text:
        _warn(_TELEMETRY_API_DISABLED_WARNING % (project, project))


def _get_user_agent() -> str:
    """Returns the User-Agent to send on OTLP exports."""
    # pylint: disable=g-import-not-at-top
    try:
        from google.cloud.aiplatform import version as aip_version
    except ImportError:
        from agentplatform import version as aip_version

    user_agent = f"Vertex-Agent-Engine/{aip_version.__version__}"
    try:
        import opentelemetry.exporter.otlp.proto.http.version

        user_agent += (
            " OTel-OTLP-Exporter-Python/"
            f"{opentelemetry.exporter.otlp.proto.http.version.__version__}"
        )
    except (ImportError, AttributeError):
        pass
    return user_agent


def _get_logs_api_endpoint(client_cert_source: bytes | None = None) -> str:
    """Returns the logs endpoint matching _get_api_endpoint's mTLS decision.

    Args:
        client_cert_source (bytes | None): The client certificate source.

    Returns:
        str: The logs API endpoint to be used.
    """
    if _get_api_endpoint(client_cert_source) == _DEFAULT_MTLS_TELEMETRY_ENDPOINT:
        return _DEFAULT_MTLS_TELEMETRY_LOGS_ENDPOINT
    return _DEFAULT_TELEMETRY_LOGS_ENDPOINT


def _create_otel_resource(project_id: str):
    """Returns the OTel resource describing the Agent Engine deployment.

    Args:
        project_id: Project to which to send telemetry.

    Returns:
        The resource to set on the providers.
    """
    import os
    import uuid

    import opentelemetry.sdk.resources

    location = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "") or os.getenv(
        "GOOGLE_CLOUD_LOCATION", ""
    )
    agent_engine_id = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "")
    attributes = {
        "gcp.project_id": project_id,
        "cloud.account.id": project_id,
        "cloud.provider": "gcp",
        "cloud.platform": "gcp.agent_engine",
        "service.name": agent_engine_id,
        "service.instance.id": f"{uuid.uuid4().hex}-{os.getpid()}",
        "cloud.region": location,
    }
    if location and agent_engine_id:
        attributes["cloud.resource_id"] = (
            f"//aiplatform.googleapis.com/projects/{project_id}"
            f"/locations/{location}/reasoningEngines/{agent_engine_id}"
        )

    # Provide a set of resource attributes but allow to override them with env
    # variables like OTEL_RESOURCE_ATTRIBUTES and OTEL_SERVICE_NAME.
    return opentelemetry.sdk.resources.Resource.create(attributes=attributes).merge(
        opentelemetry.sdk.resources.OTELResourceDetector().detect()
    )


def _truncate_utf8_bytes(value: str, max_bytes: int) -> str:
    """Returns value truncated to at most max_bytes UTF-8 bytes."""
    if len(value) <= max_bytes // 4:
        return value
    encoded = value.encode("utf-8", errors="ignore")
    if len(encoded) <= max_bytes:
        return value
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _truncate_compound_value(value: Any) -> Any:
    """Bounds a Mapping or nested Sequence via OTLP protobuf ByteSize."""
    if not value:
        return value
    limit = _MAX_SPAN_ATTRIBUTE_VALUE_BYTES
    try:
        # pylint: disable=g-import-not-at-top
        from opentelemetry.exporter.otlp.proto.common._internal import (
            _encode_value,
        )
    except ImportError:
        text = str(value)
        if len(text.encode("utf-8", errors="ignore")) <= limit:
            return value
        return _truncate_utf8_bytes(text, limit)
    try:
        if _encode_value(value).ByteSize() <= limit:
            return value
    except Exception:  # pylint: disable=broad-exception-caught
        return value
    return _truncate_utf8_bytes(str(value), limit)


def _truncate_attribute_value(value: Any) -> Any:
    """Bounds an OTel attribute value to fit Cloud Trace's 64 KiB limit."""
    limit = _MAX_SPAN_ATTRIBUTE_VALUE_BYTES
    if isinstance(value, str):
        return _truncate_utf8_bytes(value, limit)
    if isinstance(value, bytes):
        return value if len(value) <= limit else value[:limit]
    if isinstance(value, Mapping):
        return _truncate_compound_value(value)
    if not isinstance(value, Sequence):
        return value
    kept = []
    room = limit
    for item in value:
        if isinstance(item, str):
            encoded_len = len(item.encode("utf-8", errors="ignore"))
            size = _ARRAY_ENTRY_FRAMING_BYTES + encoded_len
        elif isinstance(item, bytes):
            size = _ARRAY_ENTRY_FRAMING_BYTES + len(item)
        elif isinstance(item, (Sequence, Mapping)):
            return _truncate_compound_value(value)
        else:
            size = _MAX_SCALAR_ARRAY_ENTRY_BYTES
        if size > room:
            room -= _ARRAY_ENTRY_FRAMING_BYTES
            if room > 0 and isinstance(item, str):
                cut = _truncate_utf8_bytes(item, room)
                if cut:
                    kept.append(cut)
            elif room > 0 and isinstance(item, bytes):
                kept.append(item[:room])
            return tuple(kept) if isinstance(value, tuple) else kept
        kept.append(item)
        room -= size
    return value


def _sanitize_span_attributes(attributes: Any) -> tuple[Any, list[str]]:
    """Bounds attribute keys and values to Cloud Trace Telemetry API limits."""
    if not isinstance(attributes, Mapping) or not attributes:
        return attributes, []
    sanitized: Dict[str, Any] = {}
    truncated_keys: list[str] = []
    for key, value in attributes.items():
        new_key = (
            _truncate_utf8_bytes(key, _MAX_SPAN_ATTRIBUTE_KEY_BYTES)
            if isinstance(key, str)
            else key
        )
        new_value = _truncate_attribute_value(value)
        key_truncated = new_key is not key
        if key_truncated or new_value is not value:
            truncated_keys.append(str(new_key))
        if not key_truncated or new_key not in sanitized:
            sanitized[new_key] = new_value
    if not truncated_keys:
        return attributes, []
    return sanitized, truncated_keys


def _default_span_limits():
    """Returns default SpanLimits when no value length env var is set."""
    if (
        "OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT" in os.environ
        or "OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT" in os.environ
    ):
        return None
    # pylint: disable=g-import-not-at-top
    import opentelemetry.sdk.trace

    return opentelemetry.sdk.trace.SpanLimits(
        max_attribute_length=_MAX_SPAN_ATTRIBUTE_VALUE_BYTES,
    )


def _register_otlp_error_response_hook(session: Any) -> None:
    """Logs bounded diagnostic details for non-retryable OTLP HTTP 4xx."""
    hooks = getattr(session, "hooks", None)
    if not isinstance(hooks, dict):
        return

    def _log_otlp_4xx(response: Any, *args: Any, **kwargs: Any) -> None:
        del args, kwargs
        try:
            code = response.status_code
            if not isinstance(code, int) or not 400 <= code < 500:
                return
            if code in (401, 429):
                return
            raw = response.content or b""
            headers = response.headers or {}
            content_type = str(headers.get("content-type", "")).lower()
            text = ""
            if "protobuf" in content_type and raw:
                try:
                    # pylint: disable=g-import-not-at-top
                    from google.rpc import status_pb2

                    text = status_pb2.Status.FromString(bytes(raw)).message
                except Exception:  # pylint: disable=broad-exception-caught
                    text = ""
            elif raw:
                text = bytes(raw).decode("utf-8", errors="ignore")
            printable = "".join(c if c.isprintable() else " " for c in text)
            body = " ".join(printable.split())
            if len(body) > _MAX_OTLP_ERROR_BODY_CHARS:
                body = f"{body[:_MAX_OTLP_ERROR_BODY_CHARS - 3]}..."
            label = f"HTTP {code} {response.reason or ''}".strip()
            suffix = f": {body}" if body else "."
            _warn(f"OTLP trace export failed with {label}{suffix}")
        except Exception:  # pylint: disable=broad-exception-caught
            return

    hooks.setdefault("response", []).append(_log_otlp_4xx)


def _gcp_batch_span_processor(exporter):
    """Returns a BatchSpanProcessor bounding attributes for Cloud Trace."""
    # pylint: disable=g-import-not-at-top
    from opentelemetry.attributes import BoundedAttributes
    import opentelemetry.sdk.trace
    from opentelemetry.sdk.trace import export as trace_export
    from opentelemetry.sdk.util import BoundedList
    import opentelemetry.trace

    def _with_dropped_attrs(attrs: Any, dropped: int) -> Any:
        if not dropped:
            return attrs
        bounded = BoundedAttributes(attributes=attrs)
        bounded.dropped += dropped
        return bounded

    def _with_dropped_items(items: Sequence[Any], dropped: int) -> Any:
        if not dropped:
            return tuple(items)
        bounded = BoundedList.from_seq(None, items)
        bounded.dropped = dropped
        return bounded

    def _sanitize_items(items, label, build, truncated_keys):
        out = []
        changed = False
        for item in items:
            attrs, keys = _sanitize_span_attributes(item.attributes)
            if keys:
                changed = True
                truncated_keys.extend(f"{label}:{k}" for k in keys)
                wrapped = _with_dropped_attrs(attrs, item.dropped_attributes)
                out.append(build(item, wrapped))
            else:
                out.append(item)
        return out if changed else items

    class GCPBatchSpanProcessor(trace_export.BatchSpanProcessor):
        """Bounds span, event, and link attributes to Cloud Trace limits."""

        def __init__(self, span_exporter):
            super().__init__(span_exporter=span_exporter)
            self._warn_lock = threading.Lock()
            self._last_warn_time = float("-inf")

        def _warn_truncated(self, span_name: str, keys: list[str]) -> None:
            with self._warn_lock:
                now = time.monotonic()
                elapsed = now - self._last_warn_time
                if elapsed < _SPAN_TRUNCATION_WARN_INTERVAL_SECONDS:
                    return
                self._last_warn_time = now
            preview = ", ".join(
                f"{k[:125]}..." if len(k) > 128 else k for k in keys[:5]
            )
            if len(keys) > 5:
                preview += f" (+{len(keys) - 5} more)"
            _warn(
                f"Truncated span attribute(s) on span {span_name!r} to fit"
                f" Cloud Trace's 64 KiB limit: {preview}"
            )

        def on_end(self, span: opentelemetry.sdk.trace.ReadableSpan) -> None:
            if not (span.context and span.context.trace_flags.sampled):
                super().on_end(span)
                return

            attrs, truncated_keys = _sanitize_span_attributes(span.attributes)
            events = _sanitize_items(
                span.events or (),
                "event",
                lambda ev, a: opentelemetry.sdk.trace.Event(
                    name=ev.name,
                    attributes=a,
                    timestamp=ev.timestamp,
                ),
                truncated_keys,
            )
            links = _sanitize_items(
                span.links or (),
                "link",
                lambda lk, a: opentelemetry.trace.Link(
                    context=lk.context,
                    attributes=a,
                ),
                truncated_keys,
            )
            if not truncated_keys:
                super().on_end(span)
                return

            self._warn_truncated(span.name, truncated_keys)
            emitted = opentelemetry.sdk.trace.ReadableSpan(
                name=span.name,
                context=span.get_span_context(),
                parent=span.parent,
                resource=span.resource,
                attributes=_with_dropped_attrs(attrs, span.dropped_attributes),
                events=_with_dropped_items(events, span.dropped_events),
                links=_with_dropped_items(links, span.dropped_links),
                kind=span.kind,
                status=span.status,
                start_time=span.start_time,
                end_time=span.end_time,
                instrumentation_scope=span.instrumentation_scope,
            )
            super().on_end(emitted)

    return GCPBatchSpanProcessor(span_exporter=exporter)


def _gcp_batch_log_record_processor(exporter, project_id: str):
    """Returns a batch processor that keeps log names and labels stable.

    Args:
        exporter: The OTLP log exporter to wrap.
        project_id (str): Project to which to send telemetry.

    Returns:
        The configured log record processor.
    """
    import copy
    import os

    import opentelemetry.sdk._logs.export
    import opentelemetry.sdk.resources

    class GCPBatchLogRecordProcessor(
        opentelemetry.sdk._logs.export.BatchLogRecordProcessor
    ):
        """Keeps Cloud Logging log names and labels stable."""

        def __init__(
            self,
            exporter: opentelemetry.sdk._logs.export.LogRecordExporter,
            project_id: str,
        ):
            super().__init__(exporter)
            self._log_resource = self._agent_engine_log_resource(project_id)
            self._default_log_name = os.getenv(
                # OTel logs used to be written to stdout in Agent Engine.
                # Let's keep the same log name for backward compatibility.
                "GCP_DEFAULT_LOG_NAME",
                "aiplatform.googleapis.com/reasoning_engine_stdout",
            )
            # Resource attributes are dropped once ingested as a
            # MonitoredResource, so the version has to travel as a label to
            # stay queryable.
            self._service_version = os.getenv(
                "GOOGLE_CLOUD_AGENT_ENGINE_RUNTIME_REVISION_ID", ""
            )

        @staticmethod
        def _agent_engine_log_resource(project_id: str):
            """Returns the MonitoredResource hints Cloud Logging needs.

            These are logs-only: `gcp.resource_type` also steers metric
            ingestion, so putting them on the resource traces and metrics
            share would move Agent Engine metrics off their monitored
            resource.

            Args:
                project_id (str): Project to which to send telemetry.

            Returns:
                The resource to merge onto every exported log record.
            """
            location = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "") or os.getenv(
                "GOOGLE_CLOUD_LOCATION", ""
            )
            return opentelemetry.sdk.resources.Resource(
                attributes={
                    # Cloud Logging otherwise detects the resource as
                    # `generic_task`.
                    _GCP_RESOURCE_TYPE: "aiplatform.googleapis.com/ReasoningEngine",
                    _LOCATION: location,
                    _REASONING_ENGINE_ID: os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", ""),
                    # Without `projects/`, telemetry.googleapis.com returns a 4xx.
                    _RESOURCE_CONTAINER: f"projects/{project_id}",
                }
            )

        def on_emit(
            self, log_record: opentelemetry.sdk._logs.ReadWriteLogRecord
        ) -> None:
            # The provider hands the same record to every registered
            # processor, so the rewrites below go on a copy of our own.
            # Shallow is enough: nothing here mutates the body, the
            # attributes or the resource in place.
            emitted = copy.copy(log_record)
            record = emitted.log_record = copy.copy(log_record.log_record)

            attributes = dict(record.attributes or {})
            if record.event_name:
                attributes.setdefault(_EVENT_NAME, record.event_name)
                # Cloud Logging derives the log name from `event_name` in
                # preference to `gcp.log_name`, which would scatter records
                # over one log per event type. The name survives as the
                # `event.name` label set above.
                record.event_name = None
            attributes.setdefault(_GCP_LOG_NAME, self._default_log_name)
            emitted.resource = (
                log_record.resource or opentelemetry.sdk.resources.Resource.get_empty()
            ).merge(self._log_resource)
            if self._service_version:
                attributes.setdefault(_SERVICE_VERSION, self._service_version)
            record.attributes = attributes
            super().on_emit(emitted)

    return GCPBatchLogRecordProcessor(exporter, project_id)


def _get_api_endpoint(client_cert_source: bytes | None = None) -> str:
    """Returns API endpoint based on mTLS configuration and cert availability.

    Args:
        client_cert_source (bytes | None): The client certificate source.

    Returns:
        str: The API endpoint to be used.
    """
    use_mtls_endpoint_str = os.getenv(
        "GOOGLE_API_USE_MTLS_ENDPOINT", _MtlsEndpoint.AUTO.value
    ).lower()

    try:
        use_mtls_endpoint = _MtlsEndpoint(use_mtls_endpoint_str)
    except ValueError:
        _warn(
            f"Environment variable `GOOGLE_API_USE_MTLS_ENDPOINT` must be one of "
            f"{[e.value for e in _MtlsEndpoint]}. Defaulting to"
            f" {_MtlsEndpoint.AUTO.value}."
        )
        use_mtls_endpoint = _MtlsEndpoint.AUTO

    if (use_mtls_endpoint == _MtlsEndpoint.ALWAYS) or (
        use_mtls_endpoint == _MtlsEndpoint.AUTO and client_cert_source
    ):
        return _DEFAULT_MTLS_TELEMETRY_ENDPOINT

    return _DEFAULT_TELEMETRY_ENDPOINT


def _use_client_cert_effective() -> bool:
    """Returns whether client certificate should be used for mTLS.

    This checks if the google-auth version supports should_use_client_cert
    automatic mTLS enablement. Alternatively, it reads from the
    GOOGLE_API_USE_CLIENT_CERTIFICATE env var.

    Returns:
        bool: whether client certificate should be used for mTLS.
    """
    # check if google-auth version supports should_use_client_cert for automatic
    # mTLS enablement
    try:
        return mtls.should_use_client_cert()
    except (ImportError, AttributeError):
        # if unsupported, fallback to reading from env var
        use_client_cert_str = os.getenv(
            "GOOGLE_API_USE_CLIENT_CERTIFICATE", "false"
        ).lower()
        if use_client_cert_str not in ("true", "false"):
            _warn(
                "Environment variable `GOOGLE_API_USE_CLIENT_CERTIFICATE` must be"
                " either `true` or `false`"
            )
        return use_client_cert_str == "true"


class AdkApp:
    """An ADK Application."""

    agent_framework = "google-adk"

    def __init__(
        self,
        *,
        app: "App" = None,
        agent: "BaseAgent" = None,
        app_name: Optional[str] = None,
        plugins: Optional[List["BasePlugin"]] = None,
        enable_tracing: Optional[bool] = None,
        session_service_builder: Optional[Callable[..., "BaseSessionService"]] = None,
        artifact_service_builder: Optional[Callable[..., "BaseArtifactService"]] = None,
        memory_service_builder: Optional[Callable[..., "BaseMemoryService"]] = None,
        credential_service_builder: Optional[
            Callable[..., "BaseCredentialService"]
        ] = None,
        instrumentor_builder: Optional[Callable[..., Any]] = None,
    ):
        """An ADK Application.

        See https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/develop/adk
        for details on how to develop ADK applications on Agent Engine.

        Args:
            agent (google.adk.agents.BaseAgent):
                Required. The ADK agent to run.
            app_name (str):
                Optional. The name of the ADK application. Defaults to
                "default-app-name" when running locally, and to the
                corresponding agent engine ID when deployed on Agent Engine.
            plugins (List[BasePlugin]):
                Optional. The plugins to use for the ADK application.
                Defaults to an empty list.
            enable_tracing (bool):
                Optional. Whether to enable tracing in Cloud Trace. Defaults to
                False.
            session_service_builder (Callable[..., BaseSessionService]):
                Optional. A callable that returns an ADK session service.
                Defaults to a callable that returns InMemorySessionService
                when running locally and VertexAiSessionService when running
                on Agent Engine.
            artifact_service_builder (Callable[..., BaseArtifactService]):
                Optional. A callable that returns an ADK artifact service.
                Defaults to a callable that returns InMemoryArtifactService.
            memory_service_builder (Callable[..., BaseMemoryService]):
                Optional. A callable that returns an ADK memory service.
                Defaults to a callable that returns InMemoryMemoryService
                when running locally and VertexAiMemoryBankService when running
                on Agent Engine.
            credential_service_builder (Callable[..., BaseCredentialService]):
                Optional. A callable that returns an ADK credential service.
                Defaults to a callable that returns InMemoryCredentialService.
            instrumentor_builder (Callable[..., Any]):
                Optional. Callable that returns a new instrumentor. This can be
                used for customizing the instrumentation logic of the Agent.
                If not provided, a default instrumentor builder will be used.
                This parameter is ignored if `enable_tracing` is False.
        """
        import os

        adk_version = get_adk_version()
        if not is_version_sufficient("1.5.0"):
            msg = (
                f"Unsupported google-adk version: {adk_version}, please use "
                "google-adk>=1.5.0 for AdkApp deployment on Agent Engine."
            )
            raise ValueError(msg)

        if not agent and not app:
            raise ValueError("One of `agent` or `app` must be provided.")
        if app:
            if app_name:
                raise ValueError(
                    "When app is provided, app_name should not be provided, "
                    "since it will be derived from app.name."
                )
            if agent:
                raise ValueError("When app is provided, agent should not be provided.")
            if plugins:
                raise ValueError(
                    "When app is provided, plugins should not be provided and"
                    " should be provided in the app instead."
                )

        self._tmpl_attrs: Dict[str, Any] = {
            "agent": agent,
            "app": app,
            "app_name": app_name,
            "plugins": plugins,
            "enable_tracing": enable_tracing,
            "session_service_builder": session_service_builder,
            "artifact_service_builder": artifact_service_builder,
            "memory_service_builder": memory_service_builder,
            "credential_service_builder": credential_service_builder,
            "instrumentor_builder": instrumentor_builder,
            "express_mode_api_key": os.environ.get("GOOGLE_API_KEY"),
        }

    def _serialize(self, obj: Any) -> Any:
        """Serializes an object to be JSON compatible."""
        if hasattr(obj, "model_dump"):
            return obj.model_dump(mode="json")
        elif hasattr(obj, "dict"):
            return self._serialize(obj.dict())
        elif isinstance(obj, dict):
            return {k: self._serialize(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._serialize(v) for v in obj]
        return obj

    def _app_name(self) -> str:
        """Returns the app name."""
        app = self._tmpl_attrs.get("app")
        return app.name if app else self._tmpl_attrs.get("app_name")

    async def _init_session(
        self,
        session_service: "BaseSessionService",
        artifact_service: "BaseArtifactService",
        request: _StreamRunRequest,
        state: Optional[Dict[str, Any]] = None,
    ):
        """Initializes the session, and returns the session id."""
        from google.adk.events.event import Event

        create_session_kwargs: Dict[str, Any] = {
            "app_name": self._app_name(),
            "user_id": request.user_id,
        }
        if state is not None:
            create_session_kwargs["state"] = state
        session = await session_service.create_session(**create_session_kwargs)
        if not session:
            raise RuntimeError("Create session failed.")
        if request.events:
            for event in request.events:
                await session_service.append_event(session, Event(**event))
        if request.artifacts:
            await self._save_artifacts(session.id, artifact_service, request)
        return session

    async def _save_artifacts(
        self,
        session_id: str,
        artifact_service: "BaseArtifactService",
        request: _StreamRunRequest,
    ):
        """Saves new or changed artifacts while deduplicating prior versions."""
        if not request.artifacts:
            return

        app_name = self._app_name()
        grouped: Dict[Optional[str], List[Tuple[_ArtifactVersion, str]]] = {}
        for raw_artifact in request.artifacts:
            artifact = (
                raw_artifact
                if isinstance(raw_artifact, _Artifact)
                else _Artifact(**raw_artifact)
            )
            if not artifact.versions:
                continue
            entries = grouped.setdefault(artifact.file_name, [])
            for version_data in _sort_artifact_versions(artifact.versions):
                digest = _compute_artifact_digest(version_data.data)
                entries.append((version_data, digest))

        if not grouped:
            return

        supports_custom_metadata = _supports_custom_metadata(
            getattr(artifact_service, "save_artifact", None)
        )
        for file_name, incoming_entries in grouped.items():
            incoming_digests = [digest for _, digest in incoming_entries]
            stored_digests = await _load_stored_artifact_digests(
                artifact_service,
                app_name=app_name,
                user_id=request.user_id,
                session_id=session_id,
                filename=file_name,
                max_digests=len(incoming_digests),
            )
            overlap = _find_digest_overlap(stored_digests, incoming_digests)
            for version_data, digest in incoming_entries[overlap:]:
                (
                    saved_version,
                    supports_custom_metadata,
                ) = await _save_artifact_with_digest(
                    artifact_service,
                    app_name=app_name,
                    user_id=request.user_id,
                    session_id=session_id,
                    filename=file_name,
                    artifact=version_data.data,
                    digest=digest,
                    supports_custom_metadata=supports_custom_metadata,
                )
                if saved_version != version_data.version:
                    _get_logger().debug(
                        "Artifact '%s' saved at version %s instead of %s",
                        file_name,
                        saved_version,
                        version_data.version,
                    )

    async def _convert_response_events(
        self,
        user_id: str,
        session_id: str,
        events: List["Event"],
        artifact_service: Optional["BaseArtifactService"],
    ) -> _StreamingRunResponse:
        """Converts the events to the streaming run response object."""
        import collections

        result = _StreamingRunResponse(
            events=events, artifacts=[], session_id=session_id
        )

        # Save the generated artifacts into the result object.
        artifact_versions = collections.defaultdict(list)
        for event in events:
            if event.actions and event.actions.artifact_delta:
                for key, version in event.actions.artifact_delta.items():
                    artifact_versions[key].append(version)

        for key, versions in artifact_versions.items():
            result.artifacts.append(
                _Artifact(
                    file_name=key,
                    versions=[
                        _ArtifactVersion(
                            version=version,
                            data=await artifact_service.load_artifact(
                                app_name=self._app_name(),
                                user_id=user_id,
                                session_id=session_id,
                                filename=key,
                                version=version,
                            ),
                        )
                        for version in versions
                    ],
                )
            )

        return result.dump()

    def clone(self):
        """Returns a clone of the ADK application."""
        import copy

        return self.__class__(
            app=copy.deepcopy(self._tmpl_attrs.get("app")),
            enable_tracing=self._tmpl_attrs.get("enable_tracing"),
            agent=(
                None
                if self._tmpl_attrs.get("app")
                else copy.deepcopy(self._tmpl_attrs.get("agent"))
            ),
            app_name=(
                None
                if self._tmpl_attrs.get("app")
                else self._tmpl_attrs.get("app_name")
            ),
            plugins=(
                None
                if self._tmpl_attrs.get("app")
                else copy.deepcopy(self._tmpl_attrs.get("plugins"))
            ),
            session_service_builder=self._tmpl_attrs.get("session_service_builder"),
            artifact_service_builder=self._tmpl_attrs.get("artifact_service_builder"),
            memory_service_builder=self._tmpl_attrs.get("memory_service_builder"),
            credential_service_builder=self._tmpl_attrs.get(
                "credential_service_builder"
            ),
            instrumentor_builder=self._tmpl_attrs.get("instrumentor_builder"),
        )

    def set_up(self):
        """Sets up the ADK application."""
        import os
        from google.adk.runners import Runner
        from google.adk.sessions.in_memory_session_service import InMemorySessionService
        from google.adk.artifacts.in_memory_artifact_service import (
            InMemoryArtifactService,
        )
        from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
        from google.adk.auth.credential_service.in_memory_credential_service import (
            InMemoryCredentialService,
        )

        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "1"
        project = os.environ.get("GOOGLE_CLOUD_PROJECT")
        location = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION") or os.getenv(
            "GOOGLE_CLOUD_LOCATION"
        )
        if location:
            if "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION" not in os.environ:
                os.environ["GOOGLE_CLOUD_AGENT_ENGINE_LOCATION"] = location
            if "GOOGLE_CLOUD_LOCATION" not in os.environ:
                os.environ["GOOGLE_CLOUD_LOCATION"] = location
        runtime_location = location
        express_mode_api_key = self._tmpl_attrs.get("express_mode_api_key")
        if express_mode_api_key and not project:
            os.environ["GOOGLE_API_KEY"] = express_mode_api_key
            # Clear location and project env vars if express mode api key is provided.
            os.environ.pop("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", None)
            os.environ.pop("GOOGLE_CLOUD_LOCATION", None)
            os.environ.pop("GOOGLE_CLOUD_PROJECT", None)
            location = None

        # Disable content capture in custom ADK spans unless user enabled
        # tracing explicitly with the old flag
        # (this is to preserve compatibility with old behavior).
        if self._tmpl_attrs.get("enable_tracing"):
            os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] = "true"
        else:
            os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] = "false"

        enable_logging = bool(self._telemetry_enabled())

        custom_instrumentor = self._tmpl_attrs.get("instrumentor_builder")

        if self._tmpl_attrs.get("enable_tracing"):
            _warn_if_telemetry_api_disabled()

        if self._tmpl_attrs.get("enable_tracing") is False:
            _warn(
                (
                    "Your 'enable_tracing=False' setting is being deprecated "
                    "and will be removed in a future release.\n"
                    "This legacy setting overrides the new Cloud Console "
                    "toggle and environment variable controls.\n"
                    "Impact: The Cloud Console may incorrectly show telemetry "
                    "as 'On' when it is actually 'Off', and the UI toggle will "
                    "not work.\n"
                    "Action: To fix this and control telemetry, please remove "
                    "the 'enable_tracing' parameter from your deployment "
                    "code.\n"
                    "You can then use the "
                    "'GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY' "
                    "environment variable:\n"
                    "runtimes.create(\n"
                    "  env_vars={\n"
                    '    "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": true|false\n'
                    "  }\n"
                    ")\n"
                    "or the toggle in the Cloud Console: "
                    "https://console.cloud.google.com/vertex-ai/agents."
                ),
            )

        if custom_instrumentor and self._tracing_enabled():
            self._tmpl_attrs["instrumentor"] = custom_instrumentor(
                self._get_project_id(project)
            )

        if not custom_instrumentor:
            self._tmpl_attrs["instrumentor"] = _default_instrumentor_builder(
                self._get_project_id(project),
                enable_tracing=self._tracing_enabled(),
                enable_logging=enable_logging,
            )

        if not self._tmpl_attrs.get("app_name"):
            if "GOOGLE_CLOUD_AGENT_ENGINE_ID" in os.environ:
                self._tmpl_attrs["app_name"] = os.environ.get(
                    "GOOGLE_CLOUD_AGENT_ENGINE_ID",
                )
            else:
                self._tmpl_attrs["app_name"] = _DEFAULT_APP_NAME

        artifact_service_builder = self._tmpl_attrs.get("artifact_service_builder")
        if artifact_service_builder:
            self._tmpl_attrs["artifact_service"] = artifact_service_builder()
        else:
            self._tmpl_attrs["artifact_service"] = InMemoryArtifactService()

        session_service_builder = self._tmpl_attrs.get("session_service_builder")
        if session_service_builder:
            self._tmpl_attrs["session_service"] = session_service_builder()
        elif "GOOGLE_CLOUD_AGENT_ENGINE_ID" in os.environ:
            try:
                from google.adk.sessions.vertex_ai_session_service import (
                    VertexAiSessionService,
                )

                # If the express mode api key is set, it will be read from the
                # environment variable when initializing the session service.
                self._tmpl_attrs["session_service"] = VertexAiSessionService(
                    project=project,
                    location=runtime_location,
                    agent_engine_id=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"),
                )
            except (ImportError, AttributeError):
                from google.adk.sessions.vertex_ai_session_service_g3 import (
                    VertexAiSessionService,
                )

                # If the express mode api key is set, it will be read from the
                # environment variable when initializing the session service.
                self._tmpl_attrs["session_service"] = VertexAiSessionService(
                    project=project,
                    location=runtime_location,
                    agent_engine_id=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"),
                )

        else:
            self._tmpl_attrs["session_service"] = InMemorySessionService()

        memory_service_builder = self._tmpl_attrs.get("memory_service_builder")
        if memory_service_builder:
            self._tmpl_attrs["memory_service"] = memory_service_builder()
        elif "GOOGLE_CLOUD_AGENT_ENGINE_ID" in os.environ and is_version_sufficient(
            "1.5.0"
        ):
            try:
                from google.adk.memory.vertex_ai_memory_bank_service import (
                    VertexAiMemoryBankService,
                )

                # If the express mode api key is set, it will be read from the
                # environment variable when initializing the memory service.
                self._tmpl_attrs["memory_service"] = VertexAiMemoryBankService(
                    project=project,
                    location=runtime_location,
                    agent_engine_id=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"),
                )
            except (ImportError, AttributeError):
                from google.adk.memory.vertex_ai_memory_bank_service_g3 import (
                    VertexAiMemoryBankService,
                )

                # If the express mode api key is set, it will be read from the
                # environment variable when initializing the memory service.
                self._tmpl_attrs["memory_service"] = VertexAiMemoryBankService(
                    project=project,
                    location=runtime_location,
                    agent_engine_id=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"),
                )
        else:
            self._tmpl_attrs["memory_service"] = InMemoryMemoryService()

        credential_service_builder = self._tmpl_attrs.get("credential_service_builder")
        if credential_service_builder:
            self._tmpl_attrs["credential_service"] = credential_service_builder()
        else:
            self._tmpl_attrs["credential_service"] = InMemoryCredentialService()

        self._tmpl_attrs["runner"] = Runner(
            app=self._tmpl_attrs.get("app"),
            agent=(
                None if self._tmpl_attrs.get("app") else self._tmpl_attrs.get("agent")
            ),
            app_name=(
                None
                if self._tmpl_attrs.get("app")
                else self._tmpl_attrs.get("app_name")
            ),
            plugins=(
                None if self._tmpl_attrs.get("app") else self._tmpl_attrs.get("plugins")
            ),
            session_service=self._tmpl_attrs.get("session_service"),
            artifact_service=self._tmpl_attrs.get("artifact_service"),
            memory_service=self._tmpl_attrs.get("memory_service"),
            credential_service=self._tmpl_attrs.get("credential_service"),
            auto_create_session=True,
        )
        self._tmpl_attrs["in_memory_session_service"] = InMemorySessionService()
        self._tmpl_attrs["in_memory_artifact_service"] = InMemoryArtifactService()
        self._tmpl_attrs["in_memory_memory_service"] = InMemoryMemoryService()
        self._tmpl_attrs["in_memory_runner"] = Runner(
            app=self._tmpl_attrs.get("app"),
            app_name=(
                None
                if self._tmpl_attrs.get("app")
                else self._tmpl_attrs.get("app_name")
            ),
            agent=(
                None if self._tmpl_attrs.get("app") else self._tmpl_attrs.get("agent")
            ),
            plugins=(
                None if self._tmpl_attrs.get("app") else self._tmpl_attrs.get("plugins")
            ),
            session_service=self._tmpl_attrs.get("in_memory_session_service"),
            artifact_service=self._tmpl_attrs.get("in_memory_artifact_service"),
            memory_service=self._tmpl_attrs.get("in_memory_memory_service"),
        )
        with _CLOSE_LOCKS_GUARD:
            self._tmpl_attrs.pop("_closed_runners", None)
            self._tmpl_attrs.pop("_flushed_session_services", None)

    async def close(self) -> None:
        """Closes the underlying ADK runners and releases their resources.

        Closes toolsets and plugins managed by the app's ADK runners and
        flushes buffered writes on their session services. Because
        `session_service_builder` may return a caller-owned shared singleton,
        this method flushes rather than closes session services; callers that
        own a closeable session service (such as `DatabaseSessionService`)
        should close it separately.

        Repeated or concurrent `close()` calls on the owning event loop are
        serialized and idempotent for already-closed runner instances; calling
        `set_up()` again initializes fresh runners that will be closed on a
        subsequent `close()`. An initialized `AdkApp` should be closed on the
        same event loop that owns its runners.

        Raises:
            asyncio.CancelledError: If closing is cancelled after attempting
                cleanup of remaining runners and session services.
        """
        tmpl_attrs = getattr(self, "_tmpl_attrs", None)
        if not isinstance(tmpl_attrs, dict):
            return
        if (
            tmpl_attrs.get("runner") is None
            and tmpl_attrs.get("in_memory_runner") is None
            and not tmpl_attrs.get("_closed_runners")
            and not tmpl_attrs.get("_flushed_session_services")
        ):
            return
        loop = asyncio.get_running_loop()
        with _CLOSE_LOCKS_GUARD:
            close_locks = tmpl_attrs.get("_close_locks")
            if close_locks is None:
                close_locks = weakref.WeakKeyDictionary()
                tmpl_attrs["_close_locks"] = close_locks
            lock = close_locks.get(loop)
            if lock is None:
                lock = asyncio.Lock()
                close_locks[loop] = lock

        async with lock:
            with _CLOSE_LOCKS_GUARD:
                existing_closed = tmpl_attrs.get("_closed_runners")
                if isinstance(existing_closed, dict):
                    previously_closed = dict(existing_closed)
                else:
                    previously_closed = {}
                existing_flushed = tmpl_attrs.get("_flushed_session_services")
                if isinstance(existing_flushed, dict):
                    previously_flushed = dict(existing_flushed)
                else:
                    previously_flushed = {}
            seen_ids = set()
            attempted_runners = []
            cancelled_error = None
            active_entries = []
            for key in ("runner", "in_memory_runner"):
                runner = tmpl_attrs.get(key)
                if runner is not None:
                    active_entries.append((key, runner))
            try:
                for key, runner in active_entries:
                    if id(runner) in seen_ids:
                        continue
                    seen_ids.add(id(runner))
                    if previously_closed.get(id(runner)) is runner:
                        attempted_runners.append(runner)
                        continue
                    if _shares_closed_resources(runner, attempted_runners):
                        session_service = getattr(runner, "session_service", None)
                        flush_fn = getattr(session_service, "flush", None)
                        flush_interrupted = False
                        if (
                            session_service is not None
                            and previously_flushed.get(id(session_service))
                            is not session_service
                            and callable(flush_fn)
                        ):
                            try:
                                result = flush_fn()
                                if inspect.isawaitable(result):
                                    await result
                            except asyncio.CancelledError as e:
                                flush_interrupted = True
                                if cancelled_error is None:
                                    cancelled_error = e
                            # pylint: disable-next=broad-exception-caught
                            except Exception as e:
                                _warn(
                                    f"Failed to flush ADK {key} session_service:"
                                    f" {type(e).__name__}"
                                )
                            else:
                                previously_flushed[id(session_service)] = (
                                    session_service
                                )
                        if not flush_interrupted:
                            previously_closed[id(runner)] = runner
                        attempted_runners.append(runner)
                        continue
                    close_fn = getattr(runner, "close", None)
                    if not callable(close_fn):
                        continue
                    close_interrupted = False
                    try:
                        result = close_fn()
                        if inspect.isawaitable(result):
                            await result
                    except asyncio.CancelledError as e:
                        close_interrupted = True
                        if cancelled_error is None:
                            cancelled_error = e
                    except Exception as e:  # pylint: disable=broad-exception-caught
                        _warn(f"Failed to close ADK {key}: {type(e).__name__}")
                    else:
                        session_service = getattr(runner, "session_service", None)
                        if session_service is not None:
                            previously_flushed[id(session_service)] = session_service
                    finally:
                        attempted_runners.append(runner)
                    if not close_interrupted:
                        previously_closed[id(runner)] = runner
            finally:
                with _CLOSE_LOCKS_GUARD:
                    latest_closed = tmpl_attrs.get("_closed_runners")
                    if isinstance(latest_closed, dict):
                        merged_closed = dict(latest_closed)
                    else:
                        merged_closed = {}
                    merged_closed.update(previously_closed)
                    latest_flushed = tmpl_attrs.get("_flushed_session_services")
                    if isinstance(latest_flushed, dict):
                        merged_flushed = dict(latest_flushed)
                    else:
                        merged_flushed = {}
                    merged_flushed.update(previously_flushed)
                    current_runners = [
                        r
                        for r in (
                            tmpl_attrs.get("runner"),
                            tmpl_attrs.get("in_memory_runner"),
                        )
                        if r is not None
                    ]
                    active_closed = {
                        id(r): r
                        for r in current_runners
                        if merged_closed.get(id(r)) is r
                    }
                    tmpl_attrs["_closed_runners"] = active_closed
                    active_flushed = {}
                    for r in active_closed.values():
                        svc = getattr(r, "session_service", None)
                        if svc is not None and merged_flushed.get(id(svc)) is svc:
                            active_flushed[id(svc)] = svc
                    tmpl_attrs["_flushed_session_services"] = active_flushed
            if cancelled_error is not None:
                raise cancelled_error

    async def async_stream_query(
        self,
        *,
        message: Union[str, Dict[str, Any]],
        user_id: str,
        session_id: Optional[str] = None,
        session_events: Optional[List[Dict[str, Any]]] = None,
        run_config: Optional[Dict[str, Any]] = None,
        **kwargs,
    ) -> AsyncIterable[Dict[str, Any]]:
        """Streams responses asynchronously from the ADK application.

        Callers that stop iterating early (for example via `break` or an early
        return) should wrap the returned async generator in
        `contextlib.aclosing(...)` so the underlying ADK runner stream closes
        deterministically in the same asyncio task.

        Args:
            message (Union[str, Dict[str, Any]]):
                Required. The message to stream responses for. Either a text
                string or a dictionary representing a
                `google.genai.types.Content` object (for example,
                `content.model_dump(exclude_none=True, mode="json")` for
                multimodal inputs).
            user_id (str):
                Required. The ID of the user.
            session_id (str):
                Optional. The ID of the session. If not provided, a new
                session will be created for the user. If this is specified, then
                `session_events` will be ignored.
            session_events (Optional[List[Dict[str, Any]]]):
                Optional. The session events to use for the query. This will be
                used to initialize the session if `session_id` is not provided.
                That session exists only for this query and is deleted once the
                stream ends.
            run_config (Optional[Dict[str, Any]]):
                Optional. The run config to use for the query. If you want to
                pass in a `run_config` pydantic object, you can pass in a dict
                representing it as `run_config.model_dump(mode="json")`.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                runner.

        Yields:
            Event dictionaries asynchronously.

        Raises:
            TypeError: If message is not a string or a dictionary representing
                a Content object.
            ValueError: If both session_id and session_events are specified.
        """
        from agentplatform._genai import _runtimes_utils
        from google.genai import types

        _validate_user_id(user_id)
        if isinstance(message, Dict):
            content = types.Content.model_validate(message)
        elif isinstance(message, str):
            content = types.Content(role="user", parts=[types.Part(text=message)])
        else:
            raise TypeError(
                "message must be a string or a dictionary representing"
                " a Content object."
            )

        if not self._tmpl_attrs.get("runner"):
            self.set_up()
        if session_id and session_events:
            raise ValueError(
                "Only one of session_id and session_events should be specified."
            )
        scratch_session_id = None
        if not session_id:
            session = await self.async_create_session(user_id=user_id)
            session_id = session["id"]
            if session_events is not None:
                scratch_session_id = session_id

        try:
            if scratch_session_id:
                # We allow for session_events to be an empty list.
                from google.adk.events.event import Event

                session_service = self._tmpl_attrs.get("session_service")
                session_obj = await session_service.get_session(
                    app_name=self._app_name(),
                    user_id=user_id,
                    session_id=scratch_session_id,
                )
                for event in session_events:
                    if not isinstance(event, Event):
                        event = Event.model_validate(event)
                    await session_service.append_event(
                        session=session_obj,
                        event=event,
                    )

            run_config = _validate_run_config(run_config)
            if run_config:
                events_async = self._tmpl_attrs.get("runner").run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=content,
                    run_config=run_config,
                    **kwargs,
                )
            else:
                events_async = self._tmpl_attrs.get("runner").run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=content,
                    **kwargs,
                )

            async with _aclosing(events_async) as agen:
                async for event in agen:
                    # Yield the event data as a dictionary
                    yield _runtimes_utils.dump_event_for_json(event)
        finally:
            # The caller never sees the id of a session created for
            # session_events, so nothing else can delete it.
            if scratch_session_id:
                try:
                    await self._tmpl_attrs.get("session_service").delete_session(
                        app_name=self._app_name(),
                        user_id=user_id,
                        session_id=scratch_session_id,
                    )
                except Exception as e:  # pylint: disable=broad-exception-caught
                    _warn(f"Failed to delete scratch session {scratch_session_id}: {e}")
            # Avoid telemetry data loss having to do with CPU throttling on instance turndown
            _ = await _force_flush_otel(
                tracing_enabled=self._tracing_enabled(),
                logging_enabled=bool(self._telemetry_enabled()),
            )

    def stream_query(
        self,
        *,
        message: Union[str, Dict[str, Any]],
        user_id: str,
        session_id: Optional[str] = None,
        run_config: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        """Deprecated. Use async_stream_query instead.

        Streams responses from the ADK application in response to a message.

        Args:
            message (Union[str, Dict[str, Any]]):
                Required. The message to stream responses for.
            user_id (str):
                Required. The ID of the user.
            session_id (str):
                Optional. The ID of the session. If not provided, a new
                session will be created for the user.
            run_config (Optional[Dict[str, Any]]):
                Optional. The run config to use for the query. If you want to
                pass in a `run_config` pydantic object, you can pass in a dict
                representing it as `run_config.model_dump(mode="json")`.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                runner.

        Yields:
            The output of querying the ADK application.
        """
        warnings.warn(
            (
                "AdkApp.stream_query(...) is deprecated. "
                "Use AdkApp.async_stream_query(...) instead. See "
                "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/use/adk#stream-responses "
                "for more details."
            ),
            DeprecationWarning,
            stacklevel=2,
        )
        from agentplatform._genai import _runtimes_utils
        from google.genai import types

        _validate_user_id(user_id)
        if isinstance(message, Dict):
            content = types.Content.model_validate(message)
        elif isinstance(message, str):
            content = types.Content(role="user", parts=[types.Part(text=message)])
        else:
            raise TypeError(
                "message must be a string or a dictionary representing"
                " a Content object."
            )

        if not self._tmpl_attrs.get("runner"):
            self.set_up()
        if not session_id:
            session = self.create_session(user_id=user_id)
            session_id = session["id"]
        run_config = _validate_run_config(run_config)
        if run_config:
            for event in self._tmpl_attrs.get("runner").run(
                user_id=user_id,
                session_id=session_id,
                new_message=content,
                run_config=run_config,
                **kwargs,
            ):
                yield _runtimes_utils.dump_event_for_json(event)
        else:
            for event in self._tmpl_attrs.get("runner").run(
                user_id=user_id,
                session_id=session_id,
                new_message=content,
                **kwargs,
            ):
                yield _runtimes_utils.dump_event_for_json(event)

    async def streaming_agent_run_with_events(self, request_json: str):
        """Streams responses asynchronously from the ADK application.

        In general, you should use `async_stream_query` instead, as it has a
        more structured API and works with the respective ADK services that
        you have defined for the AdkApp. This method is primarily meant for
        invocation from AgentSpace.

        When `request_json` includes a `session_id` and
        `session_service.get_session` returns `None` or raises a 400/404
        `ClientError`, a new fallback session is created and the caller's
        `session_id` is stored in `session.state` under
        `agent_engine:upstream_session_id` (`_UPSTREAM_SESSION_ID_KEY`).

        Callers that stop iterating early should wrap the returned async
        generator in `contextlib.aclosing(...)` so the underlying ADK runner
        stream closes deterministically in the same asyncio task.

        Args:
            request_json (str):
                Required. The request to stream responses for.

        Raises:
            google.genai.errors.ClientError: If `session_service.get_session`
                fails with a status code other than 400 or 404 (for example,
                401, 403, or 429), or if saving request artifacts to an
                existing session fails.
        """

        import json
        from google.genai import types
        from google.genai.errors import ClientError

        request = _StreamRunRequest(**json.loads(request_json))
        _validate_user_id(request.user_id)
        if not any(
            self._tmpl_attrs.get(service)
            for service in (
                "in_memory_runner",
                "runner",
                "in_memory_artifact_service",
                "artifact_service",
                "in_memory_session_service",
                "session_service",
                "in_memory_memory_service",
                "memory_service",
            )
        ):
            self.set_up()

        # Forward the user's OAuth access tokens as ephemeral `temp:` state.
        # ADK exposes `temp:` keys to the agent for the duration of the
        # invocation but trims them before the session is written to durable
        # storage, so the tokens are never persisted.
        state_delta = None
        if request.authorizations:
            state_delta = {}
            for auth_id, auth in request.authorizations.items():
                auth = _Authorization(**auth)
                state_delta[f"temp:{auth_id}"] = auth.access_token

        # Try to get the session, if it doesn't exist, create a new one.
        if request.session_id:
            session_service = self._tmpl_attrs.get("session_service")
            artifact_service = self._tmpl_attrs.get("artifact_service")
            runner = self._tmpl_attrs.get("runner")
            session = None
            try:
                session = await session_service.get_session(
                    app_name=self._app_name(),
                    user_id=request.user_id,
                    session_id=request.session_id,
                )
            except ClientError as e:
                # Only fall back when the upstream session ID is invalid or not
                # found; propagate auth, permission, throttling, and other
                # client errors directly.
                if e.code not in (400, 404):
                    raise
            if session:
                await self._save_artifacts(
                    session_id=request.session_id,
                    artifact_service=artifact_service,
                    request=request,
                )
            else:
                #  Fall back to create session if the session is not found.
                #  Specifying session_id on creation is not supported,
                #  so session id will be regenerated.
                session = await self._init_session(
                    session_service=session_service,
                    artifact_service=artifact_service,
                    request=request,
                    state={_UPSTREAM_SESSION_ID_KEY: request.session_id},
                )
        else:
            # Not providing a session ID will create a new in-memory session.
            session_service = self._tmpl_attrs.get("in_memory_session_service")
            artifact_service = self._tmpl_attrs.get("in_memory_artifact_service")
            runner = self._tmpl_attrs.get("in_memory_runner")
            session = await self._init_session(
                session_service=session_service,
                artifact_service=artifact_service,
                request=request,
            )
        if not session:
            raise RuntimeError("Session initialization failed.")

        # Run the agent
        message_for_agent = types.Content(**request.message)
        # Propagate per-request user labels (e.g. billing/attribution) onto a
        # RunConfig so the ADK flow forwards them to downstream Vertex requests.
        # Only attach them if the installed google-adk RunConfig supports the
        # `labels` field; older versions forbid unknown fields.
        run_config = None
        if request.labels:
            from google.adk.agents.run_config import RunConfig

            if "labels" in RunConfig.model_fields:
                run_config = RunConfig(labels=request.labels)
        try:
            events_async = runner.run_async(
                user_id=request.user_id,
                session_id=session.id,
                new_message=message_for_agent,
                state_delta=state_delta,
                run_config=run_config,
            )
            async with _aclosing(events_async) as agen:
                async for event in agen:
                    converted_event = await self._convert_response_events(
                        user_id=request.user_id,
                        session_id=session.id,
                        events=[event],
                        artifact_service=artifact_service,
                    )
                    yield converted_event
        finally:
            if session and not request.session_id:
                await session_service.delete_session(
                    app_name=self._app_name(),
                    user_id=request.user_id,
                    session_id=session.id,
                )
            # Avoid telemetry data loss having to do with CPU throttling on instance turndown
            _ = await _force_flush_otel(
                tracing_enabled=self._tracing_enabled(),
                logging_enabled=bool(self._telemetry_enabled()),
            )

    async def async_get_session(
        self,
        *,
        user_id: str,
        session_id: str,
        **kwargs,
    ):
        """Get a session for the given user.

        Args:
            user_id (str):
                Required. The ID of the user.
            session_id (str):
                Required. The ID of the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                session service.

        Returns:
            Session: The session instance (if any). It returns None if the
            session is not found.

        Raises:
            RuntimeError: If the session is not found.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("session_service"):
            self.set_up()
        session = await self._tmpl_attrs.get("session_service").get_session(
            app_name=self._app_name(),
            user_id=user_id,
            session_id=session_id,
            **kwargs,
        )
        if not session:
            raise RuntimeError(
                "Session not found. Please create it using .create_session()"
            )
        return session

    def get_session(
        self,
        *,
        user_id: str,
        session_id: str,
        **kwargs,
    ):
        """Deprecated. Use async_get_session instead.

        Get a session for the given user.
        """
        warnings.warn(
            (
                "AdkApp.get_session(...) is deprecated. "
                "Use AdkApp.async_get_session(...) instead. See "
                "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/use/adk#get-session "
                "for more details."
            ),
            DeprecationWarning,
            stacklevel=2,
        )
        return _run_coroutine_on_thread(
            lambda: self.async_get_session(
                user_id=user_id, session_id=session_id, **kwargs
            )
        )

    async def async_list_sessions(self, *, user_id: str, **kwargs):
        """List sessions for the given user.

        Args:
            user_id (str):
                Required. The ID of the user.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                session service.

        Returns:
            ListSessionsResponse: The list of sessions.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("session_service"):
            self.set_up()
        return await self._tmpl_attrs.get("session_service").list_sessions(
            app_name=self._app_name(),
            user_id=user_id,
            **kwargs,
        )

    def list_sessions(self, *, user_id: str, **kwargs):
        """Deprecated. Use async_list_sessions instead.

        List sessions for the given user.
        """
        warnings.warn(
            (
                "AdkApp.list_sessions(...) is deprecated. "
                "Use AdkApp.async_list_sessions(...) instead. See "
                "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/use/adk#list-sessions "
                "for more details."
            ),
            DeprecationWarning,
            stacklevel=2,
        )
        return _run_coroutine_on_thread(
            lambda: self.async_list_sessions(user_id=user_id, **kwargs)
        )

    async def async_create_session(
        self,
        *,
        user_id: str,
        session_id: Optional[str] = None,
        state: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        """Creates a new session.

        Args:
            user_id (str):
                Required. The ID of the user.
            session_id (str):
                Optional. The ID of the session. If not provided, an ID
                will be be generated for the session.
            state (dict[str, Any]):
                Optional. The initial state of the session.
            ttl (str):
                Optional. The time-to-live for the session.
            expire_time (str):
                Optional. The expiration time for the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                session service.

        Returns:
            Session: The newly created session instance.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("session_service"):
            self.set_up()
        session = await self._tmpl_attrs.get("session_service").create_session(
            app_name=self._app_name(),
            user_id=user_id,
            session_id=session_id,
            state=state,
            **kwargs,
        )
        return self._serialize(session)

    def create_session(
        self,
        *,
        user_id: str,
        session_id: Optional[str] = None,
        state: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        """Deprecated. Use async_create_session instead.

        Creates a new session.
        """
        warnings.warn(
            (
                "AdkApp.create_session(...) is deprecated. "
                "Use AdkApp.async_create_session(...) instead. See "
                "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/use/adk#create-session "
                "for more details."
            ),
            DeprecationWarning,
            stacklevel=2,
        )
        return _run_coroutine_on_thread(
            lambda: self.async_create_session(
                user_id=user_id,
                session_id=session_id,
                state=state,
                **kwargs,
            )
        )

    async def async_delete_session(
        self,
        *,
        user_id: str,
        session_id: str,
        **kwargs,
    ):
        """Deletes a session for the given user.

        Args:
            user_id (str):
                Required. The ID of the user.
            session_id (str):
                Required. The ID of the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                session service.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("session_service"):
            self.set_up()
        await self._tmpl_attrs.get("session_service").delete_session(
            app_name=self._app_name(),
            user_id=user_id,
            session_id=session_id,
            **kwargs,
        )

    def delete_session(
        self,
        *,
        user_id: str,
        session_id: str,
        **kwargs,
    ):
        """Deprecated. Use async_delete_session instead.

        Deletes a session for the given user.
        """
        warnings.warn(
            (
                "AdkApp.delete_session(...) is deprecated. "
                "Use AdkApp.async_delete_session(...) instead. See "
                "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/use/adk#delete-session "
                "for more details."
            ),
            DeprecationWarning,
            stacklevel=2,
        )
        _run_coroutine_on_thread(
            lambda: self.async_delete_session(
                user_id=user_id, session_id=session_id, **kwargs
            )
        )

    async def async_add_session_to_memory(self, *, session: Dict[str, Any]):
        """Generates memories.

        Always reloads the canonical session from `session_service` (ignoring
        caller-supplied `events` and `app_name`).

        Args:
            session (Dict[str, Any]):
                Required. The session to use for generating memories. It should
                be a dictionary representing an ADK Session object, e.g.
                session.model_dump(mode="json").

        Raises:
            TypeError: If session is not a Session object or dictionary.
            ValueError: If session.user_id is not a non-empty string.
            RuntimeError: If the session is not found in session_service.
        """
        from google.adk.sessions.session import Session

        if isinstance(session, Dict):
            session = Session.model_validate(session)
        elif not isinstance(session, Session):
            raise TypeError("session must be a Session object.")
        # Always fetch the canonical session from the session service rather
        # than trusting caller-supplied events or app_name.
        session = await self.async_get_session(
            user_id=session.user_id,
            session_id=session.id,
        )
        if not self._tmpl_attrs.get("memory_service"):
            self.set_up()
        return await self._tmpl_attrs.get("memory_service").add_session_to_memory(
            session=session,
        )

    async def async_search_memory(self, *, user_id: str, query: str):
        """Searches memories for the given user.

        Args:
            user_id: The id of the user.
            query: The query to match the memories on.

        Returns:
            A SearchMemoryResponse containing the matching memories.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("memory_service"):
            self.set_up()
        return await self._tmpl_attrs.get("memory_service").search_memory(
            app_name=self._app_name(),
            user_id=user_id,
            query=query,
        )

    async def async_save_artifact(
        self,
        *,
        user_id: str,
        filename: str,
        artifact: Union["types.Part", Dict[str, Any], str],
        session_id: Optional[str] = None,
        custom_metadata: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        """Saves an artifact to the artifact service storage.

        Args:
            user_id (str):
                Required. The ID of the user.
            filename (str):
                Required. The filename of the artifact.
            artifact (Union[types.Part, Dict[str, Any], str]):
                Required. The artifact to save.
            session_id (Optional[str]):
                Optional. The ID of the session.
            custom_metadata (Optional[Dict[str, Any]]):
                Optional. Custom metadata to associate with the artifact.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.

        Returns:
            int: The revision ID.
        """
        _validate_user_id(user_id)
        if isinstance(artifact, str):
            try:
                from google.genai import types
            except ImportError:
                raise ImportError(
                    "The `google-genai` package is required to use AdkApp. "
                    "Please install it with `pip install google-genai`."
                )
            artifact = types.Part(text=artifact)

        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        return await self._tmpl_attrs.get("artifact_service").save_artifact(
            app_name=self._app_name(),
            user_id=user_id,
            filename=filename,
            artifact=artifact,
            session_id=session_id,
            custom_metadata=custom_metadata,
            **kwargs,
        )

    async def async_load_artifact(
        self,
        *,
        user_id: str,
        filename: str,
        session_id: Optional[str] = None,
        version: Optional[int] = None,
        **kwargs,
    ):
        """Gets an artifact from the artifact service storage.

        Args:
            user_id (str):
                Required. The ID of the user.
            filename (str):
                Required. The filename of the artifact.
            session_id (Optional[str]):
                Optional. The ID of the session.
            version (Optional[int]):
                Optional. The version of the artifact.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.

        Returns:
            Optional[types.Part]: The artifact or None if not found.
        """
        _validate_user_id(user_id)
        normalized_version = _normalize_artifact_version(version)
        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        return await self._tmpl_attrs.get("artifact_service").load_artifact(
            app_name=self._app_name(),
            user_id=user_id,
            filename=filename,
            session_id=session_id,
            version=normalized_version,
            **kwargs,
        )

    async def async_list_artifact_keys(
        self,
        *,
        user_id: str,
        session_id: Optional[str] = None,
        **kwargs,
    ):
        """Lists all the artifact filenames within a session.

        Args:
            user_id (str):
                Required. The ID of the user.
            session_id (Optional[str]):
                Optional. The ID of the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.

        Returns:
            list[str]: A list of artifact filenames.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        return await self._tmpl_attrs.get("artifact_service").list_artifact_keys(
            app_name=self._app_name(),
            user_id=user_id,
            session_id=session_id,
            **kwargs,
        )

    async def async_delete_artifact(
        self,
        *,
        user_id: str,
        filename: str,
        session_id: Optional[str] = None,
        **kwargs,
    ):
        """Deletes an artifact.

        Args:
            user_id (str):
                Required. The ID of the user.
            filename (str):
                Required. The filename of the artifact.
            session_id (Optional[str]):
                Optional. The ID of the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        await self._tmpl_attrs.get("artifact_service").delete_artifact(
            app_name=self._app_name(),
            user_id=user_id,
            filename=filename,
            session_id=session_id,
            **kwargs,
        )

    async def async_list_versions(
        self,
        *,
        user_id: str,
        filename: str,
        session_id: Optional[str] = None,
        **kwargs,
    ):
        """Lists all versions of an artifact.

        Args:
            user_id (str):
                Required. The ID of the user.
            filename (str):
                Required. The filename of the artifact.
            session_id (Optional[str]):
                Optional. The ID of the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.

        Returns:
            list[int]: A list of all available versions of the artifact.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        return await self._tmpl_attrs.get("artifact_service").list_versions(
            app_name=self._app_name(),
            user_id=user_id,
            filename=filename,
            session_id=session_id,
            **kwargs,
        )

    async def async_list_artifact_versions(
        self,
        *,
        user_id: str,
        filename: str,
        session_id: Optional[str] = None,
        **kwargs,
    ):
        """Lists all versions and their metadata for a specific artifact.

        Args:
            user_id (str):
                Required. The ID of the user.
            filename (str):
                Required. The filename of the artifact.
            session_id (Optional[str]):
                Optional. The ID of the session.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.

        Returns:
            list[ArtifactVersion]: A list of ArtifactVersion objects.
        """
        _validate_user_id(user_id)
        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        return await self._tmpl_attrs.get("artifact_service").list_artifact_versions(
            app_name=self._app_name(),
            user_id=user_id,
            filename=filename,
            session_id=session_id,
            **kwargs,
        )

    async def async_get_artifact_version(
        self,
        *,
        user_id: str,
        filename: str,
        session_id: Optional[str] = None,
        version: Optional[int] = None,
        **kwargs,
    ):
        """Gets the metadata for a specific version of an artifact.

        Args:
            user_id (str):
                Required. The ID of the user.
            filename (str):
                Required. The filename of the artifact.
            session_id (Optional[str]):
                Optional. The ID of the session.
            version (Optional[int]):
                Optional. The version number of the artifact.
            **kwargs (dict[str, Any]):
                Optional. Additional keyword arguments to pass to the
                artifact service.

        Returns:
            Optional[ArtifactVersion]: An ArtifactVersion object or None.
        """
        _validate_user_id(user_id)
        normalized_version = _normalize_artifact_version(version)
        if not self._tmpl_attrs.get("artifact_service"):
            self.set_up()
        return await self._tmpl_attrs.get("artifact_service").get_artifact_version(
            app_name=self._app_name(),
            user_id=user_id,
            filename=filename,
            session_id=session_id,
            version=normalized_version,
            **kwargs,
        )

    def register_operations(self) -> Dict[str, List[str]]:
        """Registers the operations of the ADK application."""
        return {
            "": [
                "get_session",
                "list_sessions",
                "create_session",
                "delete_session",
            ],
            "async": [
                "async_get_session",
                "async_list_sessions",
                "async_create_session",
                "async_delete_session",
                "async_add_session_to_memory",
                "async_search_memory",
                "async_save_artifact",
                "async_load_artifact",
                "async_list_artifact_keys",
                "async_delete_artifact",
                "async_list_versions",
                "async_list_artifact_versions",
                "async_get_artifact_version",
            ],
            "stream": ["stream_query"],
            "async_stream": [
                "async_stream_query",
                "streaming_agent_run_with_events",
            ],
        }

    def _telemetry_enabled(self) -> Optional[bool]:
        """Return status of telemetry enablement depending on enablement env variable.

        In detail:
        - Logging is always enabled when telemetry is enabled.
        - Tracing is enabled depending on the truth table seen in `_tracing_enabled` method, in order to not break existing user enablement.

        Returns:
            True if telemetry is enabled, False if telemetry is disabled, or None
            if telemetry enablement is not set (i.e. old deployments which don't support this env variable).
        """
        import os

        GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY = (
            "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"
        )

        env_value = os.getenv(
            GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY, "unspecified"
        ).lower()

        if env_value in ("true", "1"):
            return True
        if env_value in ("false", "0"):
            return False
        return None

    # Tracing enablement follows truth table:
    def _tracing_enabled(self) -> bool:
        """Tracing enablement follows true table:

        | enable_tracing | enable_telemetry(env) | tracing_actually_enabled |
        |----------------|-----------------------|--------------------------|
        | false          | false                 | false                    |
        | false          | true                  | false                    |
        | false          | None                  | false                    |
        | true           | false                 | false                    |
        | true           | true                  | true                     |
        | true           | None                  | true                     |
        | None(default)  | false                 | false                    |
        | None(default)  | true                  | adk_version >= 1.17      |
        | None(default)  | None                  | false                    |
        """
        enable_tracing: Optional[bool] = self._tmpl_attrs.get("enable_tracing")
        enable_telemetry: Optional[bool] = self._telemetry_enabled()

        return (enable_tracing is True and enable_telemetry is not False) or (
            enable_tracing is None
            and enable_telemetry is True
            and is_version_sufficient("1.17.0")
        )

    def _get_project_id(self, project: str) -> Optional[str]:
        if project and str(project).isdigit():
            try:
                from google.cloud.aiplatform.utils import (
                    resource_manager_utils,
                )

                return resource_manager_utils.get_project_id(project)
            # This runs from set_up() on the Agent Runtime cold-start path, so
            # anything escaping here kills the uvicorn worker before it serves.
            # The lookup is cosmetic -- every caller works with the project
            # number -- so fail open on everything, including the import
            # failing when google-cloud-aiplatform is not installed.
            except Exception as e:  # pylint: disable=broad-exception-caught
                _warn(
                    "Failed to convert project number to project ID, proceeding"
                    f" with the project number: {e}"
                )
                return project

        return project or None
