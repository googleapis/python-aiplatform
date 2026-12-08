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
import concurrent.futures
import functools
import importlib
import json
import os
import threading
import time
from unittest import mock

from google import auth
from google.auth import credentials as auth_credentials
import agentplatform
from google.cloud import aiplatform
from agentplatform._genai import _runtimes_utils
from agentplatform._genai import sandbox_snapshots
from agentplatform._genai import sandbox_templates
from agentplatform._genai import sandboxes
from agentplatform._genai import types as agentplatform_types
from google.cloud.aiplatform import initializer
from vertexai._genai import (
    agent_engines as vertexai_agent_engines,
)
from vertexai._genai import (
    sandboxes as vertexai_sandboxes,
)
import pytest

_TEST_CREDENTIALS = mock.Mock(spec=auth_credentials.AnonymousCredentials())
_TEST_LOCATION = "us-central1"
_TEST_PROJECT = "test-project"
_TEST_RESOURCE_ID = "1028944691210842416"
_TEST_SANDBOX_ID = "sandbox-123"
_TEST_PARENT = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
_TEST_AGENT_ENGINE_RESOURCE_NAME = (
    f"{_TEST_PARENT}/reasoningEngines/{_TEST_RESOURCE_ID}"
)
_TEST_SANDBOX_RESOURCE_NAME = (
    f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/sandboxes/{_TEST_SANDBOX_ID}"
)
_TEST_SANDBOX_TEMPLATE_ID = "template-123"
_TEST_SANDBOX_TEMPLATE_RESOURCE_NAME = (
    f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}"
    f"/sandboxEnvironmentTemplates/{_TEST_SANDBOX_TEMPLATE_ID}"
)
_TEST_AGENT_ENGINE_ENV_KEY = "GOOGLE_CLOUD_AGENT_ENGINE_ENV"
_TEST_AGENT_ENGINE_ENV_VALUE = "test_env_value"
_TEST_SERVICE_ACCOUNT_EMAIL = "test-sa@test-project.iam.gserviceaccount.com"


@pytest.fixture(scope="module")
def google_auth_mock():
    with mock.patch.object(auth, "default") as google_auth_mock:
        google_auth_mock.return_value = (
            auth_credentials.AnonymousCredentials(),
            _TEST_PROJECT,
        )
        yield google_auth_mock


@pytest.mark.usefixtures("google_auth_mock")
class TestSandbox:

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        os.environ[_TEST_AGENT_ENGINE_ENV_KEY] = _TEST_AGENT_ENGINE_ENV_VALUE
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @mock.patch.object(sandboxes.requests, "request")
    def test_send_command(self, mock_request):
        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.load_balancer_hostname = (
            "test-us-central1.example.vertexai.goog"
        )
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = "{}"
        mock_response.headers = {}
        mock_request.return_value = mock_response

        self.client.sandboxes.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=mock_sandbox,
            path="test/path",
        )

        # The sandbox data plane is called with requests, not the genai client.
        call_args = mock_request.call_args
        assert call_args is not None
        args, kwargs = call_args
        assert args[0] == "GET"
        assert args[1] == "https://test-us-central1.example.vertexai.goog/test/path"
        assert kwargs["headers"]["Authorization"] == "Bearer test_token"
        assert kwargs["headers"]["X-Sandbox-Routing-Token"] == "test_routing_token"
        # A GET with no request body must not send a JSON payload.
        assert kwargs["data"] is None

    @mock.patch.object(sandboxes.requests, "request")
    def test_send_command_post_serializes_body(self, mock_request):
        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.load_balancer_hostname = (
            "test-us-central1.example.vertexai.goog"
        )
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = "{}"
        mock_response.headers = {}
        mock_request.return_value = mock_response

        self.client.sandboxes.send_command(
            http_method="POST",
            access_token="test_token",
            sandbox_environment=mock_sandbox,
            path="cdp",
            request_dict={"command": "Page.navigate"},
        )

        _, kwargs = mock_request.call_args
        assert kwargs["data"] == json.dumps({"command": "Page.navigate"})
        assert kwargs["headers"]["Content-Type"] == "application/json"

    @mock.patch.object(sandboxes.Sandboxes, "generate_access_token")
    @mock.patch.object(sandboxes.requests, "request")
    def test_generate_browser_ws_headers(
        self, mock_request, mock_generate_access_token
    ):
        mock_generate_access_token.return_value = "test_token"

        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.load_balancer_hostname = (
            "test-us-central1.example.vertexai.goog"
        )
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = '{"endpoint": "test/endpoint"}'
        mock_response.headers = {}
        mock_request.return_value = mock_response
        ws_url, headers = self.client.sandboxes.generate_browser_ws_headers(
            sandbox_environment=mock_sandbox,
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
            timeout=3600,
        )
        assert ws_url == "wss://test-us-central1.example.vertexai.goog/test/endpoint"
        assert (
            headers["Sec-WebSocket-Protocol"]
            == "v1.stream, test_token, test_routing_token, 9222"
        )

    @mock.patch.object(sandboxes.requests, "request")
    def test_send_command_vpcsc_uses_psc_endpoint(self, mock_request):
        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_hostname = None
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = "{}"
        mock_response.headers = {}
        mock_request.return_value = mock_response

        self.client.sandboxes.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=mock_sandbox,
            port="9000",
            path="test/path",
            psc_endpoint="10.0.0.10",
        )

        args, kwargs = mock_request.call_args
        assert args[0] == "GET"
        # PSC-E ingress goes to the router pod directly (no Google-managed L7
        # LB in front), and the router serves plain HTTP on the sandbox port.
        # The URL must therefore be http://host:port, not https://host on the
        # default 443.
        assert args[1] == "http://10.0.0.10:9000/test/path"
        assert kwargs["headers"]["Authorization"] == "Bearer test_token"
        assert kwargs["headers"]["X-Sandbox-Routing-Token"] == "test_routing_token"
        # X-Sandbox-Port must flow through even on the VPC-SC path; the
        # reverse proxy behind the customer's PSC endpoint uses it to route
        # to the correct sandbox container port.
        assert kwargs["headers"]["X-Sandbox-Port"] == "9000"

    @mock.patch.object(sandboxes.requests, "request")
    def test_send_command_vpcsc_accepts_hostname_as_psc_endpoint(self, mock_request):
        """psc_endpoint accepts a resolvable hostname, not only an IP."""
        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_hostname = None
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = "{}"
        mock_response.headers = {}
        mock_request.return_value = mock_response

        self.client.sandboxes.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=mock_sandbox,
            path="test/path",
            psc_endpoint="psc-endpoint.internal.example.com",
        )

        args, _ = mock_request.call_args
        # Default port "8080" is baked into the URL; scheme is plain http.
        assert (
            args[1]
            == "http://psc-endpoint.internal.example.com:8080/test/path"
        )

    def test_send_command_raises_when_no_endpoint_available(self):
        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_hostname = None
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.routing_token = "test_routing_token"

        with pytest.raises(ValueError, match="psc_endpoint"):
            self.client.sandboxes.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=mock_sandbox,
                path="test/path",
            )

    @mock.patch.object(sandboxes.Sandboxes, "generate_access_token")
    @mock.patch.object(sandboxes.requests, "request")
    def test_generate_browser_ws_headers_vpcsc_uses_psc_endpoint(
        self, mock_request, mock_generate_access_token
    ):
        mock_generate_access_token.return_value = "test_token"

        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_hostname = None
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = '{"endpoint": "test/endpoint"}'
        mock_response.headers = {}
        mock_request.return_value = mock_response

        ws_url, headers = self.client.sandboxes.generate_browser_ws_headers(
            sandbox_environment=mock_sandbox,
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
            timeout=3600,
            psc_endpoint="10.0.0.10",
        )
        # Plain ws:// with the explicit port for the same reason send_command
        # uses http://host:port on this branch — see that method's docstring.
        assert ws_url == "ws://10.0.0.10:8080/test/endpoint"
        assert (
            headers["Sec-WebSocket-Protocol"]
            == "v1.stream, test_token, test_routing_token, 9222"
        )
        # The delegated send_command call that fetches the CDP endpoint must
        # also target the PSC endpoint host, not the (empty) load balancer.
        req_args, req_kwargs = mock_request.call_args
        assert req_args[1] == "http://10.0.0.10:8080/cdp_ws_endpoint"
        assert req_kwargs["headers"]["X-Sandbox-Routing-Token"] == "test_routing_token"

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    def test_create_with_shell_environment_and_existing_template(self, mock_create):
        mock_operation = mock.Mock()
        mock_create.return_value = mock_operation

        result = self.client.sandboxes.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec={"shell_environment": {}},
            config={
                "sandbox_environment_template": (_TEST_SANDBOX_TEMPLATE_RESOURCE_NAME),
                "wait_for_completion": False,
            },
        )

        assert result is mock_operation
        mock_create.assert_called_once()
        _, kwargs = mock_create.call_args
        assert kwargs["name"] == _TEST_AGENT_ENGINE_RESOURCE_NAME
        assert (
            kwargs["config"].sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    @mock.patch.object(sandbox_templates.SandboxTemplates, "create")
    def test_create_with_shell_environment_creates_template_when_absent(
        self, mock_template_create, mock_create
    ):
        mock_template_operation = mock.Mock()
        mock_template_operation.response.name = _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        mock_template_create.return_value = mock_template_operation
        mock_create.return_value = mock.Mock()

        self.client.sandboxes.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec={"shell_environment": {}},
            config={"wait_for_completion": False},
        )

        mock_template_create.assert_called_once()
        _, template_kwargs = mock_template_create.call_args
        template_config = template_kwargs["config"]
        assert (
            template_config.default_container_environment.default_container_category
            == agentplatform_types.DefaultContainerCategory.DEFAULT_CONTAINER_CATEGORY_SHELL_SANDBOX
        )
        mock_create.assert_called_once()
        _, create_kwargs = mock_create.call_args
        assert (
            create_kwargs["config"].sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    @mock.patch.object(sandbox_templates.SandboxTemplates, "create")
    def test_create_with_typed_shell_environment_creates_template_when_absent(
        self, mock_template_create, mock_create
    ):
        mock_template_operation = mock.Mock()
        mock_template_operation.response.name = _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        mock_template_create.return_value = mock_template_operation
        mock_create.return_value = mock.Mock()

        shell_environment = agentplatform_types.SandboxEnvironmentSpecShellEnvironment()
        self.client.sandboxes.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec=agentplatform_types.SandboxEnvironmentSpec(
                shell_environment=shell_environment,
            ),
            config={"wait_for_completion": False},
        )

        mock_template_create.assert_called_once()
        _, template_kwargs = mock_template_create.call_args
        template_config = template_kwargs["config"]
        assert (
            template_config.default_container_environment.default_container_category
            == agentplatform_types.DefaultContainerCategory.DEFAULT_CONTAINER_CATEGORY_SHELL_SANDBOX
        )
        mock_create.assert_called_once()
        _, create_kwargs = mock_create.call_args
        assert (
            create_kwargs["config"].sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    @mock.patch.object(sandbox_templates.SandboxTemplates, "create")
    def test_create_with_computer_use_environment_creates_template_when_absent(
        self, mock_template_create, mock_create
    ):
        mock_template_operation = mock.Mock()
        mock_template_operation.response.name = _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        mock_template_create.return_value = mock_template_operation
        mock_create.return_value = mock.Mock()

        self.client.sandboxes.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec={"computer_use_environment": {}},
            config={"wait_for_completion": False},
        )

        mock_template_create.assert_called_once()
        _, template_kwargs = mock_template_create.call_args
        template_config = template_kwargs["config"]
        assert (
            template_config.default_container_environment.default_container_category
            == agentplatform_types.DefaultContainerCategory.DEFAULT_CONTAINER_CATEGORY_COMPUTER_USE
        )
        mock_create.assert_called_once()
        _, create_kwargs = mock_create.call_args
        assert (
            create_kwargs["config"].sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    @mock.patch.object(sandbox_templates.SandboxTemplates, "create")
    def test_create_with_snapshot_does_not_create_template(
        self, mock_template_create, mock_create
    ):
        mock_operation = mock.Mock()
        mock_create.return_value = mock_operation

        result = self.client.sandboxes.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec={"computer_use_environment": {}},
            config={
                "sandbox_environment_snapshot": (
                    "projects/p/locations/l/agentEngines/ae/sandboxEnvironmentSnapshots/s1"
                ),
                "wait_for_completion": False,
            },
        )

        assert result is mock_operation
        mock_template_create.assert_not_called()
        mock_create.assert_called_once()
        _, create_kwargs = mock_create.call_args
        assert (
            create_kwargs["config"].sandbox_environment_snapshot
            == "projects/p/locations/l/agentEngines/ae/sandboxEnvironmentSnapshots/s1"
        )

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    def test_create_without_spec_template_or_snapshot_raises(self, mock_create):
        for spec in (None, {}, agentplatform_types.SandboxEnvironmentSpec()):
            with pytest.raises(ValueError, match="must be provided"):
                self.client.sandboxes.create(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    spec=spec,
                )

        mock_create.assert_not_called()

    @staticmethod
    def _exec_response(payload):
        """Builds the response the sandbox proxy returns for POST /exec."""
        return agentplatform_types.ExecuteSandboxEnvironmentResponse(
            outputs=[
                agentplatform_types.Chunk(
                    mime_type="application/json",
                    data=json.dumps(payload).encode("utf-8"),
                )
            ]
        )

    @staticmethod
    def _sent_chunks(mock_execute_code):
        """Returns the uri, port and JSON body sent to the sandbox."""
        _, kwargs = mock_execute_code.call_args
        chunks = {chunk.mime_type: chunk.data for chunk in kwargs["inputs"]}
        return (
            chunks["application/x.sandbox-request-uri"],
            chunks["application/x.sandbox-request-port"],
            json.loads(chunks["application/json"]),
        )

    @mock.patch.object(sandboxes.Sandboxes, "_execute_code")
    def test_execute_bash_runs_command_and_parses_result(self, mock_execute_code):
        """A command is sent to /exec and its JSON result is returned."""
        expected = {
            "stdout": "hello\n",
            "stderr": "",
            "returncode": 0,
            "duration_ms": 5,
        }
        mock_execute_code.return_value = self._exec_response(expected)

        result = self.client.sandboxes.execute_bash(
            name=_TEST_SANDBOX_RESOURCE_NAME,
            command="echo hello",
        )

        assert result == expected
        _, kwargs = mock_execute_code.call_args
        assert kwargs["name"] == _TEST_SANDBOX_RESOURCE_NAME
        uri, port, body = self._sent_chunks(mock_execute_code)
        assert uri == b"/exec"
        assert port == b"8080"
        # cwd and timeout are left to the sandbox's own defaults when unset.
        assert body == {"command": "echo hello"}

    @mock.patch.object(sandboxes.Sandboxes, "_execute_code")
    def test_execute_bash_forwards_cwd_and_timeout(self, mock_execute_code):
        """cwd and timeout reach the container when the caller sets them."""
        mock_execute_code.return_value = self._exec_response({"stdout": "/tmp\n"})

        self.client.sandboxes.execute_bash(
            name=_TEST_SANDBOX_RESOURCE_NAME,
            command="pwd",
            cwd="/tmp",
            timeout=30,
        )

        _, _, body = self._sent_chunks(mock_execute_code)
        assert body == {"command": "pwd", "cwd": "/tmp", "timeout": 30}

    @mock.patch.object(sandboxes.Sandboxes, "_execute_code")
    def test_execute_bash_uses_custom_port(self, mock_execute_code):
        """A caller-supplied port overrides the shell server default."""
        mock_execute_code.return_value = self._exec_response({"stdout": ""})

        self.client.sandboxes.execute_bash(
            name=_TEST_SANDBOX_RESOURCE_NAME,
            command="true",
            port="9222",
        )

        _, port, _ = self._sent_chunks(mock_execute_code)
        assert port == b"9222"

    @mock.patch.object(sandboxes.Sandboxes, "_execute_code")
    def test_execute_bash_reports_failure_without_raising(self, mock_execute_code):
        """A non-zero exit is returned on the result, not raised."""
        expected = {
            "stdout": "",
            "stderr": "ls: cannot access '/nope': No such file or directory\n",
            "returncode": 2,
            "duration_ms": 4,
        }
        mock_execute_code.return_value = self._exec_response(expected)

        result = self.client.sandboxes.execute_bash(
            name=_TEST_SANDBOX_RESOURCE_NAME,
            command="ls /nope",
        )

        assert result == expected

    @mock.patch.object(sandboxes.Sandboxes, "_execute_code")
    def test_execute_bash_forwards_config(self, mock_execute_code):
        """The request config is passed through untouched."""
        mock_execute_code.return_value = self._exec_response({"stdout": ""})
        config = agentplatform_types.ExecuteCodeRuntimeSandboxConfig()

        self.client.sandboxes.execute_bash(
            name=_TEST_SANDBOX_RESOURCE_NAME,
            command="true",
            config=config,
        )

        _, kwargs = mock_execute_code.call_args
        assert kwargs["config"] is config

    @mock.patch.object(sandboxes.Sandboxes, "_execute_code")
    def test_execute_bash_without_output_raises(self, mock_execute_code):
        """An empty response is an error, not a silent success."""
        mock_execute_code.return_value = (
            agentplatform_types.ExecuteSandboxEnvironmentResponse(outputs=[])
        )

        with pytest.raises(ValueError, match="returned no output"):
            self.client.sandboxes.execute_bash(
                name=_TEST_SANDBOX_RESOURCE_NAME,
                command="echo hello",
            )

    @mock.patch.object(sandboxes.Sandboxes, "_create")
    @mock.patch.object(sandbox_templates.SandboxTemplates, "create")
    def test_sync_backwards_compatibility(
        self, mock_template_create, mock_create
    ):
        """Preserves existing sync Sandboxes behavior for callers."""
        mock_template_operation = mock.Mock()
        mock_template_operation.response.name = (
            _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )
        mock_template_create.return_value = mock_template_operation
        mock_create.return_value = mock.Mock()

        config = agentplatform_types.CreateRuntimeSandboxConfig(
            wait_for_completion=False
        )
        self.client.sandboxes.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            spec={"shell_environment": {}},
            config=config,
        )
        assert (
            config.sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.load_balancer_hostname = (
            "test-us-central1.example.vertexai.goog"
        )
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = ""
        mock_response.headers = {}

        with (
            mock.patch.object(
                sandboxes.requests, "request", return_value=mock_response
            ),
            mock.patch.object(
                sandboxes.Sandboxes,
                "generate_access_token",
                return_value="test_token",
            ),
        ):
            caller_headers = {"X-Custom": "value"}
            self.client.sandboxes.send_command(
                http_method="POST",
                access_token="test_token",
                sandbox_environment=mock_sandbox,
                headers=caller_headers,
                request_dict={"key": "val"},
            )
            assert caller_headers["Authorization"] == "Bearer test_token"

            with pytest.raises(json.JSONDecodeError):
                self.client.sandboxes.generate_browser_ws_headers(
                    sandbox_environment=mock_sandbox,
                    service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
                    timeout=3600,
                )


@pytest.mark.usefixtures("google_auth_mock")
class TestSandboxTemplates:
    """Tests for sandbox_templates.SandboxTemplates.

    Exercises the create-side wiring of fields on
    `CreateSandboxEnvironmentTemplateConfig`, including
    `ingress_control_config` (see cl/972355621), which is otherwise not
    covered by the sandboxes.create tests above.
    """

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    def test_create_config_ingress_control_config_is_optional(self):
        """Constructing without ingress_control_config must succeed."""
        config = agentplatform_types.CreateSandboxEnvironmentTemplateConfig()
        assert config.ingress_control_config is None

    def test_create_config_accepts_ingress_control_config_object(self):
        """The typed field accepts a PrivateServiceConnectConfig instance."""
        psc = agentplatform_types.PrivateServiceConnectConfig(
            enable_private_service_connect=True,
            project_allowlist=["test-project"],
        )
        config = agentplatform_types.CreateSandboxEnvironmentTemplateConfig(
            ingress_control_config=psc,
        )
        assert config.ingress_control_config is not None
        assert config.ingress_control_config.enable_private_service_connect is True
        assert config.ingress_control_config.project_allowlist == ["test-project"]

    def test_create_config_accepts_ingress_control_config_dict(self):
        """The typed field validates and coerces a dict input."""
        config = (
            agentplatform_types.CreateSandboxEnvironmentTemplateConfig.model_validate(
                {
                    "ingress_control_config": {
                        "enable_private_service_connect": True,
                        "project_allowlist": ["test-project"],
                    },
                }
            )
        )
        assert isinstance(
            config.ingress_control_config,
            agentplatform_types.PrivateServiceConnectConfig,
        )
        assert config.ingress_control_config.enable_private_service_connect is True
        assert config.ingress_control_config.project_allowlist == ["test-project"]

    @mock.patch.object(sandbox_templates.SandboxTemplates, "_create")
    def test_create_forwards_ingress_control_config(self, mock_create):
        """templates.create(...) passes ingress_control_config through to _create."""
        mock_create.return_value = mock.Mock()

        config = agentplatform_types.CreateSandboxEnvironmentTemplateConfig(
            ingress_control_config=agentplatform_types.PrivateServiceConnectConfig(
                enable_private_service_connect=True,
                project_allowlist=["test-project"],
            ),
            wait_for_completion=False,
        )
        self.client.sandboxes.templates.create(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            display_name="test-template",
            config=config,
        )

        mock_create.assert_called_once()
        _, kwargs = mock_create.call_args
        assert kwargs["name"] == _TEST_AGENT_ENGINE_RESOURCE_NAME
        assert kwargs["display_name"] == "test-template"
        ingress = kwargs["config"].ingress_control_config
        assert ingress is not None
        assert ingress.enable_private_service_connect is True
        assert ingress.project_allowlist == ["test-project"]


_MODULES = pytest.mark.parametrize(
    "module",
    [sandboxes, vertexai_sandboxes],
    ids=["agentplatform", "vertexai"],
)


class _NoUniverseDomainCredentials:
    """Credentials without a `universe_domain`, to exercise the fallback."""


def _mock_signing(module, credentials, responses, is_mtls=False):
    """Patches google_auth.default and AuthorizedSession for `module`."""
    session = mock.Mock(is_mtls=is_mtls)
    session.post.side_effect = responses
    return (
        mock.patch.object(
            module.google_auth,
            "default",
            return_value=(credentials, _TEST_PROJECT),
        ),
        mock.patch.object(
            module.google_auth_requests,
            "AuthorizedSession",
            return_value=session,
        ),
        session,
    )


def _ok_response(signed_jwt="signed-jwt-value"):
    response = mock.Mock(status_code=200)
    response.json.return_value = {"signedJwt": signed_jwt}
    return response


@_MODULES
def test_sandboxes_module_does_not_reference_google_cloud_iam(module):
    """`google-cloud-iam` is no longer a dependency of this SDK.

    Signing goes through `google-auth`, a core requirement, so nothing may
    reach for `iam_credentials_v1` again. See b/541269262.
    """
    assert not hasattr(module, "iam_credentials_v1")
    assert not hasattr(module, "iam_credentials")


@_MODULES
@pytest.mark.parametrize(
    "credentials_factory,expected_host",
    [
        (_NoUniverseDomainCredentials, "iamcredentials.googleapis.com"),
        (
            lambda: mock.Mock(universe_domain="googleapis.com"),
            "iamcredentials.googleapis.com",
        ),
        (
            lambda: mock.Mock(universe_domain="test.tpc.example"),
            "iamcredentials.test.tpc.example",
        ),
    ],
    ids=["no-universe-domain", "default-universe", "tpc-universe"],
)
def test_generate_access_token_signs_via_google_auth(
    module, credentials_factory, expected_host
):
    """The token is minted by POSTing to the IAM Credentials signJwt endpoint."""
    credentials = credentials_factory()
    default_patch, session_patch, session = _mock_signing(
        module, credentials, [_ok_response()]
    )

    with default_patch as google_auth_default, session_patch as authorized_session:
        client_obj = module.Sandboxes(api_client_=mock.Mock())
        token = client_obj.generate_access_token(
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
            timeout=1234,
        )

    assert token == "signed-jwt-value"
    # Signed with the resolved credentials, at the cloud-platform scope the
    # generated IAM client used.
    authorized_session.assert_called_once_with(credentials)
    assert google_auth_default.call_args.kwargs["scopes"] == [
        "https://www.googleapis.com/auth/cloud-platform"
    ]

    assert session.post.call_args.args[0] == (
        f"https://{expected_host}/v1/projects/-/serviceAccounts/"
        f"{_TEST_SERVICE_ACCOUNT_EMAIL}:signJwt"
    )
    # Always offered; google-auth decides whether mTLS actually applies.
    session.configure_mtls_channel.assert_called_once_with()
    # A request that never returns must not hang forever.
    assert session.post.call_args.kwargs["timeout"] > 0

    payload = json.loads(session.post.call_args.kwargs["json"]["payload"])
    assert payload["iss"] == _TEST_SERVICE_ACCOUNT_EMAIL
    assert payload["sub"] == _TEST_SERVICE_ACCOUNT_EMAIL
    assert payload["aud"] == "https://aiplatform.googleapis.com/"
    # iat/exp are derived from a single clock read, so this is exact.
    assert payload["exp"] - payload["iat"] == 1234


@_MODULES
@pytest.mark.parametrize("status_code", [503, 504])
def test_generate_access_token_retries_transient_failures(module, status_code):
    """503/504 are retried, as the generated IAM client did."""
    transient = mock.Mock(status_code=status_code)
    default_patch, session_patch, session = _mock_signing(
        module,
        mock.Mock(universe_domain="googleapis.com"),
        [transient, transient, _ok_response()],
    )

    with default_patch, session_patch, mock.patch.object(module.time, "sleep") as sleep:
        client_obj = module.Sandboxes(api_client_=mock.Mock())
        token = client_obj.generate_access_token(
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL
        )

    assert token == "signed-jwt-value"
    assert session.post.call_count == 3
    # Backoff grows, matching the replaced client's multiplier.
    delays = [call.args[0] for call in sleep.call_args_list]
    assert delays == sorted(delays) and delays[0] > 0
    transient.raise_for_status.assert_not_called()


@_MODULES
def test_generate_access_token_does_not_retry_client_errors(module):
    """A 4xx is surfaced immediately rather than retried."""
    failure = mock.Mock(status_code=403)
    failure.raise_for_status.side_effect = ValueError("403 Forbidden")
    default_patch, session_patch, session = _mock_signing(
        module, mock.Mock(universe_domain="googleapis.com"), [failure]
    )

    with default_patch, session_patch:
        client_obj = module.Sandboxes(api_client_=mock.Mock())
        with pytest.raises(ValueError, match="403 Forbidden"):
            client_obj.generate_access_token(
                service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL
            )

    assert session.post.call_count == 1


@_MODULES
@pytest.mark.parametrize(
    "universe_domain,expected_host",
    [
        ("googleapis.com", "iamcredentials.mtls.googleapis.com"),
        # mTLS is not defined off the default universe, so stay on the plain host.
        ("test.tpc.example", "iamcredentials.test.tpc.example"),
    ],
    ids=["default-universe", "tpc-universe"],
)
def test_generate_access_token_uses_mtls_endpoint_when_enabled(
    module, universe_domain, expected_host
):
    """With client certificates in play the mTLS host is used.

    The generated IAM client this replaced switched to
    `iamcredentials.mtls.googleapis.com` under
    `GOOGLE_API_USE_CLIENT_CERTIFICATE`, and the genai client backing every
    other call in this module does the same.
    """
    default_patch, session_patch, session = _mock_signing(
        module,
        mock.Mock(universe_domain=universe_domain),
        [_ok_response()],
        is_mtls=True,
    )

    with default_patch, session_patch:
        client_obj = module.Sandboxes(api_client_=mock.Mock())
        client_obj.generate_access_token(
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL
        )

    assert session.post.call_args.args[0] == (
        f"https://{expected_host}/v1/projects/-/serviceAccounts/"
        f"{_TEST_SERVICE_ACCOUNT_EMAIL}:signJwt"
    )


@pytest.mark.usefixtures("google_auth_mock")
class TestAsyncSandbox:

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        importlib.reload(agentplatform)
        os.environ[_TEST_AGENT_ENGINE_ENV_KEY] = _TEST_AGENT_ENGINE_ENV_VALUE
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    def test_templates_and_snapshots_properties(self):
        assert isinstance(
            self.client.aio.sandboxes.templates,
            sandbox_templates.AsyncSandboxTemplates,
        )
        assert isinstance(
            self.client.aio.sandboxes.snapshots,
            sandbox_snapshots.AsyncSandboxSnapshots,
        )

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_create", new_callable=mock.AsyncMock
    )
    def test_create_with_shell_environment_and_existing_template(
        self, mock_create
    ):
        mock_operation = mock.Mock()
        mock_create.return_value = mock_operation

        result = asyncio.run(
            self.client.aio.sandboxes.create(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec={"shell_environment": {}},
                config={
                    "sandbox_environment_template": (
                        _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
                    ),
                    "wait_for_completion": False,
                },
            )
        )

        assert result is mock_operation
        mock_create.assert_awaited_once()
        _, kwargs = mock_create.call_args
        assert kwargs["name"] == _TEST_AGENT_ENGINE_RESOURCE_NAME
        assert (
            kwargs["config"].sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_create", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandbox_templates.AsyncSandboxTemplates,
        "create",
        new_callable=mock.AsyncMock,
    )
    def test_create_with_shell_environment_creates_template_when_absent(
        self, mock_template_create, mock_create
    ):
        mock_template_operation = mock.Mock()
        mock_template_operation.response.name = (
            _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )
        mock_template_create.return_value = mock_template_operation
        mock_create.return_value = mock.Mock()

        asyncio.run(
            self.client.aio.sandboxes.create(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec={"shell_environment": {}},
                config={"wait_for_completion": False},
            )
        )

        mock_template_create.assert_awaited_once()
        mock_create.assert_awaited_once()
        _, create_kwargs = mock_create.call_args
        assert (
            create_kwargs["config"].sandbox_environment_template
            == _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_create", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandbox_templates.AsyncSandboxTemplates,
        "create",
        new_callable=mock.AsyncMock,
    )
    def test_create_with_computer_use_and_snapshot_or_config_model(
        self, mock_template_create, mock_create
    ):
        mock_template_operation = mock.Mock()
        mock_template_operation.response.name = (
            _TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )
        mock_template_create.return_value = mock_template_operation
        mock_create.return_value = mock.Mock()

        shared_config = agentplatform_types.CreateRuntimeSandboxConfig(
            wait_for_completion=False
        )
        asyncio.run(
            self.client.aio.sandboxes.create(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec={"computer_use_environment": {}},
                config=shared_config,
            )
        )
        assert shared_config.sandbox_environment_template is None
        mock_template_create.assert_awaited_once()

        mock_template_create.reset_mock()
        asyncio.run(
            self.client.aio.sandboxes.create(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec={"computer_use_environment": {}},
                config={
                    "sandbox_environment_snapshot": "snap-1",
                    "wait_for_completion": False,
                },
            )
        )
        mock_template_create.assert_not_awaited()

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "get", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        _runtimes_utils, "_await_async_operation", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_create", new_callable=mock.AsyncMock
    )
    def test_create_waits_for_completion_and_refreshes(
        self, mock_create, mock_await_op, mock_get
    ):
        pending_op = agentplatform_types.RuntimeSandboxOperation(
            name=f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/operations/1",
            done=False,
        )
        completed_op = agentplatform_types.RuntimeSandboxOperation(
            name=f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}/operations/1",
            done=True,
            response=agentplatform_types.SandboxEnvironment(
                name=_TEST_SANDBOX_RESOURCE_NAME
            ),
        )
        refreshed_sandbox = agentplatform_types.SandboxEnvironment(
            name=_TEST_SANDBOX_RESOURCE_NAME,
            display_name="refreshed-sandbox",
        )
        mock_create.return_value = pending_op
        mock_await_op.return_value = completed_op
        mock_get.return_value = refreshed_sandbox

        result = asyncio.run(
            self.client.aio.sandboxes.create(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                spec={
                    "code_execution_environment": {
                        "machineConfig": "MACHINE_CONFIG_VCPU4_RAM4GIB"
                    }
                },
                config={"wait_for_completion": True},
            )
        )

        mock_await_op.assert_awaited_once()
        mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
        assert result.response == refreshed_sandbox

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_create", new_callable=mock.AsyncMock
    )
    def test_create_without_spec_template_or_snapshot_raises(self, mock_create):
        with pytest.raises(ValueError, match="must be provided"):
            asyncio.run(
                self.client.aio.sandboxes.create(
                    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                    spec=None,
                )
            )
        mock_create.assert_not_awaited()

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_list", new_callable=mock.AsyncMock
    )
    def test_list_sandboxes(self, mock_list):
        sandbox_item = agentplatform_types.SandboxEnvironment(
            name=_TEST_SANDBOX_RESOURCE_NAME
        )
        mock_list.return_value = (
            agentplatform_types.ListRuntimeSandboxesResponse(
                sandbox_environments=[sandbox_item]
            )
        )

        async def run_list():
            pager = await self.client.aio.sandboxes.list(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME
            )
            return [item async for item in pager]

        items = asyncio.run(run_list())
        assert items == [sandbox_item]
        mock_list.assert_awaited_once_with(
            name=_TEST_AGENT_ENGINE_RESOURCE_NAME, config=None
        )

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_get", new_callable=mock.AsyncMock
    )
    def test_get_and_delete_sandbox(self, mock_get):
        expected = agentplatform_types.SandboxEnvironment(
            name=_TEST_SANDBOX_RESOURCE_NAME
        )
        mock_get.return_value = expected

        got = asyncio.run(
            self.client.aio.sandboxes.get(name=_TEST_SANDBOX_RESOURCE_NAME)
        )
        assert got == expected
        mock_get.assert_awaited_once_with(
            name=_TEST_SANDBOX_RESOURCE_NAME, config=None
        )

        with mock.patch.object(
            sandboxes.AsyncSandboxes, "_delete", new_callable=mock.AsyncMock
        ) as mock_delete:
            delete_op = agentplatform_types.DeleteRuntimeSandboxOperation(
                name=f"{_TEST_SANDBOX_RESOURCE_NAME}/operations/del-1"
            )
            mock_delete.return_value = delete_op
            got_del = asyncio.run(
                self.client.aio.sandboxes.delete(
                    name=_TEST_SANDBOX_RESOURCE_NAME
                )
            )
            assert got_del == delete_op
            mock_delete.assert_awaited_once_with(
                name=_TEST_SANDBOX_RESOURCE_NAME, config=None
            )

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "get", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        _runtimes_utils, "_await_async_operation", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_pause", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_resume", new_callable=mock.AsyncMock
    )
    def test_pause_and_resume_sandbox(
        self, mock_resume, mock_pause, mock_await_op, mock_get
    ):
        op_response = agentplatform_types.SandboxEnvironment(
            name=_TEST_SANDBOX_RESOURCE_NAME
        )
        mock_pause.return_value = agentplatform_types.RuntimeSandboxOperation(
            name="op-pause", done=False
        )
        mock_resume.return_value = agentplatform_types.RuntimeSandboxOperation(
            name="op-resume", done=False
        )
        mock_await_op.return_value = (
            agentplatform_types.RuntimeSandboxOperation(
                name="op-done", done=True, response=op_response
            )
        )
        refreshed = agentplatform_types.SandboxEnvironment(
            name=_TEST_SANDBOX_RESOURCE_NAME, display_name="refreshed"
        )
        mock_get.return_value = refreshed

        pause_res = asyncio.run(
            self.client.aio.sandboxes.pause(name=_TEST_SANDBOX_RESOURCE_NAME)
        )
        assert pause_res.response == refreshed

        resume_res = asyncio.run(
            self.client.aio.sandboxes.resume(name=_TEST_SANDBOX_RESOURCE_NAME)
        )
        assert resume_res.response == refreshed
        assert mock_await_op.await_count == 2
        assert mock_get.await_count == 2

        empty_name_op = agentplatform_types.RuntimeSandboxOperation(
            name="op-empty",
            done=True,
            response=agentplatform_types.SandboxEnvironment(name=""),
        )
        mock_await_op.return_value = empty_name_op
        asyncio.run(
            self.client.aio.sandboxes.pause(name=_TEST_SANDBOX_RESOURCE_NAME)
        )
        asyncio.run(
            self.client.aio.sandboxes.resume(name=_TEST_SANDBOX_RESOURCE_NAME)
        )
        assert mock_get.await_count == 2

    @mock.patch.object(
        sandboxes.AsyncSandboxes, "_execute_code", new_callable=mock.AsyncMock
    )
    def test_execute_code_and_execute_bash(self, mock_execute_code):
        mock_execute_code.return_value = (
            agentplatform_types.ExecuteSandboxEnvironmentResponse(
                outputs=[
                    agentplatform_types.Chunk(
                        mime_type=None,
                        data=b"hello",
                        metadata={"attributes": {"file_name": b"out.txt"}},
                    )
                ]
            )
        )

        code_res = asyncio.run(
            self.client.aio.sandboxes.execute_code(
                name=_TEST_SANDBOX_RESOURCE_NAME,
                input_data={
                    "code": "x = 1 + 1",
                    "files": [
                        {
                            "name": "in.txt",
                            "mimeType": "text/plain",
                            "content": b"abc",
                        }
                    ],
                },
            )
        )
        assert code_res.outputs[0].mime_type == "text/plain"

        expected_bash = {
            "stdout": "hello\n",
            "stderr": "",
            "returncode": 0,
            "duration_ms": 5,
        }
        mock_execute_code.return_value = TestSandbox._exec_response(
            expected_bash
        )
        bash_res = asyncio.run(
            self.client.aio.sandboxes.execute_bash(
                name=_TEST_SANDBOX_RESOURCE_NAME,
                command="echo hello",
                cwd="/tmp",
                timeout=10,
            )
        )
        assert bash_res == expected_bash

        mock_execute_code.return_value = (
            agentplatform_types.ExecuteSandboxEnvironmentResponse(outputs=[])
        )
        with pytest.raises(ValueError, match="returned no output"):
            asyncio.run(
                self.client.aio.sandboxes.execute_bash(
                    name=_TEST_SANDBOX_RESOURCE_NAME,
                    command="echo hello",
                )
            )

    @mock.patch.object(sandboxes.Sandboxes, "generate_access_token")
    @mock.patch.object(sandboxes.requests, "request")
    def test_send_command_and_generate_browser_ws_headers(
        self, mock_request, mock_generate_access_token
    ):
        mock_generate_access_token.return_value = "test_token"
        mock_sandbox = mock.Mock()
        mock_sandbox.connection_info.load_balancer_ip = None
        mock_sandbox.connection_info.load_balancer_hostname = (
            "test-us-central1.example.vertexai.goog"
        )
        mock_sandbox.connection_info.routing_token = "test_routing_token"
        mock_response = mock.Mock()
        mock_response.text = '{"endpoint": "test/endpoint"}'
        mock_response.headers = {}
        mock_request.return_value = mock_response

        ws_url, headers = asyncio.run(
            self.client.aio.sandboxes.generate_browser_ws_headers(
                sandbox_environment=mock_sandbox,
                service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
                timeout=3600,
            )
        )
        assert (
            ws_url
            == "wss://test-us-central1.example.vertexai.goog/test/endpoint"
        )
        assert (
            headers["Sec-WebSocket-Protocol"]
            == "v1.stream, test_token, test_routing_token, 9222"
        )

        mock_response.text = ""
        with pytest.raises(
            ValueError, match="Failed to get the websocket endpoint."
        ):
            asyncio.run(
                self.client.aio.sandboxes.generate_browser_ws_headers(
                    sandbox_environment=mock_sandbox,
                    service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
                    timeout=3600,
                )
            )

        caller_headers = {"X-Custom": "value"}
        asyncio.run(
            self.client.aio.sandboxes.send_command(
                http_method="POST",
                access_token="test_token",
                sandbox_environment=mock_sandbox,
                headers=caller_headers,
                request_dict={"key": "val"},
            )
        )
        assert caller_headers == {"X-Custom": "value"}

    @mock.patch.object(
        sandbox_templates.AsyncSandboxTemplates,
        "_get",
        new_callable=mock.AsyncMock,
    )
    @mock.patch.object(
        _runtimes_utils, "_await_async_operation", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandbox_templates.AsyncSandboxTemplates,
        "_create",
        new_callable=mock.AsyncMock,
    )
    @mock.patch.object(
        sandbox_templates.AsyncSandboxTemplates,
        "_list",
        new_callable=mock.AsyncMock,
    )
    @mock.patch.object(
        sandbox_templates.AsyncSandboxTemplates,
        "_delete",
        new_callable=mock.AsyncMock,
    )
    def test_async_sandbox_templates_crud(
        self,
        mock_delete,
        mock_list,
        mock_create,
        mock_await_op,
        mock_get,
    ):
        template_obj = agentplatform_types.SandboxEnvironmentTemplate(
            name=_TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
        )
        mock_create.return_value = (
            agentplatform_types.SandboxEnvironmentTemplateOperation(
                name="op-tmpl", done=False
            )
        )
        mock_await_op.return_value = (
            agentplatform_types.SandboxEnvironmentTemplateOperation(
                name="op-tmpl", done=True, response=template_obj
            )
        )
        mock_get.return_value = template_obj
        mock_list.return_value = (
            agentplatform_types.ListSandboxEnvironmentTemplatesResponse(
                sandbox_environment_templates=[template_obj]
            )
        )
        del_op = agentplatform_types.DeleteSandboxEnvironmentTemplateOperation(
            name="op-del-tmpl"
        )
        mock_delete.return_value = del_op

        created = asyncio.run(
            self.client.aio.sandboxes.templates.create(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
                display_name="test-tmpl",
                config={"wait_for_completion": True},
            )
        )
        assert created.response == template_obj
        mock_get.assert_awaited_once_with(
            name=_TEST_SANDBOX_TEMPLATE_RESOURCE_NAME, config=None
        )

        async def collect_templates():
            pager = await self.client.aio.sandboxes.templates.list(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME
            )
            return [item async for item in pager]

        assert asyncio.run(collect_templates()) == [template_obj]
        assert (
            asyncio.run(
                self.client.aio.sandboxes.templates.delete(
                    name=_TEST_SANDBOX_TEMPLATE_RESOURCE_NAME
                )
            )
            == del_op
        )

    @mock.patch.object(
        sandbox_snapshots.AsyncSandboxSnapshots,
        "_get",
        new_callable=mock.AsyncMock,
    )
    @mock.patch.object(
        _runtimes_utils, "_await_async_operation", new_callable=mock.AsyncMock
    )
    @mock.patch.object(
        sandbox_snapshots.AsyncSandboxSnapshots,
        "_create",
        new_callable=mock.AsyncMock,
    )
    @mock.patch.object(
        sandbox_snapshots.AsyncSandboxSnapshots,
        "_list",
        new_callable=mock.AsyncMock,
    )
    @mock.patch.object(
        sandbox_snapshots.AsyncSandboxSnapshots,
        "_delete",
        new_callable=mock.AsyncMock,
    )
    def test_async_sandbox_snapshots_crud(
        self,
        mock_delete,
        mock_list,
        mock_create,
        mock_await_op,
        mock_get,
    ):
        snapshot_name = (
            f"{_TEST_AGENT_ENGINE_RESOURCE_NAME}"
            "/sandboxEnvironmentSnapshots/snap-1"
        )
        snapshot_obj = agentplatform_types.SandboxEnvironmentSnapshot(
            name=snapshot_name
        )
        mock_create.return_value = (
            agentplatform_types.RuntimeSandboxSnapshotOperation(
                name="op-snap", done=False
            )
        )
        mock_await_op.return_value = (
            agentplatform_types.RuntimeSandboxSnapshotOperation(
                name="op-snap", done=True, response=snapshot_obj
            )
        )
        mock_get.return_value = snapshot_obj
        mock_list.return_value = (
            agentplatform_types.ListSandboxEnvironmentSnapshotsResponse(
                sandbox_environment_snapshots=[snapshot_obj]
            )
        )
        del_op = agentplatform_types.DeleteSandboxEnvironmentSnapshotOperation(
            name="op-del-snap"
        )
        mock_delete.return_value = del_op

        created = asyncio.run(
            self.client.aio.sandboxes.snapshots.create(
                source_sandbox_environment_name=_TEST_SANDBOX_RESOURCE_NAME,
                config={"wait_for_completion": True},
            )
        )
        assert created.response == snapshot_obj
        mock_get.assert_awaited_once_with(name=snapshot_name, config=None)

        async def collect_snapshots():
            pager = await self.client.aio.sandboxes.snapshots.list(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME
            )
            return [item async for item in pager]

        assert asyncio.run(collect_snapshots()) == [snapshot_obj]
        assert (
            asyncio.run(
                self.client.aio.sandboxes.snapshots.delete(name=snapshot_name)
            )
            == del_op
        )


def _encode_raw_jwt_segment(raw_bytes: bytes) -> str:
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")


def _encode_jwt_segment(data: dict[str, object]) -> str:
    return _encode_raw_jwt_segment(json.dumps(data).encode("utf-8"))


def _make_routing_jwt(payload: dict[str, object]) -> str:
    """Builds an unverified JWT with the given payload for token-expiry tests."""
    return f"{_encode_jwt_segment({'alg': 'RS256'})}.{_encode_jwt_segment(payload)}.signature"


def _make_mock_sandbox(routing_token: str) -> mock.Mock:
    sandbox = mock.Mock()
    sandbox.name = _TEST_SANDBOX_RESOURCE_NAME
    sandbox.connection_info = mock.Mock(
        load_balancer_ip=None,
        load_balancer_hostname="test-us-central1.example.vertexai.goog",
        routing_token=routing_token,
    )
    return sandbox


def _make_http_response(status_code: int = 200, text: str = "{}") -> mock.Mock:
    return mock.Mock(status_code=status_code, text=text, headers={})


@_MODULES
def test_is_routing_token_expiring(module):
    now = int(time.time())
    check = module.Sandboxes._is_routing_token_expiring
    header_seg = _encode_jwt_segment({"alg": "RS256"})
    nan_seg = _encode_raw_jwt_segment(b'{"exp": NaN}')
    inf_seg = _encode_raw_jwt_segment(b'{"exp": Infinity}')
    assert check(_make_routing_jwt({"exp": now - 10}))
    assert check(_make_routing_jwt({"exp": now + 120}))
    assert not check(_make_routing_jwt({"exp": now + 1800}))
    assert not check("test_routing_token")
    assert not check("a.!!!.c")
    assert not check(_make_routing_jwt({"sub": "sandbox"}))
    assert not check(_make_routing_jwt({"exp": True}))
    assert not check(f"{header_seg}.{nan_seg}.sig")
    assert not check(f"{header_seg}.{inf_seg}.sig")
    assert not check(_make_routing_jwt({"exp": 10**400}))
    assert not check(_make_routing_jwt({"exp": now + 3600, "iat": 10**400}))
    assert check(_make_routing_jwt({"exp": now + 60, "iat": 10**400}))
    assert not check(mock.Mock())


@_MODULES
def test_send_command_proactively_refreshes_expiring_token(module):
    now = int(time.time())
    sandbox = _make_mock_sandbox(_make_routing_jwt({"exp": now + 60}))
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get", return_value=refreshed) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    mock_req.assert_called_once()
    assert mock_req.call_args.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token
    assert sandbox.connection_info is refreshed.connection_info


@_MODULES
@pytest.mark.parametrize(
    "token_factory",
    [
        lambda: _make_routing_jwt({"exp": int(time.time()) + 3600}),
        lambda: "test_routing_token",
    ],
    ids=["unexpired_jwt", "opaque_stub"],
)
def test_send_command_does_not_refresh_valid_or_opaque_token(module, token_factory):
    token = token_factory()
    sandbox = _make_mock_sandbox(token)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get") as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_not_called()
    assert mock_req.call_args.kwargs["headers"]["X-Sandbox-Routing-Token"] == token


@_MODULES
def test_send_command_proactive_refresh_error_falls_back(module):
    expiring = _make_routing_jwt({"exp": int(time.time()) + 60})
    sandbox = _make_mock_sandbox(expiring)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get", side_effect=RuntimeError("transient")) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_args.kwargs["headers"]["X-Sandbox-Routing-Token"] == expiring


@_MODULES
def test_send_command_retries_once_on_401_when_token_rotates(module):
    now = int(time.time())
    stale_token = _make_routing_jwt({"exp": now + 3600})
    fresh_token = _make_routing_jwt({"exp": now + 7200})
    sandbox = _make_mock_sandbox(stale_token)
    refreshed = _make_mock_sandbox(fresh_token)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get", return_value=refreshed) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            side_effect=[
                _make_http_response(401, '{"error": "unauthorized"}'),
                _make_http_response(200, '{"ok": true}'),
            ],
        ) as mock_req,
    ):
        result = client.send_command(
            http_method="POST",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="cdp",
            request_dict={"command": "Page.navigate"},
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 2
    assert mock_req.call_args_list[0].kwargs["headers"]["X-Sandbox-Routing-Token"] == stale_token
    assert mock_req.call_args_list[1].kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token
    assert sandbox.connection_info is refreshed.connection_info
    assert result.body == '{"ok": true}'


@_MODULES
def test_send_command_does_not_retry_401_when_token_unchanged(module):
    token = _make_routing_jwt({"exp": int(time.time()) + 3600})
    sandbox = _make_mock_sandbox(token)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get", return_value=_make_mock_sandbox(token)) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "bad iam token"}'),
        ) as mock_req,
    ):
        result = client.send_command(
            http_method="GET",
            access_token="bad_iam_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    mock_req.assert_called_once()
    assert result.body == '{"error": "bad iam token"}'


@_MODULES
def test_generate_browser_ws_headers_uses_refreshed_routing_token(module):
    now = int(time.time())
    sandbox = _make_mock_sandbox(_make_routing_jwt({"exp": now - 5}))
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    refreshed.connection_info.load_balancer_hostname = (
        "rotated-us-central1.example.vertexai.goog"
    )
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "generate_access_token", return_value="test_token"),
        mock.patch.object(client, "get", return_value=refreshed) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            return_value=_make_http_response(200, '{"endpoint": "test/endpoint"}'),
        ),
    ):
        ws_url, headers = client.generate_browser_ws_headers(
            sandbox_environment=sandbox,
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
            timeout=3600,
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert ws_url == "wss://rotated-us-central1.example.vertexai.goog/test/endpoint"
    assert headers["Sec-WebSocket-Protocol"] == f"v1.stream, test_token, {fresh_token}, 9222"
    assert sandbox.connection_info is refreshed.connection_info


def test_async_send_command_proactively_refreshes_expiring_token():
    now = int(time.time())
    sandbox = _make_mock_sandbox(_make_routing_jwt({"exp": now + 60}))
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    async_sandboxes = sandboxes.AsyncSandboxes(api_client_=mock.Mock())
    caller_headers = {"X-Custom": "value"}

    with (
        mock.patch.object(
            async_sandboxes, "get", new_callable=mock.AsyncMock, return_value=refreshed
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        asyncio.run(
            async_sandboxes.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=sandbox,
                headers=caller_headers,
                path="test/path",
            )
        )

    mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_args.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token
    assert caller_headers == {"X-Custom": "value"}
    assert sandbox.connection_info is refreshed.connection_info


def test_async_send_command_retries_once_on_401_and_guards_unchanged_token():
    now = int(time.time())
    stale_token = _make_routing_jwt({"exp": now + 3600})
    fresh_token = _make_routing_jwt({"exp": now + 7200})
    sandbox = _make_mock_sandbox(stale_token)
    refreshed = _make_mock_sandbox(fresh_token)
    async_sandboxes = sandboxes.AsyncSandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            async_sandboxes, "get", new_callable=mock.AsyncMock, return_value=refreshed
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests,
            "request",
            side_effect=[
                _make_http_response(401, '{"error": "unauthorized"}'),
                _make_http_response(200, '{"ok": true}'),
            ],
        ) as mock_req,
    ):
        result = asyncio.run(
            async_sandboxes.send_command(
                http_method="POST",
                access_token="test_token",
                sandbox_environment=sandbox,
                path="cdp",
                request_dict={"command": "Page.navigate"},
            )
        )

    mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 2
    assert mock_req.call_args_list[0].kwargs["headers"]["X-Sandbox-Routing-Token"] == stale_token
    assert mock_req.call_args_list[1].kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token
    assert sandbox.connection_info is refreshed.connection_info
    assert result.body == '{"ok": true}'

    unchanged_sandbox = _make_mock_sandbox(fresh_token)
    unchanged_sandbox.name = f"{_TEST_SANDBOX_RESOURCE_NAME}-2"
    with (
        mock.patch.object(
            async_sandboxes,
            "get",
            new_callable=mock.AsyncMock,
            return_value=_make_mock_sandbox(fresh_token),
        ) as mock_get_same,
        mock.patch.object(
            sandboxes.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "bad iam token"}'),
        ) as mock_req_same,
    ):
        same_result = asyncio.run(
            async_sandboxes.send_command(
                http_method="GET",
                access_token="bad_iam_token",
                sandbox_environment=unchanged_sandbox,
                path="test/path",
            )
        )

    mock_get_same.assert_awaited_once_with(name=unchanged_sandbox.name)
    mock_req_same.assert_called_once()
    assert same_result.body == '{"error": "bad iam token"}'


def test_async_generate_browser_ws_headers_uses_refreshed_routing_token():
    now = int(time.time())
    stale_token = _make_routing_jwt({"exp": now + 3600})
    fresh_token = _make_routing_jwt({"exp": now + 7200})
    sandbox = _make_mock_sandbox(stale_token)
    refreshed = _make_mock_sandbox(fresh_token)
    refreshed.connection_info.load_balancer_hostname = (
        "rotated-us-central1.example.vertexai.goog"
    )
    async_sandboxes = sandboxes.AsyncSandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            async_sandboxes,
            "generate_access_token",
            new_callable=mock.AsyncMock,
            return_value="test_token",
        ),
        mock.patch.object(
            async_sandboxes, "get", new_callable=mock.AsyncMock, return_value=refreshed
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests,
            "request",
            side_effect=[
                _make_http_response(401, '{"error": "unauthorized"}'),
                _make_http_response(200, '{"endpoint": "test/endpoint"}'),
            ],
        ),
    ):
        ws_url, headers = asyncio.run(
            async_sandboxes.generate_browser_ws_headers(
                sandbox_environment=sandbox,
                service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
                timeout=3600,
            )
        )

    mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert ws_url == "wss://rotated-us-central1.example.vertexai.goog/test/endpoint"
    assert headers["Sec-WebSocket-Protocol"] == f"v1.stream, test_token, {fresh_token}, 9222"
    assert sandbox.connection_info is refreshed.connection_info


def test_send_command_refreshes_real_pydantic_sandbox_environment_and_endpoint():
    now = int(time.time())
    expiring = _make_routing_jwt({"iat": now - 3500, "exp": now + 60})
    fresh = _make_routing_jwt({"iat": now, "exp": now + 3600})
    sandbox = agentplatform_types.SandboxEnvironment(
        name=_TEST_SANDBOX_RESOURCE_NAME,
        connection_info=agentplatform_types.SandboxEnvironmentConnectionInfo(
            load_balancer_hostname="old-us-central1.example.vertexai.goog",
            routing_token=expiring,
        ),
    )
    refreshed = agentplatform_types.SandboxEnvironment(
        name=_TEST_SANDBOX_RESOURCE_NAME,
        connection_info=agentplatform_types.SandboxEnvironmentConnectionInfo(
            load_balancer_hostname="new-us-central1.example.vertexai.goog",
            routing_token=fresh,
        ),
    )
    client = sandboxes.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get", return_value=refreshed) as mock_get,
        mock.patch.object(
            sandboxes.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_args.args[1] == "https://new-us-central1.example.vertexai.goog/test/path"
    assert mock_req.call_args.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh
    assert sandbox.connection_info.routing_token == fresh


@_MODULES
def test_is_routing_token_expiring_caps_leeway_for_short_ttl(module):
    now = int(time.time())
    check = module.Sandboxes._is_routing_token_expiring
    assert not check(_make_routing_jwt({"iat": now, "exp": now + 200}))
    assert check(_make_routing_jwt({"iat": now - 150, "exp": now + 50}))


@_MODULES
def test_send_command_proactive_failure_plus_401_does_not_double_call_get(module):
    now = int(time.time())
    sandbox = _make_mock_sandbox(_make_routing_jwt({"exp": now + 60}))
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            client, "get", side_effect=RuntimeError("outage")
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "unauthorized"}'),
        ) as mock_req,
    ):
        result = client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    mock_req.assert_called_once()
    assert result.body == '{"error": "unauthorized"}'


def _slow_sync_get(refreshed: mock.Mock, name: str) -> mock.Mock:
    del name
    time.sleep(0.05)
    return refreshed


def _run_sync_worker(
    barrier: threading.Barrier, client: object, sandbox: mock.Mock
):
    barrier.wait(timeout=5)
    return client.send_command(
        http_method="GET",
        access_token="test_token",
        sandbox_environment=sandbox,
        path="test/path",
    )


async def _slow_async_get(refreshed: mock.Mock, name: str) -> mock.Mock:
    del name
    await asyncio.sleep(0.02)
    return refreshed


async def _run_concurrent_async_commands(
    async_sandboxes: sandboxes.AsyncSandboxes, sandboxes_list: list[mock.Mock]
) -> None:
    await asyncio.gather(
        *[
            async_sandboxes.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=sb,
                path="test/path",
            )
            for sb in sandboxes_list
        ]
    )


@_MODULES
def test_send_command_coalesces_concurrent_proactive_refreshes(module):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    sandboxes_list = [_make_mock_sandbox(expiring) for _ in range(4)]
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    client = module.Sandboxes(api_client_=mock.Mock())
    barrier = threading.Barrier(4)

    with (
        mock.patch.object(
            client, "get", side_effect=functools.partial(_slow_sync_get, refreshed)
        ) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(_run_sync_worker, barrier, client, sb)
                for sb in sandboxes_list
            ]
            results = [future.result() for future in futures]

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert all(res.body == "{}" for res in results)
    assert all(sb.connection_info is refreshed.connection_info for sb in sandboxes_list)
    assert mock_req.call_count == 4
    for call in mock_req.call_args_list:
        assert call.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token


def test_async_send_command_coalesces_concurrent_proactive_refreshes():
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    sandboxes_list = [_make_mock_sandbox(expiring) for _ in range(4)]
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    async_sandboxes = sandboxes.AsyncSandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            async_sandboxes,
            "get",
            new_callable=mock.AsyncMock,
            side_effect=functools.partial(_slow_async_get, refreshed),
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        asyncio.run(
            _run_concurrent_async_commands(async_sandboxes, sandboxes_list)
        )

    mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 4
    for call in mock_req.call_args_list:
        assert call.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token


def _request_401_then_200(fresh_token: str, *args, **kwargs):
    del args
    if kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token:
        return _make_http_response(200)
    return _make_http_response(401, '{"error": "expired"}')


@_MODULES
def test_send_command_coalesces_concurrent_401_refreshes(module):
    now = int(time.time())
    stale_token = _make_routing_jwt({"exp": now + 1800})
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    sandboxes_list = [_make_mock_sandbox(stale_token) for _ in range(4)]
    refreshed = _make_mock_sandbox(fresh_token)
    client = module.Sandboxes(api_client_=mock.Mock())
    barrier = threading.Barrier(4)

    with (
        mock.patch.object(
            client, "get", side_effect=functools.partial(_slow_sync_get, refreshed)
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            side_effect=functools.partial(_request_401_then_200, fresh_token),
        ),
    ):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(_run_sync_worker, barrier, client, sb)
                for sb in sandboxes_list
            ]
            results = [future.result() for future in futures]

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert all(res.body == "{}" for res in results)
    assert all(sb.connection_info is refreshed.connection_info for sb in sandboxes_list)


@_MODULES
def test_send_command_cooldown_prevents_repeated_get_under_clock_skew(module):
    now = int(time.time())
    expiring_token = _make_routing_jwt({"exp": now + 60})
    still_expiring_token = _make_routing_jwt({"exp": now + 90})
    sandbox = _make_mock_sandbox(expiring_token)
    refreshed = _make_mock_sandbox(still_expiring_token)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(client, "get", return_value=refreshed) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        for _ in range(3):
            client.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=sandbox,
                path="test/path",
            )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 3
    for call in mock_req.call_args_list:
        assert (
            call.kwargs["headers"]["X-Sandbox-Routing-Token"]
            == still_expiring_token
        )


@_MODULES
def test_send_command_outage_cooldown_suppresses_waiter_storm(module):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    sandboxes_list = [_make_mock_sandbox(expiring) for _ in range(4)]
    client = module.Sandboxes(api_client_=mock.Mock())
    barrier = threading.Barrier(4)

    with (
        mock.patch.object(
            client, "get", side_effect=RuntimeError("outage")
        ) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(_run_sync_worker, barrier, client, sb)
                for sb in sandboxes_list
            ]
            for future in futures:
                future.result()

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 4


class _ReadOnlySandboxWrapper:
    def __init__(self, name: str, connection_info: object):
        self.name = name
        self._connection_info = connection_info

    @property
    def connection_info(self) -> object:
        return self._connection_info

    @connection_info.setter
    def connection_info(self, value: object) -> None:
        raise ValueError(f"frozen wrapper rejected connection_info={value!r}")


@_MODULES
def test_send_command_resumes_refresh_after_cooldown_expires(module):
    now = int(time.time())
    expiring_token = _make_routing_jwt({"exp": now + 60})
    still_expiring_1 = _make_routing_jwt({"exp": now + 90})
    still_expiring_2 = _make_routing_jwt({"exp": now + 120})
    sandbox = _make_mock_sandbox(expiring_token)
    client = module.Sandboxes(api_client_=mock.Mock())
    now_mono = [100.0]

    with (
        mock.patch.object(
            module.time, "monotonic", side_effect=lambda: now_mono[0]
        ),
        mock.patch.object(
            client,
            "get",
            side_effect=[
                _make_mock_sandbox(still_expiring_1),
                _make_mock_sandbox(still_expiring_2),
            ],
        ) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )
        now_mono[0] = 110.0
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )
        now_mono[0] = 131.0
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    assert mock_get.call_count == 2
    sent_tokens = [
        call.kwargs["headers"]["X-Sandbox-Routing-Token"]
        for call in mock_req.call_args_list
    ]
    assert sent_tokens == [still_expiring_1, still_expiring_1, still_expiring_2]


@_MODULES
def test_send_command_401_does_not_rollback_to_older_cached_token(module):
    now = int(time.time())
    t1_expiring = _make_routing_jwt({"exp": now + 60})
    t2_cached = _make_routing_jwt({"exp": now + 3600})
    t3_newer = _make_routing_jwt({"exp": now + 7200})
    t4_fresh = _make_routing_jwt({"exp": now + 10800})
    client = module.Sandboxes(api_client_=mock.Mock())

    sandbox_a = _make_mock_sandbox(t1_expiring)
    sandbox_b = _make_mock_sandbox(t3_newer)

    with (
        mock.patch.object(
            client,
            "get",
            side_effect=[
                _make_mock_sandbox(t2_cached),
                _make_mock_sandbox(t4_fresh),
            ],
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            side_effect=[
                _make_http_response(200),
                _make_http_response(401, '{"error": "expired"}'),
                _make_http_response(200),
            ],
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox_a,
            path="test/path",
        )
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox_b,
            path="test/path",
        )

    assert mock_get.call_count == 2
    assert (
        mock_req.call_args_list[2].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == t4_fresh
    )


@_MODULES
def test_send_command_401_unchanged_token_cooldown_suppresses_get_storm(module):
    now = int(time.time())
    same_token = _make_routing_jwt({"exp": now + 1800})
    sandbox = _make_mock_sandbox(same_token)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            client, "get", return_value=_make_mock_sandbox(same_token)
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "bad iam"}'),
        ),
    ):
        for _ in range(3):
            client.send_command(
                http_method="GET",
                access_token="bad_iam",
                sandbox_environment=sandbox,
                path="test/path",
            )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)


@_MODULES
def test_readonly_sandbox_writeback_does_not_log_routing_token(module, caplog):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    base_conn = _make_mock_sandbox(expiring).connection_info
    readonly_sandbox = _ReadOnlySandboxWrapper(
        _TEST_SANDBOX_RESOURCE_NAME, base_conn
    )
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        caplog.at_level("WARNING"),
        mock.patch.object(
            client, "get", return_value=_make_mock_sandbox(fresh_token)
        ) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=readonly_sandbox,
            path="test/path",
        )
        warnings_after_first = len(caplog.records)
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=readonly_sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 2
    for call in mock_req.call_args_list:
        assert call.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token
    assert warnings_after_first == 1
    assert len(caplog.records) == 1
    assert fresh_token not in caplog.text


@_MODULES
def test_generate_browser_ws_headers_readonly_wrapper_uses_cached_refresh(
    module,
):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    base_conn = _make_mock_sandbox(expiring).connection_info
    readonly_sandbox = _ReadOnlySandboxWrapper(
        _TEST_SANDBOX_RESOURCE_NAME, base_conn
    )
    refreshed = _make_mock_sandbox(fresh_token)
    refreshed.connection_info.load_balancer_hostname = (
        "rotated-ro.example.vertexai.goog"
    )
    client = module.Sandboxes(api_client_=mock.Mock())
    cdp_resp = _make_http_response(200, '{"endpoint": "devtools/ro"}')

    with (
        mock.patch.object(
            client, "generate_access_token", return_value="test_token"
        ),
        mock.patch.object(client, "get", return_value=refreshed),
        mock.patch.object(module.requests, "request", return_value=cdp_resp),
    ):
        ws_url, headers = client.generate_browser_ws_headers(
            sandbox_environment=readonly_sandbox,
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
            timeout=3600,
        )

    assert ws_url == "wss://rotated-ro.example.vertexai.goog/devtools/ro"
    assert (
        headers["Sec-WebSocket-Protocol"]
        == f"v1.stream, test_token, {fresh_token}, 9222"
    )


def test_async_generate_browser_ws_headers_readonly_wrapper_uses_cached_refresh():
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    base_conn = _make_mock_sandbox(expiring).connection_info
    readonly_sandbox = _ReadOnlySandboxWrapper(
        _TEST_SANDBOX_RESOURCE_NAME, base_conn
    )
    refreshed = _make_mock_sandbox(fresh_token)
    refreshed.connection_info.load_balancer_hostname = (
        "rotated-async-ro.example.vertexai.goog"
    )
    async_sandboxes = sandboxes.AsyncSandboxes(api_client_=mock.Mock())
    cdp_resp = _make_http_response(200, '{"endpoint": "devtools/aro"}')

    with (
        mock.patch.object(
            async_sandboxes,
            "generate_access_token",
            new_callable=mock.AsyncMock,
            return_value="test_token",
        ),
        mock.patch.object(
            async_sandboxes,
            "get",
            new_callable=mock.AsyncMock,
            return_value=refreshed,
        ),
        mock.patch.object(sandboxes.requests, "request", return_value=cdp_resp),
    ):
        ws_url, headers = asyncio.run(
            async_sandboxes.generate_browser_ws_headers(
                sandbox_environment=readonly_sandbox,
                service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
                timeout=3600,
            )
        )

    assert ws_url == "wss://rotated-async-ro.example.vertexai.goog/devtools/aro"
    assert (
        headers["Sec-WebSocket-Protocol"]
        == f"v1.stream, test_token, {fresh_token}, 9222"
    )


@_MODULES
def test_send_command_psc_refresh_without_lb_and_isolated_from_non_psc(module):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    psc_token = _make_routing_jwt({"exp": now + 3600})
    lb_token = _make_routing_jwt({"exp": now + 7200})
    psc_sandbox = _make_mock_sandbox(expiring)
    psc_sandbox.connection_info.load_balancer_hostname = None
    psc_refreshed = _make_mock_sandbox(psc_token)
    psc_refreshed.connection_info.load_balancer_hostname = None
    lb_sandbox = _make_mock_sandbox(expiring)
    lb_refreshed = _make_mock_sandbox(lb_token)
    lb_refreshed.connection_info.load_balancer_hostname = (
        "lb-refreshed.example.vertexai.goog"
    )
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            client, "get", side_effect=[psc_refreshed, lb_refreshed]
        ) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=psc_sandbox,
            path="test/path",
            psc_endpoint="10.0.0.5",
        )
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=lb_sandbox,
            path="test/path",
        )

    assert mock_get.call_count == 2
    assert (
        mock_req.call_args_list[0].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == psc_token
    )
    assert (
        mock_req.call_args_list[1].args[1]
        == "https://lb-refreshed.example.vertexai.goog/test/path"
    )
    assert (
        mock_req.call_args_list[1].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == lb_token
    )
    assert lb_sandbox.connection_info is lb_refreshed.connection_info


@_MODULES
def test_refresh_error_does_not_log_raw_exception_details(module, caplog):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    sandbox = _make_mock_sandbox(expiring)
    client = module.Sandboxes(api_client_=mock.Mock())
    secret_payload = "secret_jwt_header_value_xyz"

    with (
        caplog.at_level("WARNING"),
        mock.patch.object(
            client, "get", side_effect=RuntimeError(f"leaked {secret_payload}")
        ),
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ),
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    assert "RuntimeError" in caplog.text
    assert secret_payload not in caplog.text


@_MODULES
def test_send_command_401_rejects_older_refreshed_token_and_preserves_cache(
    module,
):
    now = int(time.time())
    older_token = _make_routing_jwt({"exp": now + 1800})
    newer_token = _make_routing_jwt({"exp": now + 7200})
    sandbox = _make_mock_sandbox(newer_token)
    original_conn = sandbox.connection_info
    client = module.Sandboxes(api_client_=mock.Mock())
    owner = client._refresh_state_owner()
    cached_newer = _make_mock_sandbox(newer_token).connection_info
    module.Sandboxes._record_refresh_result_for(
        owner, _TEST_SANDBOX_RESOURCE_NAME, cached_newer
    )
    module.Sandboxes._record_refresh_result_for(
        owner,
        _TEST_SANDBOX_RESOURCE_NAME,
        _make_mock_sandbox(older_token).connection_info,
    )
    cached_entry = module.Sandboxes._get_cached_refresh_for(
        owner, _TEST_SANDBOX_RESOURCE_NAME
    )
    assert cached_entry is not None
    assert cached_entry[1] is cached_newer

    isolated_client = module.Sandboxes(api_client_=mock.Mock())
    with (
        mock.patch.object(
            isolated_client, "get", return_value=_make_mock_sandbox(older_token)
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "unauthorized"}'),
        ) as mock_req,
    ):
        result = isolated_client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    mock_req.assert_called_once()
    assert sandbox.connection_info is original_conn
    assert result.body == '{"error": "unauthorized"}'


def test_async_send_command_401_rejects_older_refreshed_token():
    now = int(time.time())
    older_token = _make_routing_jwt({"exp": now + 1800})
    newer_token = _make_routing_jwt({"exp": now + 7200})
    sandbox = _make_mock_sandbox(newer_token)
    original_conn = sandbox.connection_info
    async_sandboxes = sandboxes.AsyncSandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            async_sandboxes,
            "get",
            new_callable=mock.AsyncMock,
            return_value=_make_mock_sandbox(older_token),
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "unauthorized"}'),
        ) as mock_req,
    ):
        result = asyncio.run(
            async_sandboxes.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=sandbox,
                path="test/path",
            )
        )

    mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    mock_req.assert_called_once()
    assert sandbox.connection_info is original_conn
    assert result.body == '{"error": "unauthorized"}'


def _run_client_property_sync_worker(
    barrier: threading.Barrier, client: object, sandbox: mock.Mock
):
    barrier.wait(timeout=5)
    return client.sandboxes.send_command(
        http_method="GET",
        access_token="test_token",
        sandbox_environment=sandbox,
        path="test/path",
    )


def test_client_sandboxes_property_shares_refresh_cache_and_coalesces():
    client = agentplatform.Client(
        project=_TEST_PROJECT,
        location=_TEST_LOCATION,
        credentials=_TEST_CREDENTIALS,
    )
    assert client.sandboxes is not client.sandboxes
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    refreshed.connection_info.load_balancer_hostname = (
        "rotated-client.example.vertexai.goog"
    )
    sandboxes_list = [_make_mock_sandbox(expiring) for _ in range(4)]
    barrier = threading.Barrier(4)

    with (
        mock.patch.object(
            sandboxes.Sandboxes,
            "get",
            side_effect=functools.partial(_slow_sync_get, refreshed),
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(
                    _run_client_property_sync_worker, barrier, client, sb
                )
                for sb in sandboxes_list
            ]
            for future in futures:
                future.result()

        readonly_sandbox = _ReadOnlySandboxWrapper(
            _TEST_SANDBOX_RESOURCE_NAME,
            _make_mock_sandbox(expiring).connection_info,
        )
        client.sandboxes.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=readonly_sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 5
    for call in mock_req.call_args_list:
        assert call.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token

    ws_sandbox = _ReadOnlySandboxWrapper(
        f"{_TEST_SANDBOX_RESOURCE_NAME}-ws",
        _make_mock_sandbox(expiring).connection_info,
    )
    ws_refreshed = _make_mock_sandbox(fresh_token)
    ws_refreshed.name = ws_sandbox.name
    ws_refreshed.connection_info.load_balancer_hostname = (
        "rotated-ws-client.example.vertexai.goog"
    )
    with (
        mock.patch.object(
            sandboxes.Sandboxes,
            "generate_access_token",
            return_value="test_token",
        ),
        mock.patch.object(
            sandboxes.Sandboxes, "get", return_value=ws_refreshed
        ) as mock_ws_get,
        mock.patch.object(
            sandboxes.requests,
            "request",
            return_value=_make_http_response(200, '{"endpoint": "cdp/client"}'),
        ),
    ):
        ws_url, ws_headers = client.sandboxes.generate_browser_ws_headers(
            sandbox_environment=ws_sandbox,
            service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
            timeout=3600,
        )

    mock_ws_get.assert_called_once_with(name=ws_sandbox.name)
    assert ws_url == "wss://rotated-ws-client.example.vertexai.goog/cdp/client"
    assert (
        ws_headers["Sec-WebSocket-Protocol"]
        == f"v1.stream, test_token, {fresh_token}, 9222"
    )


async def _run_concurrent_client_aio_commands(
    client: agentplatform.Client, sandboxes_list: list[mock.Mock]
) -> None:
    await asyncio.gather(
        *[
            client.aio.sandboxes.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=sb,
                path="test/path",
            )
            for sb in sandboxes_list
        ]
    )


def test_client_aio_sandboxes_property_shares_refresh_cache_and_coalesces():
    client = agentplatform.Client(
        project=_TEST_PROJECT,
        location=_TEST_LOCATION,
        credentials=_TEST_CREDENTIALS,
    )
    assert client.aio.sandboxes is not client.aio.sandboxes
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    fresh_token = _make_routing_jwt({"exp": now + 3600})
    refreshed = _make_mock_sandbox(fresh_token)
    sandboxes_list = [_make_mock_sandbox(expiring) for _ in range(4)]

    with (
        mock.patch.object(
            sandboxes.AsyncSandboxes,
            "get",
            new_callable=mock.AsyncMock,
            side_effect=functools.partial(_slow_async_get, refreshed),
        ) as mock_get,
        mock.patch.object(
            sandboxes.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        asyncio.run(_run_concurrent_client_aio_commands(client, sandboxes_list))
        readonly_sandbox = _ReadOnlySandboxWrapper(
            _TEST_SANDBOX_RESOURCE_NAME,
            _make_mock_sandbox(expiring).connection_info,
        )
        asyncio.run(
            client.aio.sandboxes.send_command(
                http_method="GET",
                access_token="test_token",
                sandbox_environment=readonly_sandbox,
                path="test/path",
            )
        )

    mock_get.assert_awaited_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 5
    for call in mock_req.call_args_list:
        assert call.kwargs["headers"]["X-Sandbox-Routing-Token"] == fresh_token

    ws_sandbox = _ReadOnlySandboxWrapper(
        f"{_TEST_SANDBOX_RESOURCE_NAME}-aiows",
        _make_mock_sandbox(expiring).connection_info,
    )
    ws_refreshed = _make_mock_sandbox(fresh_token)
    ws_refreshed.name = ws_sandbox.name
    ws_refreshed.connection_info.load_balancer_hostname = (
        "rotated-aio-ws-client.example.vertexai.goog"
    )
    with (
        mock.patch.object(
            sandboxes.AsyncSandboxes,
            "generate_access_token",
            new_callable=mock.AsyncMock,
            return_value="test_token",
        ),
        mock.patch.object(
            sandboxes.AsyncSandboxes,
            "get",
            new_callable=mock.AsyncMock,
            return_value=ws_refreshed,
        ) as mock_ws_get,
        mock.patch.object(
            sandboxes.requests,
            "request",
            return_value=_make_http_response(
                200, '{"endpoint": "cdp/aioclient"}'
            ),
        ),
    ):
        ws_url, ws_headers = asyncio.run(
            client.aio.sandboxes.generate_browser_ws_headers(
                sandbox_environment=ws_sandbox,
                service_account_email=_TEST_SERVICE_ACCOUNT_EMAIL,
                timeout=3600,
            )
        )

    mock_ws_get.assert_awaited_once_with(name=ws_sandbox.name)
    assert (
        ws_url == "wss://rotated-aio-ws-client.example.vertexai.goog/cdp/aioclient"
    )
    assert (
        ws_headers["Sec-WebSocket-Protocol"]
        == f"v1.stream, test_token, {fresh_token}, 9222"
    )


def test_vertexai_agent_engines_sandboxes_property_shares_refresh_state():
    agent_engines = vertexai_agent_engines.AgentEngines(api_client_=mock.Mock())
    assert agent_engines.sandboxes is not agent_engines.sandboxes
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    still_expiring = _make_routing_jwt({"exp": now + 90})
    refreshed = _make_mock_sandbox(still_expiring)
    sandboxes_list = [_make_mock_sandbox(expiring) for _ in range(4)]
    barrier = threading.Barrier(4)

    with (
        mock.patch.object(
            vertexai_sandboxes.Sandboxes,
            "get",
            side_effect=functools.partial(_slow_sync_get, refreshed),
        ) as mock_get,
        mock.patch.object(
            vertexai_sandboxes.requests,
            "request",
            return_value=_make_http_response(200),
        ) as mock_req,
    ):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(
                    _run_client_property_sync_worker,
                    barrier,
                    agent_engines,
                    sb,
                )
                for sb in sandboxes_list
            ]
            for future in futures:
                future.result()

        agent_engines.sandboxes.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=_make_mock_sandbox(expiring),
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 5
    for call in mock_req.call_args_list:
        assert (
            call.kwargs["headers"]["X-Sandbox-Routing-Token"] == still_expiring
        )


@_MODULES
def test_is_token_not_older_rejects_malformed_candidate_for_valid_jwt_baseline(
    module,
):
    now = int(time.time())
    valid_jwt = _make_routing_jwt({"exp": now + 3600})
    newer_jwt = _make_routing_jwt({"exp": now + 7200})
    older_jwt = _make_routing_jwt({"exp": now + 1800})
    check = module.Sandboxes._is_token_not_older
    assert check(newer_jwt, valid_jwt)
    assert not check(older_jwt, valid_jwt)
    assert not check("malformed_non_jwt", valid_jwt)
    assert not check("a.!!!.c", valid_jwt)
    assert check(valid_jwt, "opaque_baseline")
    assert check("opaque_candidate", "opaque_baseline")


@_MODULES
def test_send_command_non_psc_missing_lb_failure_does_not_suppress_psc_refresh(
    module,
):
    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    psc_token = _make_routing_jwt({"exp": now + 3600})
    lb_sandbox = _make_mock_sandbox(expiring)
    missing_lb_refreshed = _make_mock_sandbox(psc_token)
    missing_lb_refreshed.connection_info.load_balancer_hostname = None
    missing_lb_refreshed.connection_info.load_balancer_ip = None
    psc_sandbox = _make_mock_sandbox(expiring)
    psc_sandbox.connection_info.load_balancer_hostname = None
    psc_sandbox.connection_info.load_balancer_ip = None
    psc_refreshed = _make_mock_sandbox(psc_token)
    psc_refreshed.connection_info.load_balancer_hostname = None
    psc_refreshed.connection_info.load_balancer_ip = None
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            client, "get", side_effect=[missing_lb_refreshed, psc_refreshed]
        ) as mock_get,
        mock.patch.object(
            module.requests, "request", return_value=_make_http_response(200)
        ) as mock_req,
    ):
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=lb_sandbox,
            path="test/path",
        )
        client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=psc_sandbox,
            path="test/path",
            psc_endpoint="10.0.0.5",
        )

    assert mock_get.call_count == 2
    assert (
        mock_req.call_args_list[0].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == expiring
    )
    assert (
        mock_req.call_args_list[1].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == psc_token
    )
    assert psc_sandbox.connection_info is psc_refreshed.connection_info


def _get_while_externally_rotated(
    sandbox: mock.Mock,
    rotated_conn: object,
    stale_refreshed: mock.Mock,
    name: str,
) -> mock.Mock:
    del name
    sandbox.connection_info = rotated_conn
    return stale_refreshed


@_MODULES
def test_send_command_401_rejects_token_older_than_current_token(module):
    now = int(time.time())
    t1_sent = _make_routing_jwt({"exp": now + 1800})
    t2_stale = _make_routing_jwt({"exp": now + 3600})
    t3_rotated = _make_routing_jwt({"exp": now + 7200})
    sandbox = _make_mock_sandbox(t1_sent)
    rotated_conn = _make_mock_sandbox(t3_rotated).connection_info
    stale_refreshed = _make_mock_sandbox(t2_stale)
    client = module.Sandboxes(api_client_=mock.Mock())

    with (
        mock.patch.object(
            client,
            "get",
            side_effect=functools.partial(
                _get_while_externally_rotated,
                sandbox,
                rotated_conn,
                stale_refreshed,
            ),
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            return_value=_make_http_response(401, '{"error": "unauthorized"}'),
        ) as mock_req,
    ):
        result = client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )

    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    mock_req.assert_called_once()
    assert sandbox.connection_info is rotated_conn
    assert result.body == '{"error": "unauthorized"}'


@_MODULES
def test_is_token_not_older_accepts_newer_iat_with_shorter_exp(module):
    now = int(time.time())
    old_12h_token = _make_routing_jwt({"iat": now - 600, "exp": now + 43200})
    new_1h_token = _make_routing_jwt({"iat": now, "exp": now + 3600})
    assert module.Sandboxes._is_token_not_older(new_1h_token, old_12h_token)
    assert not module.Sandboxes._is_token_not_older(old_12h_token, new_1h_token)


@_MODULES
def test_send_command_proactive_cache_hit_401_triggers_reactive_refresh(module):
    now = int(time.time())
    stale_token = _make_routing_jwt({"exp": now + 60})
    cached_revoked = _make_routing_jwt({"iat": now, "exp": now + 3600})
    rotated_fresh = _make_routing_jwt({"iat": now + 60, "exp": now + 7200})
    client = module.Sandboxes(api_client_=mock.Mock())
    owner = client._refresh_state_owner()
    module.Sandboxes._record_refresh_result_for(
        owner,
        _TEST_SANDBOX_RESOURCE_NAME,
        _make_mock_sandbox(cached_revoked).connection_info,
        now_monotonic=100.0,
    )
    sandbox = _make_mock_sandbox(stale_token)
    with (
        mock.patch.object(module.time, "monotonic", return_value=200.0),
        mock.patch.object(
            client, "get", return_value=_make_mock_sandbox(rotated_fresh)
        ) as mock_get,
        mock.patch.object(
            module.requests,
            "request",
            side_effect=[
                _make_http_response(401, '{"error": "revoked"}'),
                _make_http_response(200, '{"ok": true}'),
            ],
        ) as mock_req,
    ):
        result = client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )
    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert mock_req.call_count == 2
    assert (
        mock_req.call_args_list[0].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == cached_revoked
    )
    assert (
        mock_req.call_args_list[1].kwargs["headers"]["X-Sandbox-Routing-Token"]
        == rotated_fresh
    )
    assert result.body == '{"ok": true}'


def test_failed_refresh_preserves_prior_fetched_at():
    from agentplatform._genai import (
        _sandbox_routing_token_utils,
    )

    now = int(time.time())
    owner = mock.Mock()
    first_conn = _make_mock_sandbox(
        _make_routing_jwt({"exp": now + 3600})
    ).connection_info
    _sandbox_routing_token_utils.record_refresh_result_for(
        owner,
        _TEST_SANDBOX_RESOURCE_NAME,
        first_conn,
        now_monotonic=100.0,
    )
    _sandbox_routing_token_utils.record_refresh_result_for(
        owner,
        _TEST_SANDBOX_RESOURCE_NAME,
        None,
        now_monotonic=500.0,
    )
    entry = _sandbox_routing_token_utils.get_cached_refresh_for(
        owner, _TEST_SANDBOX_RESOURCE_NAME
    )
    assert entry is not None
    fetched_at, stored_info, failure_until = entry
    assert fetched_at == 100.0
    assert stored_info is first_conn
    assert failure_until == 530.0


class _NoWeakRefLoop:
    __slots__ = ("_closed",)

    def __init__(self, closed=False):
        self._closed = closed

    def is_closed(self):
        return self._closed


def test_async_refresh_lock_non_weakrefable_loop_fallback():
    from agentplatform._genai import (
        _sandbox_routing_token_utils,
    )

    owner = mock.Mock()
    loop_1 = _NoWeakRefLoop()
    loop_2 = _NoWeakRefLoop(closed=True)
    lock_a = _sandbox_routing_token_utils.get_async_lock(
        owner, _TEST_SANDBOX_RESOURCE_NAME, loop=loop_1
    )
    lock_b = _sandbox_routing_token_utils.get_async_lock(
        owner, _TEST_SANDBOX_RESOURCE_NAME, loop=loop_1
    )
    assert lock_a is lock_b
    _sandbox_routing_token_utils.get_async_lock(
        owner, _TEST_SANDBOX_RESOURCE_NAME, loop=loop_2
    )
    lock_c = _sandbox_routing_token_utils.get_async_lock(
        owner, _TEST_SANDBOX_RESOURCE_NAME, loop=loop_1
    )
    assert lock_c is lock_a


def test_send_command_real_pydantic_vertexai_sandbox_environment():
    from vertexai._genai import types as vertexai_types

    now = int(time.time())
    expiring = _make_routing_jwt({"exp": now + 60})
    fresh = _make_routing_jwt({"exp": now + 3600})
    sandbox = vertexai_types.SandboxEnvironment(
        name=_TEST_SANDBOX_RESOURCE_NAME,
        connection_info=vertexai_types.SandboxEnvironmentConnectionInfo(
            load_balancer_hostname="sandbox.example.com",
            routing_token=expiring,
        ),
    )
    refreshed = vertexai_types.SandboxEnvironment(
        name=_TEST_SANDBOX_RESOURCE_NAME,
        connection_info=vertexai_types.SandboxEnvironmentConnectionInfo(
            load_balancer_hostname="sandbox.example.com",
            routing_token=fresh,
        ),
    )
    client = vertexai_sandboxes.Sandboxes(api_client_=mock.Mock())
    with (
        mock.patch.object(client, "get", return_value=refreshed) as mock_get,
        mock.patch.object(
            vertexai_sandboxes.requests,
            "request",
            return_value=_make_http_response(200, '{"ok": true}'),
        ) as mock_req,
    ):
        result = client.send_command(
            http_method="GET",
            access_token="test_token",
            sandbox_environment=sandbox,
            path="test/path",
        )
    mock_get.assert_called_once_with(name=_TEST_SANDBOX_RESOURCE_NAME)
    assert (
        mock_req.call_args.kwargs["headers"]["X-Sandbox-Routing-Token"]
        == fresh
    )
    assert sandbox.connection_info.routing_token == fresh
    assert result.body == '{"ok": true}'
