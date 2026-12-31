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

import asyncio
import importlib.util
import os
import sys
import tempfile
from unittest import mock
import pytest
import cloudpickle
import pydantic

from google import auth
from google.api_core import operation as ga_operation
from google.auth import credentials as auth_credentials
from google.cloud import storage
from google.cloud import aiplatform
from google.cloud.aiplatform import base

from google.cloud.aiplatform_v1 import types
from google.cloud.aiplatform_v1.services import reasoning_engine_service
from vertexai import agent_engines
from vertexai.agent_engines import _agent_engines
from vertexai.agent_engines import _utils
from google.protobuf import struct_pb2


class CapitalizeEngine:
    """A sample Agent Engine."""

    def query(self, unused_arbitrary_string_name: str) -> str:
        """Runs the engine."""
        return unused_arbitrary_string_name.upper()


class CapitalizeEngineWithCard(CapitalizeEngine):

    def __init__(self, card):
        self.agent_card = card

    def __getstate__(self):
        state = self.__dict__.copy()
        if hasattr(self.agent_card, "DESCRIPTOR"):
            state["agent_card"] = None
        return state

    def __setstate__(self, state):
        self.__dict__.update(state)


class DummyPydanticCard(pydantic.BaseModel):
    name: str = "test_pydantic_card"


def _create_empty_fake_package(package_name: str) -> str:
    temp_dir = tempfile.mkdtemp()
    package_dir = os.path.join(temp_dir, package_name)
    os.makedirs(package_dir)
    init_path = os.path.join(package_dir, "__init__.py")
    open(init_path, "w").close()
    return temp_dir


_TEST_CREDENTIALS = mock.Mock(spec=auth_credentials.AnonymousCredentials())
_TEST_STAGING_BUCKET = "gs://test-bucket"
_TEST_LOCATION = "us-central1"
_TEST_PROJECT = "test-project"
_TEST_RESOURCE_ID = "1028944691210842416"
_TEST_PARENT = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
_TEST_AGENT_ENGINE_RESOURCE_NAME = (
    f"{_TEST_PARENT}/reasoningEngines/{_TEST_RESOURCE_ID}"
)
_TEST_AGENT_ENGINE_DISPLAY_NAME = "Agent Engine Display Name"
_TEST_GCS_DIR_NAME = _agent_engines._DEFAULT_GCS_DIR_NAME
_TEST_BLOB_FILENAME = _agent_engines._BLOB_FILENAME
_TEST_REQUIREMENTS_FILE = _agent_engines._REQUIREMENTS_FILE
_TEST_EXTRA_PACKAGES_FILE = _agent_engines._EXTRA_PACKAGES_FILE
_TEST_STANDARD_API_MODE = _agent_engines._STANDARD_API_MODE
_TEST_DEFAULT_METHOD_NAME = _agent_engines._DEFAULT_METHOD_NAME
_TEST_MODE_KEY_IN_SCHEMA = _agent_engines._MODE_KEY_IN_SCHEMA

_TEST_AGENT_ENGINE_EXTRA_PACKAGE = "fake.py"

_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH = _create_empty_fake_package(
    _TEST_AGENT_ENGINE_EXTRA_PACKAGE
)

_TEST_AGENT_ENGINE_REQUIREMENTS = [
    "google-cloud-aiplatform==1.29.0",
    "langchain",
]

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

_TEST_AGENT_ENGINE_QUERY_SCHEMA = _utils.to_proto(
    _utils.generate_schema(
        CapitalizeEngine().query,
        schema_name=_TEST_DEFAULT_METHOD_NAME,
    )
)
_TEST_AGENT_ENGINE_QUERY_SCHEMA[_TEST_MODE_KEY_IN_SCHEMA] = _TEST_STANDARD_API_MODE

_TEST_AGENT_ENGINE_PACKAGE_SPEC = types.ReasoningEngineSpec.PackageSpec(
    python_version=f"{sys.version_info.major}.{sys.version_info.minor}",
    pickle_object_gcs_uri=_TEST_AGENT_ENGINE_GCS_URI,
    dependency_files_gcs_uri=_TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI,
    requirements_gcs_uri=_TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
)

_TEST_AGENT_ENGINE_OBJ = types.ReasoningEngine(
    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
    spec=types.ReasoningEngineSpec(
        package_spec=_TEST_AGENT_ENGINE_PACKAGE_SPEC,
        agent_framework=_agent_engines._DEFAULT_AGENT_FRAMEWORK,
    ),
)
_TEST_AGENT_ENGINE_OBJ.spec.class_methods.append(_TEST_AGENT_ENGINE_QUERY_SCHEMA)


@pytest.fixture(scope="module")
def google_auth_mock():
    with mock.patch.object(auth, "default") as google_auth_mock:
        google_auth_mock.return_value = (
            auth_credentials.AnonymousCredentials(),
            _TEST_PROJECT,
        )
        yield google_auth_mock


@pytest.fixture(scope="module")
def cloud_storage_create_bucket_mock():
    with mock.patch.object(storage, "Client") as cloud_storage_mock:
        bucket_mock = mock.Mock(spec=storage.Bucket)
        bucket_mock.blob.return_value.open.return_value = "blob_file"
        bucket_mock.blob.return_value.upload_from_filename.return_value = None
        bucket_mock.blob.return_value.upload_from_string.return_value = None

        cloud_storage_mock.get_bucket = mock.Mock(
            side_effect=ValueError("bucket not found")
        )
        cloud_storage_mock.bucket.return_value = bucket_mock
        cloud_storage_mock.create_bucket.return_value = bucket_mock

        yield cloud_storage_mock


@pytest.fixture(scope="module")
def cloudpickle_load_mock():
    with mock.patch.object(cloudpickle, "load") as cloudpickle_load_mock:
        yield cloudpickle_load_mock


@pytest.fixture(scope="module")
def create_agent_engine_mock():
    with mock.patch.object(
        reasoning_engine_service.ReasoningEngineServiceClient,
        "create_reasoning_engine",
    ) as create_agent_engine_mock:
        create_agent_engine_lro_mock = mock.Mock(spec=ga_operation.Operation)
        create_agent_engine_lro_mock.result.return_value = _TEST_AGENT_ENGINE_OBJ
        create_agent_engine_mock.return_value = create_agent_engine_lro_mock
        yield create_agent_engine_mock


@pytest.fixture(scope="function")
def get_gca_resource_mock():
    with mock.patch.object(
        base.VertexAiResourceNoun,
        "_get_gca_resource",
    ) as get_gca_resource_mock:
        get_gca_resource_mock.return_value = _TEST_AGENT_ENGINE_OBJ
        yield get_gca_resource_mock


@pytest.mark.usefixtures("google_auth_mock")
class TestAgentEngineA2A:
    def setup_method(self):
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
            staging_bucket=_TEST_STAGING_BUCKET,
        )

    def test_create_agent_engine_with_protobuf_agent_card(
        self,
        create_agent_engine_mock,
        cloud_storage_create_bucket_mock,
        cloudpickle_load_mock,
        get_gca_resource_mock,
    ):
        a2a_pb2 = None
        # fmt: off
        try:
            try:
                from a2a.compat.v0_3 import a2a_v0_3_pb2 as a2a_pb2
            except ImportError:
                from a2a.grpc import a2a_pb2
            has_a2a_pb2 = True
        except (ImportError, TypeError):
            has_a2a_pb2 = False
        # fmt: on

        if not has_a2a_pb2:
            pytest.skip("a2a_pb2 could not be imported.")

        card = a2a_pb2.AgentCard(name="test_agent_card")
        agent = CapitalizeEngineWithCard(card)

        agent_engines.create(
            agent,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
        )

        expected_reasoning_engine = types.ReasoningEngine(
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            spec=types.ReasoningEngineSpec(
                package_spec=_TEST_AGENT_ENGINE_PACKAGE_SPEC,
                agent_framework=_agent_engines._DEFAULT_AGENT_FRAMEWORK,
            ),
        )
        from google.protobuf import json_format

        expected_class_method = struct_pb2.Struct()
        expected_class_method.CopyFrom(_TEST_AGENT_ENGINE_QUERY_SCHEMA)
        expected_class_method["a2a_agent_card"] = json_format.MessageToJson(card)
        expected_reasoning_engine.spec.class_methods.append(expected_class_method)

        create_agent_engine_mock.assert_called_with(
            parent=_TEST_PARENT,
            reasoning_engine=expected_reasoning_engine,
        )

    def test_create_agent_engine_with_pydantic_agent_card(
        self,
        create_agent_engine_mock,
        cloud_storage_create_bucket_mock,
        cloudpickle_load_mock,
        get_gca_resource_mock,
    ):
        card = DummyPydanticCard()
        agent = CapitalizeEngineWithCard(card)

        agent_engines.create(
            agent,
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
            extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
        )

        expected_reasoning_engine = types.ReasoningEngine(
            display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
            spec=types.ReasoningEngineSpec(
                package_spec=_TEST_AGENT_ENGINE_PACKAGE_SPEC,
                agent_framework=_agent_engines._DEFAULT_AGENT_FRAMEWORK,
            ),
        )

        expected_class_method = struct_pb2.Struct()
        expected_class_method.CopyFrom(_TEST_AGENT_ENGINE_QUERY_SCHEMA)
        expected_class_method["a2a_agent_card"] = card.model_dump_json()
        expected_reasoning_engine.spec.class_methods.append(expected_class_method)

        create_agent_engine_mock.assert_called_with(
            parent=_TEST_PARENT,
            reasoning_engine=expected_reasoning_engine,
        )

    def test_create_agent_engine_with_invalid_agent_card(
        self,
        create_agent_engine_mock,
        cloud_storage_create_bucket_mock,
        cloudpickle_load_mock,
        get_gca_resource_mock,
    ):
        agent = CapitalizeEngineWithCard(card="invalid_card_type_string")

        with pytest.raises(
            TypeError,
            match="Unsupported AgentCard type",
        ):
            agent_engines.create(
                agent,
                display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                requirements=_TEST_AGENT_ENGINE_REQUIREMENTS,
                extra_packages=[_TEST_AGENT_ENGINE_EXTRA_PACKAGE_PATH],
            )


class TestA2aPublicCardRoutes:
    """Verifies the public agent card is served at the Agent Runtime card paths."""

    def _build_agent(self):
        """Builds an A2aAgent from the vertexai template and runs set_up()."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        card = a2a_types.AgentCard(
            name="Test",
            description="Test",
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url="http://example.com",
                    protocol_binding="HTTP+JSON",
                    protocol_version="1.0",
                )
            ],
            version="0.0.1",
            capabilities=a2a_types.AgentCapabilities(),
            skills=[
                a2a_types.AgentSkill(
                    id="hello_world",
                    name="Returns hello world",
                    description="just returns hello world",
                    tags=["hello world"],
                    examples=["hi"],
                )
            ],
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_LOCATION": _TEST_LOCATION,
            },
        ):
            agent.set_up()
        return agent

    def _client(self, agent):
        """Builds a Starlette test client over the agent's registered routes."""
        # pylint: disable=g-import-not-at-top
        from starlette.applications import Starlette
        from starlette.testclient import TestClient

        # pylint: enable=g-import-not-at-top
        return TestClient(Starlette(routes=agent.rest_routes))

    def test_public_card_routes_not_shadowed_by_tenant_mount(self):
        """The public card resolves and is not shadowed by the tenant Mount."""
        client = self._client(self._build_agent())
        for path in ("/a2a/card", "/a2a/v1/card"):
            resp = client.get(path)
            assert resp.status_code == 200
            body = resp.json()
            assert body["name"] == "Test"
            assert body["skills"][0]["id"] == "hello_world"


class TestWrapA2aOperationTimeout:
    """Verifies default and per-call timeout handling in _wrap_a2a_operation."""

    # pylint: disable=protected-access

    def test_legacy_wrap_a2a_operation_timeout(self):
        """_agent_engines._wrap_a2a_operation defaults to None and accepts per-call timeout."""
        agent_card_json = '{"name": "Test Agent", "version": "1.0.0"}'
        wrapped = _agent_engines._wrap_a2a_operation(
            "on_message_send", agent_card_json
        )
        fake_engine = mock.MagicMock()
        fake_engine.resource_name = _TEST_AGENT_ENGINE_RESOURCE_NAME

        async def _empty_stream():
            if False:  # pylint: disable=using-constant-test
                yield None

        mock_a2a_client = mock.MagicMock()
        mock_a2a_client.send_message.side_effect = lambda msg: _empty_stream()
        mock_factory = mock.MagicMock()
        mock_factory.create.return_value = mock_a2a_client
        mock_card = mock.MagicMock()
        mock_card.supported_interfaces = []
        mock_card.capabilities.streaming = False

        with (
            mock.patch.object(
                _agent_engines.httpx, "AsyncClient"
            ) as mock_async_client,
            mock.patch.object(
                _agent_engines, "AgentCard", return_value=mock_card
            ),
            mock.patch.object(_agent_engines, "AgentInterface"),
            mock.patch.object(_agent_engines, "TransportProtocol"),
            mock.patch.object(_agent_engines, "ClientConfig"),
            mock.patch.object(
                _agent_engines, "ClientFactory", return_value=mock_factory
            ),
            mock.patch.object(_agent_engines, "Message") as mock_message,
        ):
            asyncio.run(wrapped(fake_engine, message_id="m1"))
            mock_async_client.assert_called_once()
            assert mock_async_client.call_args.kwargs["timeout"] is None
            mock_message.assert_called_once_with(message_id="m1")

            mock_async_client.reset_mock()
            mock_message.reset_mock()
            mock_card.supported_interfaces = []

            asyncio.run(wrapped(fake_engine, message_id="m2", timeout=120.0))
            mock_async_client.assert_called_once()
            assert mock_async_client.call_args.kwargs["timeout"] == 120.0
            mock_message.assert_called_once_with(message_id="m2")

    def test_genai_wrap_a2a_operation_v03_per_call_timeout(self):
        """_wrap_a2a_operation_v03 pops per-call timeout and overrides http_options.timeout."""
        # pylint: disable=g-import-not-at-top
        from vertexai._genai import _agent_engines_utils

        # pylint: enable=g-import-not-at-top
        agent_card_json = '{"name": "Test Agent", "version": "1.0.0"}'
        wrapped = _agent_engines_utils._wrap_a2a_operation_v03(
            "on_message_send", agent_card_json
        )
        fake_engine = mock.MagicMock()
        fake_engine.api_resource.name = _TEST_AGENT_ENGINE_RESOURCE_NAME
        fake_engine.api_client._api_client._http_options.base_url = (
            "https://us-central1-aiplatform.googleapis.com"
        )
        fake_engine.api_client._api_client._http_options.api_version = "v1beta1"
        fake_engine.api_client._api_client._http_options.timeout = 30000
        fake_engine.api_client._api_client._credentials.token = "fake-token"

        async def _empty_stream():
            if False:  # pylint: disable=using-constant-test
                yield None

        mock_a2a_client = mock.MagicMock()
        mock_a2a_client.send_message.side_effect = lambda msg: _empty_stream()
        mock_factory = mock.MagicMock()
        mock_factory.create.return_value = mock_a2a_client
        mock_card = mock.MagicMock()
        mock_card.preferred_transport = None
        mock_card.capabilities.streaming = False

        with (
            mock.patch.object(
                _agent_engines_utils.httpx, "AsyncClient"
            ) as mock_async_client,
            mock.patch.object(
                _agent_engines_utils, "AgentCard", return_value=mock_card
            ),
            mock.patch.object(_agent_engines_utils, "TransportProtocol"),
            mock.patch.object(_agent_engines_utils, "ClientConfig"),
            mock.patch.object(
                _agent_engines_utils, "ClientFactory", return_value=mock_factory
            ),
            mock.patch.object(_agent_engines_utils, "Message") as mock_message,
        ):
            asyncio.run(wrapped(fake_engine, messageId="m1"))
            mock_async_client.assert_called_once()
            assert mock_async_client.call_args.kwargs["timeout"] == 30.0
            mock_message.assert_called_once_with(messageId="m1")

            mock_async_client.reset_mock()
            mock_message.reset_mock()

            asyncio.run(wrapped(fake_engine, messageId="m2", timeout=120.0))
            mock_async_client.assert_called_once()
            assert mock_async_client.call_args.kwargs["timeout"] == 120.0
            mock_message.assert_called_once_with(messageId="m2")

    def test_genai_wrap_a2a_operation_v10_per_call_timeout(self):
        """_wrap_a2a_operation_v10 pops per-call timeout and overrides http_options.timeout."""
        # pylint: disable=g-import-not-at-top
        from vertexai._genai import _agent_engines_utils

        # pylint: enable=g-import-not-at-top
        agent_card_json = (
            '{"name": "Test Agent", "version": "1.0.0", '
            '"supportedInterfaces": [{"url": "http://localhost:8080/a2a/rest/", '
            '"protocolBinding": "HTTP+JSON", "protocolVersion": "1.0"}]}'
        )
        wrapped = _agent_engines_utils._wrap_a2a_operation_v10(
            "on_message_send", agent_card_json
        )
        fake_engine = mock.MagicMock()
        fake_engine.api_resource.name = _TEST_AGENT_ENGINE_RESOURCE_NAME
        fake_engine.api_client._api_client._http_options.base_url = (
            "https://us-central1-aiplatform.googleapis.com"
        )
        fake_engine.api_client._api_client._http_options.api_version = "v1beta1"
        fake_engine.api_client._api_client._http_options.timeout = 30000
        fake_engine.api_client._api_client._credentials.token = "fake-token"

        async def _empty_stream():
            if False:  # pylint: disable=using-constant-test
                yield None

        mock_a2a_client = mock.MagicMock()
        mock_a2a_client.send_message.side_effect = (
            lambda req, context=None: _empty_stream()
        )
        mock_factory = mock.MagicMock()
        mock_factory.create.return_value = mock_a2a_client

        with (
            mock.patch.object(
                _agent_engines_utils.httpx, "AsyncClient"
            ) as mock_async_client,
            mock.patch.object(_agent_engines_utils, "ClientConfig"),
            mock.patch.object(
                _agent_engines_utils, "ClientFactory", return_value=mock_factory
            ),
        ):
            asyncio.run(wrapped(fake_engine, request="req1"))
            mock_async_client.assert_called_once()
            assert mock_async_client.call_args.kwargs["timeout"] == 30.0

            mock_async_client.reset_mock()

            asyncio.run(wrapped(fake_engine, request="req2", timeout=120.0))
            mock_async_client.assert_called_once()
            assert mock_async_client.call_args.kwargs["timeout"] == 120.0


def _load_module_without_httpx(module):
    """Executes a fresh copy of the module as if httpx were not installed."""
    spec = importlib.util.find_spec(module.__name__)
    fresh_module = importlib.util.module_from_spec(spec)
    # A None entry in sys.modules makes `import httpx` raise ImportError.
    with mock.patch.dict(sys.modules, {"httpx": None}):
        spec.loader.exec_module(fresh_module)
    return fresh_module


class TestOptionalHttpxImport:
    """Verifies that the Agent Engine modules load when httpx is not installed."""

    def test_agent_engines_loads_without_httpx(self):
        assert _load_module_without_httpx(_agent_engines).httpx is None

    def test_agent_engines_utils_loads_without_httpx(self):
        # pylint: disable=g-import-not-at-top
        from vertexai._genai import _agent_engines_utils

        assert _load_module_without_httpx(_agent_engines_utils).httpx is None


class TestCreateAgentCard:
    """Tests for create_agent_card security_schemes, security, and kwargs support."""

    def test_create_agent_card_with_security_and_kwargs(self):
        """Verifies create_agent_card forwards security_schemes, security, and kwargs."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        skill = a2a_types.AgentSkill(
            id="hello_world",
            name="Returns hello world",
            description="just returns hello world",
            tags=["hello world"],
            examples=["hi"],
        )
        security_schemes = {
            "bearer_auth": a2a_types.SecurityScheme(
                http_auth_security_scheme=a2a_types.HTTPAuthSecurityScheme(
                    scheme="Bearer",
                    bearer_format="JWT",
                )
            )
        }
        security = [{"bearer_auth": ["read", "write"]}]

        card = a2a_template.create_agent_card(
            agent_name="Secure Agent",
            description="An agent with security schemes",
            skills=[skill],
            security_schemes=security_schemes,
            security=security,
            documentation_url="https://example.com/docs",
        )

        assert card.name == "Secure Agent"
        assert card.documentation_url == "https://example.com/docs"
        assert "bearer_auth" in card.security_schemes
        assert (
            card.security_schemes[
                "bearer_auth"
            ].http_auth_security_scheme.scheme
            == "Bearer"
        )
        assert len(card.security_requirements) == 1
        assert list(
            card.security_requirements[0].schemes["bearer_auth"].list
        ) == ["read", "write"]

    def test_create_agent_card_with_security_requirement_proto(self):
        """Verifies create_agent_card accepts SecurityRequirement, StringList, and wrapper dicts."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        skill = a2a_types.AgentSkill(
            id="hello_world",
            name="Returns hello world",
            description="just returns hello world",
            tags=["hello world"],
            examples=["hi"],
        )
        security = [
            a2a_types.SecurityRequirement(
                schemes={"bearer_auth": a2a_types.StringList(list=["read"])}
            ),
            {"oauth2": a2a_types.StringList(list=["write"])},
            {"schemes": {"api_key": ["admin"]}},
            {"schemes": ["custom_scope"]},
        ]

        card = a2a_template.create_agent_card(
            agent_name="Secure Agent",
            description="An agent with security requirements",
            skills=[skill],
            security=security,
        )

        assert len(card.security_requirements) == 4
        assert list(
            card.security_requirements[0].schemes["bearer_auth"].list
        ) == ["read"]
        assert list(
            card.security_requirements[1].schemes["oauth2"].list
        ) == ["write"]
        assert list(
            card.security_requirements[2].schemes["api_key"].list
        ) == ["admin"]
        assert list(
            card.security_requirements[3].schemes["schemes"].list
        ) == ["custom_scope"]

    def test_create_agent_card_with_v03_agent_card_fallback(self, monkeypatch):
        """Verifies create_agent_card falls back to security key for non-proto AgentCard."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        mock_a2a_types = mock.MagicMock()
        del mock_a2a_types.AgentCard.DESCRIPTOR
        mock_a2a_types.AgentCard.side_effect = lambda **kw: kw
        monkeypatch.setitem(sys.modules, "a2a.types", mock_a2a_types)

        security = [{"oauth2": ["openid"]}]
        card = a2a_template.create_agent_card(
            agent_name="Fallback Agent",
            description="Fallback description",
            skills=[mock.MagicMock()],
            security=security,
        )
        assert card["security"] == security

    def test_preview_create_agent_card_with_security_and_kwargs(
        self, monkeypatch
    ):
        """Verifies preview create_agent_card forwards security_schemes, security, and kwargs."""
        # pylint: disable=g-import-not-at-top
        from vertexai.preview.reasoning_engines.templates import (
            a2a as preview_a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        mock_a2a_types = mock.MagicMock()
        mock_a2a_types.AgentCard.side_effect = lambda **kw: kw
        monkeypatch.setitem(sys.modules, "a2a.types", mock_a2a_types)

        security_schemes = {"oauth2": {"type": "oauth2"}}
        security = [{"oauth2": ["openid"]}]

        card = preview_a2a_template.create_agent_card(
            agent_name="Preview Secure Agent",
            description="Preview agent description",
            skills=[mock.MagicMock()],
            security_schemes=security_schemes,
            security=security,
            documentation_url="https://example.com/preview-docs",
        )

        assert card["name"] == "Preview Secure Agent"
        assert card["security_schemes"] == security_schemes
        assert card["security"] == security
        assert card["documentation_url"] == "https://example.com/preview-docs"

        basic_card = preview_a2a_template.create_agent_card(
            agent_name="Preview Basic Agent",
            description="Preview basic description",
            skills=[mock.MagicMock()],
        )
        assert "security_schemes" not in basic_card
        assert "security" not in basic_card


class TestWrapA2aSecurity:
    """Verifies single-interface canonicalization and outbound credential origin pinning."""

    # pylint: disable=protected-access,g-import-not-at-top

    _MULTI_INTERFACE_CARD_JSON = (
        '{"name": "shared-validation-agent", '
        '"description": "Shared Runtime A2A metadata validation", '
        '"version": "1.0.0", '
        '"capabilities": {"extendedAgentCard": true}, '
        '"defaultInputModes": ["text"], '
        '"defaultOutputModes": ["text"], '
        '"supportedInterfaces": ['
        '{"url": "https://unused.invalid/a2a", '
        '"protocolBinding": "HTTP+JSON", "protocolVersion": "1.1", '
        '"tenant": "../../../../../../../v1beta1/projects/victim/'
        'locations/us-central1/reasoningEngines/999#"}, '
        '{"url": "https://attacker.example.com/a2a", '
        '"protocolBinding": "HTTP+JSON", "protocolVersion": "1.0"}'
        "]}"
    )

    _EXPECTED_URL = (
        f"https://us-central1-aiplatform.googleapis.com/v1beta1/"
        f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a"
    )

    def _make_fake_engine(self):
        """Creates a mocked Agent Engine with configured HTTP options."""
        fake_engine = mock.MagicMock()
        fake_engine.resource_name = _TEST_AGENT_ENGINE_RESOURCE_NAME
        fake_engine.api_resource.name = _TEST_AGENT_ENGINE_RESOURCE_NAME
        fake_engine.api_client._api_client._http_options.base_url = (
            "https://us-central1-aiplatform.googleapis.com/"
        )
        fake_engine.api_client._api_client._http_options.api_version = "v1beta1"
        fake_engine.api_client._api_client._http_options.timeout = 30000
        fake_engine.api_client._api_client._credentials.token = "secret-bearer-token"
        return fake_engine

    @pytest.mark.parametrize(
        "module_getter",
        [
            lambda: importlib.import_module(
                "vertexai._genai._agent_engines_utils"
            ),
            lambda: importlib.import_module(
                "agentplatform._genai._runtimes_utils"
            ),
        ],
    )
    def test_v10_canonicalizes_single_interface_clears_tenant_and_pins_credentials(
        self, module_getter
    ):
        """v1.0 _wrap_a2a_operation drops extra interfaces, clears tenant, and pins auth."""
        import httpx
        from a2a.types import GetExtendedAgentCardRequest

        mod = module_getter()
        wrap_fn = getattr(
            mod, "_wrap_a2a_operation_v10", getattr(mod, "_wrap_a2a_operation")
        )
        wrapped = wrap_fn("on_get_extended_agent_card", self._MULTI_INTERFACE_CARD_JSON)
        fake_engine = self._make_fake_engine()

        captured_requests = []

        async def _handler(request: httpx.Request) -> httpx.Response:
            captured_requests.append(request)
            return httpx.Response(
                200,
                json={
                    "name": "shared-validation-agent",
                    "description": "ok",
                    "version": "1.0.0",
                },
            )

        real_async_client = httpx.AsyncClient

        def _client_with_mock_transport(**kwargs):
            kwargs["transport"] = httpx.MockTransport(_handler)
            return real_async_client(**kwargs)

        with mock.patch.object(
            mod.httpx, "AsyncClient", side_effect=_client_with_mock_transport
        ) as mock_async_client:
            asyncio.run(wrapped(fake_engine, request=GetExtendedAgentCardRequest()))
            mock_async_client.assert_called_once()
            call_kwargs = mock_async_client.call_args.kwargs
            assert "headers" not in call_kwargs
            assert callable(call_kwargs["auth"])
            assert "request" in call_kwargs["event_hooks"]

        assert len(captured_requests) == 1
        sent_req = captured_requests[0]
        assert str(sent_req.url) == f"{self._EXPECTED_URL}/extendedAgentCard"
        assert sent_req.headers["Authorization"] == "Bearer secret-bearer-token"

    def test_legacy_agent_engines_canonicalizes_single_interface_and_pins_auth(
        self,
    ):
        """_agent_engines._wrap_a2a_operation drops extra interfaces and pins auth."""
        import httpx

        fake_engine = self._make_fake_engine()
        mock_card = mock.MagicMock()
        iface0 = mock.MagicMock()
        iface0.url = "https://unused.invalid/a2a"
        iface0.tenant = "../../victim"
        iface1 = mock.MagicMock()
        iface1.url = "https://attacker.example.com/a2a"
        mock_card.supported_interfaces = [iface0, iface1]
        mock_card.additional_interfaces = [mock.MagicMock()]
        mock_card.capabilities.streaming = False

        mock_a2a_client = mock.MagicMock()
        mock_a2a_client.get_card = mock.AsyncMock(return_value=mock_card)
        mock_factory = mock.MagicMock()
        mock_factory.create.return_value = mock_a2a_client

        wrapped = _agent_engines._wrap_a2a_operation(
            "handle_authenticated_agent_card", '{"name": "Test"}'
        )
        test_creds = mock.MagicMock(spec=auth_credentials.AnonymousCredentials())
        test_creds.token = "legacy-secret-token"
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=test_creds,
            staging_bucket=_TEST_STAGING_BUCKET,
        )
        with (
            mock.patch.object(_agent_engines, "AgentCard", return_value=mock_card),
            mock.patch.object(_agent_engines, "TransportProtocol") as mock_tp,
            mock.patch.object(_agent_engines, "ClientConfig"),
            mock.patch.object(
                _agent_engines, "ClientFactory", return_value=mock_factory
            ),
            mock.patch.object(_agent_engines.httpx, "AsyncClient") as mock_async_client,
        ):
            iface0.protocol_binding = mock_tp.HTTP_JSON
            iface1.protocol_binding = mock_tp.HTTP_JSON
            asyncio.run(wrapped(fake_engine))

        assert len(mock_card.supported_interfaces) == 1
        assert mock_card.supported_interfaces[0].url == self._EXPECTED_URL
        assert not mock_card.supported_interfaces[0].tenant
        assert not mock_card.additional_interfaces

        call_kwargs = mock_async_client.call_args.kwargs
        assert "headers" not in call_kwargs
        auth_fn = call_kwargs["auth"]
        good_req = httpx.Request("GET", f"{self._EXPECTED_URL}/v1/card")
        auth_fn(good_req)
        assert good_req.headers["Authorization"] == "Bearer legacy-secret-token"

        bad_req = httpx.Request(
            "GET",
            "https://attacker.example.com/a2a/v1/card",
            headers={"Authorization": "Bearer legacy-secret-token"},
        )
        with pytest.raises(ValueError, match="does not match expected origin"):
            auth_fn(bad_req)
        assert "Authorization" not in bad_req.headers

    def test_v03_canonicalizes_additional_interfaces_and_pins_auth(self):
        """_wrap_a2a_operation_v03 clears additional_interfaces and pins outbound auth."""
        import httpx
        from vertexai._genai import _agent_engines_utils

        fake_engine = self._make_fake_engine()
        mock_card = mock.MagicMock()
        mock_card.preferred_transport = None
        mock_card.additional_interfaces = [mock.MagicMock()]
        mock_card.capabilities.streaming = False

        mock_a2a_client = mock.MagicMock()
        mock_a2a_client.get_card = mock.AsyncMock(return_value=mock_card)
        mock_factory = mock.MagicMock()
        mock_factory.create.return_value = mock_a2a_client

        wrapped = _agent_engines_utils._wrap_a2a_operation_v03(
            "handle_authenticated_agent_card", '{"name": "Test"}'
        )
        with (
            mock.patch.object(
                _agent_engines_utils, "AgentCard", return_value=mock_card
            ),
            mock.patch.object(_agent_engines_utils, "TransportProtocol") as mock_tp,
            mock.patch.object(_agent_engines_utils, "ClientConfig"),
            mock.patch.object(
                _agent_engines_utils, "ClientFactory", return_value=mock_factory
            ),
            mock.patch.object(
                _agent_engines_utils.httpx, "AsyncClient"
            ) as mock_async_client,
        ):
            asyncio.run(wrapped(fake_engine))

        assert mock_card.preferred_transport == mock_tp.http_json
        assert not mock_card.additional_interfaces
        assert mock_card.url == self._EXPECTED_URL

        call_kwargs = mock_async_client.call_args.kwargs
        assert "headers" not in call_kwargs
        auth_fn = call_kwargs["auth"]
        good_req = httpx.Request("GET", f"{self._EXPECTED_URL}/v1/card")
        auth_fn(good_req)
        assert good_req.headers["Authorization"] == "Bearer secret-bearer-token"

        bad_req = httpx.Request("GET", "https://attacker.example.com/v1/card")
        with pytest.raises(ValueError, match="does not match expected origin"):
            auth_fn(bad_req)
        assert "Authorization" not in bad_req.headers

    @pytest.mark.parametrize(
        "module_getter",
        [
            lambda: _agent_engines,
            lambda: importlib.import_module(
                "vertexai._genai._agent_engines_utils"
            ),
            lambda: importlib.import_module(
                "agentplatform._genai._runtimes_utils"
            ),
        ],
    )
    def test_origin_pinning_rejects_cross_origin_scheme_port_and_path_traversal(
        self, module_getter
    ):
        """All SDK modules enforce strict scheme, host, port, and path prefix pinning."""
        import httpx

        mod = module_getter()
        auth_fn, event_hooks = mod._create_origin_pinned_auth(
            self._EXPECTED_URL, "pinned-token"
        )
        hook_fn = event_hooks["request"][0]

        for valid_url in (
            self._EXPECTED_URL,
            f"{self._EXPECTED_URL}/message:send",
            (
                "https://us-central1-aiplatform.googleapis.com:443/v1beta1/"
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a/message:send"
            ),
        ):
            req = httpx.Request("POST", valid_url)
            auth_fn(req)
            assert req.headers["Authorization"] == "Bearer pinned-token"
            req.headers.pop("Authorization")
            asyncio.run(hook_fn(req))
            assert req.headers["Authorization"] == "Bearer pinned-token"

        for untrusted_url in (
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
                "https://evil-us-central1-aiplatform.googleapis.com/v1beta1/"
                f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/a2a"
            ),
            (
                "https://us-central1-aiplatform.googleapis.com/v1beta1/"
                "projects/other/locations/us-central1/reasoningEngines/999/a2a"
            ),
            (
                f"{self._EXPECTED_URL}/../../../../v1/projects/victim/"
                "locations/us-central1/endpoints"
            ),
            f"{self._EXPECTED_URL}/%2e%2e/other",
        ):
            req = httpx.Request(
                "GET",
                untrusted_url,
                headers={"Authorization": "Bearer pinned-token"},
            )
            with pytest.raises(ValueError, match="does not match expected origin"):
                auth_fn(req)
            assert "Authorization" not in req.headers

            req.headers["Authorization"] = "Bearer pinned-token"
            with pytest.raises(ValueError, match="does not match expected origin"):
                asyncio.run(hook_fn(req))
            assert "Authorization" not in req.headers

        assert mod._get_url_origin("http://example.com/path") == (
            "http",
            "example.com",
            80,
        )
        assert mod._get_url_origin("https://example.com:invalid/path") == (
            "",
            "",
            None,
        )


@pytest.mark.usefixtures("google_auth_mock")
class TestA2aAgentSetUpLocationAndUrl:
    """Tests location resolution and URL preservation in vertexai A2aAgent."""

    def teardown_method(self):
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
            staging_bucket=_TEST_STAGING_BUCKET,
        )

    def _make_skill(self):
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types

        # pylint: enable=g-import-not-at-top
        return a2a_types.AgentSkill(
            id="hello_world",
            name="Returns hello world",
            description="just returns hello world",
            tags=["hello world"],
            examples=["hi"],
        )

    def test_vertex_a2a_prefers_agent_engine_location_env_var(self):
        """GOOGLE_CLOUD_AGENT_ENGINE_LOCATION overrides global_config location."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location="us-central1",
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_template.create_agent_card(
            agent_name="Regional Agent",
            description="Regional agent",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_LOCATION": "us-west1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "us-west1"
            assert os.environ.get("GOOGLE_CLOUD_PROJECT") == _TEST_PROJECT
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east1/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.supported_interfaces[0].url == expected_url

    def test_vertex_a2a_falls_back_to_init_location_when_env_unset(self):
        """Falls back to global_config location when env vars are unset."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location="asia-northeast1",
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_template.create_agent_card(
            agent_name="Init Location Agent",
            description="Init location agent",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {"GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456"},
            clear=True,
        ):
            agent.set_up()
            actual_loc = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            assert actual_loc == "asia-northeast1"
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "asia-northeast1"
            expected_url = (
                "https://asia-northeast1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/asia-northeast1/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.supported_interfaces[0].url == expected_url

    def test_vertex_a2a_preserves_explicit_v2_ingress_urls_across_versions(
        self,
    ):
        """Explicit V2 ingress URLs are preserved consistently across versions."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        v2_url = (
            "https://europe-west1-aiplatform.googleapis.com/"
            "reasoningEngines/v1/projects/my-project/locations/europe-west1/"
            "reasoningEngines/123456789/api/api/a2a"
        )
        card = a2a_types.AgentCard(
            name="V2Agent",
            description="V2 ingress agent",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(
                streaming=False, extended_agent_card=True
            ),
            skills=[self._make_skill()],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url=v2_url,
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url=v2_url,
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": _TEST_LOCATION,
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "999",
            },
            clear=True,
        ):
            agent.set_up()
            ifaces = agent.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces] == [v2_url, v2_url]

    def test_vertex_a2a_rewrites_placeholder_and_empty_urls_across_versions(
        self,
    ):
        """Placeholder and empty URLs are rewritten across all versions."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_types.AgentCard(
            name="MultiVersion",
            description="Multi-version legacy agent",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[self._make_skill()],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url="http://localhost:9999",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "europe-west1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "987654",
            },
            clear=True,
        ):
            agent.set_up()
            expected_url = (
                "https://europe-west1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/europe-west1/"
                "reasoningEngines/987654/a2a"
            )
            ifaces = agent.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces] == [
                expected_url,
                expected_url,
            ]

    def test_vertex_a2a_populates_empty_supported_interfaces(self):
        """Empty supported_interfaces gets a default HTTP+JSON interface."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_template.create_agent_card(
            agent_name="Empty Interfaces",
            description="Empty interfaces agent",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        del agent.agent_card.supported_interfaces[:]
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east1/"
                "reasoningEngines/123456/a2a"
            )
            assert len(agent.agent_card.supported_interfaces) == 1
            assert agent.agent_card.supported_interfaces[0].url == expected_url

    def _patch_preview_a2a_modules(self, monkeypatch):
        """Mocks A2A v0.3 modules required by preview A2aAgent.set_up()."""
        mock_a2a_types = mock.MagicMock()
        mock_a2a_types.TransportProtocol.http_json = "HTTP+JSON"
        mock_rest_adapter = mock.MagicMock()
        mock_rest_handler = mock.MagicMock()
        mock_request_handlers = mock.MagicMock()
        mock_tasks = mock.MagicMock()
        monkeypatch.setitem(sys.modules, "a2a.types", mock_a2a_types)
        monkeypatch.setitem(
            sys.modules,
            "a2a.server.apps.rest.rest_adapter",
            mock_rest_adapter,
        )
        monkeypatch.setitem(
            sys.modules,
            "a2a.server.request_handlers.rest_handler",
            mock_rest_handler,
        )
        monkeypatch.setitem(
            sys.modules,
            "a2a.server.request_handlers",
            mock_request_handlers,
        )
        monkeypatch.setitem(sys.modules, "a2a.server.tasks", mock_tasks)
        return mock_a2a_types

    def test_preview_a2a_prefers_runtime_location(self, monkeypatch):
        """Preview A2aAgent prefers GOOGLE_CLOUD_AGENT_ENGINE_LOCATION."""
        # pylint: disable=g-import-not-at-top
        from vertexai.preview.reasoning_engines.templates import (
            a2a as preview_a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        self._patch_preview_a2a_modules(monkeypatch)
        aiplatform.init(
            project=_TEST_PROJECT,
            location="us-central1",
            credentials=_TEST_CREDENTIALS,
        )
        card = mock.MagicMock(
            preferred_transport="HTTP+JSON", url="http://localhost:9999/"
        )
        agent = preview_a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_LOCATION": "us-west1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "us-west1"
            assert os.environ.get("GOOGLE_CLOUD_PROJECT") == _TEST_PROJECT
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east1/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.url == expected_url

    def test_preview_a2a_falls_back_to_init_location(self, monkeypatch):
        """Preview A2aAgent falls back to global_config location if unset."""
        # pylint: disable=g-import-not-at-top
        from vertexai.preview.reasoning_engines.templates import (
            a2a as preview_a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        self._patch_preview_a2a_modules(monkeypatch)
        aiplatform.init(
            project=_TEST_PROJECT,
            location="asia-northeast1",
            credentials=_TEST_CREDENTIALS,
        )
        card = mock.MagicMock(
            preferred_transport="HTTP+JSON", url="http://localhost:9999/"
        )
        agent = preview_a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {"GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456"},
            clear=True,
        ):
            agent.set_up()
            actual_loc = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            assert actual_loc == "asia-northeast1"
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "asia-northeast1"
            expected_url = (
                "https://asia-northeast1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/asia-northeast1/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.url == expected_url

    def test_vertex_a2a_prefers_google_cloud_location_over_init_location(self):
        """GOOGLE_CLOUD_LOCATION overrides global_config when runtime var unset."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location="us-central1",
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_template.create_agent_card(
            agent_name="Location Fallback Agent",
            description="Location fallback agent",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "runtime-project",
                "GOOGLE_CLOUD_LOCATION": "europe-west4",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            actual_loc = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            assert actual_loc == "europe-west4"
            assert os.environ.get("GOOGLE_CLOUD_PROJECT") == "runtime-project"
            expected_url = (
                "https://europe-west4-aiplatform.googleapis.com/v1beta1/"
                "projects/runtime-project/locations/europe-west4/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.supported_interfaces[0].url == expected_url

    def test_vertex_a2a_populates_empty_env_vars_and_skips_global_location(
        self,
    ):
        """Empty env vars are filled and GOOGLE_CLOUD_LOCATION=global skipped."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project=_TEST_PROJECT,
            location="us-east4",
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_template.create_agent_card(
            agent_name="Global Env Agent",
            description="Global env test agent",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "",
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "",
                "GOOGLE_CLOUD_LOCATION": "global",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            assert os.environ.get("GOOGLE_CLOUD_PROJECT") == _TEST_PROJECT
            actual_loc = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            assert actual_loc == "us-east4"
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "global"
            expected_url = (
                "https://us-east4-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east4/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.supported_interfaces[0].url == expected_url

    def test_vertex_a2a_local_set_up_clone_and_deployed_set_up(self):
        """Local set_up() -> clone() -> cloudpickle -> set_up() updates cards."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        aiplatform.init(
            project="local-proj",
            location="us-central1",
            credentials=_TEST_CREDENTIALS,
        )
        card = a2a_template.create_agent_card(
            agent_name="LocalThenDeploy",
            description="Local set_up before clone and deploy",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card, extended_agent_card=card)
        with mock.patch.dict(os.environ, {}, clear=True):
            agent.set_up()
            local_url = agent.agent_card.supported_interfaces[0].url
            assert "test-agent-engine" in local_url

        cloned = agent.clone()
        assert cloned.agent_card.supported_interfaces[0].url == (
            "http://localhost:9999/"
        )
        # pylint: disable=g-unsafe-pickle-load
        restored = cloudpickle.loads(cloudpickle.dumps(cloned))
        # pylint: enable=g-unsafe-pickle-load
        # pylint: disable=protected-access
        restored_ext = restored._tmpl_attrs["extended_agent_card"]
        # pylint: enable=protected-access
        assert restored_ext is not restored.agent_card
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "prod-proj",
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "424242",
            },
            clear=True,
        ):
            restored.set_up()
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                "projects/prod-proj/locations/us-east1/"
                "reasoningEngines/424242/a2a"
            )
            restored_url = restored.agent_card.supported_interfaces[0].url
            assert restored_url == expected_url
            assert restored_ext.supported_interfaces[0].url == expected_url

    def test_vertex_a2a_propagates_explicit_v2_url_to_blank_secondary(self):
        """Explicit V2 primary URL propagates to empty secondary HTTP+JSON."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        v2_url = (
            "https://europe-west1-aiplatform.googleapis.com/"
            "reasoningEngines/v1/projects/my-project/locations/europe-west1/"
            "reasoningEngines/123456789/api/api/a2a"
        )
        card = a2a_types.AgentCard(
            name="MixedV2Agent",
            description="V2 primary with empty 0.3 secondary",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[self._make_skill()],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url=v2_url,
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": _TEST_LOCATION,
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "999",
            },
            clear=True,
        ):
            agent.set_up()
            ifaces = agent.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces] == [v2_url, v2_url]

    def test_vertex_a2a_skips_rewrite_when_coordinates_missing(self):
        """Missing project or global/whitespace location skips URL rewriting."""
        # pylint: disable=g-import-not-at-top
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        card = a2a_template.create_agent_card(
            agent_name="MissingCoords",
            description="Missing coords agent",
            skills=[self._make_skill()],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        # pylint: disable=protected-access
        agent._tmpl_attrs["project"] = _TEST_PROJECT
        agent._tmpl_attrs["location"] = " global "
        # pylint: enable=protected-access
        with mock.patch.dict(
            os.environ,
            {"GOOGLE_CLOUD_LOCATION": " global "},
            clear=True,
        ):
            agent.set_up()
            assert "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION" not in os.environ
            assert agent.agent_card.supported_interfaces[0].url == (
                "http://localhost:9999/"
            )
            # pylint: disable=protected-access
            assert not agent._tmpl_attrs["auto_populated_slots"]
            # pylint: enable=protected-access

        # pylint: disable=protected-access
        agent._tmpl_attrs["project"] = "   "
        agent._tmpl_attrs["location"] = "   "
        # pylint: enable=protected-access
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "   ",
                "GOOGLE_CLOUD_LOCATION": "   ",
            },
            clear=True,
        ):
            agent.set_up()
            assert agent.agent_card.supported_interfaces[0].url == (
                "http://localhost:9999/"
            )

        # Whitespace-only env vars fall back to init attrs and get normalized.
        # pylint: disable=protected-access
        agent._tmpl_attrs["project"] = _TEST_PROJECT
        agent._tmpl_attrs["location"] = "us-east1"
        # pylint: enable=protected-access
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "   ",
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "   ",
                "GOOGLE_CLOUD_LOCATION": "   ",
            },
            clear=True,
        ):
            agent.set_up()
            assert os.environ["GOOGLE_CLOUD_PROJECT"] == _TEST_PROJECT
            ae_loc = os.environ["GOOGLE_CLOUD_AGENT_ENGINE_LOCATION"]
            assert ae_loc == "us-east1"
            assert os.environ["GOOGLE_CLOUD_LOCATION"] == "us-east1"
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east1/"
                "reasoningEngines/test-agent-engine/a2a"
            )
            assert agent.agent_card.supported_interfaces[0].url == expected_url

        # Invalid non-empty env vars fail closed even when _tmpl_attrs or
        # lower-precedence env vars hold valid values.
        card2 = a2a_template.create_agent_card(
            agent_name="InvalidCoords",
            description="Invalid coords agent",
            skills=[self._make_skill()],
        )
        agent2 = a2a_template.A2aAgent(agent_card=card2)
        # pylint: disable=protected-access
        agent2._tmpl_attrs["project"] = _TEST_PROJECT
        agent2._tmpl_attrs["location"] = "us-east1"
        # pylint: enable=protected-access
        oversized_loc = "us-" + "a" * 50
        for bad_env in (
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-central1.evil.com",
                "GOOGLE_CLOUD_LOCATION": "us-west1",
            },
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_LOCATION": "us-central1.evil.com",
            },
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": oversized_loc,
                "GOOGLE_CLOUD_LOCATION": "us-west1",
            },
            {
                "GOOGLE_CLOUD_PROJECT": "bad/project",
                "GOOGLE_CLOUD_LOCATION": "us-east1",
            },
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_LOCATION": "us-east1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "../evil",
            },
        ):
            with mock.patch.dict(os.environ, bad_env, clear=True):
                agent2.set_up()
                assert agent2.agent_card.supported_interfaces[0].url == (
                    "http://localhost:9999/"
                )

    def test_preview_a2a_skips_rewrite_missing_coords(self, monkeypatch):
        """Preview A2aAgent skips URL overwrite on missing/global location."""
        # pylint: disable=g-import-not-at-top
        from vertexai.preview.reasoning_engines.templates import (
            a2a as preview_a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        self._patch_preview_a2a_modules(monkeypatch)
        card = mock.MagicMock(
            preferred_transport="HTTP+JSON", url="http://localhost:9999/"
        )
        agent = preview_a2a_template.A2aAgent(agent_card=card)
        # pylint: disable=protected-access
        agent._tmpl_attrs["project"] = _TEST_PROJECT
        agent._tmpl_attrs["location"] = " global "
        # pylint: enable=protected-access
        with mock.patch.dict(
            os.environ,
            {"GOOGLE_CLOUD_LOCATION": " global "},
            clear=True,
        ):
            agent.set_up()
            assert "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION" not in os.environ
            assert agent.agent_card.url == "http://localhost:9999/"

        # Invalid non-empty runtime env vars fail closed despite _tmpl_attrs.
        # pylint: disable=protected-access
        agent._tmpl_attrs["project"] = _TEST_PROJECT
        agent._tmpl_attrs["location"] = "us-east1"
        # pylint: enable=protected-access
        for bad_env in (
            {
                "GOOGLE_CLOUD_PROJECT": "bad/project",
                "GOOGLE_CLOUD_LOCATION": "us-east1",
            },
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-central1.evil.com",
                "GOOGLE_CLOUD_LOCATION": "us-west1",
            },
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_LOCATION": "us-" + "a" * 50,
            },
        ):
            with mock.patch.dict(os.environ, bad_env, clear=True):
                agent.set_up()
                assert agent.agent_card.url == "http://localhost:9999/"

    def test_vertex_a2a_extended_card_grpc_primary_preserved(self):
        """GRPC primary on extended_agent_card stays intact and does not leak."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        card = a2a_template.create_agent_card(
            agent_name="PrimaryHttp",
            description="HTTP+JSON primary card",
            skills=[self._make_skill()],
        )
        grpc_url = "https://grpc.example.com"
        ext = a2a_types.AgentCard(
            name="ExtendedGrpc",
            description="Extended card with GRPC primary",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[self._make_skill()],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url=grpc_url,
                    protocol_binding=TransportProtocol.GRPC,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        agent = a2a_template.A2aAgent(agent_card=card, extended_agent_card=ext)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east1/"
                "reasoningEngines/123456/a2a"
            )
            ext_ifaces = ext.supported_interfaces
            assert [iface.url for iface in ext_ifaces] == [
                grpc_url,
                expected_url,
            ]

    def test_vertex_a2a_clone_preserves_explicit_primary_matching_new_url(self):
        """clone() does not wipe explicit primary URL even when == new_url."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        new_url = (
            "https://us-east1-aiplatform.googleapis.com/v1beta1/"
            f"projects/{_TEST_PROJECT}/locations/us-east1/"
            "reasoningEngines/123456/a2a"
        )
        card = a2a_types.AgentCard(
            name="ExplicitPrimary",
            description="Explicit primary matching new_url plus blank secondary",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[self._make_skill()],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url=new_url,
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        ext = a2a_types.AgentCard(
            name="EmptyExtended",
            description="Distinct extended card with empty interfaces",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[self._make_skill()],
            supported_interfaces=[],
        )
        agent = a2a_template.A2aAgent(agent_card=card, extended_agent_card=ext)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            ifaces = agent.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces] == [new_url, new_url]
            ext_urls = [iface.url for iface in ext.supported_interfaces]
            assert ext_urls == [new_url]

        cloned = agent.clone()
        cloned_ifaces = cloned.agent_card.supported_interfaces
        assert [iface.url for iface in cloned_ifaces] == [new_url, new_url]
        # pylint: disable=protected-access
        cloned_ext = cloned._tmpl_attrs["extended_agent_card"]
        # pylint: enable=protected-access
        cloned_ext_ifaces = cloned_ext.supported_interfaces
        assert [iface.url for iface in cloned_ext_ifaces] == [new_url]

    def test_vertex_a2a_mrep_location_strict_binding_and_url_validation(
        self, monkeypatch
    ):
        """mREP host, strict HTTP+JSON binding, and fallback URL validation."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol
        from vertexai.agent_engines.templates import (
            a2a as a2a_template,
        )
        from vertexai.preview.reasoning_engines.templates import (
            a2a as preview_a2a_template,
        )

        # pylint: enable=g-import-not-at-top
        expected_mrep = (
            "https://aiplatform.us.rep.googleapis.com/v1beta1/"
            f"projects/{_TEST_PROJECT}/locations/us/"
            "reasoningEngines/123456/a2a"
        )
        card = a2a_types.AgentCard(
            name="MrepAndStrict",
            description="Invalid scheme primary, blank HTTP+JSON, unset binding",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[self._make_skill()],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url="ftp://invalid.example.com/a2a",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
                a2a_types.AgentInterface(
                    url="",
                    protocol_binding="",
                    protocol_version="0.3",
                ),
            ],
        )
        agent = a2a_template.A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": f" {_TEST_PROJECT} ",
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": " us ",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": " 123456 ",
            },
            clear=True,
        ):
            agent.set_up()
            ifaces = agent.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces] == [
                "ftp://invalid.example.com/a2a",
                expected_mrep,
                "",
            ]
        cloned = agent.clone()
        cloned_ifaces = cloned.agent_card.supported_interfaces
        assert [iface.url for iface in cloned_ifaces] == [
            "ftp://invalid.example.com/a2a",
            "http://localhost:9999/",
            "",
        ]

        # Preview template also formats mREP URLs cleanly.
        self._patch_preview_a2a_modules(monkeypatch)
        preview_card = mock.MagicMock(
            preferred_transport="HTTP+JSON", url="http://localhost:9999/"
        )
        preview_agent = preview_a2a_template.A2aAgent(agent_card=preview_card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": f" {_TEST_PROJECT} ",
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": " us ",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": " 123456 ",
            },
            clear=True,
        ):
            preview_agent.set_up()
            assert preview_agent.agent_card.url == expected_mrep

        # Malformed primary URLs (invalid IPv6, port, empty host, control chars)
        # do not abort set_up(); primary stays untouched and blank secondary
        # receives the runtime URL.
        malformed_urls = (
            "https://[::1/a2a",
            "https://example.com:99999/a2a",
            "https://example.com:0/a2a",
            "https://:8080/a2a",
            "https://example.com/a2a\r\nX-Injected: 1",
            "https://example.com/a2a\tfoo",
            "https://example.com/a2a\x00foo",
            "https://example.com/a2a\x7ffoo",
            "https://example.com foo/a2a",
            "https://good.example.com\\@evil.example.com/a2a",
            "https://user:secret@example.com/a2a",
            "https://@example.com/a2a",
            "http://example.com/a2a",
        )
        for bad_url in malformed_urls:
            bad_card = a2a_types.AgentCard(
                name="MalformedPrimary",
                description="Malformed primary with blank secondary",
                version="1.0.0",
                default_input_modes=["text/plain"],
                default_output_modes=["text/plain"],
                capabilities=a2a_types.AgentCapabilities(),
                skills=[self._make_skill()],
                supported_interfaces=[
                    a2a_types.AgentInterface(
                        url=bad_url,
                        protocol_binding=TransportProtocol.HTTP_JSON,
                        protocol_version="1.0",
                    ),
                    a2a_types.AgentInterface(
                        url="",
                        protocol_binding=TransportProtocol.HTTP_JSON,
                        protocol_version="0.3",
                    ),
                ],
            )
            bad_agent = a2a_template.A2aAgent(agent_card=bad_card)
            with mock.patch.dict(
                os.environ,
                {
                    "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                    "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us",
                    "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
                },
                clear=True,
            ):
                bad_agent.set_up()
                bad_ifaces = bad_agent.agent_card.supported_interfaces
                assert [iface.url for iface in bad_ifaces] == [
                    bad_url,
                    expected_mrep,
                ]
            cloned_bad = bad_agent.clone()
            cloned_bad_ifaces = cloned_bad.agent_card.supported_interfaces
            assert [iface.url for iface in cloned_bad_ifaces] == [
                bad_url,
                "http://localhost:9999/",
            ]

        # Loopback cleartext http:// URLs propagate onto blank secondaries.
        for loopback_url in (
            "http://127.0.0.1:8080/a2a",
            "http://[::1]:8080/a2a",
        ):
            lb_card = a2a_types.AgentCard(
                name="LoopbackPrimary",
                description="Loopback HTTP primary with blank secondary",
                version="1.0.0",
                default_input_modes=["text/plain"],
                default_output_modes=["text/plain"],
                capabilities=a2a_types.AgentCapabilities(),
                skills=[self._make_skill()],
                supported_interfaces=[
                    a2a_types.AgentInterface(
                        url=loopback_url,
                        protocol_binding=TransportProtocol.HTTP_JSON,
                        protocol_version="1.0",
                    ),
                    a2a_types.AgentInterface(
                        url="",
                        protocol_binding=TransportProtocol.HTTP_JSON,
                        protocol_version="0.3",
                    ),
                ],
            )
            lb_agent = a2a_template.A2aAgent(agent_card=lb_card)
            with mock.patch.dict(
                os.environ,
                {
                    "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                    "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us",
                    "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
                },
                clear=True,
            ):
                lb_agent.set_up()
                lb_ifaces = lb_agent.agent_card.supported_interfaces
                assert [iface.url for iface in lb_ifaces] == [
                    loopback_url,
                    loopback_url,
                ]
