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
import base64
import importlib
import io
import json
import logging
import os
import sys
import tarfile
import tempfile
from typing import Any, AsyncIterable, Dict, Iterable, List
from unittest import mock
from urllib.parse import urlencode

from google import auth
from google.auth import credentials as auth_credentials
import agentplatform
from google.cloud import aiplatform
from agentplatform._genai import _runtimes_utils
from agentplatform._genai import runtimes
from agentplatform._genai import types as _genai_types
from agentplatform.frameworks import adk
from google.cloud.aiplatform import initializer
from google.genai import client as genai_client
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import pytest

from google.api import httpbody_pb2

_TEST_AGENT_FRAMEWORK = "google-adk"
GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY = (
    "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"
)


class CapitalizeEngine:
    """A sample Agent Engine."""

    def set_up(self):
        pass

    def query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the engine."""
        return unused_arbitrary_string_name.upper()

    def clone(self):
        return self


class CapitalizeEngineWithAgentCard(CapitalizeEngine):
    """A sample Agent Engine that advertises an A2A AgentCard."""

    def __init__(self, agent_card: Any):
        self.agent_card = agent_card


class AsyncQueryEngine:
    """A sample Agent Engine that implements `async_query`."""

    def set_up(self):
        pass

    async def async_query(self, unused_arbitrary_string_name: str):
        """Runs the query asynchronously."""
        return unused_arbitrary_string_name.upper()

    def clone(self):
        return self


class AsyncStreamQueryEngine:
    """A sample Agent Engine that implements `async_stream_query`."""

    def set_up(self):
        pass

    async def async_stream_query(
        self, unused_arbitrary_string_name: str
    ) -> AsyncIterable[Any]:
        """Runs the async stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    def clone(self):
        return self


class StreamQueryEngine:
    """A sample Agent Engine that implements `stream_query`."""

    def set_up(self):
        pass

    def stream_query(self, unused_arbitrary_string_name: str) -> Iterable[Any]:
        """Runs the stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    def clone(self):
        return self


class OperationRegistrableEngine:
    """Add a test class that implements OperationRegistrable."""

    agent_framework = _TEST_AGENT_FRAMEWORK

    def query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the engine."""
        return unused_arbitrary_string_name.upper()

    async def async_query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the query asynchronously."""
        return unused_arbitrary_string_name.upper()

    # Add a custom method to test the custom method registration.
    def custom_method(self, x: str) -> str:
        return x.upper()

    # Add a custom async method to test the custom async method registration.
    async def custom_async_method(self, x: str):
        return x.upper()

    def stream_query(self, unused_arbitrary_string_name: str) -> Iterable[Any]:
        """Runs the stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    async def async_stream_query(
        self, unused_arbitrary_string_name: str
    ) -> AsyncIterable[Any]:
        """Runs the async stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    # Add a custom method to test the custom stream method registration.
    def custom_stream_query(self, unused_arbitrary_string_name: str) -> Iterable[Any]:
        """Runs the stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    # Add a custom method to test the custom stream method registration.
    def custom_stream_method(self, unused_arbitrary_string_name: str) -> Iterable[Any]:
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    async def custom_async_stream_method(
        self, unused_arbitrary_string_name: str
    ) -> AsyncIterable[Any]:
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    async def bidi_stream_query(self, input_queue: asyncio.Queue) -> AsyncIterable[Any]:
        """Runs the bidi stream engine."""
        while True:
            chunk = await input_queue.get()
            yield chunk

    async def custom_bidi_stream_method(
        self, input_queue: asyncio.Queue
    ) -> AsyncIterable[Any]:
        """Runs the async bidi stream engine."""
        while True:
            chunk = await input_queue.get()
            yield chunk

    def clone(self):
        return self

    def register_operations(self) -> Dict[str, List[str]]:
        return {
            _TEST_STANDARD_API_MODE: [
                _TEST_DEFAULT_METHOD_NAME,
                _TEST_CUSTOM_METHOD_NAME,
            ],
            _TEST_ASYNC_API_MODE: [
                _TEST_DEFAULT_ASYNC_METHOD_NAME,
                _TEST_CUSTOM_ASYNC_METHOD_NAME,
            ],
            _TEST_STREAM_API_MODE: [
                _TEST_DEFAULT_STREAM_METHOD_NAME,
                _TEST_CUSTOM_STREAM_METHOD_NAME,
            ],
            _TEST_ASYNC_STREAM_API_MODE: [
                _TEST_DEFAULT_ASYNC_STREAM_METHOD_NAME,
                _TEST_CUSTOM_ASYNC_STREAM_METHOD_NAME,
            ],
            _TEST_BIDI_STREAM_API_MODE: [
                _TEST_DEFAULT_BIDI_STREAM_METHOD_NAME,
                _TEST_CUSTOM_BIDI_STREAM_METHOD_NAME,
            ],
        }


class SameRegisteredOperationsEngine:
    """Add a test class that is different from `OperationRegistrableEngine` but has the same registered operations."""

    def query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the engine."""
        return unused_arbitrary_string_name.upper()

    async def async_query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the query asynchronously."""
        return unused_arbitrary_string_name.upper()

    # Add a custom method to test the custom method registration
    def custom_method(self, x: str) -> str:
        return x.upper()

    # Add a custom method that is not registered.
    def custom_method_2(self, x: str) -> str:
        return x.upper()

    # Add a custom async method to test the custom async method registration.
    async def custom_async_method(self, x: str):
        return x.upper()

    def stream_query(self, unused_arbitrary_string_name: str) -> Iterable[Any]:
        """Runs the stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    async def async_stream_query(
        self, unused_arbitrary_string_name: str
    ) -> AsyncIterable[Any]:
        """Runs the async stream engine."""
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    # Add a custom method to test the custom stream method registration.
    def custom_stream_method(self, unused_arbitrary_string_name: str) -> Iterable[Any]:
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    async def custom_async_stream_method(
        self, unused_arbitrary_string_name: str
    ) -> AsyncIterable[Any]:
        for chunk in _TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE:
            yield chunk

    def clone(self):
        return self

    def register_operations(self) -> Dict[str, List[str]]:
        return {
            _TEST_STANDARD_API_MODE: [
                _TEST_DEFAULT_METHOD_NAME,
                _TEST_CUSTOM_METHOD_NAME,
            ],
            _TEST_ASYNC_API_MODE: [
                _TEST_DEFAULT_ASYNC_METHOD_NAME,
                _TEST_CUSTOM_ASYNC_METHOD_NAME,
            ],
            _TEST_STREAM_API_MODE: [
                _TEST_DEFAULT_STREAM_METHOD_NAME,
                _TEST_CUSTOM_STREAM_METHOD_NAME,
            ],
            _TEST_ASYNC_STREAM_API_MODE: [
                _TEST_DEFAULT_ASYNC_STREAM_METHOD_NAME,
                _TEST_CUSTOM_ASYNC_STREAM_METHOD_NAME,
            ],
        }


class OperationNotRegisteredEngine:
    """Add a test class that has a method that is not registered."""

    def query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the engine."""
        return unused_arbitrary_string_name.upper()

    def custom_method(self, x: str) -> str:
        return x.upper()

    def clone(self):
        return self

    def register_operations(self) -> Dict[str, List[str]]:
        # `query` method is not exported in registered operations.
        return {
            _TEST_STANDARD_API_MODE: [
                _TEST_CUSTOM_METHOD_NAME,
            ]
        }


class RegisteredOperationNotExistEngine:
    """Add a test class that has a method that is registered but does not exist."""

    def query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the engine."""
        return unused_arbitrary_string_name.upper()

    def custom_method(self, x: str) -> str:
        return x.upper()

    def clone(self):
        return self

    def register_operations(self) -> Dict[str, List[str]]:
        # Registered method `missing_method` is not a method of the Runtime.
        return {
            _TEST_STANDARD_API_MODE: [
                _TEST_DEFAULT_METHOD_NAME,
                _TEST_CUSTOM_METHOD_NAME,
                "missing_method",
            ]
        }


class MethodToBeUnregisteredEngine:
    """An Agent Engine that has a method to be unregistered."""

    def method_to_be_unregistered(self, unused_arbitrary_string_name: str) -> str:
        """Method to be unregistered."""
        return unused_arbitrary_string_name.upper()

    def register_operations(self) -> Dict[str, List[str]]:
        # Registered method `missing_method` is not a method of the Runtime.
        return {_TEST_STANDARD_API_MODE: [_TEST_METHOD_TO_BE_UNREGISTERED_NAME]}


_TEST_CREDENTIALS = mock.Mock(spec=auth_credentials.AnonymousCredentials())
_TEST_STAGING_BUCKET = "gs://test-bucket"
_TEST_LOCATION = "us-central1"
_TEST_PROJECT = "test-project"
_TEST_RESOURCE_ID = "1028944691210842416"
_TEST_OPERATION_ID = "4589432830794137600"
_TEST_PARENT = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
_TEST_AGENT_ENGINE_RESOURCE_NAME = (
    f"{_TEST_PARENT}/reasoningEngines/{_TEST_RESOURCE_ID}"
)
_TEST_AGENT_ENGINE_OPERATION_NAME = f"{_TEST_PARENT}/operations/{_TEST_OPERATION_ID}"
_TEST_AGENT_ENGINE_DISPLAY_NAME = "Agent Engine Display Name"
_TEST_AGENT_ENGINE_DESCRIPTION = "Agent Engine Description"
_TEST_AGENT_ENGINE_LIST_FILTER = f'display_name="{_TEST_AGENT_ENGINE_DISPLAY_NAME}"'
_TEST_GCS_DIR_NAME = _runtimes_utils._DEFAULT_GCS_DIR_NAME
_TEST_BLOB_FILENAME = _runtimes_utils._BLOB_FILENAME
_TEST_REQUIREMENTS_FILE = _runtimes_utils._REQUIREMENTS_FILE
_TEST_EXTRA_PACKAGES_FILE = _runtimes_utils._EXTRA_PACKAGES_FILE
_TEST_STANDARD_API_MODE = _runtimes_utils._STANDARD_API_MODE
_TEST_ASYNC_API_MODE = _runtimes_utils._ASYNC_API_MODE
_TEST_STREAM_API_MODE = _runtimes_utils._STREAM_API_MODE
_TEST_ASYNC_STREAM_API_MODE = _runtimes_utils._ASYNC_STREAM_API_MODE
_TEST_BIDI_STREAM_API_MODE = _runtimes_utils._BIDI_STREAM_API_MODE
_TEST_DEFAULT_METHOD_NAME = _runtimes_utils._DEFAULT_METHOD_NAME
_TEST_DEFAULT_ASYNC_METHOD_NAME = _runtimes_utils._DEFAULT_ASYNC_METHOD_NAME
_TEST_DEFAULT_STREAM_METHOD_NAME = _runtimes_utils._DEFAULT_STREAM_METHOD_NAME
_TEST_DEFAULT_ASYNC_STREAM_METHOD_NAME = (
    _runtimes_utils._DEFAULT_ASYNC_STREAM_METHOD_NAME
)
_TEST_DEFAULT_BIDI_STREAM_METHOD_NAME = _runtimes_utils._DEFAULT_BIDI_STREAM_METHOD_NAME
_TEST_CAPITALIZE_ENGINE_METHOD_DOCSTRING = "Runs the engine."
_TEST_STREAM_METHOD_DOCSTRING = "Runs the stream engine."
_TEST_ASYNC_STREAM_METHOD_DOCSTRING = "Runs the async stream engine."
_TEST_BIDI_STREAM_METHOD_DOCSTRING = "Runs the bidi stream engine."
_TEST_MODE_KEY_IN_SCHEMA = _runtimes_utils._MODE_KEY_IN_SCHEMA
_TEST_METHOD_NAME_KEY_IN_SCHEMA = _runtimes_utils._METHOD_NAME_KEY_IN_SCHEMA
_TEST_CUSTOM_METHOD_NAME = "custom_method"
_TEST_CUSTOM_ASYNC_METHOD_NAME = "custom_async_method"
_TEST_CUSTOM_STREAM_METHOD_NAME = "custom_stream_method"
_TEST_CUSTOM_ASYNC_STREAM_METHOD_NAME = "custom_async_stream_method"
_TEST_CUSTOM_BIDI_STREAM_METHOD_NAME = "custom_bidi_stream_method"
_TEST_CUSTOM_METHOD_DEFAULT_DOCSTRING = """
    Runs the Agent Engine to serve the user request.

    This will be based on the `.custom_method(...)` of the python object that
    was passed in when creating the Agent Engine. The method will invoke the
    `query` API client of the python object.

    Args:
        **kwargs:
            Optional. The arguments of the `.custom_method(...)` method.

    Returns:
        dict[str, Any]: The response from serving the user request.
"""
_TEST_CUSTOM_ASYNC_METHOD_DEFAULT_DOCSTRING = """
    Runs the Agent Engine to serve the user request.

    This will be based on the `.custom_async_method(...)` of the python object that
    was passed in when creating the Agent Engine. The method will invoke the
    `async_query` API client of the python object.

    Args:
        **kwargs:
            Optional. The arguments of the `.custom_async_method(...)` method.

    Returns:
        Coroutine[Any]: The response from serving the user request.
"""
_TEST_CUSTOM_STREAM_METHOD_DEFAULT_DOCSTRING = """
    Runs the Agent Engine to serve the user request.

    This will be based on the `.custom_stream_method(...)` of the python object that
    was passed in when creating the Agent Engine. The method will invoke the
    `stream_query` API client of the python object.

    Args:
        **kwargs:
            Optional. The arguments of the `.custom_stream_method(...)` method.

    Returns:
        Iterable[Any]: The response from serving the user request.
"""
_TEST_CUSTOM_ASYNC_STREAM_METHOD_DEFAULT_DOCSTRING = """
    Runs the Agent Engine to serve the user request.

    This will be based on the `.custom_async_stream_method(...)` of the python object that
    was passed in when creating the Agent Engine. The method will invoke the
    `async_stream_query` API client of the python object.

    Args:
        **kwargs:
            Optional. The arguments of the `.custom_async_stream_method(...)` method.

    Returns:
        AsyncIterable[Any]: The response from serving the user request.
"""
_TEST_METHOD_TO_BE_UNREGISTERED_NAME = "method_to_be_unregistered"
_TEST_QUERY_PROMPT = "Find the first fibonacci number greater than 999"
_UNSET_HTTP_OPTIONS = object()
_TEST_AGENT_ENGINE_ENV_KEY = "GOOGLE_CLOUD_AGENT_ENGINE_ENV"
_TEST_AGENT_ENGINE_ENV_VALUE = "test_env_value"
_TEST_AGENT_ENGINE_GCS_URI = "{}/{}/{}".format(
    _TEST_STAGING_BUCKET,
    _TEST_GCS_DIR_NAME,
    _TEST_BLOB_FILENAME,
)
_TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI = "{}/{}/{}".format(
    _TEST_STAGING_BUCKET,
    _TEST_GCS_DIR_NAME,
    _TEST_EXTRA_PACKAGES_FILE,
)
_TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI = "{}/{}/{}".format(
    _TEST_STAGING_BUCKET,
    _TEST_GCS_DIR_NAME,
    _TEST_REQUIREMENTS_FILE,
)
_TEST_AGENT_ENGINE_REQUIREMENTS = [
    "google-cloud-aiplatform==1.29.0",
    "langchain",
]
_TEST_AGENT_ENGINE_INVALID_EXTRA_PACKAGES = [
    "lib",
    "main.py",
]
_TEST_AGENT_ENGINE_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    CapitalizeEngine().query,
    schema_name=_TEST_DEFAULT_METHOD_NAME,
)
_TEST_AGENT_ENGINE_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = _TEST_STANDARD_API_MODE
_TEST_PYTHON_VERSION = f"{sys.version_info.major}.{sys.version_info.minor}"
_TEST_PYTHON_VERSION_OVERRIDE = "3.11"
_TEST_GIT_SOURCE = {
    "url": "https://github.com/test-owner/test-repo.git",
    "dir": "agent",
    "revision": "main",
}
_TEST_AGENT_ENGINE_FRAMEWORK = _runtimes_utils._DEFAULT_AGENT_FRAMEWORK
_TEST_AGENT_ENGINE_CLASS_METHOD_1 = {
    "description": "Runs the engine.",
    "name": "query",
    "parameters": {
        "type": "object",
        "properties": {
            "unused_arbitrary_string_name": {"type": "string"},
        },
        "required": ["unused_arbitrary_string_name"],
    },
    "api_mode": "",
}
_TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_QUERY = {
    "description": "Runs the engine.",
    "name": "async_query",
    "parameters": {
        "type": "object",
        "properties": {
            "unused_arbitrary_string_name": {"type": "string"},
        },
        "required": ["unused_arbitrary_string_name"],
    },
    "api_mode": "async",
}
_TEST_AGENT_ENGINE_CLASS_METHOD_STREAM_QUERY = {
    "description": "Runs the engine.",
    "name": "stream_query",
    "parameters": {
        "type": "object",
        "properties": {
            "unused_arbitrary_string_name": {"type": "string"},
        },
        "required": ["unused_arbitrary_string_name"],
    },
    "api_mode": "stream",
}
_TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_STREAM_QUERY = {
    "description": "Runs the engine.",
    "name": "async_stream_query",
    "parameters": {
        "type": "object",
        "properties": {
            "unused_arbitrary_string_name": {"type": "string"},
        },
        "required": ["unused_arbitrary_string_name"],
    },
    "api_mode": "async_stream",
}
_TEST_AGENT_ENGINE_ENV_VARS_INPUT = {
    "TEST_ENV_VAR": "TEST_ENV_VAR_VALUE",
    "TEST_ENV_VAR_2": "TEST_ENV_VAR_VALUE_2",
    "TEST_SECRET_ENV_VAR": {
        "secret": "TEST_SECRET_NAME_1",
        "version": "TEST_SECRET_VERSION_1",
    },
}
_TEST_AGENT_ENGINE_PSC_INTERFACE_CONFIG = {
    "network_attachment": "test-network-attachment",
    "dns_peering_configs": [
        {
            "domain": "test-domain",
            "target_project": "test-target-project",
            "target_network": "test-target-network",
        }
    ],
}
_TEST_AGENT_ENGINE_AGENT_GATEWAY_CONFIG = {
    "client_to_agent_config": {
        "agent_gateway": (
            "projects/test-project/locations/us-central1/agentGateways/"
            "test-client-to-agent-gateway"
        ),
    },
    "agent_to_anywhere_config": {
        "agent_gateway": (
            "projects/test-project/locations/us-central1/agentGateways/"
            "test-agent-to-anywhere-gateway"
        ),
    },
}
_TEST_AGENT_ENGINE_MIN_INSTANCES = 2
_TEST_AGENT_ENGINE_MAX_INSTANCES = 4
_TEST_AGENT_ENGINE_RESOURCE_LIMITS = {
    "cpu": "2",
    "memory": "4Gi",
}
_TEST_AGENT_ENGINE_CONTAINER_CONCURRENCY = 4
_TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT = "test-custom-service-account"
_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT = (
    _genai_types.IdentityType.SERVICE_ACCOUNT
)
_TEST_AGENT_ENGINE_ENCRYPTION_SPEC = {"kms_key_name": "test-kms-key"}
_TEST_AGENT_ENGINE_BUILD_WORKER_POOL = (
    "projects/test-project/locations/us-central1/workerPools/test-pool"
)
_TEST_AGENT_ENGINE_BUILD_SERVICE_ACCOUNT = (
    "test-build-sa@test-project.iam.gserviceaccount.com"
)
_TEST_AGENT_ENGINE_BUILD_CONFIG = _genai_types.ReasoningEngineSpecBuildSpecDict(
    worker_pool=_TEST_AGENT_ENGINE_BUILD_WORKER_POOL,
    service_account=_TEST_AGENT_ENGINE_BUILD_SERVICE_ACCOUNT,
)
_TEST_AGENT_ENGINE_KEEP_ALIVE_PROBE = {
    "http_get": {
        "path": "/health",
    },
    "max_seconds": 60,
}
_TEST_AGENT_CARD = {"name": "test-agent", "defaultInputModes": ["text"]}
_TEST_AGENT_ENGINE_SPEC = _genai_types.ReasoningEngineSpecDict(
    agent_framework=_TEST_AGENT_ENGINE_FRAMEWORK,
    class_methods=[_TEST_AGENT_ENGINE_CLASS_METHOD_1],
    deployment_spec={
        "env": [
            {"name": "TEST_ENV_VAR", "value": "TEST_ENV_VAR_VALUE"},
            {"name": "TEST_ENV_VAR_2", "value": "TEST_ENV_VAR_VALUE_2"},
        ],
        "secret_env": [
            {
                "name": "TEST_SECRET_ENV_VAR",
                "secret_ref": {
                    "secret": "TEST_SECRET_NAME_1",
                    "version": "TEST_SECRET_VERSION_1",
                },
            },
        ],
    },
    package_spec=_genai_types.ReasoningEngineSpecPackageSpecDict(
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}",
        pickle_object_gcs_uri=_TEST_AGENT_ENGINE_GCS_URI,
        dependency_files_gcs_uri=_TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI,
        requirements_gcs_uri=_TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
    ),
    service_account=_TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
    identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
)
_TEST_AGENT_ENGINE_STREAM_QUERY_RESPONSE = [{"output": "hello"}, {"output": "world"}]
_TEST_AGENT_ENGINE_OPERATION_SCHEMAS = []
_TEST_AGENT_ENGINE_EXTRA_PACKAGE = "fake.py"
_TEST_AGENT_ENGINE_ASYNC_METHOD_SCHEMA = _runtimes_utils._generate_schema(
    AsyncQueryEngine().async_query,
    schema_name=_TEST_DEFAULT_ASYNC_METHOD_NAME,
)
_TEST_AGENT_ENGINE_ASYNC_METHOD_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = _TEST_ASYNC_API_MODE
_TEST_AGENT_ENGINE_CUSTOM_METHOD_SCHEMA = _runtimes_utils._generate_schema(
    OperationRegistrableEngine().custom_method,
    schema_name=_TEST_CUSTOM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_CUSTOM_METHOD_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_STANDARD_API_MODE
)
_TEST_AGENT_ENGINE_ASYNC_CUSTOM_METHOD_SCHEMA = _runtimes_utils._generate_schema(
    OperationRegistrableEngine().custom_async_method,
    schema_name=_TEST_CUSTOM_ASYNC_METHOD_NAME,
)
_TEST_AGENT_ENGINE_ASYNC_CUSTOM_METHOD_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_ASYNC_API_MODE
)
_TEST_AGENT_ENGINE_STREAM_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    StreamQueryEngine().stream_query,
    schema_name=_TEST_DEFAULT_STREAM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_STREAM_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = _TEST_STREAM_API_MODE
_TEST_AGENT_ENGINE_CUSTOM_STREAM_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    OperationRegistrableEngine().custom_stream_method,
    schema_name=_TEST_CUSTOM_STREAM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_CUSTOM_STREAM_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_STREAM_API_MODE
)
_TEST_AGENT_ENGINE_ASYNC_STREAM_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    AsyncStreamQueryEngine().async_stream_query,
    schema_name=_TEST_DEFAULT_ASYNC_STREAM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_ASYNC_STREAM_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_ASYNC_STREAM_API_MODE
)
_TEST_AGENT_ENGINE_CUSTOM_ASYNC_STREAM_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    OperationRegistrableEngine().custom_async_stream_method,
    schema_name=_TEST_CUSTOM_ASYNC_STREAM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_CUSTOM_ASYNC_STREAM_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_ASYNC_STREAM_API_MODE
)
_TEST_AGENT_ENGINE_BIDI_STREAM_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    OperationRegistrableEngine().bidi_stream_query,
    schema_name=_TEST_DEFAULT_BIDI_STREAM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_BIDI_STREAM_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_BIDI_STREAM_API_MODE
)
_TEST_AGENT_ENGINE_CUSTOM_BIDI_STREAM_QUERY_SCHEMA = _runtimes_utils._generate_schema(
    OperationRegistrableEngine().custom_bidi_stream_method,
    schema_name=_TEST_CUSTOM_BIDI_STREAM_METHOD_NAME,
)
_TEST_AGENT_ENGINE_CUSTOM_BIDI_STREAM_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_BIDI_STREAM_API_MODE
)
_TEST_OPERATION_REGISTRABLE_SCHEMAS = [
    _TEST_AGENT_ENGINE_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_CUSTOM_METHOD_SCHEMA,
    _TEST_AGENT_ENGINE_ASYNC_METHOD_SCHEMA,
    _TEST_AGENT_ENGINE_ASYNC_CUSTOM_METHOD_SCHEMA,
    _TEST_AGENT_ENGINE_STREAM_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_CUSTOM_STREAM_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_ASYNC_STREAM_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_CUSTOM_ASYNC_STREAM_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_BIDI_STREAM_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_CUSTOM_BIDI_STREAM_QUERY_SCHEMA,
]
_TEST_OPERATION_NOT_REGISTERED_SCHEMAS = [
    _TEST_AGENT_ENGINE_CUSTOM_METHOD_SCHEMA,
]
_TEST_REGISTERED_OPERATION_NOT_EXIST_SCHEMAS = [
    _TEST_AGENT_ENGINE_QUERY_SCHEMA,
    _TEST_AGENT_ENGINE_CUSTOM_METHOD_SCHEMA,
]
_TEST_NO_OPERATION_REGISTRABLE_SCHEMAS = [
    _TEST_AGENT_ENGINE_QUERY_SCHEMA,
]
_TEST_METHOD_TO_BE_UNREGISTERED_SCHEMA = _runtimes_utils._generate_schema(
    MethodToBeUnregisteredEngine().method_to_be_unregistered,
    schema_name=_TEST_METHOD_TO_BE_UNREGISTERED_NAME,
)
_TEST_METHOD_TO_BE_UNREGISTERED_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = (
    _TEST_STANDARD_API_MODE
)
_TEST_ASYNC_QUERY_SCHEMAS = [_TEST_AGENT_ENGINE_ASYNC_METHOD_SCHEMA]
_TEST_STREAM_QUERY_SCHEMAS = [
    _TEST_AGENT_ENGINE_STREAM_QUERY_SCHEMA,
]
_TEST_ASYNC_STREAM_QUERY_SCHEMAS = [
    _TEST_AGENT_ENGINE_ASYNC_STREAM_QUERY_SCHEMA,
]
_TEST_PACKAGE_DISTRIBUTIONS = {
    "requests": ["requests"],
    "cloudpickle": ["cloudpickle"],
    "pydantic": ["pydantic"],
}
_TEST_OPERATION_NAME = "test_operation_name"
_TEST_AGENT_ENGINE_ERROR = {
    "message": "The following quotas are exceeded",
    "code": 8,
}


_TEST_AGENT_ENGINE_CLASS_METHODS = [
    {
        "name": "query",
        "description": "Simple query method",
        "parameters": {"type": "object", "properties": {"input": {"type": "string"}}},
        "api_mode": "",
    }
]


def _create_empty_fake_package(package_name: str) -> str:
    """Creates a temporary directory structure representing an empty fake Python package.

    Args:
        package_name (str): The name of the fake package.

    Returns:
        str: The path to the top-level directory of the fake package.
    """
    temp_dir = tempfile.mkdtemp()
    package_dir = os.path.join(temp_dir, package_name)
    os.makedirs(package_dir)

    # Create an empty __init__.py file to mark it as a package
    init_path = os.path.join(package_dir, "__init__.py")
    open(init_path, "w").close()

    return temp_dir


_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH = _create_empty_fake_package(
    _TEST_AGENT_ENGINE_EXTRA_PACKAGE
)


@pytest.fixture(scope="module")
def google_auth_mock():
    with mock.patch.object(auth, "default") as google_auth_mock:
        google_auth_mock.return_value = (
            auth_credentials.AnonymousCredentials(),
            _TEST_PROJECT,
        )
        yield google_auth_mock


@pytest.fixture(scope="module")
def importlib_metadata_version_mock():
    with mock.patch.object(
        importlib.metadata, "version"
    ) as importlib_metadata_version_mock:

        def get_version(pkg):
            versions = {
                "requests": "2.0.0",
                "cloudpickle": "3.0.0",
                "pydantic": "1.11.1",
            }
            return versions.get(pkg, "unknown")

        importlib_metadata_version_mock.side_effect = get_version
        yield importlib_metadata_version_mock


class InvalidCapitalizeEngineWithoutQuerySelf:
    """A sample Agent Engine with an invalid query method."""

    def set_up(self):
        pass

    def query() -> str:
        """Runs the engine."""
        return "RESPONSE"


class InvalidCapitalizeEngineWithoutAsyncQuerySelf:
    """A sample Agent Engine with an invalid async_query method."""

    def set_up(self):
        pass

    async def async_query() -> str:
        """Runs the engine."""
        return "RESPONSE"


class InvalidCapitalizeEngineWithoutStreamQuerySelf:
    """A sample Agent Engine with an invalid query_stream_query method."""

    def set_up(self):
        pass

    def stream_query() -> str:
        """Runs the engine."""
        return "RESPONSE"


class InvalidCapitalizeEngineWithoutAsyncStreamQuerySelf:
    """A sample Agent Engine with an invalid async_stream_query method."""

    def set_up(self):
        pass

    async def async_stream_query() -> str:
        """Runs the engine."""
        return "RESPONSE"


class InvalidCapitalizeEngineWithoutRegisterOperationsSelf:
    """A sample Agent Engine with an invalid register_operations method."""

    def set_up(self):
        pass

    def register_operations() -> str:
        """Runs the engine."""
        return "RESPONSE"


class InvalidCapitalizeEngineWithoutQueryMethod:
    """A sample Agent Engine without a query method."""

    def set_up(self):
        pass

    def invoke(self) -> str:
        """Runs the engine."""
        return "RESPONSE"


class InvalidCapitalizeEngineWithNoncallableQueryStreamQuery:
    """A sample Agent Engine with a noncallable query attribute."""

    def __init__(self):
        self.query = "RESPONSE"

    def set_up(self):
        pass


def _create_fake_object_with_module(module_name):
    class FakeObject:
        pass

    FakeObject.__module__ = module_name
    return FakeObject()


@pytest.mark.usefixtures("google_auth_mock")
class TestRuntimeHelpers:
    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        importlib.reload(os)
        os.environ[_TEST_AGENT_ENGINE_ENV_KEY] = _TEST_AGENT_ENGINE_ENV_VALUE
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        self.test_agent = CapitalizeEngine()

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_create_runtime_config_lightweight(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="create",
            staging_bucket=_TEST_STAGING_BUCKET,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
        )
        assert config == {
            "display_name": _TEST_AGENT_ENGINE_DISPLAY_NAME,
            "description": _TEST_AGENT_ENGINE_DESCRIPTION,
        }

    @mock.patch.object(_runtimes_utils, "_prepare")
    @pytest.mark.parametrize(
        "env_vars,expected_env_vars",
        [
            ({}, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (None, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (
                {"some_env": "some_val"},
                {
                    "some_env": "some_val",
                    GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified",
                },
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
            ),
        ],
    )
    def test_runtime_adk_telemetry_enablement(
        self,
        mock_prepare: mock.Mock,
        env_vars: dict[str, str],
        expected_env_vars: dict[str, str],
    ):
        agent = mock.Mock(spec=adk.AdkApp)
        agent.clone = lambda: agent
        agent.register_operations = lambda: {}

        config = self.client.runtimes._create_config(
            mode="create",
            agent=agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            env_vars=env_vars,
        )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["deployment_spec"]["env"] == [
            {"name": key, "value": value} for key, value in expected_env_vars.items()
        ]

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    @mock.patch.object(_runtimes_utils, "_prepare")
    @pytest.mark.parametrize(
        "env_vars,expected_env_vars",
        [
            ({}, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (None, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (
                {"some_env": "some_val"},
                {
                    "some_env": "some_val",
                    GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified",
                },
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
            ),
        ],
    )
    def test_runtime_adk_telemetry_enablement_through_source_packages(
        self,
        mock_prepare: mock.Mock,
        mock_create_base64_encoded_tarball: mock.Mock,
        env_vars: dict[str, str],
        expected_env_vars: dict[str, str],
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            config = self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                source_packages=[test_file_path],
                class_methods=[],
                entrypoint_module=".",
                entrypoint_object=".",
                env_vars=env_vars,
                agent_framework="google-adk",
            )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["deployment_spec"]["env"] == [
            {"name": key, "value": value} for key, value in expected_env_vars.items()
        ]

    @pytest.mark.parametrize("agent_framework", ["claude-sdk", "openai-sdk"])
    def test_supported_third_party_sdk_agent_frameworks(
        self, agent_framework: str
    ):
        assert (
            _runtimes_utils._get_agent_framework(
                agent_framework=agent_framework, agent=self.test_agent
            )
            == agent_framework
        )
        assert (
            _genai_types.AgentRuntimeConfig(
                agent_framework=agent_framework
            ).agent_framework
            == agent_framework
        )
        assert (
            _genai_types.CreateRuntimeConfig(
                agent_framework=agent_framework
            ).agent_framework
            == agent_framework
        )
        assert (
            _genai_types.UpdateRuntimeConfig(
                agent_framework=agent_framework
            ).agent_framework
            == agent_framework
        )

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_create_runtime_config_full(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="create",
            agent=self.test_agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            gcs_dir_name=_TEST_GCS_DIR_NAME,
            extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
            env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
            service_account=_TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
            psc_interface_config=_TEST_AGENT_ENGINE_PSC_INTERFACE_CONFIG,
            agent_gateway_config=_TEST_AGENT_ENGINE_AGENT_GATEWAY_CONFIG,
            min_instances=_TEST_AGENT_ENGINE_MIN_INSTANCES,
            max_instances=_TEST_AGENT_ENGINE_MAX_INSTANCES,
            resource_limits=_TEST_AGENT_ENGINE_RESOURCE_LIMITS,
            container_concurrency=_TEST_AGENT_ENGINE_CONTAINER_CONCURRENCY,
            encryption_spec=_TEST_AGENT_ENGINE_ENCRYPTION_SPEC,
            python_version=_TEST_PYTHON_VERSION_OVERRIDE,
        )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["agent_framework"] == "custom"
        assert config["spec"]["package_spec"] == {
            "python_version": _TEST_PYTHON_VERSION_OVERRIDE,
            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
            "dependency_files_gcs_uri": _TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI,
            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
        }
        assert config["spec"]["deployment_spec"] == {
            "env": [
                {"name": "TEST_ENV_VAR", "value": "TEST_ENV_VAR_VALUE"},
                {"name": "TEST_ENV_VAR_2", "value": "TEST_ENV_VAR_VALUE_2"},
            ],
            "secret_env": [
                {
                    "name": "TEST_SECRET_ENV_VAR",
                    "secret_ref": {
                        "secret": "TEST_SECRET_NAME_1",
                        "version": "TEST_SECRET_VERSION_1",
                    },
                },
            ],
            "psc_interface_config": _TEST_AGENT_ENGINE_PSC_INTERFACE_CONFIG,
            "agent_gateway_config": _TEST_AGENT_ENGINE_AGENT_GATEWAY_CONFIG,
            "min_instances": _TEST_AGENT_ENGINE_MIN_INSTANCES,
            "max_instances": _TEST_AGENT_ENGINE_MAX_INSTANCES,
            "resource_limits": _TEST_AGENT_ENGINE_RESOURCE_LIMITS,
            "container_concurrency": _TEST_AGENT_ENGINE_CONTAINER_CONCURRENCY,
        }
        assert config["encryption_spec"] == _TEST_AGENT_ENGINE_ENCRYPTION_SPEC
        assert config["spec"]["class_methods"] == [_TEST_AGENT_ENGINE_CLASS_METHOD_1]
        assert (
            config["spec"]["service_account"]
            == _TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT
        )
        assert (
            config["spec"]["identity_type"]
            == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
        )

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_create_runtime_config_with_build_config(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="create",
            agent=self.test_agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            build_config=_TEST_AGENT_ENGINE_BUILD_CONFIG,
        )
        assert config["spec"]["build_spec"] == {
            "worker_pool": _TEST_AGENT_ENGINE_BUILD_WORKER_POOL,
            "service_account": _TEST_AGENT_ENGINE_BUILD_SERVICE_ACCOUNT,
        }

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_create_runtime_config_with_build_config_worker_pool_only(
        self, mock_prepare
    ):
        config = self.client.runtimes._create_config(
            mode="create",
            agent=self.test_agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            build_config={"worker_pool": _TEST_AGENT_ENGINE_BUILD_WORKER_POOL},
        )
        assert config["spec"]["build_spec"] == {
            "worker_pool": _TEST_AGENT_ENGINE_BUILD_WORKER_POOL,
        }

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_agent_engine_config_with_build_config(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="update",
            build_config=_TEST_AGENT_ENGINE_BUILD_CONFIG,
        )
        assert config["spec"]["build_spec"] == {
            "worker_pool": _TEST_AGENT_ENGINE_BUILD_WORKER_POOL,
            "service_account": _TEST_AGENT_ENGINE_BUILD_SERVICE_ACCOUNT,
        }
        update_mask = config["update_mask"].split(",")
        assert "spec.build_spec.worker_pool" in update_mask
        assert "spec.build_spec.service_account" in update_mask

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    def test_create_runtime_config_with_source_packages(
        self, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")

            config = self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                source_packages=[test_file_path],
                entrypoint_module="main",
                entrypoint_object="app",
                requirements_file=requirements_file_path,
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                agent_framework=_TEST_AGENT_FRAMEWORK,
                identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                python_version=_TEST_PYTHON_VERSION_OVERRIDE,
            )
            assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
            assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
            assert config["spec"]["agent_framework"] == _TEST_AGENT_FRAMEWORK
            assert config["spec"]["source_code_spec"] == {
                "inline_source": {"source_archive": "test_tarball"},
                "python_spec": {
                    "version": _TEST_PYTHON_VERSION_OVERRIDE,
                    "entrypoint_module": "main",
                    "entrypoint_object": "app",
                    "requirements_file": requirements_file_path,
                },
            }
            assert config["spec"]["class_methods"] == _TEST_AGENT_ENGINE_CLASS_METHODS
            mock_create_base64_encoded_tarball.assert_called_once_with(
                source_packages=[test_file_path]
            )
            assert (
                config["spec"]["identity_type"]
                == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
            )
            assert "keep_alive_probe" not in config["spec"].get("deployment_spec", {})

    def test_create_runtime_config_with_developer_connect_source(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")
            developer_connect_source = {
                "git_repository_link": "projects/test-project/locations/us-central1/connections/test-connection/gitRepositoryLinks/test-repo",
                "revision": "main",
                "dir": "agent",
            }
            config = self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                developer_connect_source=developer_connect_source,
                entrypoint_module="main",
                entrypoint_object="app",
                requirements_file=requirements_file_path,
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                agent_framework=_TEST_AGENT_FRAMEWORK,
                identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                python_version=_TEST_PYTHON_VERSION_OVERRIDE,
            )
            assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
            assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
            assert config["spec"]["agent_framework"] == _TEST_AGENT_FRAMEWORK
            assert config["spec"]["source_code_spec"] == {
                "developer_connect_source": {"config": developer_connect_source},
                "python_spec": {
                    "version": _TEST_PYTHON_VERSION_OVERRIDE,
                    "entrypoint_module": "main",
                    "entrypoint_object": "app",
                    "requirements_file": requirements_file_path,
                },
            }
            assert config["spec"]["class_methods"] == _TEST_AGENT_ENGINE_CLASS_METHODS
            assert (
                config["spec"]["identity_type"]
                == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
            )
            assert "keep_alive_probe" not in config["spec"].get("deployment_spec", {})

    def test_create_runtime_config_with_git_source(self):
        config = self.client.runtimes._create_config(
            mode="create",
            git_source=_TEST_GIT_SOURCE,
            entrypoint_module="main",
            entrypoint_object="app",
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            python_version=_TEST_PYTHON_VERSION_OVERRIDE,
        )
        # Unlike `developer_connect_source`, `git_source` is serialized flat:
        # the proto has no wrapper message around it.
        assert config["spec"]["source_code_spec"] == {
            "git_source": _TEST_GIT_SOURCE,
            "python_spec": {
                "version": _TEST_PYTHON_VERSION_OVERRIDE,
                "entrypoint_module": "main",
                "entrypoint_object": "app",
            },
        }

    def test_update_runtime_config_with_git_source(self):
        config = self.client.runtimes._create_config(
            mode="update",
            git_source=_TEST_GIT_SOURCE,
            entrypoint_module="main",
            entrypoint_object="app",
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            python_version=_TEST_PYTHON_VERSION_OVERRIDE,
        )
        assert config["spec"]["source_code_spec"] == {
            "git_source": _TEST_GIT_SOURCE,
            "python_spec": {
                "version": _TEST_PYTHON_VERSION_OVERRIDE,
                "entrypoint_module": "main",
                "entrypoint_object": "app",
            },
        }
        assert config["update_mask"] == ",".join(
            [
                "spec.source_code_spec.git_source",
                "spec.class_methods",
                "spec.source_code_spec.python_spec.version",
                "spec.source_code_spec.python_spec.entrypoint_module",
                "spec.source_code_spec.python_spec.entrypoint_object",
                "spec.agent_framework",
            ]
        )

    def test_create_runtime_config_with_git_source_requires_entrypoint(self):
        with pytest.raises(ValueError, match="`entrypoint_module` must be specified"):
            self.client.runtimes._create_config(
                mode="create",
                git_source=_TEST_GIT_SOURCE,
                entrypoint_object="app",
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            )

    def test_create_runtime_config_with_git_source_and_others_raises(self):
        def create_config_with_git_source(**other_source_kwargs):
            return self.client.runtimes._create_config(
                mode="create",
                git_source=_TEST_GIT_SOURCE,
                entrypoint_module="main",
                entrypoint_object="app",
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                **other_source_kwargs,
            )

        with pytest.raises(ValueError) as excinfo:
            create_config_with_git_source(agent=self.test_agent)
        assert "`git_source`" in str(excinfo.value)

        with pytest.raises(ValueError) as excinfo:
            create_config_with_git_source(source_packages=["."])
        assert "`git_source`" in str(excinfo.value)

        with pytest.raises(ValueError) as excinfo:
            create_config_with_git_source(
                developer_connect_source={
                    "git_repository_link": "projects/p/locations/l/connections/c/gitRepositoryLinks/r",
                    "revision": "main",
                },
            )
        assert "`git_source`" in str(excinfo.value)

        with pytest.raises(ValueError) as excinfo:
            create_config_with_git_source(
                container_spec={"image_uri": "gcr.io/test-project/test-image"},
            )
        assert "`git_source`" in str(excinfo.value)

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    def test_create_runtime_config_with_empty_keep_alive_probe(
        self, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            config = self.client.runtimes._create_config(
                mode="create",
                source_packages=[test_file_path],
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                entrypoint_module="main",
                entrypoint_object="app",
                keep_alive_probe={},
            )
            assert "keep_alive_probe" in config["spec"].get("deployment_spec", {})

    def test_create_runtime_config_with_agent_config_source_and_requirements_file(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")

            config = self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                agent_framework=_TEST_AGENT_FRAMEWORK,
                identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                python_version=_TEST_PYTHON_VERSION_OVERRIDE,
                agent_config_source={"adk_config": {"json_config": {}}},
                requirements_file=requirements_file_path,
            )

            assert config["spec"]["source_code_spec"] == {
                "agent_config_source": {"adk_config": {"json_config": {}}},
                "python_spec": {
                    "version": _TEST_PYTHON_VERSION_OVERRIDE,
                    "requirements_file": requirements_file_path,
                },
            }

    def test_create_runtime_config_with_agent_config_source_and_entrypoint_module_warns(
        self, caplog
    ):
        caplog.set_level(logging.WARNING, logger="vertexai_genai.agentengines")

        config = self.client.runtimes._create_config(
            mode="create",
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            agent_framework=_TEST_AGENT_FRAMEWORK,
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
            python_version=_TEST_PYTHON_VERSION_OVERRIDE,
            agent_config_source={"adk_config": {"json_config": {}}},
            entrypoint_module="some_module",
        )

        assert (
            "`entrypoint_module` and `entrypoint_object` are ignored when"
            in caplog.text
        )
        assert config["spec"]["source_code_spec"] == {
            "agent_config_source": {"adk_config": {"json_config": {}}},
            "python_spec": {
                "version": _TEST_PYTHON_VERSION_OVERRIDE,
            },
        }
        # entrypoint_module is NOT in python_spec

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    def test_create_runtime_config_with_source_packages_and_image_spec_raises(
        self, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")

            with pytest.raises(ValueError) as excinfo:
                self.client.runtimes._create_config(
                    mode="create",
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    description=_TEST_AGENT_ENGINE_DESCRIPTION,
                    source_packages=[test_file_path],
                    entrypoint_module="main",
                    entrypoint_object="app",
                    requirements_file=requirements_file_path,
                    class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                    agent_framework=_TEST_AGENT_FRAMEWORK,
                    identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                    python_version=_TEST_PYTHON_VERSION_OVERRIDE,
                    image_spec={},
                )
            assert "`image_spec` cannot be specified alongside" in str(excinfo.value)

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    def test_create_runtime_config_with_agent_config_source_and_image_spec_raises(
        self, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")

            with pytest.raises(ValueError) as excinfo:
                self.client.runtimes._create_config(
                    mode="create",
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    description=_TEST_AGENT_ENGINE_DESCRIPTION,
                    class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                    agent_framework=_TEST_AGENT_FRAMEWORK,
                    identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                    python_version=_TEST_PYTHON_VERSION_OVERRIDE,
                    image_spec={},
                    agent_config_source={"adk_config": {"json_config": {}}},
                )
            assert "`image_spec` cannot be specified alongside" in str(excinfo.value)

    def test_create_runtime_config_with_agent_config_source(self):
        config = self.client.runtimes._create_config(
            mode="create",
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            agent_framework=_TEST_AGENT_FRAMEWORK,
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
            python_version=_TEST_PYTHON_VERSION_OVERRIDE,
            agent_config_source={"adk_config": {"json_config": {}}},
        )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["agent_framework"] == _TEST_AGENT_FRAMEWORK
        assert config["spec"]["source_code_spec"] == {
            "agent_config_source": {"adk_config": {"json_config": {}}},
            "python_spec": {"version": _TEST_PYTHON_VERSION_OVERRIDE},
        }
        assert config["spec"]["class_methods"] == _TEST_AGENT_ENGINE_CLASS_METHODS
        assert (
            config["spec"]["identity_type"]
            == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
        )

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    def test_create_runtime_config_with_source_packages_and_agent_config_source(
        self, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")

            config = self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                source_packages=[test_file_path],
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                agent_framework=_TEST_AGENT_FRAMEWORK,
                identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                python_version=_TEST_PYTHON_VERSION_OVERRIDE,
                agent_config_source={"adk_config": {"json_config": {}}},
            )
            assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
            assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
            assert config["spec"]["agent_framework"] == _TEST_AGENT_FRAMEWORK
            assert config["spec"]["source_code_spec"] == {
                "agent_config_source": {
                    "adk_config": {"json_config": {}},
                    "inline_source": {"source_archive": "test_tarball"},
                },
                "python_spec": {"version": _TEST_PYTHON_VERSION_OVERRIDE},
            }
            assert config["spec"]["class_methods"] == _TEST_AGENT_ENGINE_CLASS_METHODS
            mock_create_base64_encoded_tarball.assert_called_once_with(
                source_packages=[test_file_path]
            )
            assert (
                config["spec"]["identity_type"]
                == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
            )

    def test_create_runtime_config_with_container_spec(self):
        container_spec = {"image_uri": "gcr.io/test-project/test-image"}
        config = self.client.runtimes._create_config(
            mode="create",
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            container_spec=container_spec,
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
        )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["container_spec"] == container_spec
        assert config["spec"]["class_methods"] == _TEST_AGENT_ENGINE_CLASS_METHODS
        assert (
            config["spec"]["identity_type"]
            == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
        )
        assert "keep_alive_probe" not in config["spec"].get("deployment_spec", {})

    def test_create_runtime_config_with_container_spec_and_agent_card(self):
        container_spec = {"image_uri": "gcr.io/test-project/test-image"}
        config = self.client.runtimes._create_config(
            mode="create",
            container_spec=container_spec,
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            agent_card=_TEST_AGENT_CARD,
        )
        assert config["spec"]["container_spec"] == container_spec
        assert config["spec"]["agent_card"] == _TEST_AGENT_CARD
        assert "update_mask" not in config

    def test_create_runtime_config_with_container_spec_and_keep_alive_probe(
        self,
    ):
        container_spec = {"image_uri": "gcr.io/test-project/test-image"}
        config = self.client.runtimes._create_config(
            mode="create",
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            container_spec=container_spec,
            class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
            keep_alive_probe=_TEST_AGENT_ENGINE_KEEP_ALIVE_PROBE,
        )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["container_spec"] == container_spec
        assert config["spec"]["class_methods"] == _TEST_AGENT_ENGINE_CLASS_METHODS
        assert (
            config["spec"]["identity_type"]
            == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
        )
        assert (
            config["spec"]["deployment_spec"]["keep_alive_probe"]
            == _TEST_AGENT_ENGINE_KEEP_ALIVE_PROBE
        )

    def test_create_runtime_config_with_container_spec_and_others_raises(self):
        container_spec = {"image_uri": "gcr.io/test-project/test-image"}
        with pytest.raises(ValueError) as excinfo:
            self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                container_spec=container_spec,
                agent=self.test_agent,
            )
        assert "please do not specify `agent`" in str(excinfo.value)

        with pytest.raises(ValueError) as excinfo:
            self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=_TEST_AGENT_ENGINE_DESCRIPTION,
                container_spec=container_spec,
                source_packages=["."],
            )
        assert "please do not specify `source_packages`" in str(excinfo.value)

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    @mock.patch.object(_runtimes_utils, "_validate_packages_or_raise")
    def test_create_runtime_config_with_source_packages_and_build_options(
        self, mock_validate_packages, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "main.py")
            with open(test_file_path, "w") as f:
                f.write("app = None")
            build_options = {
                "installation_scripts": ["installation_scripts/install.sh"]
            }
            source_packages = [test_file_path, "installation_scripts/install.sh"]
            mock_validate_packages.return_value = source_packages

            self.client.runtimes._create_config(
                mode="create",
                source_packages=source_packages,
                entrypoint_module="main",
                entrypoint_object="app",
                build_options=build_options,
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
            )
            mock_validate_packages.assert_called_once_with(
                packages=source_packages,
                build_options=build_options,
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_validate_packages_or_raise")
    def test_create_runtime_config_with_build_options(
        self, mock_validate_packages, mock_prepare
    ):
        build_options = {"installation_scripts": ["install.sh"]}
        extra_packages = ["install.sh"]

        self.client.runtimes._create_config(
            mode="create",
            agent=self.test_agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            extra_packages=extra_packages,
            build_options=build_options,
        )

        mock_validate_packages.assert_called_once_with(
            packages=extra_packages,
            build_options=build_options,
        )

    @pytest.mark.parametrize(
        "packages, script_paths",
        [
            (
                [
                    "installation_scripts/install.sh",
                    "installation_scripts/swp-CA.crt",
                ],
                ["installation_scripts/install.sh"],
            ),
            (
                ["installation_scripts"],
                ["installation_scripts/install.sh"],
            ),
            (
                ["./installation_scripts/install.sh"],
                ["./installation_scripts/install.sh"],
            ),
        ],
    )
    def test_validate_packages_or_raise_with_installation_scripts(
        self, packages, script_paths
    ):
        """Tests packages validation with installation_scripts."""
        with mock.patch("os.path.exists", return_value=True):
            got = _runtimes_utils._validate_packages_or_raise(  # pylint: disable=protected-access
                packages=packages,
                build_options={"installation_scripts": script_paths},
            )
        assert got == packages

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_runtime_config_full(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="update",
            agent=self.test_agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
            gcs_dir_name=_TEST_GCS_DIR_NAME,
            extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
            env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
            service_account=_TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
            python_version=_TEST_PYTHON_VERSION_OVERRIDE,
        )
        assert config["display_name"] == _TEST_AGENT_ENGINE_DISPLAY_NAME
        assert config["description"] == _TEST_AGENT_ENGINE_DESCRIPTION
        assert config["spec"]["agent_framework"] == "custom"
        assert config["spec"]["package_spec"] == {
            "python_version": _TEST_PYTHON_VERSION_OVERRIDE,
            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
            "dependency_files_gcs_uri": _TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI,
            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
        }
        assert config["spec"]["deployment_spec"] == {
            "env": [
                {"name": "TEST_ENV_VAR", "value": "TEST_ENV_VAR_VALUE"},
                {"name": "TEST_ENV_VAR_2", "value": "TEST_ENV_VAR_VALUE_2"},
            ],
            "secret_env": [
                {
                    "name": "TEST_SECRET_ENV_VAR",
                    "secret_ref": {
                        "secret": "TEST_SECRET_NAME_1",
                        "version": "TEST_SECRET_VERSION_1",
                    },
                },
            ],
        }
        assert config["spec"]["class_methods"] == [_TEST_AGENT_ENGINE_CLASS_METHOD_1]
        assert (
            config["spec"]["service_account"]
            == _TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT
        )
        assert (
            config["spec"]["identity_type"]
            == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
        )
        assert config["update_mask"] == ",".join(
            [
                "display_name",
                "description",
                "spec.package_spec.pickle_object_gcs_uri",
                "spec.package_spec.dependency_files_gcs_uri",
                "spec.package_spec.requirements_gcs_uri",
                "spec.class_methods",
                "spec.deployment_spec.env",
                "spec.deployment_spec.secret_env",
                "spec.agent_framework",
                "spec.identity_type",
                "spec.service_account",
            ]
        )

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_runtime_config_with_agent_card(self, mock_prepare):
        from google.protobuf import struct_pb2
        from google.protobuf import json_format

        card = struct_pb2.Struct()
        card["version"] = "1.3.0"
        agent = CapitalizeEngineWithAgentCard(agent_card=card)

        config = self.client.runtimes._create_config(
            mode="update",
            agent=agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
        )

        # The serialized card must be written into the request body ...
        assert config["spec"]["agent_card"] == json_format.MessageToDict(card)
        # ... and, crucially, registered in the update mask. Without the mask
        # entry the server silently drops `spec.agent_card` on a PATCH, so the
        # advertised card can never be changed after the first deployment
        # (GitHub #7064).
        update_masks = config["update_mask"].split(",")
        assert "spec.agent_card" in update_masks
        # The card mask is emitted immediately before the agent_framework mask.
        assert update_masks.index("spec.agent_card") + 1 == update_masks.index(
            "spec.agent_framework"
        )

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_runtime_config_without_agent_card_omits_mask(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="update",
            agent=self.test_agent,
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
        )

        assert "agent_card" not in config["spec"]
        assert "spec.agent_card" not in config["update_mask"].split(",")

    @pytest.mark.parametrize("agent_card", [_TEST_AGENT_CARD, {}])
    def test_update_runtime_config_with_only_agent_card(self, agent_card):
        config = self.client.runtimes._create_config(
            mode="update",
            agent_card=agent_card,
        )
        assert config["spec"] == {"agent_card": agent_card}
        assert config["update_mask"] == "spec.agent_card"

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_runtime_config_agent_card_overrides_agent(self, mock_prepare):
        from google.protobuf import struct_pb2

        agent_object_card = struct_pb2.Struct()
        agent_object_card["version"] = "1.0.0"
        config_card = {"name": "test-agent", "version": "2.0.0"}
        config = self.client.runtimes._create_config(
            mode="update",
            agent=CapitalizeEngineWithAgentCard(agent_card=agent_object_card),
            staging_bucket=_TEST_STAGING_BUCKET,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            agent_card=config_card,
        )
        assert config["spec"]["agent_card"] == config_card
        assert config["update_mask"].split(",").count("spec.agent_card") == 1

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_runtime_clear_service_account(self, mock_prepare):
        config = self.client.runtimes._create_config(
            mode="update",
            service_account="",
            identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
        )
        assert "service_account" not in config["spec"].keys()
        assert (
            config["spec"]["identity_type"]
            == _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT
        )
        assert config["update_mask"] == ",".join(
            [
                "spec.identity_type",
                "spec.service_account",
            ]
        )

    def test_get_agent_operation(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {
                        "name": _TEST_AGENT_ENGINE_OPERATION_NAME,
                        "done": True,
                        "response": _TEST_AGENT_ENGINE_SPEC,
                    }
                ),
            )
            operation = self.client.runtimes._get_agent_operation(
                operation_name=_TEST_AGENT_ENGINE_OPERATION_NAME,
            )
            request_mock.assert_called_with(
                "get",
                _TEST_AGENT_ENGINE_OPERATION_NAME,
                {"_url": {"operationName": _TEST_AGENT_ENGINE_OPERATION_NAME}},
                None,
            )
            assert isinstance(operation, _genai_types.RuntimeOperation)
            assert operation.done
            assert isinstance(operation.response, _genai_types.ReasoningEngine)

    def test_await_operation(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {
                        "name": _TEST_AGENT_ENGINE_OPERATION_NAME,
                        "done": True,
                        "response": _TEST_AGENT_ENGINE_SPEC,
                    }
                ),
            )
            operation = _runtimes_utils._await_operation(
                operation_name=_TEST_AGENT_ENGINE_OPERATION_NAME,
                get_operation_fn=self.client.runtimes._get_agent_operation,
            )
            request_mock.assert_called_with(
                "get",
                _TEST_AGENT_ENGINE_OPERATION_NAME,
                {"_url": {"operationName": _TEST_AGENT_ENGINE_OPERATION_NAME}},
                None,
            )
            assert isinstance(operation, _genai_types.RuntimeOperation)

    def test_register_api_methods(self):
        agent = self.client.runtimes._register_api_methods(
            runtime=_genai_types.Runtime(
                api_client=self.client.runtimes._api_client,
                api_resource=_genai_types.ReasoningEngine(
                    spec=_genai_types.ReasoningEngineSpec(
                        class_methods=[
                            _TEST_AGENT_ENGINE_CLASS_METHOD_1,
                        ]
                    ),
                ),
            )
        )
        assert agent.query.__doc__ == _TEST_AGENT_ENGINE_CLASS_METHOD_1.get(
            "description"
        )

    @pytest.mark.usefixtures("caplog")
    def test_invalid_requirement_warning(self, caplog):
        _runtimes_utils._parse_constraints(
            constraints=["invalid requirement line"],
        )
        assert "Failed to parse constraint" in caplog.text

    def test_requirements_with_whl_files(self):
        whl_files = [
            "wxPython-4.2.4-cp39-cp39-macosx_12_0_x86_64.whl",
            "/content/wxPython-4.2.3-cp39-cp39-macosx_12_0_x86_64.whl",
            "https://wxpython.org/Phoenix/snapshot-builds/wxPython-4.2.2-cp38-cp38-macosx_12_0_x86_64.whl",
        ]
        result = _runtimes_utils._parse_constraints(
            constraints=whl_files,
        )
        assert result == {
            "wxPython-4.2.2-cp38-cp38-macosx_12_0_x86_64.whl": None,
            "wxPython-4.2.3-cp39-cp39-macosx_12_0_x86_64.whl": None,
            "wxPython-4.2.4-cp39-cp39-macosx_12_0_x86_64.whl": None,
        }

    def test_compare_requirements_with_required_packages(self):
        requirements = {"requests": "2.0.0"}
        constraints = ["requests==1.0.0"]
        result = _runtimes_utils._compare_requirements(
            requirements=requirements,
            constraints=constraints,
        )
        assert result == {
            "actions": {"append": set()},
            "warnings": {
                "incompatible": {"requests==2.0.0 (required: ==1.0.0)"},
                "missing": set(),
            },
        }

    @pytest.mark.usefixtures("importlib_metadata_version_mock")
    def test_scan_simple_object(self):
        """Test scanning an object importing a known third-party package."""
        fake_obj = _create_fake_object_with_module("requests")
        requirements = _runtimes_utils._scan_requirements(
            obj=fake_obj,
            package_distributions=_TEST_PACKAGE_DISTRIBUTIONS,
        )
        assert requirements == {
            "cloudpickle": "3.0.0",
            "pydantic": "1.11.1",
            "requests": "2.0.0",
        }

    @pytest.mark.usefixtures("importlib_metadata_version_mock")
    def test_scan_object_with_stdlib_module(self):
        """Test that stdlib modules are ignored by default."""
        fake_obj_stdlib = _create_fake_object_with_module("json")
        requirements = _runtimes_utils._scan_requirements(
            obj=fake_obj_stdlib,
            package_distributions=_TEST_PACKAGE_DISTRIBUTIONS,
        )
        # Requirements should not contain 'json',
        # because 'json' is a stdlib module.
        assert requirements == {
            "cloudpickle": "3.0.0",
            "pydantic": "1.11.1",
        }

    @pytest.mark.usefixtures("importlib_metadata_version_mock")
    def test_scan_with_default_ignore_modules(self, monkeypatch):
        """Test implicitly ignoring a module."""
        fake_obj = _create_fake_object_with_module("requests")
        original_base = _runtimes_utils._BASE_MODULES
        monkeypatch.setattr(
            _runtimes_utils,
            "_BASE_MODULES",
            set(original_base) | {"requests"},
        )
        requirements = _runtimes_utils._scan_requirements(
            obj=fake_obj,
            package_distributions=_TEST_PACKAGE_DISTRIBUTIONS,
        )
        # Requirements should not contain 'requests',
        # because 'requests' is implicitly ignored in `_BASE_MODULES`.
        assert requirements == {
            "cloudpickle": "3.0.0",
            "pydantic": "1.11.1",
        }

    @pytest.mark.usefixtures("importlib_metadata_version_mock")
    def test_scan_with_explicit_ignore_modules(self):
        """Test explicitly ignoring a module."""
        fake_obj = _create_fake_object_with_module("requests")
        requirements = _runtimes_utils._scan_requirements(
            obj=fake_obj,
            ignore_modules=["requests"],
            package_distributions=_TEST_PACKAGE_DISTRIBUTIONS,
        )
        # Requirements should not contain 'requests',
        # because 'requests' is explicitly ignored in `ignore_modules`.
        assert requirements == {
            "cloudpickle": "3.0.0",
            "pydantic": "1.11.1",
        }

    # pytest does not allow absl.testing.parameterized.named_parameters.
    @pytest.mark.parametrize(
        "obj, expected",
        [
            (
                # "valid_json",
                genai_types.HttpResponse(body='{"a": 1, "b": "hello"}'),
                [{"a": 1, "b": "hello"}],
            ),
            (
                # "invalid_json",
                genai_types.HttpResponse(body='{"a": 1, "b": "hello"'),
                ['{"a": 1, "b": "hello"'],  # returns the unparsed string
            ),
            (
                # "nil_body",
                genai_types.HttpResponse(body=None),
                [None],
            ),
            (
                # "empty_data",
                genai_types.HttpResponse(body=""),
                [None],
            ),
            (
                # "nested_json",
                genai_types.HttpResponse(body='{"a": {"b": 1}}'),
                [{"a": {"b": 1}}],
            ),
            (
                # "multiline_json",
                genai_types.HttpResponse(body='{"a": {"b": 1}}\n{"a": {"b": 2}}'),
                [{"a": {"b": 1}}, {"a": {"b": 2}}],
            ),
        ],
    )
    def test_to_parsed_json(self, obj, expected):
        for got, want in zip(_runtimes_utils._yield_parsed_json(obj), expected):
            assert got == want

    # pytest does not allow absl.testing.parameterized.named_parameters.
    @pytest.mark.parametrize(
        "obj, expected",
        [
            (
                # "valid_json",
                httpbody_pb2.HttpBody(
                    content_type="application/json", data=b'{"a": 1, "b": "hello"}'
                ),
                [{"a": 1, "b": "hello"}],
            ),
            (
                # "invalid_json",
                httpbody_pb2.HttpBody(
                    content_type="application/json", data=b'{"a": 1, "b": "hello"'
                ),
                ['{"a": 1, "b": "hello"'],  # returns the unparsed string
            ),
            (
                # "empty_data",
                httpbody_pb2.HttpBody(content_type="application/json", data=b""),
                [None],
            ),
            (
                # "multiline_json",
                httpbody_pb2.HttpBody(
                    content_type="application/json",
                    data=b'{"a": {"b": 1}}\n{"a": {"b": 2}}',
                ),
                [{"a": {"b": 1}}, {"a": {"b": 2}}],
            ),
        ],
    )
    def test_yield_parsed_json_from_httpbody(self, obj, expected):
        got = list(_runtimes_utils._yield_parsed_json_from_httpbody(obj))
        assert got == expected

    # pytest does not allow absl.testing.parameterized.named_parameters.
    @pytest.mark.parametrize(
        "obj, expected",
        [
            (
                # "sse_single_event",
                genai_types.HttpResponse(body='data: {"a": 1}\n\n'),
                [{"a": 1}],
            ),
            (
                # "sse_multiple_events",
                genai_types.HttpResponse(body='data: {"a": 1}\n\ndata: {"a": 2}\n\n'),
                [{"a": 1}, {"a": 2}],
            ),
            (
                # "sse_no_space_after_colon",
                genai_types.HttpResponse(body='data:{"a": 1}\n\n'),
                [{"a": 1}],
            ),
            (
                # "sse_crlf_line_endings",
                genai_types.HttpResponse(body='data: {"a": 1}\r\n\r\n'),
                [{"a": 1}],
            ),
            (
                # "sse_empty_data_line_is_skipped",
                genai_types.HttpResponse(body='data:\n\ndata: {"a": 1}\n\n'),
                [{"a": 1}],
            ),
            (
                # "json_string_value_beginning_with_data_is_untouched",
                genai_types.HttpResponse(body='"data: hello"'),
                ["data: hello"],
            ),
        ],
    )
    def test_to_parsed_json_server_sent_events(self, obj, expected):
        """An SSE-framed response is parsed into the same objects as NDJSON."""
        assert list(_runtimes_utils._yield_parsed_json(obj)) == expected

    def test_yield_parsed_json_from_httpbody_event_stream(self):
        """The gRPC path parses SSE instead of yielding the raw proto."""
        body = httpbody_pb2.HttpBody(
            content_type="text/event-stream",
            data=b'data: {"a": 1}\n\ndata: {"a": 2}\n\n',
        )
        assert list(_runtimes_utils._yield_parsed_json_from_httpbody(body)) == [
            {"a": 1},
            {"a": 2},
        ]

    def test_yield_parsed_json_from_httpbody_non_json_content_type(self):
        body = httpbody_pb2.HttpBody(content_type="text/plain", data=b"hello")
        assert list(_runtimes_utils._yield_parsed_json_from_httpbody(body)) == [body]

    def test_create_origin_pinned_auth_enforces_origin_pinning(self):
        """Tests that _create_origin_pinned_auth pins tokens to origin and path."""
        target_url = (
            "https://us-central1-aiplatform.googleapis.com/v1beta1/"
            f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a"
        )
        # pylint: disable=protected-access
        auth_fn, event_hooks = _runtimes_utils._create_origin_pinned_auth(
            target_url, "pinned-token"
        )
        hook_fn = event_hooks["request"][0]

        class _FakeRequest:

            def __init__(self, url, headers=None):
                self.url = url
                self.headers = dict(headers or {})

        same_origin_req = _FakeRequest(f"{target_url}/extendedAgentCard")
        auth_fn(same_origin_req)
        assert same_origin_req.headers["Authorization"] == "Bearer pinned-token"

        same_origin_hook_req = _FakeRequest(
            "https://us-central1-aiplatform.googleapis.com:443/v1beta1/"
            f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a/message:send"
        )
        asyncio.run(hook_fn(same_origin_hook_req))
        assert same_origin_hook_req.headers["Authorization"] == "Bearer pinned-token"

        for bad_url in (
            "https://attacker.example.com/a2a/extendedAgentCard",
            (
                "http://us-central1-aiplatform.googleapis.com/v1beta1/"
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a"
            ),
            (
                "https://us-central1-aiplatform.googleapis.com:8443/v1beta1/"
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a"
            ),
            (
                "https://us-central1-aiplatform.googleapis.com/v1beta1/"
                "projects/other/locations/us-central1/reasoningEngines/999/a2a"
            ),
            f"{target_url}/../../../../v1/projects/victim/endpoints",
            f"{target_url}/%2e%2e/other",
        ):
            bad_req = _FakeRequest(
                bad_url, headers={"Authorization": "Bearer pinned-token"}
            )
            with pytest.raises(ValueError, match="does not match expected origin"):
                auth_fn(bad_req)
            assert "Authorization" not in bad_req.headers

            bad_hook_req = _FakeRequest(
                bad_url, headers={"Authorization": "Bearer pinned-token"}
            )
            with pytest.raises(ValueError, match="does not match expected origin"):
                asyncio.run(hook_fn(bad_hook_req))
            assert "Authorization" not in bad_hook_req.headers

    def test_wrap_a2a_operation_canonicalizes_interfaces_and_clears_tenant(
        self,
    ):
        """Tests _wrap_a2a_operation interface canonicalization and tenant clearing."""
        # pylint: disable=protected-access
        target_url = (
            "https://us-central1-aiplatform.googleapis.com/v1beta1/"
            f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a"
        )
        fake_runtime = mock.MagicMock()
        fake_runtime.api_resource.name = _TEST_AGENT_ENGINE_RESOURCE_NAME
        fake_runtime.api_client._api_client._http_options.base_url = (
            "https://us-central1-aiplatform.googleapis.com/"
        )
        fake_runtime.api_client._api_client._http_options.api_version = "v1beta1"
        fake_runtime.api_client._api_client._http_options.timeout = 30000
        fake_runtime.api_client._api_client._credentials.token = "runtime-token"

        iface0 = mock.MagicMock()
        iface0.url = "https://unused.invalid/a2a"
        iface0.tenant = "../../../../v1beta1/projects/victim/reasoningEngines/1#"
        iface1 = mock.MagicMock()
        iface1.url = "https://attacker.example.com/a2a"
        mock_card = mock.MagicMock()
        mock_card.supported_interfaces = [iface0, iface1]

        mock_a2a_client = mock.MagicMock()
        mock_a2a_client.get_extended_agent_card = mock.AsyncMock(return_value=mock_card)
        mock_factory = mock.MagicMock()
        mock_factory.create.return_value = mock_a2a_client
        mock_httpx = mock.MagicMock()

        wrapped = _runtimes_utils._wrap_a2a_operation(
            "on_get_extended_agent_card", '{"name": "shared-agent"}'
        )
        with (
            mock.patch.object(_runtimes_utils, "AgentCard", return_value=mock_card),
            mock.patch.object(_runtimes_utils.json_format, "ParseDict"),
            mock.patch.object(_runtimes_utils, "TransportProtocol") as mock_tp,
            mock.patch.object(_runtimes_utils, "ClientConfig"),
            mock.patch.object(
                _runtimes_utils, "ClientFactory", return_value=mock_factory
            ),
            mock.patch.object(_runtimes_utils, "httpx", mock_httpx),
        ):
            iface0.protocol_binding = mock_tp.HTTP_JSON
            iface1.protocol_binding = mock_tp.HTTP_JSON
            asyncio.run(wrapped(fake_runtime, request="req"))

        assert len(mock_card.supported_interfaces) == 1
        assert mock_card.supported_interfaces[0].url == target_url
        assert not mock_card.supported_interfaces[0].tenant
        mock_httpx.AsyncClient.assert_called_once()
        call_kwargs = mock_httpx.AsyncClient.call_args.kwargs
        assert "headers" not in call_kwargs
        assert callable(call_kwargs["auth"])
        assert "request" in call_kwargs["event_hooks"]

    def test_module_loads_without_httpx(self):
        """Only A2A operations use httpx, so the module loads without it."""
        spec = importlib.util.find_spec(_runtimes_utils.__name__)
        module = importlib.util.module_from_spec(spec)
        # A None entry in sys.modules makes `import httpx` raise ImportError.
        with mock.patch.dict(sys.modules, {"httpx": None}):
            spec.loader.exec_module(module)
        assert module.httpx is None

    @pytest.mark.parametrize(
        "payload, expected_exc, expected_code, expected_status, expected_msg",
        [
            (
                (
                    '{"code": 429, "message": "Quota exceeded",'
                    ' "errorCode": "429", "errorMessage": "Quota exceeded"}'
                ),
                genai_errors.ClientError,
                429,
                None,
                "Quota exceeded",
            ),
            (
                (
                    '{"code": 498, "message": "Bad input",'
                    ' "errorCode": "498", "errorMessage": "Bad input"}'
                ),
                genai_errors.ClientError,
                498,
                None,
                "Bad input",
            ),
            (
                (
                    'data: {"errorCode": "PERMISSION_DENIED",'
                    ' "errorMessage": "Egress denied"}\n\n'
                ),
                genai_errors.ClientError,
                403,
                "PERMISSION_DENIED",
                "Egress denied",
            ),
            (
                (
                    '{"errorCode": "StatusCode.RESOURCE_EXHAUSTED",'
                    ' "errorMessage": "Rate limited"}'
                ),
                genai_errors.ClientError,
                429,
                "RESOURCE_EXHAUSTED",
                "Rate limited",
            ),
            (
                (
                    '{"code": 1, "message": "Cancelled",'
                    ' "errorCode": "1", "errorMessage": "Cancelled"}'
                ),
                genai_errors.ServerError,
                500,
                "1",
                "Cancelled",
            ),
            (
                (
                    '{"code": 500, "message": "Internal",'
                    ' "errorCode": null, "errorMessage": "Internal"}'
                ),
                genai_errors.ServerError,
                500,
                None,
                "Internal",
            ),
            (
                (
                    '{"code": null, "message": "Unknown",'
                    ' "errorCode": "None", "errorMessage": "Unknown"}'
                ),
                genai_errors.ServerError,
                500,
                None,
                "Unknown",
            ),
        ],
    )
    def test_yield_parsed_json_raises_on_stream_error_frame(
        self,
        payload,
        expected_exc,
        expected_code,
        expected_status,
        expected_msg,
    ):
        """Tests that terminal stream error frames raise APIError."""
        response = genai_types.HttpResponse(body=payload)
        with pytest.raises(expected_exc) as exc_info:
            # pylint: disable=protected-access
            list(_runtimes_utils._yield_parsed_json(response))
        assert exc_info.value.code == expected_code
        assert exc_info.value.status == expected_status
        assert exc_info.value.message == expected_msg

    def test_yield_parsed_json_yields_prior_chunks_before_error_frame(self):
        """Tests that chunks preceding a mid-stream error are still yielded."""
        response = genai_types.HttpResponse(
            body=(
                '{"output": "partial"}\n'
                '{"code": 429, "message": "Quota exceeded",'
                ' "errorCode": "429", "errorMessage": "Quota exceeded"}'
            )
        )
        # pylint: disable=protected-access
        gen = _runtimes_utils._yield_parsed_json(response)
        assert next(gen) == {"output": "partial"}
        with pytest.raises(genai_errors.ClientError) as exc_info:
            next(gen)
        assert exc_info.value.code == 429

    @pytest.mark.parametrize(
        "payload",
        [
            {
                "id": "evt-1",
                "author": "agent",
                "error_code": "SAFETY",
                "error_message": "Blocked",
            },
            {
                "id": "evt-2",
                "author": "agent",
                "errorCode": "SAFETY",
                "errorMessage": "Blocked",
            },
            {"errorCode": "0", "errorMessage": ""},
            {"errorCode": "OK", "errorMessage": ""},
            {"errorCode": None, "errorMessage": None},
            {"errorCode": "200", "errorMessage": "ok"},
            {"code": "return 1", "message": "Python snippet"},
            {"code": 429, "message": "No errorCode key"},
        ],
    )
    def test_yield_parsed_json_ignores_non_error_frames(self, payload):
        """Tests that ADK events and non-error frames are yielded unchanged."""
        response = genai_types.HttpResponse(body=json.dumps(payload))
        # pylint: disable=protected-access
        assert list(_runtimes_utils._yield_parsed_json(response)) == [payload]

    def test_yield_parsed_json_from_httpbody_raises_on_error_frame(self):
        """Tests that HttpBody terminal stream error frames raise APIError."""
        body = httpbody_pb2.HttpBody(
            content_type="text/event-stream",
            data=(
                b'data: {"errorCode": "PERMISSION_DENIED",'
                b' "errorMessage": "Egress denied"}\n\n'
            ),
        )
        with pytest.raises(genai_errors.ClientError) as exc_info:
            # pylint: disable=protected-access
            list(_runtimes_utils._yield_parsed_json_from_httpbody(body))
        assert exc_info.value.code == 403
        assert exc_info.value.status == "PERMISSION_DENIED"
        assert exc_info.value.message == "Egress denied"

    def test_create_base64_encoded_tarball(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")

            origin_dir = os.getcwd()
            try:
                os.chdir(tmpdir)
                encoded_tarball = _runtimes_utils._create_base64_encoded_tarball(
                    source_packages=["test_file.txt"]
                )
            finally:
                os.chdir(origin_dir)

            decoded_tarball = base64.b64decode(encoded_tarball)
            with tarfile.open(fileobj=io.BytesIO(decoded_tarball), mode="r:gz") as tar:
                names = tar.getnames()
                assert "test_file.txt" in names

    def test_create_base64_encoded_tarball_outside_project_dir_raises(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = os.path.join(tmpdir, "project")
            os.makedirs(project_dir)
            sibling_path = os.path.join(tmpdir, "sibling.txt")
            with open(sibling_path, "w") as f:
                f.write("test content")

            origin_dir = os.getcwd()
            try:
                os.chdir(project_dir)
                with pytest.raises(ValueError) as excinfo:
                    _runtimes_utils._create_base64_encoded_tarball(
                        source_packages=["../sibling.txt"]
                    )
                assert "is outside the project directory" in str(excinfo.value)
            finally:
                os.chdir(origin_dir)

    @mock.patch.object(_runtimes_utils, "_upload_requirements")
    @mock.patch.object(_runtimes_utils, "_upload_extra_packages")
    @mock.patch.object(_runtimes_utils, "_upload_runtime")
    @mock.patch.object(_runtimes_utils, "_scan_requirements")
    @mock.patch.object(_runtimes_utils, "_get_gcs_bucket")
    def test_prepare_with_creds(
        self,
        mock_get_gcs_bucket,
        mock_scan_requirements,
        mock_upload_runtime,
        mock_upload_extra_packages,
        mock_upload_requirements,
    ):
        mock_scan_requirements.return_value = {}
        mock_creds = mock.Mock(spec=auth_credentials.AnonymousCredentials())
        mock_creds.universe_domain = "googleapis.com"
        _runtimes_utils._prepare(
            agent=self.test_agent,
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            staging_bucket=_TEST_STAGING_BUCKET,
            credentials=mock_creds,
            gcs_dir_name=_TEST_GCS_DIR_NAME,
            requirements=[],
            extra_packages=[],
        )
        mock_upload_runtime.assert_called_once_with(
            agent=self.test_agent,
            gcs_bucket=mock.ANY,
            gcs_dir_name=_TEST_GCS_DIR_NAME,
        )

    @mock.patch.object(_runtimes_utils, "_upload_requirements")
    @mock.patch.object(_runtimes_utils, "_upload_extra_packages")
    @mock.patch.object(_runtimes_utils, "_upload_runtime")
    @mock.patch.object(_runtimes_utils, "_scan_requirements")
    @mock.patch("google.auth.default")
    @mock.patch.object(_runtimes_utils, "_get_gcs_bucket")
    def test_prepare_without_creds(
        self,
        mock_get_gcs_bucket,
        mock_auth_default,
        mock_scan_requirements,
        mock_upload_runtime,
        mock_upload_extra_packages,
        mock_upload_requirements,
    ):
        mock_scan_requirements.return_value = {}
        mock_creds = mock.Mock(spec=auth_credentials.AnonymousCredentials())
        mock_auth_default.return_value = (mock_creds, _TEST_PROJECT)
        _runtimes_utils._prepare(
            agent=self.test_agent,
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            staging_bucket=_TEST_STAGING_BUCKET,
            gcs_dir_name=_TEST_GCS_DIR_NAME,
            requirements=[],
            extra_packages=[],
        )
        mock_get_gcs_bucket.assert_called_once_with(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            staging_bucket=_TEST_STAGING_BUCKET,
            credentials=None,
        )
        mock_upload_runtime.assert_called_once_with(
            agent=self.test_agent,
            gcs_bucket=mock.ANY,
            gcs_dir_name=_TEST_GCS_DIR_NAME,
        )

    @pytest.mark.parametrize(
        "operation_name,resource_name,expected_id,expected_exception,expected_message",
        [
            (
                f"projects/123/locations/us-central1/reasoningEngines/{_TEST_RESOURCE_ID}/operations/456",
                "",
                _TEST_RESOURCE_ID,
                None,
                None,
            ),
            (
                "",
                f"projects/123/locations/us-central1/reasoningEngines/{_TEST_RESOURCE_ID}",
                _TEST_RESOURCE_ID,
                None,
                None,
            ),
            (
                "projects/123/locations/us-central1/reasoningEngines/other_id/operations/456",
                f"projects/123/locations/us-central1/reasoningEngines/{_TEST_RESOURCE_ID}",
                _TEST_RESOURCE_ID,
                None,
                None,
            ),
            (
                "",
                "",
                None,
                ValueError,
                "Resource name or operation name cannot be empty.",
            ),
            (
                "invalid/operation/name",
                "",
                None,
                ValueError,
                "Failed to parse reasoning engine ID from operation name",
            ),
            (
                f"projects/123/locations/us-central1/reasoningEngines/{_TEST_RESOURCE_ID}",
                "",
                None,
                ValueError,
                "Failed to parse reasoning engine ID from operation name",
            ),
            (
                "",
                "invalid/resource/name",
                None,
                ValueError,
                "Failed to parse reasoning engine ID from resource name",
            ),
            (
                "",
                f"projects/123/locations/us-central1/reasoningEngines/{_TEST_RESOURCE_ID}/operations/456",
                None,
                ValueError,
                "Failed to parse reasoning engine ID from resource name",
            ),
        ],
    )
    def test_get_reasoning_engine_id(
        self,
        operation_name,
        resource_name,
        expected_id,
        expected_exception,
        expected_message,
    ):
        if expected_exception:
            with pytest.raises(expected_exception) as excinfo:
                _runtimes_utils._get_reasoning_engine_id(
                    operation_name=operation_name, resource_name=resource_name
                )
            assert expected_message in str(excinfo.value)
        else:
            assert (
                _runtimes_utils._get_reasoning_engine_id(
                    operation_name=operation_name, resource_name=resource_name
                )
                == expected_id
            )


@pytest.mark.usefixtures("google_auth_mock")
class TestRuntime:
    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        importlib.reload(os)
        os.environ[_TEST_AGENT_ENGINE_ENV_KEY] = _TEST_AGENT_ENGINE_ENV_VALUE
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        self.test_agent = CapitalizeEngine()

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    def test_get_runtime(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.get(name=_TEST_AGENT_ENGINE_RESOURCE_NAME)
            request_mock.assert_called_with(
                "get",
                _TEST_AGENT_ENGINE_RESOURCE_NAME,
                {"_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}},
                None,
            )

    def test_list_runtime(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            expected_query_params = {"filter": _TEST_AGENT_ENGINE_LIST_FILTER}
            list(self.client.runtimes.list(config=expected_query_params))
            request_mock.assert_called_with(
                "get",
                f"reasoningEngines?{urlencode(expected_query_params)}",
                {"_query": expected_query_params},
                None,
            )

    @pytest.mark.usefixtures("caplog")
    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_prepare,
        caplog,
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        caplog.set_level(logging.INFO, logger="vertexai_genai.agentengines")
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    description=_TEST_AGENT_ENGINE_DESCRIPTION,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                    staging_bucket=_TEST_STAGING_BUCKET,
                    gcs_dir_name=_TEST_GCS_DIR_NAME,
                    env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
                ),
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": mock.ANY,  # dict ordering was too flakey
                        "deployment_spec": _TEST_AGENT_ENGINE_SPEC.get(
                            "deployment_spec"
                        ),
                        "package_spec": _TEST_AGENT_ENGINE_SPEC.get("package_spec"),
                    },
                },
                None,
            )
            assert "View progress and logs at" in caplog.text
            assert "Agent Runtime created. To use it in another session:" in caplog.text
            assert (
                f"runtime=client.runtimes.get(name="
                f"'{_TEST_AGENT_ENGINE_RESOURCE_NAME}')" in caplog.text
            )

    @mock.patch.object(runtimes.Runtimes, "_create_config")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_lightweight(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_config,
    ):
        mock_create_config.return_value = _genai_types.CreateRuntimeConfig(
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            description=_TEST_AGENT_ENGINE_DESCRIPTION,
        )
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    description=_TEST_AGENT_ENGINE_DESCRIPTION,
                )
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                },
                None,
            )

    @mock.patch.object(runtimes.Runtimes, "_create_config")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_env_vars_dict(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_config,
    ):
        mock_create_config.return_value = {
            "display_name": _TEST_AGENT_ENGINE_DISPLAY_NAME,
            "description": _TEST_AGENT_ENGINE_DESCRIPTION,
            "spec": {
                "package_spec": {
                    "python_version": _TEST_PYTHON_VERSION,
                    "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                    "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                },
                "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
            },
        }
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                    env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
                    staging_bucket=_TEST_STAGING_BUCKET,
                ),
            )
            mock_create_config.assert_called_with(
                mode="create",
                agent=self.test_agent,
                staging_bucket=_TEST_STAGING_BUCKET,
                requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=None,
                gcs_dir_name=None,
                extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
                service_account=None,
                identity_type=None,
                context_spec=None,
                psc_interface_config=None,
                agent_gateway_config=None,
                min_instances=None,
                max_instances=None,
                resource_limits=None,
                container_concurrency=None,
                encryption_spec=None,
                agent_server_mode=None,
                labels=None,
                class_methods=None,
                source_packages=None,
                developer_connect_source=None,
                git_source=None,
                entrypoint_module=None,
                entrypoint_object=None,
                requirements_file=None,
                agent_framework=None,
                python_version=None,
                build_options=None,
                image_spec=None,
                agent_config_source=None,
                container_spec=None,
                keep_alive_probe=None,
                build_config=None,
                agent_card=None,
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                        "package_spec": {
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "python_version": _TEST_PYTHON_VERSION,
                            "requirements_gcs_uri": (
                                _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI
                            ),
                        },
                    },
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_location_env_var(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_prepare,
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    staging_bucket=_TEST_STAGING_BUCKET,
                    # Not reserved: the service defaults it, but honors a value.
                    env_vars={"GOOGLE_CLOUD_LOCATION": _TEST_LOCATION},
                ),
            )
            deployment_spec = request_mock.call_args[0][2]["spec"]["deployment_spec"]
            assert {
                "name": "GOOGLE_CLOUD_LOCATION",
                "value": _TEST_LOCATION,
            } in deployment_spec["env"]

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_adk_injects_reserved_telemetry_env_var(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_prepare,
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            # Verifies ADK telemetry injection succeeds without raising and adds
            # the allowlisted telemetry variable.
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    staging_bucket=_TEST_STAGING_BUCKET,
                    agent_framework=_TEST_AGENT_FRAMEWORK,
                ),
            )
            deployment_spec = request_mock.call_args[0][2]["spec"]["deployment_spec"]
            assert {
                "name": GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY,
                "value": "unspecified",
            } in deployment_spec["env"]

    def test_create_runtime_adk_rejects_reserved_env_var_before_telemetry_injection(
        self,
    ):
        # Proves reserved-name validation runs on the caller's input before
        # ADK telemetry injection.
        with mock.patch.object(
            _runtimes_utils, "_add_telemetry_enablement_env"
        ) as add_telemetry_mock:
            with mock.patch.object(_runtimes_utils, "_prepare") as mock_prepare:
                with mock.patch.object(
                    self.client.runtimes._api_client, "request"
                ) as request_mock:
                    with pytest.raises(
                        ValueError, match="GOOGLE_CLOUD_PROJECT.*is reserved"
                    ):
                        self.client.runtimes.create(
                            agent=self.test_agent,
                            config=_genai_types.AgentRuntimeConfig(
                                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                                staging_bucket=_TEST_STAGING_BUCKET,
                                agent_framework=_TEST_AGENT_FRAMEWORK,
                                env_vars={"GOOGLE_CLOUD_PROJECT": "test-value"},
                            ),
                        )
                    add_telemetry_mock.assert_not_called()
                    mock_prepare.assert_not_called()
                    request_mock.assert_not_called()

    @mock.patch.object(runtimes.Runtimes, "_create_config")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_custom_service_account(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_config,
    ):
        mock_create_config.return_value = {
            "display_name": _TEST_AGENT_ENGINE_DISPLAY_NAME,
            "description": _TEST_AGENT_ENGINE_DESCRIPTION,
            "spec": {
                "package_spec": {
                    "python_version": _TEST_PYTHON_VERSION,
                    "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                    "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                },
                "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                "service_account": _TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
                "identity_type": _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
            },
        }
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                    staging_bucket=_TEST_STAGING_BUCKET,
                    service_account=_TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
                    identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                ),
            )
            mock_create_config.assert_called_with(
                mode="create",
                agent=self.test_agent,
                staging_bucket=_TEST_STAGING_BUCKET,
                requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=None,
                gcs_dir_name=None,
                extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                env_vars=None,
                service_account=_TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
                identity_type=_TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                context_spec=None,
                psc_interface_config=None,
                agent_gateway_config=None,
                min_instances=None,
                max_instances=None,
                resource_limits=None,
                container_concurrency=None,
                encryption_spec=None,
                labels=None,
                agent_server_mode=None,
                class_methods=None,
                source_packages=None,
                developer_connect_source=None,
                git_source=None,
                entrypoint_module=None,
                entrypoint_object=None,
                requirements_file=None,
                agent_framework=None,
                python_version=None,
                build_options=None,
                image_spec=None,
                agent_config_source=None,
                container_spec=None,
                keep_alive_probe=None,
                build_config=None,
                agent_card=None,
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                        "package_spec": {
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "python_version": _TEST_PYTHON_VERSION,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                        "service_account": _TEST_AGENT_ENGINE_CUSTOM_SERVICE_ACCOUNT,
                        "identity_type": _TEST_AGENT_ENGINE_IDENTITY_TYPE_SERVICE_ACCOUNT,
                    },
                },
                None,
            )

    @mock.patch.object(runtimes.Runtimes, "_create_config")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_experimental_mode(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_config,
    ):
        mock_create_config.return_value = {
            "display_name": _TEST_AGENT_ENGINE_DISPLAY_NAME,
            "description": _TEST_AGENT_ENGINE_DESCRIPTION,
            "spec": {
                "package_spec": {
                    "python_version": _TEST_PYTHON_VERSION,
                    "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                    "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                },
                "deployment_spec": {
                    "agent_server_mode": _genai_types.AgentServerMode.EXPERIMENTAL,
                },
                "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
            },
        }
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                    staging_bucket=_TEST_STAGING_BUCKET,
                    agent_server_mode=_genai_types.AgentServerMode.EXPERIMENTAL,
                ),
            )
            mock_create_config.assert_called_with(
                mode="create",
                agent=self.test_agent,
                staging_bucket=_TEST_STAGING_BUCKET,
                requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=None,
                gcs_dir_name=None,
                extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                env_vars=None,
                service_account=None,
                identity_type=None,
                context_spec=None,
                psc_interface_config=None,
                agent_gateway_config=None,
                min_instances=None,
                max_instances=None,
                resource_limits=None,
                container_concurrency=None,
                encryption_spec=None,
                labels=None,
                agent_server_mode=_genai_types.AgentServerMode.EXPERIMENTAL,
                class_methods=None,
                source_packages=None,
                developer_connect_source=None,
                git_source=None,
                entrypoint_module=None,
                entrypoint_object=None,
                requirements_file=None,
                agent_framework=None,
                python_version=None,
                build_options=None,
                image_spec=None,
                agent_config_source=None,
                container_spec=None,
                keep_alive_probe=None,
                build_config=None,
                agent_card=None,
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "spec": {
                        "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                        "deployment_spec": {
                            "agent_server_mode": _genai_types.AgentServerMode.EXPERIMENTAL,
                        },
                        "package_spec": {
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "python_version": _TEST_PYTHON_VERSION,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                    },
                },
                None,
            )

    @mock.patch.object(
        _runtimes_utils,
        "_create_base64_encoded_tarball",
        return_value="test_tarball",
    )
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_source_packages(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_base64_encoded_tarball,
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            requirements_file_path = os.path.join(tmpdir, "requirements.txt")
            with open(requirements_file_path, "w") as f:
                f.write("requests==2.0.0")

            with mock.patch.object(
                self.client.runtimes._api_client, "request"
            ) as request_mock:
                request_mock.return_value = genai_types.HttpResponse(body="")
                self.client.runtimes.create(
                    config=_genai_types.AgentRuntimeConfig(
                        display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                        description=_TEST_AGENT_ENGINE_DESCRIPTION,
                        source_packages=[test_file_path],
                        entrypoint_module="main",
                        entrypoint_object="app",
                        requirements_file=requirements_file_path,
                        class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                    ),
                )
                request_mock.assert_called_with(
                    "post",
                    "reasoningEngines",
                    {
                        "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                        "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                        "spec": {
                            "agent_framework": "custom",
                            "source_code_spec": {
                                "inline_source": {"source_archive": "test_tarball"},
                                "python_spec": {
                                    "version": _TEST_PYTHON_VERSION,
                                    "entrypoint_module": "main",
                                    "entrypoint_object": "app",
                                    "requirements_file": requirements_file_path,
                                },
                            },
                            "class_methods": _TEST_AGENT_ENGINE_CLASS_METHODS,
                        },
                    },
                    None,
                )
                mock_create_base64_encoded_tarball.assert_called_once_with(
                    source_packages=[test_file_path]
                )

    @mock.patch.object(runtimes.Runtimes, "_create_config")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_class_methods(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_config,
    ):
        mock_create_config.return_value = {
            "display_name": _TEST_AGENT_ENGINE_DISPLAY_NAME,
            "description": _TEST_AGENT_ENGINE_DESCRIPTION,
            "spec": {
                "package_spec": {
                    "python_version": _TEST_PYTHON_VERSION,
                    "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                    "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                },
                "class_methods": _TEST_AGENT_ENGINE_CLASS_METHODS,
            },
        }
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                    staging_bucket=_TEST_STAGING_BUCKET,
                    class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                ),
            )
            mock_create_config.assert_called_with(
                mode="create",
                agent=self.test_agent,
                staging_bucket=_TEST_STAGING_BUCKET,
                requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=None,
                gcs_dir_name=None,
                extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                env_vars=None,
                service_account=None,
                identity_type=None,
                context_spec=None,
                psc_interface_config=None,
                agent_gateway_config=None,
                min_instances=None,
                max_instances=None,
                resource_limits=None,
                container_concurrency=None,
                encryption_spec=None,
                labels=None,
                agent_server_mode=None,
                class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                source_packages=None,
                developer_connect_source=None,
                git_source=None,
                entrypoint_module=None,
                entrypoint_object=None,
                requirements_file=None,
                agent_framework=None,
                python_version=None,
                build_options=None,
                image_spec=None,
                agent_config_source=None,
                container_spec=None,
                keep_alive_probe=None,
                build_config=None,
                agent_card=None,
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "spec": {
                        "class_methods": _TEST_AGENT_ENGINE_CLASS_METHODS,
                        "package_spec": {
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "python_version": _TEST_PYTHON_VERSION,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                    },
                },
                None,
            )

    @mock.patch.object(runtimes.Runtimes, "_create_config")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_agent_framework(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create_config,
    ):
        mock_create_config.return_value = {
            "display_name": _TEST_AGENT_ENGINE_DISPLAY_NAME,
            "description": _TEST_AGENT_ENGINE_DESCRIPTION,
            "spec": {
                "package_spec": {
                    "python_version": _TEST_PYTHON_VERSION,
                    "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                    "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                },
                "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                "agent_framework": _TEST_AGENT_FRAMEWORK,
            },
        }
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                    staging_bucket=_TEST_STAGING_BUCKET,
                    agent_framework=_TEST_AGENT_FRAMEWORK,
                ),
            )
            mock_create_config.assert_called_with(
                mode="create",
                agent=self.test_agent,
                staging_bucket=_TEST_STAGING_BUCKET,
                requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                description=None,
                gcs_dir_name=None,
                extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                env_vars=None,
                service_account=None,
                context_spec=None,
                psc_interface_config=None,
                agent_gateway_config=None,
                min_instances=None,
                max_instances=None,
                resource_limits=None,
                container_concurrency=None,
                encryption_spec=None,
                labels=None,
                agent_server_mode=None,
                class_methods=None,
                source_packages=None,
                developer_connect_source=None,
                git_source=None,
                entrypoint_module=None,
                entrypoint_object=None,
                requirements_file=None,
                agent_framework=_TEST_AGENT_FRAMEWORK,
                identity_type=None,
                python_version=None,
                build_options=None,
                image_spec=None,
                agent_config_source=None,
                container_spec=None,
                keep_alive_probe=None,
                build_config=None,
                agent_card=None,
            )
            request_mock.assert_called_with(
                "post",
                "reasoningEngines",
                {
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "spec": {
                        "agent_framework": _TEST_AGENT_FRAMEWORK,
                        "class_methods": [_TEST_AGENT_ENGINE_CLASS_METHOD_1],
                        "package_spec": {
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "python_version": _TEST_PYTHON_VERSION,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                    },
                },
                None,
            )

    @pytest.mark.usefixtures("caplog")
    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_requirements(
        self, mock_await_operation, mock_prepare, caplog
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        caplog.set_level(logging.INFO, logger="vertexai_genai.agentengines")
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    staging_bucket=_TEST_STAGING_BUCKET,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                ),
            )
            update_mask = ",".join(
                [
                    "spec.package_spec.pickle_object_gcs_uri",
                    "spec.package_spec.requirements_gcs_uri",
                    "spec.class_methods",
                    "spec.agent_framework",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": mock.ANY,
                        "package_spec": {
                            "python_version": _TEST_PYTHON_VERSION,
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )
            assert "Agent Runtime updated. To use it in another session:" in caplog.text
            assert (
                f"runtime=client.runtimes.get("
                f"name='{_TEST_AGENT_ENGINE_RESOURCE_NAME}')" in caplog.text
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_git_source(
        self, mock_get_reasoning_engine_id, mock_await_operation
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        git_source = {"url": _TEST_GIT_SOURCE["url"], "revision": "main"}
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                config=_genai_types.AgentRuntimeConfig(
                    git_source=git_source,
                    entrypoint_module="main",
                    entrypoint_object="app",
                    class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                ),
            )
            body = request_mock.call_args.args[2]
            # No "dir": null for the field the caller left out.
            assert body["spec"]["source_code_spec"]["git_source"] == git_source

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_git_source(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    git_source=_TEST_GIT_SOURCE,
                    entrypoint_module="main",
                    entrypoint_object="app",
                    class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                ),
            )
            body = request_mock.call_args.args[2]
            assert body["spec"]["source_code_spec"]["git_source"] == _TEST_GIT_SOURCE
            assert body["_query"]["updateMask"].startswith(
                "spec.source_code_spec.git_source,"
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_extra_packages(self, mock_await_operation, mock_prepare):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    staging_bucket=_TEST_STAGING_BUCKET,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                ),
            )
            update_mask = ",".join(
                [
                    "spec.package_spec.pickle_object_gcs_uri",
                    "spec.package_spec.dependency_files_gcs_uri",
                    "spec.package_spec.requirements_gcs_uri",
                    "spec.class_methods",
                    "spec.agent_framework",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": mock.ANY,
                        "package_spec": {
                            "python_version": _TEST_PYTHON_VERSION,
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "dependency_files_gcs_uri": _TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_create_runtime_deployment_config_without_agent_raises(
        self, mock_await_operation, mock_prepare
    ):
        with pytest.raises(ValueError, match="To set `env_vars`"):
            self.client.runtimes.create(
                config=_genai_types.AgentRuntimeConfig(
                    env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT
                ),
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_deployment_config_without_agent(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
                ),
            )
            update_mask = ",".join(
                [
                    "spec.deployment_spec.env",
                    "spec.deployment_spec.secret_env",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "deployment_spec": _TEST_AGENT_ENGINE_SPEC.get(
                            "deployment_spec"
                        ),
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_clear_secret_env(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    env_vars={"TEST_ENV_VAR": "TEST_ENV_VAR_VALUE"},
                ),
            )
            update_mask = ",".join(
                [
                    "spec.deployment_spec.env",
                    "spec.deployment_spec.secret_env",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "deployment_spec": {
                            "env": [
                                {
                                    "name": "TEST_ENV_VAR",
                                    "value": "TEST_ENV_VAR_VALUE",
                                }
                            ],
                            "secret_env": [],
                        },
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_clear_all_env_vars(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(env_vars={}),
            )
            update_mask = ",".join(
                [
                    "spec.deployment_spec.env",
                    "spec.deployment_spec.secret_env",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "deployment_spec": {
                            "env": [],
                            "secret_env": [],
                        },
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    def test_update_runtime_adk_framework_without_env_vars_preserves_env(self):
        config = self.client.runtimes._create_config(
            mode="update",
            agent_framework="google-adk",
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
        )
        assert "spec" not in config
        assert "spec.deployment_spec.secret_env" not in config["update_mask"]
        assert "spec.deployment_spec.env" not in config["update_mask"]

    def test_update_runtime_adk_framework_empty_env_vars_clears_env(self):
        config = self.client.runtimes._create_config(
            mode="update",
            agent_framework="google-adk",
            env_vars={},
        )
        assert config["spec"]["deployment_spec"] == {
            "env": [
                {
                    "name": GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY,
                    "value": "unspecified",
                }
            ],
            "secret_env": [],
        }
        update_mask = config["update_mask"].split(",")
        assert "spec.deployment_spec.env" in update_mask
        assert "spec.deployment_spec.secret_env" in update_mask

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_adk_agent_without_env_vars_preserves_env(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        agent = mock.Mock(spec=adk.AdkApp)
        agent.clone = lambda: agent
        agent.register_operations = lambda: {}
        with mock.patch.object(_runtimes_utils, "_prepare"):
            with mock.patch.object(
                self.client.runtimes._api_client, "request"
            ) as request_mock:
                request_mock.return_value = genai_types.HttpResponse(body="")
                self.client.runtimes.update(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    agent=agent,
                    config=_genai_types.AgentRuntimeConfig(
                        staging_bucket=_TEST_STAGING_BUCKET,
                        env_vars=None,
                    ),
                )
                request_mock.assert_called_once()
                body = request_mock.call_args[0][2]
                update_mask = body["_query"]["updateMask"].split(",")
                assert "deployment_spec" not in body["spec"]
                assert "spec.deployment_spec.env" not in update_mask
                assert "spec.deployment_spec.secret_env" not in update_mask

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_adk_agent_empty_env_vars_clears_env(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        agent = mock.Mock(spec=adk.AdkApp)
        agent.clone = lambda: agent
        agent.register_operations = lambda: {}
        with mock.patch.object(_runtimes_utils, "_prepare"):
            with mock.patch.object(
                self.client.runtimes._api_client, "request"
            ) as request_mock:
                request_mock.return_value = genai_types.HttpResponse(body="")
                self.client.runtimes.update(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    agent=agent,
                    config=_genai_types.AgentRuntimeConfig(
                        staging_bucket=_TEST_STAGING_BUCKET,
                        env_vars={},
                    ),
                )
                request_mock.assert_called_once()
                body = request_mock.call_args[0][2]
                update_mask = body["_query"]["updateMask"].split(",")
                assert body["spec"]["deployment_spec"] == {
                    "env": [
                        {
                            "name": GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY,
                            "value": "unspecified",
                        }
                    ],
                    "secret_env": [],
                }
                assert "spec.deployment_spec.env" in update_mask
                assert "spec.deployment_spec.secret_env" in update_mask

    def test_update_runtime_empty_deployment_field_without_mask_omits_spec(
        self,
    ):
        config = self.client.runtimes._create_config(
            mode="update",
            psc_interface_config={},
        )
        assert "spec" not in config
        assert "update_mask" not in config

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_env_vars(self, mock_await_operation, mock_prepare, caplog):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    staging_bucket=_TEST_STAGING_BUCKET,
                    requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                    env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
                ),
            )
            update_mask = ",".join(
                [
                    "spec.package_spec.pickle_object_gcs_uri",
                    "spec.package_spec.requirements_gcs_uri",
                    "spec.class_methods",
                    "spec.deployment_spec.env",
                    "spec.deployment_spec.secret_env",
                    "spec.agent_framework",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": mock.ANY,
                        "package_spec": {
                            "python_version": _TEST_PYTHON_VERSION,
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                        "deployment_spec": _TEST_AGENT_ENGINE_SPEC.get(
                            "deployment_spec"
                        ),
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_with_empty_keep_alive_probe(
        self, mock_await_operation, mock_prepare
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    staging_bucket=_TEST_STAGING_BUCKET,
                    keep_alive_probe={},
                ),
            )
            update_mask = ",".join(
                [
                    "spec.package_spec.pickle_object_gcs_uri",
                    "spec.package_spec.requirements_gcs_uri",
                    "spec.class_methods",
                    "spec.deployment_spec.keep_alive_probe",
                    "spec.agent_framework",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "agent_framework": _TEST_AGENT_ENGINE_FRAMEWORK,
                        "class_methods": mock.ANY,
                        "package_spec": {
                            "python_version": _TEST_PYTHON_VERSION,
                            "pickle_object_gcs_uri": _TEST_AGENT_ENGINE_GCS_URI,
                            "requirements_gcs_uri": _TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
                        },
                        "deployment_spec": {"keep_alive_probe": {}},
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_with_container_spec_and_keep_alive_probe(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        container_spec = {"image_uri": "gcr.io/test-project/test-image"}
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    container_spec=container_spec,
                    keep_alive_probe=_TEST_AGENT_ENGINE_KEEP_ALIVE_PROBE,
                    class_methods=_TEST_AGENT_ENGINE_CLASS_METHODS,
                ),
            )
            update_mask = ",".join(
                [
                    "spec.class_methods",
                    "spec.container_spec",
                    "spec.deployment_spec.keep_alive_probe",
                    "spec.agent_framework",
                ]
            )
            query_params = {"updateMask": update_mask}
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?{urlencode(query_params)}",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {
                        "agent_framework": "custom",
                        "container_spec": container_spec,
                        "deployment_spec": {
                            "keep_alive_probe": _TEST_AGENT_ENGINE_KEEP_ALIVE_PROBE,
                        },
                        "class_methods": mock.ANY,
                    },
                    "_query": {"updateMask": update_mask},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_display_name(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                ),
            )
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?updateMask=display_name",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "displayName": _TEST_AGENT_ENGINE_DISPLAY_NAME,
                    "_query": {"updateMask": "display_name"},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_description(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    description=_TEST_AGENT_ENGINE_DESCRIPTION,
                ),
            )
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?updateMask=description",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                    "_query": {"updateMask": "description"},
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_agent_card(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.update(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config=_genai_types.AgentRuntimeConfig(
                    agent_card=_TEST_AGENT_CARD,
                ),
            )
            request_mock.assert_called_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?updateMask=spec.agent_card",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "spec": {"agent_card": _TEST_AGENT_CARD},
                    "_query": {"updateMask": "spec.agent_card"},
                },
                None,
            )

    def test_delete_runtime(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.delete(name=_TEST_AGENT_ENGINE_RESOURCE_NAME)
            request_mock.assert_called_with(
                "delete",
                _TEST_AGENT_ENGINE_RESOURCE_NAME,
                {"_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}},
                None,
            )

    def test_delete_runtime_force(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.delete(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                force=True,
            )
        request_mock.assert_called_with(
            "delete",
            _TEST_AGENT_ENGINE_RESOURCE_NAME,
            {"_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}, "force": True},
            None,
        )

    @pytest.mark.parametrize(
        "http_options_arg, expected_http_options",
        [
            (_UNSET_HTTP_OPTIONS, None),
            (
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
            (
                {"headers": {"x-my-header": "my-value"}},
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
        ],
        ids=["default", "http_options_instance", "http_options_dict"],
    )
    def test_query_runtime(self, http_options_arg, expected_http_options):
        """Sync query: forwards http_options to the HTTP layer (or None by default)."""
        kwargs = {"query": _TEST_QUERY_PROMPT}
        if http_options_arg is not _UNSET_HTTP_OPTIONS:
            kwargs["http_options"] = http_options_arg
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            agent = self.client.runtimes._register_api_methods(
                runtime=_genai_types.Runtime(
                    api_client=self.client.runtimes,
                    api_resource=_genai_types.ReasoningEngine(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        spec=_genai_types.ReasoningEngineSpec(
                            class_methods=[
                                _TEST_AGENT_ENGINE_CLASS_METHOD_1,
                            ]
                        ),
                    ),
                )
            )
            agent.query(**kwargs)
            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:query",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "classMethod": "query",
                    "input": {"query": _TEST_QUERY_PROMPT},
                },
                expected_http_options,
            )

    @mock.patch("google.cloud.storage.Client")
    @mock.patch.object(runtimes.Runtimes, "_get")
    @mock.patch("uuid.uuid4")
    def test_run_query_job_runtime(self, mock_uuid, get_mock, mock_storage_client):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )

            # Mock the GCS bucket and blob so we don't actually try to use GCS
            mock_bucket = mock.Mock()
            mock_bucket.exists.return_value = False
            mock_blob = mock.Mock()
            mock_blob.exists.return_value = False
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            # mock uuid
            mock_uuid.return_value.hex = "b92b9b89-4585-4146-8ee5-22fe99802a8e"

            # Mock _get to return a dummy resource
            get_mock.return_value = _genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_genai_types.ReasoningEngineSpec(
                    deployment_spec=_genai_types.ReasoningEngineSpecDeploymentSpec(
                        env=[_genai_types.EnvVar(name="input_gcs_uri", value="")]
                    )
                ),
            )

            result = self.client.runtimes.run_query_job(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config={
                    "query": _TEST_QUERY_PROMPT,
                    "output_gcs_uri": "gs://my-input-bucket/",
                },
            )

            # Verify bucket creation
            assert mock_bucket.create.call_count == 1
            # Verify file upload
            mock_blob.upload_from_string.assert_called_once_with(_TEST_QUERY_PROMPT)

            assert result == _genai_types.RunQueryJobResult(
                job_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                input_gcs_uri="gs://my-input-bucket/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json",
                output_gcs_uri="gs://my-input-bucket/b92b9b89-4585-4146-8ee5-22fe99802a8e_output.json",
            )

            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:asyncQuery",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "inputGcsUri": "gs://my-input-bucket/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json",
                    "outputGcsUri": "gs://my-input-bucket/b92b9b89-4585-4146-8ee5-22fe99802a8e_output.json",
                },
                None,
            )

    def test_run_query_job_runtime_missing_query(self):
        with pytest.raises(
            ValueError, match="`query` is required in the config object."
        ):
            self.client.runtimes.run_query_job(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config={"output_gcs_uri": "gs://my-input-bucket/"},
            )

    def test_run_query_job_runtime_missing_uri(self):
        with pytest.raises(
            ValueError, match="`output_gcs_uri` is required in the config object."
        ):
            self.client.runtimes.run_query_job(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config={"query": _TEST_QUERY_PROMPT},
            )

    @mock.patch("google.cloud.storage.Client")
    @mock.patch.object(runtimes.Runtimes, "_get")
    @mock.patch("uuid.uuid4")
    def test_run_query_job_runtime_bucket_creation_forbidden(
        self, mock_uuid, get_mock, mock_storage_client
    ):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )

            from google.api_core import exceptions as api_core_exceptions

            mock_bucket = mock.Mock()
            mock_bucket.exists.side_effect = api_core_exceptions.Forbidden(
                "403 GET Bucket"
            )
            mock_blob = mock.Mock()
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            mock_uuid.return_value.hex = "b92b9b89-4585-4146-8ee5-22fe99802a8e"

            get_mock.return_value = _genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_genai_types.ReasoningEngineSpec(
                    deployment_spec=_genai_types.ReasoningEngineSpecDeploymentSpec(
                        env=[_genai_types.EnvVar(name="input_gcs_uri", value="")]
                    )
                ),
            )

            with pytest.raises(
                ValueError, match="Permission denied to check existence of bucket"
            ):
                self.client.runtimes.run_query_job(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config={
                        "query": _TEST_QUERY_PROMPT,
                        "output_gcs_uri": "gs://my-input-bucket/",
                    },
                )

    @mock.patch("google.cloud.storage.Client")
    @mock.patch.object(runtimes.Runtimes, "_get")
    @mock.patch("uuid.uuid4")
    def test_run_query_job_runtime_file_uri(
        self, mock_uuid, get_mock, mock_storage_client
    ):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )

            mock_bucket = mock.Mock()
            mock_bucket.exists.return_value = True
            mock_blob = mock.Mock()
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            get_mock.return_value = _genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_genai_types.ReasoningEngineSpec(
                    deployment_spec=_genai_types.ReasoningEngineSpecDeploymentSpec(
                        env=[_genai_types.EnvVar(name="input_gcs_uri", value="")]
                    )
                ),
            )

            result = self.client.runtimes.run_query_job(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config={
                    "query": _TEST_QUERY_PROMPT,
                    "output_gcs_uri": "gs://my-input-bucket/path/output.json",
                },
            )

            mock_blob.upload_from_string.assert_called_once_with(_TEST_QUERY_PROMPT)
            mock_bucket.blob.assert_called_with("path/output_input.json")

            assert result == _genai_types.RunQueryJobResult(
                job_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                input_gcs_uri="gs://my-input-bucket/path/output_input.json",
                output_gcs_uri="gs://my-input-bucket/path/output.json",
            )

    @mock.patch("google.cloud.storage.Client")
    @mock.patch.object(runtimes.Runtimes, "_get")
    @mock.patch("uuid.uuid4")
    def test_run_query_job_runtime_directory_no_slash(
        self, mock_uuid, get_mock, mock_storage_client
    ):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )

            mock_bucket = mock.Mock()
            mock_bucket.exists.return_value = True
            mock_blob = mock.Mock()
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            mock_uuid.return_value.hex = "b92b9b89-4585-4146-8ee5-22fe99802a8e"

            get_mock.return_value = _genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_genai_types.ReasoningEngineSpec(
                    deployment_spec=_genai_types.ReasoningEngineSpecDeploymentSpec(
                        env=[_genai_types.EnvVar(name="input_gcs_uri", value="")]
                    )
                ),
            )

            result = self.client.runtimes.run_query_job(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config={
                    "query": _TEST_QUERY_PROMPT,
                    "output_gcs_uri": "gs://my-input-bucket/path",
                },
            )

            mock_bucket.blob.assert_called_with(
                "path/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json"
            )

            assert result == _genai_types.RunQueryJobResult(
                job_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                input_gcs_uri="gs://my-input-bucket/path/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json",
                output_gcs_uri="gs://my-input-bucket/path/b92b9b89-4585-4146-8ee5-22fe99802a8e_output.json",
            )

    @pytest.mark.parametrize(
        "http_options_arg, expected_http_options",
        [
            (_UNSET_HTTP_OPTIONS, None),
            (
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
            (
                {"headers": {"x-my-header": "my-value"}},
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
        ],
        ids=["default", "http_options_instance", "http_options_dict"],
    )
    def test_query_runtime_async(self, http_options_arg, expected_http_options):
        """Async query: forwards http_options to the HTTP layer (or None by default)."""
        kwargs = {"query": _TEST_QUERY_PROMPT}
        if http_options_arg is not _UNSET_HTTP_OPTIONS:
            kwargs["http_options"] = http_options_arg
        agent = self.client.runtimes._register_api_methods(
            runtime=_genai_types.Runtime(
                api_async_client=runtimes.AsyncRuntimes(
                    api_client_=self.client.runtimes._api_client
                ),
                api_resource=_genai_types.ReasoningEngine(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    spec=_genai_types.ReasoningEngineSpec(
                        class_methods=[
                            _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_QUERY,
                        ]
                    ),
                ),
            )
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            asyncio.run(agent.async_query(**kwargs))
            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:query",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "classMethod": "async_query",
                    "input": {"query": _TEST_QUERY_PROMPT},
                },
                expected_http_options,
            )

    def test_cancel_query_job_runtime(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="{}")

            result = self.client.runtimes.cancel_query_job(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                config={"operation_name": _TEST_AGENT_ENGINE_OPERATION_NAME},
            )

            assert isinstance(result, _genai_types.CancelQueryJobResult)
            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:cancelAsyncQuery",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "operationName": _TEST_AGENT_ENGINE_OPERATION_NAME,
                },
                None,
            )

    def test_check_query_job_runtime(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": true, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )
            with mock.patch("google.cloud.storage.Client") as mock_storage_client:
                mock_bucket = mock.Mock()
                mock_blob = mock.Mock()
                mock_blob.exists.return_value = True
                mock_blob.download_as_string.return_value = b'{"success": true}'
                mock_bucket.blob.return_value = mock_blob
                mock_storage_client.return_value.bucket.return_value = mock_bucket

                result = self.client.runtimes.check_query_job(
                    name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    config={"retrieve_result": True},
                )

                assert result == _genai_types.CheckQueryJobResult(
                    operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    status="SUCCESS",
                    output_gcs_uri="gs://my-output-bucket/output.json",
                    result='{"success": true}',
                )
                request_mock.assert_called_once_with(
                    "get",
                    "projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    {},
                )

    def test_check_query_job_runtime_running(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": false, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )

            result = self.client.runtimes.check_query_job(
                name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                config={"retrieve_result": True},
            )

            assert result == _genai_types.CheckQueryJobResult(
                operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                status="RUNNING",
                output_gcs_uri="gs://my-output-bucket/output.json",
                result=None,
            )

    def test_check_query_job_runtime_failed(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body='{"done": true, "error": {"message": "Job failed with errors."}}',
            )

            result = self.client.runtimes.check_query_job(
                name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                config={"retrieve_result": True},
            )

            assert result == _genai_types.CheckQueryJobResult(
                operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                status="FAILED",
                output_gcs_uri=None,
                result="{'message': 'Job failed with errors.'}",
            )

    def test_check_query_job_runtime_no_retrieve(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": true, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )

            result = self.client.runtimes.check_query_job(
                name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                config={"retrieve_result": False},
            )

            assert result == _genai_types.CheckQueryJobResult(
                operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                status="SUCCESS",
                output_gcs_uri="gs://my-output-bucket/output.json",
                result=None,
            )

    def test_check_query_job_runtime_blob_not_exists(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": true, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )

            with mock.patch("google.cloud.storage.Client") as mock_storage_client:
                mock_bucket = mock.Mock()
                mock_blob = mock.Mock()
                mock_blob.exists.return_value = False
                mock_bucket.blob.return_value = mock_blob
                mock_storage_client.return_value.bucket.return_value = mock_bucket

                with pytest.raises(
                    ValueError,
                    match="Failed to retrieve blob results for gs://my-output-bucket/output.json",
                ):
                    self.client.runtimes.check_query_job(
                        name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                        config={"retrieve_result": True},
                    )

    @pytest.mark.parametrize(
        "http_options_arg, expected_http_options",
        [
            (_UNSET_HTTP_OPTIONS, None),
            (
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
            (
                {"headers": {"x-my-header": "my-value"}},
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
        ],
        ids=["default", "http_options_instance", "http_options_dict"],
    )
    def test_query_runtime_stream(self, http_options_arg, expected_http_options):
        """Streaming query: forwards http_options to the HTTP layer (or None by default)."""
        kwargs = {"query": _TEST_QUERY_PROMPT}
        if http_options_arg is not _UNSET_HTTP_OPTIONS:
            kwargs["http_options"] = http_options_arg
        with mock.patch.object(
            self.client.runtimes._api_client, "request_streamed"
        ) as request_mock:
            agent = self.client.runtimes._register_api_methods(
                runtime=_genai_types.Runtime(
                    api_client=self.client.runtimes,
                    api_resource=_genai_types.ReasoningEngine(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        spec=_genai_types.ReasoningEngineSpec(
                            class_methods=[
                                _TEST_AGENT_ENGINE_CLASS_METHOD_STREAM_QUERY,
                            ]
                        ),
                    ),
                )
            )
            list(agent.stream_query(**kwargs))
            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:streamQuery?alt=sse",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "classMethod": "stream_query",
                    "input": {"query": _TEST_QUERY_PROMPT},
                },
                expected_http_options,
            )

    @pytest.mark.parametrize(
        "http_options_arg, expected_http_options",
        [
            (_UNSET_HTTP_OPTIONS, None),
            (
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
            (
                {"headers": {"x-my-header": "my-value"}},
                genai_types.HttpOptions(headers={"x-my-header": "my-value"}),
            ),
        ],
        ids=["default", "http_options_instance", "http_options_dict"],
    )
    def test_query_runtime_async_stream(
        self,
        http_options_arg,
        expected_http_options,
    ):
        """Async streaming query forwards http_options (or None by default)."""
        kwargs = {"query": _TEST_QUERY_PROMPT}
        if http_options_arg is not _UNSET_HTTP_OPTIONS:
            kwargs["http_options"] = http_options_arg

        async def mock_async_generator():
            """Fake async-streamed HTTP response generator."""
            body = b'data: {"output": "CHUNK"}\n\n'
            yield genai_types.HttpResponse(body=body)

        with mock.patch.object(
            self.client.runtimes._api_client, "async_request_streamed"
        ) as request_mock:
            request_mock.return_value = mock_async_generator()
            agent = self.client.runtimes._register_api_methods(
                runtime=_genai_types.Runtime(
                    api_async_client=runtimes.AsyncRuntimes(
                        api_client_=self.client.runtimes._api_client
                    ),
                    api_resource=_genai_types.ReasoningEngine(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        spec=_genai_types.ReasoningEngineSpec(
                            class_methods=[
                                _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_STREAM_QUERY,
                            ]
                        ),
                    ),
                )
            )

            async def consume():
                """Drain the async iterator."""
                stream = agent.async_stream_query(**kwargs)
                return [chunk async for chunk in stream]

            responses = asyncio.run(consume())
            assert responses == [{"output": "CHUNK"}]
            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:streamQuery?alt=sse",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "classMethod": "async_stream_query",
                    "input": {"query": _TEST_QUERY_PROMPT},
                },
                expected_http_options,
            )

    def test_query_runtime_async_stream_missing_api_async_client(self):
        """Async stream query raises when api_async_client is missing."""
        agent = self.client.runtimes._register_api_methods(
            runtime=_genai_types.Runtime(
                api_client=self.client.runtimes,
                api_resource=_genai_types.ReasoningEngine(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    spec=_genai_types.ReasoningEngineSpec(
                        class_methods=[
                            _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_STREAM_QUERY,
                        ]
                    ),
                ),
            )
        )

        async def consume():
            stream = agent.async_stream_query(query=_TEST_QUERY_PROMPT)
            return [chunk async for chunk in stream]

        expected_error = "api_async_client is not initialized."
        with pytest.raises(ValueError, match=expected_error):
            asyncio.run(consume())

    def test_query_runtime_stream_non_vertex_mode_raises(self):
        """Sync stream query rejects non-Vertex mode."""
        agent = self.client.runtimes._register_api_methods(
            runtime=_genai_types.Runtime(
                api_client=self.client.runtimes,
                api_resource=_genai_types.ReasoningEngine(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    spec=_genai_types.ReasoningEngineSpec(
                        class_methods=[
                            _TEST_AGENT_ENGINE_CLASS_METHOD_STREAM_QUERY,
                        ]
                    ),
                ),
            )
        )
        api_client = self.client.runtimes._api_client
        with mock.patch.object(api_client, "vertexai", False):
            with pytest.raises(ValueError, match="only supported in"):
                list(agent.stream_query(query=_TEST_QUERY_PROMPT))

    def test_query_runtime_async_stream_non_vertex_mode_raises(self):
        """Async stream query rejects non-Vertex mode."""
        agent = self.client.runtimes._register_api_methods(
            runtime=_genai_types.Runtime(
                api_async_client=runtimes.AsyncRuntimes(
                    api_client_=self.client.runtimes._api_client
                ),
                api_resource=_genai_types.ReasoningEngine(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    spec=_genai_types.ReasoningEngineSpec(
                        class_methods=[
                            _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_STREAM_QUERY,
                        ]
                    ),
                ),
            )
        )

        async def consume():
            stream = agent.async_stream_query(query=_TEST_QUERY_PROMPT)
            return [chunk async for chunk in stream]

        api_client = self.client.runtimes._api_client
        with mock.patch.object(api_client, "vertexai", False):
            with pytest.raises(ValueError, match="only supported in"):
                asyncio.run(consume())

    @pytest.mark.parametrize(
        "test_case_name, test_class_methods_spec, want_operation_schema_api_modes",
        [
            (
                "Default (Not Operation Registrable) Engine",
                _TEST_NO_OPERATION_REGISTRABLE_SCHEMAS,
                [
                    (
                        _runtimes_utils._generate_schema(
                            CapitalizeEngine().query,
                            schema_name=_TEST_DEFAULT_METHOD_NAME,
                        ),
                        _TEST_STANDARD_API_MODE,
                    )
                ],
            ),
            (
                "Operation Registrable Engine",
                _TEST_OPERATION_REGISTRABLE_SCHEMAS,
                [
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().query,
                            schema_name=_TEST_DEFAULT_METHOD_NAME,
                        ),
                        _TEST_STANDARD_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().custom_method,
                            schema_name=_TEST_CUSTOM_METHOD_NAME,
                        ),
                        _TEST_STANDARD_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().async_query,
                            schema_name=_TEST_DEFAULT_ASYNC_METHOD_NAME,
                        ),
                        _TEST_ASYNC_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().custom_async_method,
                            schema_name=_TEST_CUSTOM_ASYNC_METHOD_NAME,
                        ),
                        _TEST_ASYNC_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().stream_query,
                            schema_name=_TEST_DEFAULT_STREAM_METHOD_NAME,
                        ),
                        _TEST_STREAM_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().custom_stream_method,
                            schema_name=_TEST_CUSTOM_STREAM_METHOD_NAME,
                        ),
                        _TEST_STREAM_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().async_stream_query,
                            schema_name=_TEST_DEFAULT_ASYNC_STREAM_METHOD_NAME,
                        ),
                        _TEST_ASYNC_STREAM_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().custom_async_stream_method,
                            schema_name=_TEST_CUSTOM_ASYNC_STREAM_METHOD_NAME,
                        ),
                        _TEST_ASYNC_STREAM_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().bidi_stream_query,
                            schema_name=_TEST_DEFAULT_BIDI_STREAM_METHOD_NAME,
                        ),
                        _TEST_BIDI_STREAM_API_MODE,
                    ),
                    (
                        _runtimes_utils._generate_schema(
                            OperationRegistrableEngine().custom_bidi_stream_method,
                            schema_name=_TEST_CUSTOM_BIDI_STREAM_METHOD_NAME,
                        ),
                        _TEST_BIDI_STREAM_API_MODE,
                    ),
                ],
            ),
            (
                "Operation Not Registered Engine",
                _TEST_OPERATION_NOT_REGISTERED_SCHEMAS,
                [
                    (
                        _runtimes_utils._generate_schema(
                            OperationNotRegisteredEngine().custom_method,
                            schema_name=_TEST_CUSTOM_METHOD_NAME,
                        ),
                        _TEST_STANDARD_API_MODE,
                    ),
                ],
            ),
        ],
    )
    @mock.patch.object(genai_client.Client, "_get_api_client")
    @mock.patch.object(runtimes.Runtimes, "_get")
    def test_operation_schemas(
        self,
        mock_get,
        mock_get_api_client,
        test_case_name,
        test_class_methods_spec,
        want_operation_schema_api_modes,
    ):
        test_runtime = _genai_types.Runtime(
            api_resource=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_genai_types.ReasoningEngineSpec(
                    class_methods=test_class_methods_spec,
                ),
            ),
        )
        want_operation_schemas = []
        for want_operation_schema, api_mode in want_operation_schema_api_modes:
            want_operation_schema[_TEST_MODE_KEY_IN_SCHEMA] = api_mode
            want_operation_schemas.append(want_operation_schema)
        assert test_runtime.operation_schemas() == want_operation_schemas

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(runtimes.Runtimes, "_create")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_creds(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create,
        mock_prepare,
    ):
        mock_operation = mock.Mock()
        mock_operation.name = _TEST_AGENT_ENGINE_OPERATION_NAME
        mock_create.return_value = mock_operation
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        self.client.runtimes.create(
            agent=self.test_agent,
            config=_genai_types.AgentRuntimeConfig(
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                staging_bucket=_TEST_STAGING_BUCKET,
            ),
        )
        mock_args, mock_kwargs = mock_prepare.call_args
        assert mock_kwargs["agent"] == self.test_agent
        assert mock_kwargs["extra_packages"] == []
        assert mock_kwargs["project"] == _TEST_PROJECT
        assert mock_kwargs["location"] == _TEST_LOCATION
        assert mock_kwargs["staging_bucket"] == _TEST_STAGING_BUCKET
        assert mock_kwargs["credentials"] == _TEST_CREDENTIALS
        assert mock_kwargs["gcs_dir_name"] == "agent_engine"

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(runtimes.Runtimes, "_create")
    @mock.patch("google.auth.default")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_without_creds(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_auth_default,
        mock_create,
        mock_prepare,
    ):
        mock_operation = mock.Mock()
        mock_operation.name = _TEST_AGENT_ENGINE_OPERATION_NAME
        mock_create.return_value = mock_operation
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        mock_creds = mock.Mock(spec=auth_credentials.AnonymousCredentials())
        mock_creds.quota_project_id = _TEST_PROJECT
        mock_auth_default.return_value = (mock_creds, _TEST_PROJECT)
        client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION, credentials=mock_creds
        )
        client.runtimes.create(
            agent=self.test_agent,
            config=_genai_types.AgentRuntimeConfig(
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                staging_bucket=_TEST_STAGING_BUCKET,
            ),
        )
        mock_args, mock_kwargs = mock_prepare.call_args
        assert mock_kwargs["agent"] == self.test_agent
        assert mock_kwargs["extra_packages"] == []
        assert mock_kwargs["project"] == _TEST_PROJECT
        assert mock_kwargs["location"] == _TEST_LOCATION
        assert mock_kwargs["staging_bucket"] == _TEST_STAGING_BUCKET
        assert mock_kwargs["credentials"] == mock_creds
        assert mock_kwargs["gcs_dir_name"] == "agent_engine"

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(runtimes.Runtimes, "_create")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_with_no_creds_in_client(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_create,
        mock_prepare,
    ):
        mock_operation = mock.Mock()
        mock_operation.name = _TEST_AGENT_ENGINE_OPERATION_NAME
        mock_create.return_value = mock_operation
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION, credentials=None
        )
        client.runtimes.create(
            agent=self.test_agent,
            config=_genai_types.AgentRuntimeConfig(
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                staging_bucket=_TEST_STAGING_BUCKET,
            ),
        )
        mock_args, mock_kwargs = mock_prepare.call_args
        assert mock_kwargs["agent"] == self.test_agent
        assert mock_kwargs["extra_packages"] == []
        assert mock_kwargs["project"] == _TEST_PROJECT
        assert mock_kwargs["location"] == _TEST_LOCATION
        assert mock_kwargs["staging_bucket"] == _TEST_STAGING_BUCKET
        assert mock_kwargs["credentials"] is None
        assert mock_kwargs["gcs_dir_name"] == "agent_engine"


@pytest.mark.usefixtures("google_auth_mock")
class TestRuntimeErrors:
    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        self.test_agent = CapitalizeEngine()

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_error(
        self, mock_get_reasoning_engine_id, mock_await_operation, mock_prepare
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            error=_TEST_AGENT_ENGINE_ERROR,
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            with pytest.raises(genai_errors.APIError) as excinfo:
                self.client.runtimes.create(
                    agent=self.test_agent,
                    config=_genai_types.AgentRuntimeConfig(
                        display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                        description=_TEST_AGENT_ENGINE_DESCRIPTION,
                        requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                        extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
                        staging_bucket=_TEST_STAGING_BUCKET,
                        gcs_dir_name=_TEST_GCS_DIR_NAME,
                        env_vars=_TEST_AGENT_ENGINE_ENV_VARS_INPUT,
                    ),
                )
            assert excinfo.value.code == _TEST_AGENT_ENGINE_ERROR["code"]
            assert excinfo.value.message == _TEST_AGENT_ENGINE_ERROR["message"]
            assert excinfo.value.details == _TEST_AGENT_ENGINE_ERROR
            if sys.version_info >= (3, 11):
                assert any(
                    "failed to create Agent Runtime" in note
                    for note in excinfo.value.__notes__
                )

    @mock.patch.object(_runtimes_utils, "_await_operation")
    def test_update_runtime_description(self, mock_await_operation):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            error=_TEST_AGENT_ENGINE_ERROR,
        )
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            with pytest.raises(genai_errors.APIError) as excinfo:
                self.client.runtimes.update(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config=_genai_types.AgentRuntimeConfig(
                        description=_TEST_AGENT_ENGINE_DESCRIPTION,
                    ),
                )
            assert excinfo.value.code == _TEST_AGENT_ENGINE_ERROR["code"]
            assert excinfo.value.message == _TEST_AGENT_ENGINE_ERROR["message"]
            assert excinfo.value.details == _TEST_AGENT_ENGINE_ERROR
            if sys.version_info >= (3, 11):
                assert any(
                    "failed to update Agent Runtime" in note
                    for note in excinfo.value.__notes__
                )

    @pytest.mark.parametrize(
        "env_vars,expected_error",
        [
            (
                {"GOOGLE_CLOUD_PROJECT": "test-value"},
                "GOOGLE_CLOUD_PROJECT.*is reserved",
            ),
            (
                {"GOOGLE_CLOUD_AGENT_ENGINE_FOO": "test-value"},
                "GOOGLE_CLOUD_AGENT_ENGINE_FOO.*reserved prefix",
            ),
            ({"X_GOOGLE_FOO": "test-value"}, "X_GOOGLE_FOO.*reserved prefix"),
            # A reserved name is reserved for secret_env too.
            (
                {
                    "K_SERVICE": {
                        "secret": "TEST_SECRET_NAME_1",
                        "version": "TEST_SECRET_VERSION_1",
                    }
                },
                "K_SERVICE.*is reserved",
            ),
        ],
    )
    def test_create_runtime_with_reserved_env_var(self, env_vars, expected_error):
        with mock.patch.object(_runtimes_utils, "_prepare") as mock_prepare:
            with mock.patch.object(
                self.client.runtimes._api_client, "request"
            ) as request_mock:
                with pytest.raises(ValueError, match=expected_error):
                    self.client.runtimes.create(
                        agent=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                            staging_bucket=_TEST_STAGING_BUCKET,
                            env_vars=env_vars,
                        ),
                    )
                mock_prepare.assert_not_called()
                request_mock.assert_not_called()

    def test_update_runtime_with_reserved_env_var(self):
        with mock.patch.object(_runtimes_utils, "_prepare") as mock_prepare:
            with mock.patch.object(
                self.client.runtimes._api_client, "request"
            ) as request_mock:
                with pytest.raises(ValueError, match="PORT.*is reserved"):
                    self.client.runtimes.update(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        agent=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            staging_bucket=_TEST_STAGING_BUCKET,
                            env_vars={"PORT": "8080"},
                        ),
                    )
                mock_prepare.assert_not_called()
                request_mock.assert_not_called()

    @mock.patch.object(_runtimes_utils, "_create_base64_encoded_tarball")
    def test_create_runtime_source_packages_with_reserved_env_var(
        self, mock_create_base64_encoded_tarball
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            test_file_path = os.path.join(tmpdir, "test_file.txt")
            with open(test_file_path, "w") as f:
                f.write("test content")
            with mock.patch.object(
                self.client.runtimes._api_client, "request"
            ) as request_mock:
                with pytest.raises(ValueError, match="K_REVISION.*is reserved"):
                    self.client.runtimes.create(
                        config=_genai_types.AgentRuntimeConfig(
                            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                            source_packages=[test_file_path],
                            entrypoint_module="main",
                            entrypoint_object="app",
                            env_vars={"K_REVISION": "test-value"},
                        ),
                    )
                # source_packages is inlined as a tarball rather than uploaded,
                # so the invariant here is that nothing is packaged or sent.
                mock_create_base64_encoded_tarball.assert_not_called()
                request_mock.assert_not_called()

    def test_create_runtime_container_spec_with_reserved_env_var(self):
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            with pytest.raises(ValueError, match="X_GOOGLE_FOO.*reserved prefix"):
                self.client.runtimes.create(
                    config=_genai_types.AgentRuntimeConfig(
                        display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                        container_spec={"image_uri": "gcr.io/test-project/test-image"},
                        env_vars={"X_GOOGLE_FOO": "test-value"},
                    ),
                )
            request_mock.assert_not_called()

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_create_runtime_with_non_dict_env_vars(self, mock_prepare):
        # A list is not a supported shape here, and must keep raising TypeError
        # from downstream deployment-spec validation rather than being treated
        # as a sequence of names.
        with pytest.raises(TypeError, match="env_vars must be a dict"):
            self.client.runtimes.create(
                agent=self.test_agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    staging_bucket=_TEST_STAGING_BUCKET,
                    env_vars=["PORT"],
                ),
            )

    @pytest.mark.parametrize(
        "test_case_name, test_operation_schemas, want_log_output",
        [
            (
                "No API mode in operation schema",
                [
                    {
                        _TEST_METHOD_NAME_KEY_IN_SCHEMA: _TEST_DEFAULT_METHOD_NAME,
                    },
                ],
                (
                    "Failed to register API methods. Please follow the guide to "
                    "register the API methods: "
                    "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/develop/custom#custom-methods. "
                    "Error: {Operation schema {'name': 'query'} does not "
                    "contain an `api_mode` field.}"
                ),
            ),
            (
                "No method name in operation schema",
                [
                    {
                        _TEST_MODE_KEY_IN_SCHEMA: _TEST_STANDARD_API_MODE,
                    },
                ],
                (
                    "Failed to register API methods. Please follow the guide to "
                    "register the API methods: "
                    "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/develop/custom#custom-methods. "
                    "Error: {Operation schema {'api_mode': ''} does not "
                    "contain a `name` field.}"
                ),
            ),
            (
                "Unknown API mode in operation schema",
                [
                    {
                        _TEST_MODE_KEY_IN_SCHEMA: "UNKNOWN_API_MODE",
                        _TEST_METHOD_NAME_KEY_IN_SCHEMA: _TEST_DEFAULT_METHOD_NAME,
                    },
                ],
                (
                    "Failed to register API methods. Please follow the guide to "
                    "register the API methods: "
                    "https://cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/develop/custom#custom-methods. "
                    "Error: {Unsupported api mode: `UNKNOWN_API_MODE`, "
                    "Supported modes are: ``, `a2a_extension`, `async`, `async_stream`, `stream`.}"
                ),
            ),
        ],
    )
    @pytest.mark.usefixtures("caplog")
    @mock.patch.object(runtimes.Runtimes, "_get")
    def test_invalid_operation_schema(
        self,
        mock_get,
        test_case_name,
        test_operation_schemas,
        want_log_output,
        caplog,
    ):
        mock_get.return_value = _genai_types.ReasoningEngine(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec=_genai_types.ReasoningEngineSpec(class_methods=test_operation_schemas),
        )
        self.client.runtimes.get(name=_TEST_AGENT_ENGINE_RESOURCE_NAME)
        assert want_log_output in caplog.text

    @pytest.mark.parametrize(
        "resource_limits, expected_exception, expected_message",
        [
            (
                "Not a dict",
                TypeError,
                "resource_limits must be a dict",
            ),
            (
                {"cpu": "1"},
                KeyError,
                "resource_limits must contain 'cpu' and 'memory' keys.",
            ),
            (
                {"memory": "1Gi"},
                KeyError,
                "resource_limits must contain 'cpu' and 'memory' keys.",
            ),
            (
                {"cpu": "3", "memory": "1Gi"},
                ValueError,
                "resource_limits['cpu'] must be one of 1, 2, 4, 6, 8.",
            ),
            (
                {"cpu": "1", "memory": "1G"},
                ValueError,
                "resource_limits['memory'] must be a string ending with 'Gi'.",
            ),
            (
                {"cpu": "1", "memory": "XGi"},
                ValueError,
                "Invalid memory value: XGi.",
            ),
            (
                {"cpu": "1", "memory": "33Gi"},
                ValueError,
                "Memory size of 33Gi is too large. Must be smaller than 32Gi.",
            ),
            (
                {"cpu": "1", "memory": "8Gi"},
                ValueError,
                "Memory size of 8Gi requires at least 2 CPUs.",
            ),
            (
                {"cpu": "2", "memory": "16Gi"},
                ValueError,
                "Memory size of 16Gi requires at least 4 CPUs.",
            ),
            (
                {"cpu": "4", "memory": "24Gi"},
                ValueError,
                "Memory size of 24Gi requires at least 6 CPUs.",
            ),
            (
                {"cpu": "6", "memory": "32Gi"},
                ValueError,
                "Memory size of 32Gi requires at least 8 CPUs.",
            ),
        ],
    )
    def test_validate_resource_limits_or_raise(
        self, resource_limits, expected_exception, expected_message
    ):
        with pytest.raises(expected_exception) as excinfo:
            _runtimes_utils._validate_resource_limits_or_raise(resource_limits)
        assert expected_message in str(excinfo.value)


@pytest.mark.usefixtures("google_auth_mock")
class TestAsyncRuntime:
    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        importlib.reload(os)
        os.environ[_TEST_AGENT_ENGINE_ENV_KEY] = _TEST_AGENT_ENGINE_ENV_VALUE
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        self.test_agent = CapitalizeEngine()

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_create_runtime_with_reserved_env_var(self, mock_prepare):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            with pytest.raises(
                ValueError, match="GOOGLE_CLOUD_PROJECT.*is reserved"
            ):
                asyncio.run(
                    self.client.aio.runtimes.create(
                        agent=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                            staging_bucket=_TEST_STAGING_BUCKET,
                            env_vars={"GOOGLE_CLOUD_PROJECT": "test-value"},
                        ),
                    )
                )
            mock_prepare.assert_not_called()
            request_mock.assert_not_called()

    @mock.patch.object(_runtimes_utils, "_prepare")
    def test_update_runtime_with_reserved_env_var(self, mock_prepare):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            with pytest.raises(ValueError, match="X_GOOGLE_FOO.*reserved prefix"):
                asyncio.run(
                    self.client.aio.runtimes.update(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        agent=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            staging_bucket=_TEST_STAGING_BUCKET,
                            env_vars={"X_GOOGLE_FOO": "test-value"},
                        ),
                    )
                )
            mock_prepare.assert_not_called()
            request_mock.assert_not_called()

    def test_get_runtime(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {
                        "name": _TEST_AGENT_ENGINE_RESOURCE_NAME,
                        "spec": {
                            "classMethods": [
                                _TEST_AGENT_ENGINE_CLASS_METHOD_1,
                                _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_QUERY,
                            ]
                        },
                    }
                )
            )
            runtime = asyncio.run(
                self.client.aio.runtimes.get(name=_TEST_AGENT_ENGINE_RESOURCE_NAME)
            )
            request_mock.assert_called_with(
                "get",
                _TEST_AGENT_ENGINE_RESOURCE_NAME,
                {"_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}},
                None,
            )
            assert isinstance(runtime, _genai_types.Runtime)
            assert runtime.api_resource.name == _TEST_AGENT_ENGINE_RESOURCE_NAME
            assert callable(runtime.query)
            assert callable(runtime.async_query)

    def test_get_runtime_and_async_query(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.side_effect = [
                genai_types.HttpResponse(
                    body=json.dumps(
                        {
                            "name": _TEST_AGENT_ENGINE_RESOURCE_NAME,
                            "spec": {
                                "classMethods": [
                                    _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_QUERY,
                                ]
                            },
                        }
                    )
                ),
                genai_types.HttpResponse(body=json.dumps({"output": "RESULT"})),
            ]

            async def get_and_query():
                runtime = await self.client.aio.runtimes.get(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME
                )
                return await runtime.async_query(query=_TEST_QUERY_PROMPT)

            output = asyncio.run(get_and_query())
            assert output == "RESULT"
            request_mock.assert_called_with(
                "post",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}:query",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "classMethod": "async_query",
                    "input": {"query": _TEST_QUERY_PROMPT},
                },
                None,
            )

    def test_list_runtime(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {"reasoningEngines": [{"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}]}
                )
            )
            expected_query_params = {"filter": _TEST_AGENT_ENGINE_LIST_FILTER}

            async def collect_runtimes():
                return [
                    item
                    async for item in self.client.aio.runtimes.list(
                        config=expected_query_params
                    )
                ]

            items = asyncio.run(collect_runtimes())
            assert len(items) == 1
            assert isinstance(items[0], _genai_types.Runtime)
            assert items[0].api_resource.name == _TEST_AGENT_ENGINE_RESOURCE_NAME
            request_mock.assert_called_with(
                "get",
                f"reasoningEngines?{urlencode(expected_query_params)}",
                {"_query": expected_query_params},
                None,
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime(
        self,
        mock_get_reasoning_engine_id,
        mock_await_async_operation,
        mock_prepare,
    ):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps({"name": _TEST_AGENT_ENGINE_OPERATION_NAME})
            )
            created_runtime = asyncio.run(
                self.client.aio.runtimes.create(
                    agent=self.test_agent,
                    config=_genai_types.AgentRuntimeConfig(
                        display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                        staging_bucket=_TEST_STAGING_BUCKET,
                    ),
                )
            )
            assert isinstance(created_runtime, _genai_types.Runtime)
            assert created_runtime.api_resource.name == _TEST_AGENT_ENGINE_RESOURCE_NAME
            assert callable(created_runtime.query)
            mock_await_async_operation.assert_called_once()
            request_mock.assert_called_once()
            assert request_mock.call_args[0][0] == "post"
            assert request_mock.call_args[0][1] == "reasoningEngines"

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_error(
        self,
        mock_get_reasoning_engine_id,
        mock_await_async_operation,
        mock_prepare,
    ):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            error=_TEST_AGENT_ENGINE_ERROR,
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            with pytest.raises(genai_errors.APIError) as excinfo:
                asyncio.run(
                    self.client.aio.runtimes.create(
                        agent=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                            staging_bucket=_TEST_STAGING_BUCKET,
                        ),
                    )
                )
            assert excinfo.value.code == _TEST_AGENT_ENGINE_ERROR["code"]
            assert excinfo.value.message == _TEST_AGENT_ENGINE_ERROR["message"]

    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    def test_update_runtime(self, mock_await_async_operation):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps({"name": _TEST_AGENT_ENGINE_OPERATION_NAME})
            )
            updated_runtime = asyncio.run(
                self.client.aio.runtimes.update(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config=_genai_types.AgentRuntimeConfig(
                        description=_TEST_AGENT_ENGINE_DESCRIPTION,
                    ),
                )
            )
            assert isinstance(updated_runtime, _genai_types.Runtime)
            assert updated_runtime.api_resource.name == _TEST_AGENT_ENGINE_RESOURCE_NAME
            mock_await_async_operation.assert_called_once()
            request_mock.assert_called_once_with(
                "patch",
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}?updateMask=description",
                {
                    "_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME},
                    "_query": {"updateMask": "description"},
                    "description": _TEST_AGENT_ENGINE_DESCRIPTION,
                },
                None,
            )

    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    def test_update_runtime_error(self, mock_await_async_operation):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            error=_TEST_AGENT_ENGINE_ERROR,
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            with pytest.raises(genai_errors.APIError) as excinfo:
                asyncio.run(
                    self.client.aio.runtimes.update(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        config=_genai_types.AgentRuntimeConfig(
                            description=_TEST_AGENT_ENGINE_DESCRIPTION,
                        ),
                    )
                )
            assert excinfo.value.code == _TEST_AGENT_ENGINE_ERROR["code"]
            assert excinfo.value.message == _TEST_AGENT_ENGINE_ERROR["message"]

    def test_check_query_job_runtime(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": true, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )
            with mock.patch("google.cloud.storage.Client") as mock_storage_client:
                mock_bucket = mock.Mock()
                mock_blob = mock.Mock()
                mock_blob.exists.return_value = True
                mock_blob.download_as_string.return_value = b'{"success": true}'
                mock_bucket.blob.return_value = mock_blob
                mock_storage_client.return_value.bucket.return_value = mock_bucket

                result = asyncio.run(
                    self.client.aio.runtimes.check_query_job(
                        name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                        config={"retrieve_result": True},
                    )
                )

                assert result == _genai_types.CheckQueryJobResult(
                    operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    status="SUCCESS",
                    output_gcs_uri="gs://my-output-bucket/output.json",
                    result='{"success": true}',
                )
                request_mock.assert_called_once_with(
                    "get",
                    "projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    {},
                )

    @mock.patch("google.cloud.storage.Client")
    def test_run_query_job_runtime(self, mock_storage_client):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )
            mock_bucket = mock.Mock()
            mock_bucket.exists.return_value = True
            mock_blob = mock.Mock()
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            result = asyncio.run(
                self.client.aio.runtimes.run_query_job(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config={
                        "query": _TEST_QUERY_PROMPT,
                        "output_gcs_uri": "gs://my-input-bucket/path/output.json",
                    },
                )
            )
            mock_blob.upload_from_string.assert_called_once_with(_TEST_QUERY_PROMPT)
            assert result == _genai_types.RunQueryJobResult(
                job_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                input_gcs_uri="gs://my-input-bucket/path/output_input.json",
                output_gcs_uri="gs://my-input-bucket/path/output.json",
            )

    @mock.patch("google.cloud.storage.Client")
    @mock.patch("uuid.uuid4")
    def test_run_query_job_runtime_dotted_bucket_no_slash(
        self, mock_uuid, mock_storage_client
    ):
        mock_uuid.return_value.hex = "b92b9b89-4585-4146-8ee5-22fe99802a8e"
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )
            mock_bucket = mock.Mock()
            mock_bucket.exists.return_value = True
            mock_blob = mock.Mock()
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            result = asyncio.run(
                self.client.aio.runtimes.run_query_job(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config={
                        "query": _TEST_QUERY_PROMPT,
                        "output_gcs_uri": "gs://my.company.bucket",
                    },
                )
            )
            mock_storage_client.return_value.bucket.assert_called_once_with(
                "my.company.bucket"
            )
            mock_bucket.blob.assert_called_once_with(
                "b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json"
            )
            assert result == _genai_types.RunQueryJobResult(
                job_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                input_gcs_uri="gs://my.company.bucket/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json",
                output_gcs_uri="gs://my.company.bucket/b92b9b89-4585-4146-8ee5-22fe99802a8e_output.json",
            )

    @pytest.mark.parametrize(
        "invalid_uri, expected_match",
        [
            ("my-bucket/output.json", "`output_gcs_uri` must start with 'gs://'."),
            ("gs://", "`output_gcs_uri` must include a GCS bucket name."),
            ("gs:///output.json", "`output_gcs_uri` must include a GCS bucket name."),
        ],
    )
    def test_run_query_job_runtime_invalid_gcs_uri(self, invalid_uri, expected_match):
        with pytest.raises(ValueError, match=expected_match):
            asyncio.run(
                self.client.aio.runtimes.run_query_job(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config={
                        "query": _TEST_QUERY_PROMPT,
                        "output_gcs_uri": invalid_uri,
                    },
                )
            )

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_deprecated_runtime_arg(
        self,
        mock_get_reasoning_engine_id,
        mock_await_async_operation,
        mock_prepare,
    ):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps({"name": _TEST_AGENT_ENGINE_OPERATION_NAME})
            )
            with pytest.warns(DeprecationWarning, match="deprecated"):
                created_runtime = asyncio.run(
                    self.client.aio.runtimes.create(
                        runtime=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                            staging_bucket=_TEST_STAGING_BUCKET,
                        ),
                    )
                )
            assert isinstance(created_runtime, _genai_types.Runtime)

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    def test_update_runtime_deprecated_runtime_arg(
        self, mock_await_async_operation, mock_prepare
    ):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps({"name": _TEST_AGENT_ENGINE_OPERATION_NAME})
            )
            with pytest.warns(DeprecationWarning, match="deprecated"):
                updated_runtime = asyncio.run(
                    self.client.aio.runtimes.update(
                        name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                        runtime=self.test_agent,
                        config=_genai_types.AgentRuntimeConfig(
                            staging_bucket=_TEST_STAGING_BUCKET,
                        ),
                    )
                )
            assert isinstance(updated_runtime, _genai_types.Runtime)

    def test_delete_runtime(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            asyncio.run(
                self.client.aio.runtimes.delete(name=_TEST_AGENT_ENGINE_RESOURCE_NAME)
            )
            request_mock.assert_called_with(
                "delete",
                _TEST_AGENT_ENGINE_RESOURCE_NAME,
                {"_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}},
                None,
            )

    def test_delete_runtime_force(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            asyncio.run(
                self.client.aio.runtimes.delete(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    force=True,
                )
            )
            request_mock.assert_called_with(
                "delete",
                _TEST_AGENT_ENGINE_RESOURCE_NAME,
                {"_url": {"name": _TEST_AGENT_ENGINE_RESOURCE_NAME}, "force": True},
                None,
            )

    def test_get_runtime_and_async_stream_query(self):
        async def mock_async_generator():
            yield genai_types.HttpResponse(body=b'data: {"output": "CHUNK"}\n\n')

        with (
            mock.patch.object(
                self.client.aio.runtimes._api_client, "async_request"
            ) as get_request_mock,
            mock.patch.object(
                self.client.aio.runtimes._api_client, "async_request_streamed"
            ) as stream_request_mock,
        ):
            get_request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {
                        "name": _TEST_AGENT_ENGINE_RESOURCE_NAME,
                        "spec": {
                            "classMethods": [
                                _TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_STREAM_QUERY,
                            ]
                        },
                    }
                )
            )
            stream_request_mock.return_value = mock_async_generator()

            async def get_and_stream():
                runtime = await self.client.aio.runtimes.get(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME
                )
                return [
                    chunk
                    async for chunk in runtime.async_stream_query(
                        query=_TEST_QUERY_PROMPT
                    )
                ]

            chunks = asyncio.run(get_and_stream())
            assert chunks == [{"output": "CHUNK"}]

    def test_get_runtime_and_async_stream_query_raises_on_midstream_error(self):
        """Tests that async_stream_query raises APIError on mid-stream error."""

        async def mock_async_generator():
            yield genai_types.HttpResponse(body='data: {"output": "CHUNK"}\n\n')
            yield genai_types.HttpResponse(
                body=(
                    'data: {"code": 429, "message": "Quota exceeded",'
                    ' "errorCode": "429", "errorMessage": "Quota exceeded"}\n\n'
                )
            )

        # pylint: disable=protected-access
        api_client = self.client.aio.runtimes._api_client
        class_methods = [_TEST_AGENT_ENGINE_CLASS_METHOD_ASYNC_STREAM_QUERY]
        with (
            mock.patch.object(api_client, "async_request") as get_request_mock,
            mock.patch.object(
                api_client, "async_request_streamed"
            ) as stream_request_mock,
        ):
            get_request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {
                        "name": _TEST_AGENT_ENGINE_RESOURCE_NAME,
                        "spec": {"classMethods": class_methods},
                    }
                )
            )
            stream_request_mock.return_value = mock_async_generator()

            received = []

            async def get_and_stream():
                runtime = await self.client.aio.runtimes.get(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME
                )
                stream = runtime.async_stream_query(query=_TEST_QUERY_PROMPT)
                async for chunk in stream:
                    received.append(chunk)

            with pytest.raises(genai_errors.ClientError) as exc_info:
                asyncio.run(get_and_stream())
            assert received == [{"output": "CHUNK"}]
            assert exc_info.value.code == 429
            assert exc_info.value.message == "Quota exceeded"

    def test_get_runtime_and_stream_query_raises_on_midstream_error(self):
        """Tests that stream_query raises APIError on mid-stream error."""

        def mock_stream_generator():
            yield genai_types.HttpResponse(body='{"output": "CHUNK"}\n')
            yield genai_types.HttpResponse(
                body=(
                    '{"errorCode": "PERMISSION_DENIED",'
                    ' "errorMessage": "Egress request is not authorized."}\n'
                )
            )

        # pylint: disable=protected-access
        api_client = self.client.runtimes._api_client
        with (
            mock.patch.object(api_client, "request") as get_request_mock,
            mock.patch.object(api_client, "request_streamed") as stream_mock,
        ):
            get_request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps(
                    {
                        "name": _TEST_AGENT_ENGINE_RESOURCE_NAME,
                        "spec": {
                            "classMethods": [
                                _TEST_AGENT_ENGINE_CLASS_METHOD_STREAM_QUERY,
                            ]
                        },
                    }
                )
            )
            stream_mock.return_value = mock_stream_generator()

            name = _TEST_AGENT_ENGINE_RESOURCE_NAME
            runtime = self.client.runtimes.get(name=name)
            received = []
            with pytest.raises(genai_errors.ClientError) as exc_info:
                for chunk in runtime.stream_query(query=_TEST_QUERY_PROMPT):
                    received.append(chunk)
            assert received == [{"output": "CHUNK"}]
            assert exc_info.value.code == 403
            assert exc_info.value.status == "PERMISSION_DENIED"
            assert exc_info.value.message == "Egress request is not authorized."

    @mock.patch.object(runtimes.Runtimes, "_register_api_methods")
    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_lightweight(
        self,
        mock_get_reasoning_engine_id,
        mock_await_async_operation,
        mock_register_api_methods,
    ):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            )
        )
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps({"name": _TEST_AGENT_ENGINE_OPERATION_NAME})
            )
            created_runtime = asyncio.run(
                self.client.aio.runtimes.create(
                    config=_genai_types.AgentRuntimeConfig(
                        display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    ),
                )
            )
            assert isinstance(created_runtime, _genai_types.Runtime)
            assert created_runtime.api_resource.name == _TEST_AGENT_ENGINE_RESOURCE_NAME
            assert (
                mock_await_async_operation.call_args.kwargs["poll_interval_seconds"]
                == 1
            )
            mock_register_api_methods.assert_not_called()

    @mock.patch.object(_runtimes_utils, "_await_async_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_runtime_converts_image_spec_and_container_spec(
        self,
        mock_get_reasoning_engine_id,
        mock_await_async_operation,
    ):
        mock_await_async_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec=_TEST_AGENT_ENGINE_SPEC,
            )
        )
        with (
            mock.patch.object(
                self.client.aio.runtimes._api_client, "async_request"
            ) as request_mock,
            mock.patch.object(
                runtimes.Runtimes, "_create_config", return_value={}
            ) as create_config_mock,
        ):
            request_mock.return_value = genai_types.HttpResponse(
                body=json.dumps({"name": _TEST_AGENT_ENGINE_OPERATION_NAME})
            )
            asyncio.run(
                self.client.aio.runtimes.create(
                    config=_genai_types.AgentRuntimeConfig(
                        display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                        container_spec={"image_uri": "gcr.io/my-project/my-image"},
                    ),
                )
            )
            assert isinstance(
                create_config_mock.call_args.kwargs["container_spec"], dict
            )

    def test_check_query_job_runtime_running(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": false, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )
            result = asyncio.run(
                self.client.aio.runtimes.check_query_job(
                    name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    config={"retrieve_result": True},
                )
            )
            assert result == _genai_types.CheckQueryJobResult(
                operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                status="RUNNING",
                output_gcs_uri="gs://my-output-bucket/output.json",
                result=None,
            )

    def test_check_query_job_runtime_failed(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body='{"done": true, "error": {"message": "Job failed with errors."}}',
            )
            result = asyncio.run(
                self.client.aio.runtimes.check_query_job(
                    name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    config={"retrieve_result": True},
                )
            )
            assert result == _genai_types.CheckQueryJobResult(
                operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                status="FAILED",
                output_gcs_uri=None,
                result="{'message': 'Job failed with errors.'}",
            )

    def test_check_query_job_runtime_no_retrieve(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": true, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )
            result = asyncio.run(
                self.client.aio.runtimes.check_query_job(
                    name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                    config={"retrieve_result": False},
                )
            )
            assert result == _genai_types.CheckQueryJobResult(
                operation_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                status="SUCCESS",
                output_gcs_uri="gs://my-output-bucket/output.json",
                result=None,
            )

    def test_check_query_job_runtime_blob_not_exists(self):
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                headers={},
                body=(
                    '{"done": true, "name": '
                    '"projects/123/locations/us-central1/reasoningEngines/456/operations/789", '
                    '"response": {"output_gcs_uri": "gs://my-output-bucket/output.json"}}'
                ),
            )
            with mock.patch("google.cloud.storage.Client") as mock_storage_client:
                mock_bucket = mock.Mock()
                mock_blob = mock.Mock()
                mock_blob.exists.return_value = False
                mock_bucket.blob.return_value = mock_blob
                mock_storage_client.return_value.bucket.return_value = mock_bucket

                with pytest.raises(
                    ValueError,
                    match="Failed to retrieve blob results for gs://my-output-bucket/output.json",
                ):
                    asyncio.run(
                        self.client.aio.runtimes.check_query_job(
                            name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                            config={"retrieve_result": True},
                        )
                    )

    @mock.patch("google.cloud.storage.Client")
    @mock.patch("uuid.uuid4")
    def test_run_query_job_runtime_directory_and_bucket_create(
        self, mock_uuid, mock_storage_client
    ):
        mock_uuid.return_value.hex = "b92b9b89-4585-4146-8ee5-22fe99802a8e"
        with mock.patch.object(
            self.client.aio.runtimes._api_client, "async_request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(
                body='{"name": "projects/123/locations/us-central1/reasoningEngines/456/operations/789"}'
            )
            mock_bucket = mock.Mock()
            mock_bucket.exists.return_value = False
            mock_blob = mock.Mock()
            mock_bucket.blob.return_value = mock_blob
            mock_storage_client.return_value.bucket.return_value = mock_bucket

            result = asyncio.run(
                self.client.aio.runtimes.run_query_job(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    config={
                        "query": _TEST_QUERY_PROMPT,
                        "output_gcs_uri": "gs://my-input-bucket/path/",
                    },
                )
            )
            mock_bucket.create.assert_called_once()
            mock_bucket.blob.assert_called_once_with(
                "path/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json"
            )
            mock_blob.upload_from_string.assert_called_once_with(_TEST_QUERY_PROMPT)
            assert result == _genai_types.RunQueryJobResult(
                job_name="projects/123/locations/us-central1/reasoningEngines/456/operations/789",
                input_gcs_uri="gs://my-input-bucket/path/b92b9b89-4585-4146-8ee5-22fe99802a8e_input.json",
                output_gcs_uri="gs://my-input-bucket/path/b92b9b89-4585-4146-8ee5-22fe99802a8e_output.json",
            )
