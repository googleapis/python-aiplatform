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

# pylint: disable=protected-access,bad-continuation

import importlib
from unittest import mock

from google.cloud import aiplatform
import vertexai
from agentplatform._genai import _runtimes_utils
from google.cloud.aiplatform import initializer
from vertexai._genai import _agent_engines_utils
from vertexai._genai import client as vertexai_client
from vertexai._genai import types as _genai_types
from vertexai.agent_engines.templates import adk
from google.genai import types as genai_types
import pytest


_TEST_PROJECT = "test-project"
_TEST_LOCATION = "us-central1"
_TEST_STAGING_BUCKET = "gs://test-bucket"
_TEST_DISPLAY_NAME = "Agent Engine Display Name"
_TEST_RESOURCE_NAME = (
    f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}/reasoningEngines/123"
)
_TELEMETRY_ENV_VAR = "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"

# The server's list. Every client-side copy has to agree with it, or a name the
# client accepts still fails after the upload.
_SERVER_RESERVED_ENV_VAR_PREFIX = "GOOGLE_CLOUD_AGENT_ENGINE"
_SERVER_RESERVED_X_GOOGLE_ENV_VAR_PREFIX = "X_GOOGLE_"
_SERVER_ALLOWED_RESERVED_PREFIX_ENV_VAR_NAMES = frozenset(
    {
        "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY",
        "GOOGLE_CLOUD_AGENT_ENGINE_RUN_SYNC_IN_THREADPOOL",
    }
)
_SERVER_RESERVED_ENV_VAR_NAMES = frozenset(
    {
        "GOOGLE_CLOUD_QUOTA_PROJECT",
        "GOOGLE_CLOUD_PROJECT",
        "EXTENSION_APP_FILE",
        "PORT",
        "K_SERVICE",
        "K_REVISION",
        "K_CONFIGURATION",
        "GOOGLE_APPLICATION_CREDENTIALS",
    }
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


@pytest.mark.usefixtures("google_auth_mock")
class TestAgentEnginesReservedEnvVars:
    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        with mock.patch.object(vertexai_client, "_CLIENT_WARNING_SHOWN", True):
            self.client = vertexai.Client(
                project=_TEST_PROJECT, location=_TEST_LOCATION
            )
        self.test_agent = CapitalizeEngine()

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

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
    def test_create_agent_engine_with_reserved_env_var(
        self, env_vars, expected_error
    ):
        with mock.patch.object(_agent_engines_utils, "_prepare") as prepare_mock:
            with mock.patch.object(
                self.client.agent_engines._api_client, "request"
            ) as request_mock:
                with pytest.raises(ValueError, match=expected_error):
                    self.client.agent_engines.create(
                        agent=self.test_agent,
                        config=_genai_types.AgentEngineConfig(
                            display_name=_TEST_DISPLAY_NAME,
                            staging_bucket=_TEST_STAGING_BUCKET,
                            env_vars=env_vars,
                        ),
                    )
                prepare_mock.assert_not_called()
                request_mock.assert_not_called()

    def test_update_agent_engine_with_reserved_env_var(self):
        with mock.patch.object(_agent_engines_utils, "_prepare") as prepare_mock:
            with mock.patch.object(
                self.client.agent_engines._api_client, "request"
            ) as request_mock:
                with pytest.raises(ValueError, match="PORT.*is reserved"):
                    self.client.agent_engines.update(
                        name=_TEST_RESOURCE_NAME,
                        agent=self.test_agent,
                        config=_genai_types.AgentEngineConfig(
                            staging_bucket=_TEST_STAGING_BUCKET,
                            env_vars={"PORT": "8080"},
                        ),
                    )
                prepare_mock.assert_not_called()
                request_mock.assert_not_called()

    def test_create_agent_engine_with_non_dict_env_vars(self):
        # A list is not a supported shape here, and must keep raising TypeError
        # from downstream deployment-spec validation rather than being treated
        # as a sequence of names.
        with mock.patch.object(_agent_engines_utils, "_prepare"):
            with pytest.raises(TypeError, match="env_vars must be a dict"):
                self.client.agent_engines.create(
                    agent=self.test_agent,
                    config=_genai_types.AgentEngineConfig(
                        display_name=_TEST_DISPLAY_NAME,
                        staging_bucket=_TEST_STAGING_BUCKET,
                        env_vars=["PORT"],
                    ),
                )


def _make_adk_agent() -> mock.Mock:
    agent = mock.Mock(spec=adk.AdkApp)
    agent.clone = lambda: agent
    agent.register_operations = lambda: {}
    return agent


@pytest.mark.usefixtures("google_auth_mock")
class TestAgentEnginesAdkTelemetryEnvVars:
    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        with mock.patch.object(vertexai_client, "_CLIENT_WARNING_SHOWN", True):
            self.client = vertexai.Client(
                project=_TEST_PROJECT, location=_TEST_LOCATION
            )
        self.test_agent = CapitalizeEngine()
        self.operation = _genai_types.AgentEngineOperation(
            response=_genai_types.ReasoningEngine(name=_TEST_RESOURCE_NAME)
        )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @mock.patch.object(_agent_engines_utils, "_await_operation")
    def test_update_agent_engine_adk_framework_without_env_vars_preserves_env(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = self.operation
        with mock.patch.object(
            self.client.agent_engines._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.agent_engines.update(
                name=_TEST_RESOURCE_NAME,
                config=_genai_types.AgentEngineConfig(
                    display_name=_TEST_DISPLAY_NAME,
                    agent_framework="google-adk",
                    env_vars=None,
                ),
            )
            request_mock.assert_called_once()
            body = request_mock.call_args[0][2]
            update_mask = body["_query"]["updateMask"].split(",")
            assert "spec" not in body
            assert "spec.deployment_spec.env" not in update_mask
            assert "spec.deployment_spec.secret_env" not in update_mask
            assert update_mask == ["display_name"]

    @mock.patch.object(_agent_engines_utils, "_await_operation")
    def test_update_agent_engine_adk_agent_without_env_vars_preserves_env(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = self.operation
        with mock.patch.object(_agent_engines_utils, "_prepare"):
            with mock.patch.object(
                self.client.agent_engines._api_client, "request"
            ) as request_mock:
                request_mock.return_value = genai_types.HttpResponse(body="")
                self.client.agent_engines.update(
                    name=_TEST_RESOURCE_NAME,
                    agent=_make_adk_agent(),
                    config=_genai_types.AgentEngineConfig(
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

    @mock.patch.object(_agent_engines_utils, "_await_operation")
    def test_update_agent_engine_adk_framework_empty_env_vars_clears_env(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = self.operation
        with mock.patch.object(
            self.client.agent_engines._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.agent_engines.update(
                name=_TEST_RESOURCE_NAME,
                config=_genai_types.AgentEngineConfig(
                    agent_framework="google-adk",
                    env_vars={},
                ),
            )
            request_mock.assert_called_once()
            body = request_mock.call_args[0][2]
            update_mask = body["_query"]["updateMask"].split(",")
            assert body["spec"]["deployment_spec"] == {
                "env": [{"name": _TELEMETRY_ENV_VAR, "value": "unspecified"}],
                "secret_env": [],
            }
            assert "spec.deployment_spec.env" in update_mask
            assert "spec.deployment_spec.secret_env" in update_mask

    @mock.patch.object(_agent_engines_utils, "_await_operation")
    def test_update_agent_engine_adk_agent_empty_env_vars_clears_env(
        self, mock_await_operation
    ):
        mock_await_operation.return_value = self.operation
        with mock.patch.object(_agent_engines_utils, "_prepare"):
            with mock.patch.object(
                self.client.agent_engines._api_client, "request"
            ) as request_mock:
                request_mock.return_value = genai_types.HttpResponse(body="")
                self.client.agent_engines.update(
                    name=_TEST_RESOURCE_NAME,
                    agent=_make_adk_agent(),
                    config=_genai_types.AgentEngineConfig(
                        staging_bucket=_TEST_STAGING_BUCKET,
                        env_vars={},
                    ),
                )
                request_mock.assert_called_once()
                body = request_mock.call_args[0][2]
                update_mask = body["_query"]["updateMask"].split(",")
                assert body["spec"]["deployment_spec"] == {
                    "env": [
                        {"name": _TELEMETRY_ENV_VAR, "value": "unspecified"},
                    ],
                    "secret_env": [],
                }
                assert "spec.deployment_spec.env" in update_mask
                assert "spec.deployment_spec.secret_env" in update_mask

    @pytest.mark.parametrize("use_adk_agent", [False, True])
    @mock.patch.object(_agent_engines_utils, "_await_operation")
    def test_create_agent_engine_adk_without_env_vars_injects_telemetry(
        self, mock_await_operation, use_adk_agent
    ):
        mock_await_operation.return_value = self.operation
        agent = _make_adk_agent() if use_adk_agent else self.test_agent
        agent_framework = None if use_adk_agent else "google-adk"
        with mock.patch.object(_agent_engines_utils, "_prepare"):
            with mock.patch.object(
                self.client.agent_engines._api_client, "request"
            ) as request_mock:
                request_mock.return_value = genai_types.HttpResponse(
                    body=f'{{"name": "{_TEST_RESOURCE_NAME}/operations/456"}}'
                )
                self.client.agent_engines.create(
                    agent=agent,
                    config=_genai_types.AgentEngineConfig(
                        display_name=_TEST_DISPLAY_NAME,
                        staging_bucket=_TEST_STAGING_BUCKET,
                        agent_framework=agent_framework,
                        env_vars=None,
                    ),
                )
                request_mock.assert_called_once()
                body = request_mock.call_args[0][2]
                assert body["spec"]["deployment_spec"] == {
                    "env": [
                        {"name": _TELEMETRY_ENV_VAR, "value": "unspecified"},
                    ],
                }


def test_validate_env_var_names_ignores_non_string_entries():
    # Non-string entries must not crash with AttributeError; downstream type
    # validation handles invalid shapes.
    _runtimes_utils._validate_env_var_names_or_raise([123, None, "SAFE_VAR"])


def test_reserved_env_var_names_match_the_server():
    assert (
        _agent_engines_utils._validate_env_var_names_or_raise
        is _runtimes_utils._validate_env_var_names_or_raise
    )
    for module in (_agent_engines_utils, _runtimes_utils):
        assert module._RESERVED_ENV_VAR_PREFIX == _SERVER_RESERVED_ENV_VAR_PREFIX
        assert (
            module._RESERVED_X_GOOGLE_ENV_VAR_PREFIX
            == _SERVER_RESERVED_X_GOOGLE_ENV_VAR_PREFIX
        )
        assert (
            module._ALLOWED_RESERVED_PREFIX_ENV_VAR_NAMES
            == _SERVER_ALLOWED_RESERVED_PREFIX_ENV_VAR_NAMES
        )
        assert module._RESERVED_ENV_VAR_NAMES == _SERVER_RESERVED_ENV_VAR_NAMES
