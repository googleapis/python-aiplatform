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

import importlib
import os
from unittest import mock

from google import auth
from google.auth import credentials as auth_credentials
import agentplatform
from agentplatform._genai import _runtimes_utils
from agentplatform._genai import types as _genai_types
from google.genai import types as genai_types
import pytest


from a2a.types import AgentSkill

from agentplatform.frameworks.a2a import A2aAgent
from agentplatform.frameworks.a2a import create_agent_card


_TEST_LOCATION = "us-central1"
_TEST_PROJECT = "test-project"
_TEST_RESOURCE_ID = "1028944691210842416"
_TEST_PARENT = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
_TEST_AGENT_ENGINE_RESOURCE_NAME = (
    f"{_TEST_PARENT}/reasoningEngines/{_TEST_RESOURCE_ID}"
)
_TEST_AGENT_ENGINE_DISPLAY_NAME = "test-a2a-agent"
_TEST_STAGING_BUCKET = "gs://test-bucket"
_TEST_CREDENTIALS = mock.Mock(spec=auth_credentials.AnonymousCredentials())
_TEST_SKILL = AgentSkill(
    id="hello_world",
    name="Returns hello world",
    description="just returns hello world",
    tags=["hello world"],
    examples=["hi", "hello world"],
)


def _make_agent() -> A2aAgent:
    card = create_agent_card(
        agent_name="Test",
        description="Test",
        skills=[_TEST_SKILL],
    )
    return A2aAgent(agent_card=card)


@pytest.fixture(scope="module")
def google_auth_mock():
    with mock.patch.object(auth, "default") as google_auth_mock:
        google_auth_mock.return_value = (
            auth_credentials.AnonymousCredentials(),
            _TEST_PROJECT,
        )
        yield google_auth_mock


@pytest.mark.usefixtures("google_auth_mock")
class TestA2aAgentCreate:
    def setup_method(self):
        importlib.reload(agentplatform)
        os.environ["GOOGLE_CLOUD_PROJECT"] = _TEST_PROJECT
        os.environ["GOOGLE_CLOUD_LOCATION"] = _TEST_LOCATION
        self.client = agentplatform.Client(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
        )

    def teardown_method(self):
        for key in [
            "GOOGLE_CLOUD_PROJECT",
            "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION",
            "GOOGLE_CLOUD_LOCATION",
            "GOOGLE_GENAI_USE_VERTEXAI",
        ]:
            os.environ.pop(key, None)

    @mock.patch.object(_runtimes_utils, "_prepare")
    @mock.patch.object(_runtimes_utils, "_await_operation")
    @mock.patch.object(
        _runtimes_utils,
        "_get_reasoning_engine_id",
        return_value=_TEST_RESOURCE_ID,
    )
    def test_create_agent_with_agent_card(
        self,
        mock_get_reasoning_engine_id,
        mock_await_operation,
        mock_prepare,
    ):
        mock_await_operation.return_value = _genai_types.RuntimeOperation(
            response=_genai_types.ReasoningEngine(
                name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            )
        )
        agent = _make_agent()
        with mock.patch.object(
            self.client.runtimes._api_client, "request"
        ) as request_mock:
            request_mock.return_value = genai_types.HttpResponse(body="")
            self.client.runtimes.create(
                agent=agent,
                config=_genai_types.AgentRuntimeConfig(
                    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
                    staging_bucket=_TEST_STAGING_BUCKET,
                ),
            )

        request_mock.assert_called_once()
        _, _, request_dict, _ = request_mock.call_args[0]
        class_methods = request_dict["spec"]["class_methods"]
        assert any("a2a_agent_card" in method for method in class_methods)


class TestA2aPublicCardRoutes:
    """Verifies the public agent card is served at the Agent Runtime card paths."""

    def _build_agent(self):
        """Builds an A2aAgent from the agentplatform framework and runs set_up()."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types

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
        agent = A2aAgent(agent_card=card)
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


class TestCreateAgentCard:
    """Tests for create_agent_card security_schemes, security, and kwargs support."""

    def test_create_agent_card_with_security_and_kwargs(self):
        """Verifies create_agent_card forwards security_schemes, security, and kwargs."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types

        # pylint: enable=g-import-not-at-top
        security_schemes = {
            "bearer_auth": a2a_types.SecurityScheme(
                http_auth_security_scheme=a2a_types.HTTPAuthSecurityScheme(
                    scheme="Bearer",
                    bearer_format="JWT",
                )
            )
        }
        security = [{"bearer_auth": ["read"]}]

        card = create_agent_card(
            agent_name="Secure Agent",
            description="An agent with security schemes",
            skills=[_TEST_SKILL],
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
        ) == ["read"]

    def test_create_agent_card_with_security_requirement_proto(self):
        """Verifies create_agent_card accepts SecurityRequirement, StringList, and wrapper dicts."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types

        # pylint: enable=g-import-not-at-top
        security = [
            a2a_types.SecurityRequirement(
                schemes={"bearer_auth": a2a_types.StringList(list=["read"])}
            ),
            {"oauth2": a2a_types.StringList(list=["write"])},
            {"schemes": {"api_key": ["admin"]}},
            {"schemes": ["custom_scope"]},
        ]

        card = create_agent_card(
            agent_name="Secure Agent",
            description="An agent with security requirements",
            skills=[_TEST_SKILL],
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
        import sys

        # pylint: enable=g-import-not-at-top
        mock_a2a_types = mock.MagicMock()
        del mock_a2a_types.AgentCard.DESCRIPTOR
        mock_a2a_types.AgentCard.side_effect = lambda **kw: kw
        monkeypatch.setitem(sys.modules, "a2a.types", mock_a2a_types)

        security = [{"oauth2": ["openid"]}]
        card = create_agent_card(
            agent_name="Fallback Agent",
            description="Fallback description",
            skills=[_TEST_SKILL],
            security=security,
        )
        assert card["security"] == security


class TestA2aAgentSetUpUrlAndLocation:
    """Tests A2aAgent.set_up() URL preservation, placeholder rewrite, and location."""

    def test_set_up_rewrites_default_placeholder_url_with_runtime_location(self):
        """Legacy default placeholder URL is rewritten using runtime location."""
        agent = _make_agent()
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_LOCATION": "us-west1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent.set_up()
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "us-west1"
            expected_url = (
                "https://us-east1-aiplatform.googleapis.com/v1beta1/"
                f"projects/{_TEST_PROJECT}/locations/us-east1/"
                "reasoningEngines/123456/a2a"
            )
            assert agent.agent_card.supported_interfaces[0].url == expected_url

    def test_set_up_rewrites_placeholder_and_empty_urls_across_versions(self):
        """Placeholder and empty URLs are rewritten across all versions."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
        card = a2a_types.AgentCard(
            name="MultiVersion",
            description="Multi-version legacy agent",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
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
        agent = A2aAgent(agent_card=card)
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
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "europe-west1"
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

    def test_set_up_preserves_explicit_v2_ingress_urls_across_versions(self):
        """Explicit V2 ingress URLs are preserved consistently across versions."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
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
            skills=[_TEST_SKILL],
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
        agent = A2aAgent(agent_card=card)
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

    def test_set_up_populates_empty_supported_interfaces(self):
        """Empty supported_interfaces gets a default HTTP+JSON interface."""
        agent = _make_agent()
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

    def test_set_up_preserves_custom_localhost_path_and_propagates_to_blank(
        self,
    ):
        """Explicit primary URL stays intact and fills blank secondary URL."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
        custom_url = "http://localhost:9999/custom/a2a"
        card = a2a_types.AgentCard(
            name="BoundaryAgent",
            description="Boundary URL test agent",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url=custom_url,
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="   ",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        agent = A2aAgent(agent_card=card)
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
            assert [iface.url for iface in ifaces] == [custom_url, custom_url]

    def test_set_up_rewrites_uppercase_placeholder_and_whitespace_urls(self):
        """Case-insensitive placeholder and whitespace URLs are rewritten."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
        card = a2a_types.AgentCard(
            name="CaseAgent",
            description="Case-insensitive placeholder test",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url="HTTP://LOCALHOST:9999/",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url="   ",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="0.3",
                ),
            ],
        )
        agent = A2aAgent(agent_card=card)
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
            ifaces = agent.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces] == [
                expected_url,
                expected_url,
            ]

    def test_local_set_up_clone_and_deployed_set_up_updates_url(self):
        """Local set_up() -> clone() -> cloudpickle -> set_up() updates cards."""
        # pylint: disable=g-import-not-at-top
        import cloudpickle

        # pylint: enable=g-import-not-at-top
        card = create_agent_card(
            agent_name="LocalThenDeploy",
            description="Test local set_up before clone and deploy",
            skills=[_TEST_SKILL],
        )
        agent = A2aAgent(agent_card=card, extended_agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "local-proj",
                "GOOGLE_CLOUD_LOCATION": "us-central1",
            },
            clear=True,
        ):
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
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "europe-west1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "424242",
            },
            clear=True,
        ):
            restored.set_up()
            expected_url = (
                "https://europe-west1-aiplatform.googleapis.com/v1beta1/"
                "projects/prod-proj/locations/europe-west1/"
                "reasoningEngines/424242/a2a"
            )
            restored_url = restored.agent_card.supported_interfaces[0].url
            assert restored_url == expected_url
            assert restored_ext.supported_interfaces[0].url == expected_url

    def test_clone_preserves_non_http_json_secondary_matching_auto_url(self):
        """clone() does not reset non-HTTP+JSON secondary interfaces."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
        local_url = (
            "https://us-central1-aiplatform.googleapis.com/v1beta1/"
            "projects/local-proj/locations/us-central1/"
            "reasoningEngines/test-agent-engine/a2a"
        )
        card = a2a_types.AgentCard(
            name="MixedBinding",
            description="Primary HTTP+JSON and secondary GRPC",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url="http://localhost:9999/",
                    protocol_binding=TransportProtocol.HTTP_JSON,
                    protocol_version="1.0",
                ),
                a2a_types.AgentInterface(
                    url=local_url,
                    protocol_binding=TransportProtocol.GRPC,
                    protocol_version="1.0",
                ),
            ],
        )
        agent = A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "local-proj",
                "GOOGLE_CLOUD_LOCATION": "us-central1",
            },
            clear=True,
        ):
            agent.set_up()

        cloned = agent.clone()
        ifaces = cloned.agent_card.supported_interfaces
        assert [iface.url for iface in ifaces] == [
            "http://localhost:9999/",
            local_url,
        ]

    def test_set_up_skips_url_rewrite_when_location_missing(self):
        """Missing location does not interpolate None into the card URL."""
        agent = _make_agent()
        with mock.patch.dict(os.environ, {}, clear=True):
            agent.set_up()
            assert agent.agent_card.supported_interfaces[0].url == (
                "http://localhost:9999/"
            )

    def test_set_up_skips_global_location_and_missing_project(self):
        """Global location or missing project skips v1beta1 URL rewriting."""
        agent = _make_agent()
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_LOCATION": " global ",
            },
            clear=True,
        ):
            agent.set_up()
            assert "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION" not in os.environ
            assert agent.agent_card.supported_interfaces[0].url == (
                "http://localhost:9999/"
            )

        agent2 = _make_agent()
        with mock.patch.dict(
            os.environ,
            {"GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1"},
            clear=True,
        ):
            agent2.set_up()
            assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "us-east1"
            assert agent2.agent_card.supported_interfaces[0].url == (
                "http://localhost:9999/"
            )

    def test_extended_card_grpc_primary_not_rewritten_or_copied(self):
        """GRPC primary on extended_agent_card stays intact and does not leak."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
        card = create_agent_card(
            agent_name="PrimaryHttp",
            description="HTTP+JSON primary card",
            skills=[_TEST_SKILL],
        )
        grpc_url = "https://grpc.example.com"
        ext_card = a2a_types.AgentCard(
            name="ExtendedGrpc",
            description="Extended card with GRPC primary",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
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
        agent = A2aAgent(agent_card=card, extended_agent_card=ext_card)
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
            ext_ifaces = ext_card.supported_interfaces
            assert [iface.url for iface in ext_ifaces] == [
                grpc_url,
                expected_url,
            ]

        ext_placeholder = a2a_types.AgentCard(
            name="ExtendedGrpcPlaceholder",
            description="GRPC primary with placeholder URL",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url="http://localhost:9999/",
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
        card2 = create_agent_card(
            agent_name="PrimaryHttp2",
            description="HTTP+JSON primary card 2",
            skills=[_TEST_SKILL],
        )
        agent2 = A2aAgent(agent_card=card2, extended_agent_card=ext_placeholder)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us-east1",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent2.set_up()
            ext2_ifaces = ext_placeholder.supported_interfaces
            assert [iface.url for iface in ext2_ifaces] == [
                "http://localhost:9999/",
                expected_url,
            ]
            ext_placeholder.supported_interfaces[0].url = expected_url
            cloned = agent2.clone()
            # pylint: disable=protected-access
            cloned_ext = cloned._tmpl_attrs["extended_agent_card"]
            # pylint: enable=protected-access
            cloned_ifaces = cloned_ext.supported_interfaces
            assert [iface.url for iface in cloned_ifaces] == [
                expected_url,
                "http://localhost:9999/",
            ]

    def test_clone_preserves_explicit_primary_matching_new_url(self):
        """clone() does not wipe explicit primary URL even when == new_url."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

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
            skills=[_TEST_SKILL],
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
            skills=[_TEST_SKILL],
            supported_interfaces=[],
        )
        agent = A2aAgent(agent_card=card, extended_agent_card=ext)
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

    def test_mrep_whitespace_and_url_validation(self):
        """mREP host, whitespace/invalid coords, strict binding, urlsplit."""
        # pylint: disable=g-import-not-at-top
        from a2a import types as a2a_types
        from a2a.utils.constants import TransportProtocol

        # pylint: enable=g-import-not-at-top
        agent = _make_agent()
        oversized_loc = "us-" + "a" * 50
        for bad_env in (
            {
                "GOOGLE_CLOUD_PROJECT": "   ",
                "GOOGLE_CLOUD_LOCATION": "us-east1",
            },
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_LOCATION": "   ",
            },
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
                agent.set_up()
                assert agent.agent_card.supported_interfaces[0].url == (
                    "http://localhost:9999/"
                )

        # Whitespace-padded valid primary URL strips cleanly when propagated.
        stripped_url = "https://custom.example.com/v1/a2a"
        card = a2a_types.AgentCard(
            name="PaddedPrimary",
            description="Padded valid primary plus blank HTTP+JSON and unset",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
            supported_interfaces=[
                a2a_types.AgentInterface(
                    url=f"  {stripped_url}  ",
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
        agent2 = A2aAgent(agent_card=card)
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": " us ",
                "GOOGLE_CLOUD_LOCATION": "   ",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent2.set_up()
            assert os.environ["GOOGLE_CLOUD_LOCATION"] == "us"
            ifaces2 = agent2.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces2] == [
                f"  {stripped_url}  ",
                stripped_url,
                "",
            ]

        # mREP location formats aiplatform.<loc>.rep.googleapis.com and invalid
        # scheme primary is not propagated onto blank secondary HTTP+JSON.
        card3 = a2a_types.AgentCard(
            name="MrepInvalidPrimary",
            description="Invalid scheme primary with blank secondary",
            version="1.0.0",
            default_input_modes=["text/plain"],
            default_output_modes=["text/plain"],
            capabilities=a2a_types.AgentCapabilities(),
            skills=[_TEST_SKILL],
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
            ],
        )
        agent3 = A2aAgent(agent_card=card3)
        expected_mrep = (
            "https://aiplatform.us.rep.googleapis.com/v1beta1/"
            f"projects/{_TEST_PROJECT}/locations/us/"
            "reasoningEngines/123456/a2a"
        )
        with mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": _TEST_PROJECT,
                "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION": "us",
                "GOOGLE_CLOUD_AGENT_ENGINE_ID": "123456",
            },
            clear=True,
        ):
            agent3.set_up()
            ifaces3 = agent3.agent_card.supported_interfaces
            assert [iface.url for iface in ifaces3] == [
                "ftp://invalid.example.com/a2a",
                expected_mrep,
            ]
        cloned3 = agent3.clone()
        cloned_ifaces3 = cloned3.agent_card.supported_interfaces
        assert [iface.url for iface in cloned_ifaces3] == [
            "ftp://invalid.example.com/a2a",
            "http://localhost:9999/",
        ]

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
                skills=[_TEST_SKILL],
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
            bad_agent = A2aAgent(agent_card=bad_card)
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
                skills=[_TEST_SKILL],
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
            lb_agent = A2aAgent(agent_card=lb_card)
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
