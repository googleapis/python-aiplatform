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
"""Unit tests for deploy-time default service agent warnings."""

# pylint: disable=protected-access

import asyncio
import importlib
import logging
from unittest import mock

import agentplatform
from google.cloud import aiplatform
import vertexai
from agentplatform._genai import _runtimes_utils
from agentplatform._genai import (
    types as _agentplatform_types,
)
from google.cloud.aiplatform import initializer
from vertexai._genai import _agent_engines_utils
from vertexai._genai import client as vertexai_client
from vertexai._genai import types as _vertexai_types
from google.genai import types as genai_types
import pytest

_TEST_PROJECT = "test-project"
_TEST_LOCATION = "us-central1"
_TEST_DISPLAY_NAME = "Test Agent"
_TEST_CUSTOM_SA = "my-agent@test-project.iam.gserviceaccount.com"
_TEST_RESOURCE_NAME = (
    f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}/reasoningEngines/123"
)
_DEFAULT_SA_SUBSTRING = "gcp-sa-aiplatform-re.iam.gserviceaccount.com"
_TEST_CONTAINER_SPEC = {"image_uri": "gcr.io/test-project/agent:latest"}
_TEST_DEV_CONNECT_SOURCE = {
    "git_repository_link": (
        "projects/test-project/locations/us-central1/connections/c/"
        "gitRepositoryLinks/repo"
    ),
    "revision": "main",
}
_UPDATE_QUALIFIER = "unless a custom `service_account` is already configured"
_CLEAR_QUALIFIER = "unless `identity_type='AGENT_IDENTITY'` is already"
_RUNTIMES_LOGGER = "agentplatform_genai.runtimes"
_AGENT_ENGINES_LOGGER = "vertexai_genai.agentengines"


@pytest.mark.usefixtures("google_auth_mock")
class TestAgentPlatformRuntimesDefaultServiceAgentWarning:
    """Tests deploy-time default service agent warnings in agentplatform."""

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        self.client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @pytest.mark.parametrize(
        "service_account,identity_type",
        [
            (None, None),
            ("", None),
            (None, _agentplatform_types.IdentityType.IDENTITY_TYPE_UNSPECIFIED),
            (None, _agentplatform_types.IdentityType.SERVICE_ACCOUNT),
            (None, "SERVICE_ACCOUNT"),
        ],
    )
    def test_create_config_warns_when_using_default_service_agent(
        self, caplog, service_account, identity_type
    ):
        """Warns when deployed create config falls back to shared SA."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            config = self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
                container_spec=_TEST_CONTAINER_SPEC,
                service_account=service_account,
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
        assert "AGENT_IDENTITY" in caplog.text
        assert "service_account" in caplog.text
        assert "service_account" not in config.get("spec", {})

    def test_create_config_does_not_warn_for_lightweight_create(self, caplog):
        """Does not warn on lightweight create without code/container spec."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    @pytest.mark.parametrize(
        "deploy_kwargs",
        [
            {"container_spec": _TEST_CONTAINER_SPEC},
            {
                "developer_connect_source": _TEST_DEV_CONNECT_SOURCE,
                "image_spec": {},
            },
            {
                "git_source": {"repository_url": "https://example.com/repo.git"},
                "image_spec": {},
            },
            {
                "agent_config_source": {"adk_config": {}},
                "class_methods": [],
            },
        ],
    )
    def test_create_config_warns_on_deploy_source(self, caplog, deploy_kwargs):
        """Warns across non-agent deployment sources using default SA."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
                **deploy_kwargs,
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text

    @pytest.mark.parametrize(
        "service_account,identity_type",
        [
            (_TEST_CUSTOM_SA, None),
            (_TEST_CUSTOM_SA, _agentplatform_types.IdentityType.SERVICE_ACCOUNT),
            (None, _agentplatform_types.IdentityType.AGENT_IDENTITY),
            (None, "AGENT_IDENTITY"),
            (None, "agent_identity"),
        ],
    )
    def test_create_config_does_not_warn_with_explicit_identity(
        self, caplog, service_account, identity_type
    ):
        """Does not warn when custom service_account or AGENT_IDENTITY is set."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            self.client.runtimes._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
                container_spec=_TEST_CONTAINER_SPEC,
                service_account=service_account,
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    def test_update_config_does_not_warn_when_identity_omitted(self, caplog):
        """Does not warn on update when identity fields are omitted."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            self.client.runtimes._create_config(
                mode="update",
                display_name=_TEST_DISPLAY_NAME,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    @pytest.mark.parametrize("mode", ["create", "update"])
    @pytest.mark.parametrize("service_account", [" ", "   ", "\t"])
    def test_whitespace_service_account_raises(self, mode, service_account):
        """Rejects non-empty whitespace-only service_account fail-closed."""
        with pytest.raises(ValueError, match="whitespace-only"):
            self.client.runtimes._create_config(
                mode=mode,
                service_account=service_account,
            )

    def test_update_config_warns_when_clearing_service_account(self, caplog):
        """Warns with AGENT_IDENTITY qualifier and omits empty SA on update."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            config = self.client.runtimes._create_config(
                mode="update",
                service_account="",
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
        assert "Clearing `service_account`" in caplog.text
        assert _CLEAR_QUALIFIER in caplog.text
        assert "service_account" not in config.get("spec", {})
        assert "spec.service_account" in config["update_mask"].split(",")

    @pytest.mark.parametrize(
        "identity_type",
        [
            _agentplatform_types.IdentityType.IDENTITY_TYPE_UNSPECIFIED,
            _agentplatform_types.IdentityType.SERVICE_ACCOUNT,
            "SERVICE_ACCOUNT",
        ],
    )
    def test_update_config_warns_on_identity_type_downgrade(
        self, caplog, identity_type
    ):
        """Warns with qualification when identity_type downgrades on update."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            self.client.runtimes._create_config(
                mode="update",
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
        assert _UPDATE_QUALIFIER in caplog.text

    @pytest.mark.parametrize(
        "service_account,identity_type",
        [
            (_TEST_CUSTOM_SA, _agentplatform_types.IdentityType.SERVICE_ACCOUNT),
            (None, _agentplatform_types.IdentityType.AGENT_IDENTITY),
            (None, "AGENT_IDENTITY"),
        ],
    )
    def test_update_config_does_not_warn_with_explicit_identity(
        self, caplog, service_account, identity_type
    ):
        """Does not warn on update when custom SA or AGENT_IDENTITY is set."""
        with caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER):
            self.client.runtimes._create_config(
                mode="update",
                service_account=service_account,
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    def test_async_create_warns_when_using_default_service_agent(self, caplog):
        """Warns when async runtimes.create uses the default service agent."""
        response = _agentplatform_types.ReasoningEngine(name=_TEST_RESOURCE_NAME)
        operation = _agentplatform_types.RuntimeOperation(
            name=f"{_TEST_RESOURCE_NAME}/operations/456",
            done=True,
            response=response,
        )
        with (
            mock.patch.object(
                self.client.aio.runtimes._api_client,
                "async_request",
                new_callable=mock.AsyncMock,
                return_value=genai_types.HttpResponse(
                    body=f'{{"name": "{_TEST_RESOURCE_NAME}/operations/456"}}'
                ),
            ),
            mock.patch.object(
                _runtimes_utils,
                "_await_async_operation",
                new_callable=mock.AsyncMock,
                return_value=operation,
            ),
            caplog.at_level(logging.WARNING, logger=_RUNTIMES_LOGGER),
        ):
            asyncio.run(
                self.client.aio.runtimes.create(
                    config={
                        "display_name": _TEST_DISPLAY_NAME,
                        "container_spec": _TEST_CONTAINER_SPEC,
                    }
                )
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text


@pytest.mark.usefixtures("google_auth_mock")
class TestVertexAiAgentEnginesDefaultServiceAgentWarning:
    """Tests deploy-time default service agent warnings in vertexai._genai."""

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        with mock.patch.object(vertexai_client, "_CLIENT_WARNING_SHOWN", True):
            self.client = vertexai.Client(
                project=_TEST_PROJECT, location=_TEST_LOCATION
            )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @pytest.mark.parametrize(
        "service_account,identity_type",
        [
            (None, None),
            ("", None),
            (None, _vertexai_types.IdentityType.IDENTITY_TYPE_UNSPECIFIED),
            (None, _vertexai_types.IdentityType.SERVICE_ACCOUNT),
            (None, "SERVICE_ACCOUNT"),
        ],
    )
    def test_create_config_warns_when_using_default_service_agent(
        self, caplog, service_account, identity_type
    ):
        """Warns when deployed create config falls back to shared SA."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            config = self.client.agent_engines._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
                container_spec=_TEST_CONTAINER_SPEC,
                service_account=service_account,
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
        assert "AGENT_IDENTITY" in caplog.text
        assert "service_account" in caplog.text
        assert "service_account" not in config.get("spec", {})

    def test_create_config_does_not_warn_for_lightweight_create(self, caplog):
        """Does not warn on lightweight create without code/container spec."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            self.client.agent_engines._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    @pytest.mark.parametrize(
        "deploy_kwargs",
        [
            {"container_spec": _TEST_CONTAINER_SPEC},
            {
                "developer_connect_source": _TEST_DEV_CONNECT_SOURCE,
                "image_spec": {},
            },
            {
                "agent_config_source": {"adk_config": {}},
                "class_methods": [],
            },
        ],
    )
    def test_create_config_warns_on_deploy_source(self, caplog, deploy_kwargs):
        """Warns across non-agent deployment sources using default SA."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            self.client.agent_engines._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
                **deploy_kwargs,
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text

    @pytest.mark.parametrize(
        "service_account,identity_type",
        [
            (_TEST_CUSTOM_SA, None),
            (_TEST_CUSTOM_SA, _vertexai_types.IdentityType.SERVICE_ACCOUNT),
            (None, _vertexai_types.IdentityType.AGENT_IDENTITY),
            (None, "AGENT_IDENTITY"),
            (None, "agent_identity"),
        ],
    )
    def test_create_config_does_not_warn_with_explicit_identity(
        self, caplog, service_account, identity_type
    ):
        """Does not warn when custom service_account or AGENT_IDENTITY is set."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            self.client.agent_engines._create_config(
                mode="create",
                display_name=_TEST_DISPLAY_NAME,
                container_spec=_TEST_CONTAINER_SPEC,
                service_account=service_account,
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    def test_update_config_does_not_warn_when_identity_omitted(self, caplog):
        """Does not warn on update when identity fields are omitted."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            self.client.agent_engines._create_config(
                mode="update",
                display_name=_TEST_DISPLAY_NAME,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    @pytest.mark.parametrize("mode", ["create", "update"])
    @pytest.mark.parametrize("service_account", [" ", "   ", "\t"])
    def test_whitespace_service_account_raises(self, mode, service_account):
        """Rejects non-empty whitespace-only service_account fail-closed."""
        with pytest.raises(ValueError, match="whitespace-only"):
            self.client.agent_engines._create_config(
                mode=mode,
                service_account=service_account,
            )

    def test_update_config_warns_when_clearing_service_account(self, caplog):
        """Warns with AGENT_IDENTITY qualifier and omits empty SA on update."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            config = self.client.agent_engines._create_config(
                mode="update",
                service_account="",
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
        assert "Clearing `service_account`" in caplog.text
        assert _CLEAR_QUALIFIER in caplog.text
        assert "service_account" not in config.get("spec", {})
        assert "spec.service_account" in config["update_mask"].split(",")

    @pytest.mark.parametrize(
        "identity_type",
        [
            _vertexai_types.IdentityType.IDENTITY_TYPE_UNSPECIFIED,
            _vertexai_types.IdentityType.SERVICE_ACCOUNT,
            "SERVICE_ACCOUNT",
        ],
    )
    def test_update_config_warns_on_identity_type_downgrade(
        self, caplog, identity_type
    ):
        """Warns with qualification when identity_type downgrades on update."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            self.client.agent_engines._create_config(
                mode="update",
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
        assert _UPDATE_QUALIFIER in caplog.text

    @pytest.mark.parametrize(
        "service_account,identity_type",
        [
            (_TEST_CUSTOM_SA, _vertexai_types.IdentityType.SERVICE_ACCOUNT),
            (None, _vertexai_types.IdentityType.AGENT_IDENTITY),
            (None, "AGENT_IDENTITY"),
        ],
    )
    def test_update_config_does_not_warn_with_explicit_identity(
        self, caplog, service_account, identity_type
    ):
        """Does not warn on update when custom SA or AGENT_IDENTITY is set."""
        with caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER):
            self.client.agent_engines._create_config(
                mode="update",
                service_account=service_account,
                identity_type=identity_type,
            )

        assert _DEFAULT_SA_SUBSTRING not in caplog.text

    def test_create_warns_when_using_default_service_agent(self, caplog):
        """Warns when agent_engines.create uses the default service agent."""
        operation = _vertexai_types.AgentEngineOperation(
            name=f"{_TEST_RESOURCE_NAME}/operations/456",
            done=True,
            response=_vertexai_types.ReasoningEngine(name=_TEST_RESOURCE_NAME),
        )
        with (
            mock.patch.object(
                self.client.agent_engines._api_client,
                "request",
                return_value=genai_types.HttpResponse(
                    body=f'{{"name": "{_TEST_RESOURCE_NAME}/operations/456"}}'
                ),
            ),
            mock.patch.object(
                _agent_engines_utils,
                "_await_operation",
                return_value=operation,
            ),
            caplog.at_level(logging.WARNING, logger=_AGENT_ENGINES_LOGGER),
        ):
            self.client.agent_engines.create(
                config={
                    "display_name": _TEST_DISPLAY_NAME,
                    "container_spec": _TEST_CONTAINER_SPEC,
                }
            )

        assert _DEFAULT_SA_SUBSTRING in caplog.text
