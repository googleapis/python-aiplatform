# Copyright 2023 Google LLC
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
import copy
import importlib
from unittest import mock

from google.cloud import aiplatform
from google.cloud.aiplatform import vertex_ray
import test_constants as tc
import pytest
import ray


# -*- coding: utf-8 -*-

_TEST_CLIENT_CONTEXT = ray.client_builder.ClientContext(
    dashboard_url=tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS,
    python_version="MOCK_PYTHON_VERSION",
    ray_version="MOCK_RAY_VERSION",
    ray_commit="MOCK_RAY_COMMIT",
    _num_clients=1,
    _context_to_restore=None,
)

_TEST_VERTEX_RAY_CLIENT_CONTEXT = vertex_ray.client_builder._VertexRayClientContext(
    persistent_resource_id="MOCK_PERSISTENT_RESOURCE_ID",
    ray_head_uris={
        "RAY_DASHBOARD_URI": tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS,
        "RAY_HEAD_NODE_INTERNAL_IP": tc.ClusterConstants.TEST_VERTEX_RAY_HEAD_NODE_IP,
    },
    ray_client_context=_TEST_CLIENT_CONTEXT,
)

_TEST_VERTEX_RAY_CLIENT_CONTEXT_PUBLIC = (
    vertex_ray.client_builder._VertexRayClientContext(
        persistent_resource_id="MOCK_PERSISTENT_RESOURCE_ID",
        ray_head_uris={
            "RAY_DASHBOARD_URI": tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS,
            "RAY_CLIENT_ENDPOINT": tc.ClusterConstants.TEST_VERTEX_RAY_CLIENT_ENDPOINT,
        },
        ray_client_context=_TEST_CLIENT_CONTEXT,
    )
)


@pytest.fixture
def ray_client_init_mock():
    with mock.patch.object(ray.ClientBuilder, "__init__") as ray_client_init:
        ray_client_init.return_value = None
        yield ray_client_init


@pytest.fixture
def ray_client_connect_mock():
    with mock.patch.object(ray.ClientBuilder, "connect") as ray_client_connect:
        ray_client_connect.return_value = _TEST_CLIENT_CONTEXT
        yield ray_client_connect


@pytest.fixture
def get_persistent_resource_status_running_mock():
    with mock.patch.object(
        vertex_ray.util._gapic_utils, "get_persistent_resource"
    ) as resolve_head_ip:
        resolve_head_ip.return_value = tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL
        yield resolve_head_ip


@pytest.fixture
def get_persistent_resource_status_running_no_ray_mock():
    with mock.patch.object(
        vertex_ray.util._gapic_utils, "get_persistent_resource"
    ) as resolve_head_ip:
        resolve_head_ip.return_value = tc.ClusterConstants.TEST_RESPONSE_NO_RAY_RUNNING
        yield resolve_head_ip


@pytest.fixture
def get_persistent_resource_status_running_byosa_public_mock():
    with mock.patch.object(
        vertex_ray.util._gapic_utils, "get_persistent_resource"
    ) as resolve_head_ip:
        resolve_head_ip.return_value = tc.ClusterConstants.TEST_RESPONSE_1_POOL_BYOSA
        yield resolve_head_ip


@pytest.fixture
def get_persistent_resource_status_running_byosa_private_mock():
    with mock.patch.object(
        vertex_ray.util._gapic_utils, "get_persistent_resource"
    ) as resolve_head_ip:
        resolve_head_ip.return_value = (
            tc.ClusterConstants.TEST_RESPONSE_1_POOL_BYOSA_PRIVATE
        )
        yield resolve_head_ip


class TestClientBuilder:
    def setup_method(self):
        importlib.reload(aiplatform.initializer)
        importlib.reload(aiplatform)

    def teardown_method(self):
        aiplatform.initializer.global_pool.shutdown(wait=True)

    @tc.rovminversion
    @pytest.mark.usefixtures("get_persistent_resource_status_running_mock")
    def test_init_with_full_resource_name(
        self,
        ray_client_init_mock,
    ):
        vertex_ray.ClientBuilder(tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS)
        ray_client_init_mock.assert_called_once_with(
            tc.ClusterConstants.TEST_VERTEX_RAY_HEAD_NODE_IP,
        )

    @tc.rovminversion
    @pytest.mark.usefixtures(
        "get_persistent_resource_status_running_mock", "google_auth_mock"
    )
    def test_init_with_cluster_name(
        self,
        ray_client_init_mock,
        get_project_number_mock,
    ):
        aiplatform.init(project=tc.ProjectConstants.TEST_GCP_PROJECT_ID)

        vertex_ray.ClientBuilder(tc.ClusterConstants.TEST_VERTEX_RAY_PR_ID)
        get_project_number_mock.assert_called_once_with(
            name="projects/{}".format(tc.ProjectConstants.TEST_GCP_PROJECT_ID)
        )
        ray_client_init_mock.assert_called_once_with(
            tc.ClusterConstants.TEST_VERTEX_RAY_HEAD_NODE_IP,
        )

    @tc.rovminversion
    @pytest.mark.usefixtures("get_persistent_resource_status_running_mock")
    def test_connect_running(self, ray_client_connect_mock):
        connect_result = vertex_ray.ClientBuilder(
            tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
        ).connect()
        ray_client_connect_mock.assert_called_once_with()
        assert connect_result == _TEST_VERTEX_RAY_CLIENT_CONTEXT
        assert (
            connect_result.persistent_resource_id
            == tc.ClusterConstants.TEST_VERTEX_RAY_PR_ID
        )

    @tc.rovminversion
    @pytest.mark.usefixtures("get_persistent_resource_status_running_no_ray_mock")
    def test_connect_running_no_ray(self, ray_client_connect_mock):
        expected_message = (
            "Ray Cluster ",
            tc.ClusterConstants.TEST_VERTEX_RAY_PR_ID,
            " failed to start Head node properly.",
        )
        with pytest.raises(ValueError) as exception:
            vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            ).connect()

            ray_client_connect_mock.assert_called_once_with()
            assert str(exception.value) == expected_message

    @tc.rovminversion
    @pytest.mark.usefixtures("get_persistent_resource_status_running_byosa_public_mock")
    def test_connect_running_byosa_public(self, ray_client_connect_mock):
        connect_result = vertex_ray.ClientBuilder(
            tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
        ).connect()
        ray_client_connect_mock.assert_called_once_with()
        assert connect_result == _TEST_VERTEX_RAY_CLIENT_CONTEXT_PUBLIC
        assert (
            connect_result.persistent_resource_id
            == tc.ClusterConstants.TEST_VERTEX_RAY_PR_ID
        )

    @tc.rovminversion
    @pytest.mark.usefixtures(
        "get_persistent_resource_status_running_byosa_private_mock"
    )
    def test_connect_running_byosa_private(self, ray_client_connect_mock):
        expected_message = (
            "Ray Cluster ",
            tc.ClusterConstants.TEST_VERTEX_RAY_PR_ID,
            " failed to start Head node properly because custom service"
            " account isn't supported in peered VPC network. ",
        )
        with pytest.raises(ValueError) as exception:
            vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            ).connect()

            ray_client_connect_mock.assert_called_once_with()
            assert str(exception.value) == expected_message

    @tc.rovminversion
    @pytest.mark.parametrize(
        "address",
        [
            "bad/format/address",
            "must/have/exactly/five/backslashes/no/more/or/less",
            "do/not/append/a/trailing/backslash/",
            tc.ClusterConstants.TEST_VERTEX_RAY_HEAD_NODE_IP,  # cannot input raw head node ip
        ],
    )
    def test_bad_format_address(self, address):
        expected_message = (
            "[Ray on Vertex AI]: Address must be in the following format: "
            "vertex_ray://projects/<project_num>/locations/<region>/"
            "persistentResources/<pr_id> or vertex_ray://<pr_id>."
        )

        with pytest.raises(ValueError) as exception:
            vertex_ray.ClientBuilder(address)

        assert str(exception.value) == expected_message

    @pytest.mark.parametrize(
        "untrusted_endpoint",
        [
            "example.com:443",
            "example.com/?note=.ray.vertexai.goog",
            "evil-ray.vertexai.goog:443",
            "ray.vertexai.goog@example.com:443",
            "https://88888.us-central1-1234567.ray.vertexai.goog:443",
        ],
    )
    def test_init_rejects_untrusted_public_client_endpoint(
        self, untrusted_endpoint, ray_client_init_mock
    ):
        poisoned_response = copy.deepcopy(
            tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL_BYOSA
        )
        poisoned_response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            untrusted_endpoint
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=poisoned_response,
        ):
            with pytest.raises(ValueError, match="Invalid Ray client endpoint"):
                vertex_ray.ClientBuilder(
                    tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
                )

        ray_client_init_mock.assert_not_called()

    @pytest.mark.usefixtures("ray_client_init_mock")
    def test_connect_rejects_untrusted_public_endpoint_before_token(
        self, ray_client_connect_mock
    ):
        valid_response = copy.deepcopy(
            tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL_BYOSA
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=valid_response,
        ):
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
        builder.response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            "example.com/?note=.ray.vertexai.goog"
        )
        with mock.patch.object(
            vertex_ray.util._validation_utils, "get_bearer_token"
        ) as get_bearer_token_mock:
            with pytest.raises(ValueError, match="Invalid Ray client endpoint"):
                builder.connect()

        get_bearer_token_mock.assert_not_called()
        ray_client_connect_mock.assert_not_called()

    @pytest.mark.parametrize(
        "trusted_endpoint",
        [
            "88888.us-central1-1234567.ray.vertexai.goog:443",
            "88888.us-central1-1234567.staging-ray.vertexai.goog:443",
            "88888.us-central1-1234567.autopush-ray.vertexai.goog:443",
        ],
    )
    @pytest.mark.usefixtures("google_auth_mock")
    def test_connect_accepts_trusted_public_client_endpoint(
        self, trusted_endpoint, ray_client_init_mock, ray_client_connect_mock
    ):
        aiplatform.init(project=tc.ProjectConstants.TEST_GCP_PROJECT_ID)
        response = copy.deepcopy(
            tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL_BYOSA
        )
        response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            trusted_endpoint
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ), mock.patch.object(
            vertex_ray.util._validation_utils,
            "get_bearer_token",
            return_value=tc.ClusterConstants.TEST_BEARER_TOKEN,
        ) as get_bearer_token_mock:
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
            connect_result = builder.connect()

        ray_client_init_mock.assert_called_once_with(trusted_endpoint)
        get_bearer_token_mock.assert_called_once_with()
        ray_client_connect_mock.assert_called_once_with()
        assert connect_result.persistent_resource_id == (
            tc.ClusterConstants.TEST_VERTEX_RAY_PR_ID
        )

    def test_connect_psci_endpoint_does_not_attach_bearer_token(
        self, ray_client_init_mock, ray_client_connect_mock
    ):
        response = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            "5.6.7.8:10001"
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ), mock.patch.object(
            vertex_ray.util._validation_utils, "get_bearer_token"
        ) as get_bearer_token_mock:
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
            builder.connect()

        ray_client_init_mock.assert_called_once_with("5.6.7.8:10001")
        get_bearer_token_mock.assert_not_called()
        ray_client_connect_mock.assert_called_once_with()

    @pytest.mark.parametrize(
        "untrusted_dashboard_uri",
        [
            "example.com/?note=aiplatform-training.googleusercontent.com",
            'evil.com" onclick="alert(1).aiplatform-training.googleusercontent.com',
            "https://48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com",
        ],
    )
    def test_client_context_rejects_untrusted_dashboard_uri(
        self, untrusted_dashboard_uri
    ):
        with pytest.raises(ValueError, match="Invalid dashboard URI"):
            vertex_ray.client_builder._VertexRayClientContext(
                persistent_resource_id="MOCK_PERSISTENT_RESOURCE_ID",
                ray_head_uris={"RAY_DASHBOARD_URI": untrusted_dashboard_uri},
                ray_client_context=_TEST_CLIENT_CONTEXT,
            )

    @pytest.mark.parametrize(
        "untrusted_shell_uri",
        [
            "example.com/?note=aiplatform-training.googleusercontent.com",
            'evil.com" onclick="alert(1)',
            "https://48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com",
        ],
    )
    def test_client_context_rejects_untrusted_shell_uri(self, untrusted_shell_uri):
        with pytest.raises(ValueError, match="Invalid interactive shell URI"):
            vertex_ray.client_builder._VertexRayClientContext(
                persistent_resource_id="MOCK_PERSISTENT_RESOURCE_ID",
                ray_head_uris={
                    "RAY_DASHBOARD_URI": (
                        tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS
                    ),
                    "RAY_HEAD_NODE_INTERACTIVE_SHELL_URI": untrusted_shell_uri,
                },
                ray_client_context=_TEST_CLIENT_CONTEXT,
            )

    def test_client_context_accepts_trusted_shell_uri(self):
        shell_uri = (
            "1234567890abcdef-dot-us-central1."
            "aiplatform-training.googleusercontent.com"
        )
        ctx = vertex_ray.client_builder._VertexRayClientContext(
            persistent_resource_id="MOCK_PERSISTENT_RESOURCE_ID",
            ray_head_uris={
                "RAY_DASHBOARD_URI": (
                    tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS
                ),
                "RAY_HEAD_NODE_INTERACTIVE_SHELL_URI": shell_uri,
            },
            ray_client_context=_TEST_CLIENT_CONTEXT,
        )
        assert ctx.shell_uri == shell_uri

    @pytest.mark.parametrize(
        "untrusted_endpoint",
        [
            "evil.com:10001",
            "https://evil.com/path",
            "5.6.7.8:10001/extra",
            "5.6.7.8",
        ],
    )
    def test_init_rejects_untrusted_private_ingress_endpoint(
        self, untrusted_endpoint, ray_client_init_mock
    ):
        response = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            untrusted_endpoint
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ):
            with pytest.raises(ValueError, match="Invalid Ray client endpoint"):
                vertex_ray.ClientBuilder(
                    tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
                )

        ray_client_init_mock.assert_not_called()

    @pytest.mark.usefixtures("ray_client_init_mock")
    def test_connect_rejects_untrusted_private_ingress_endpoint(
        self, ray_client_connect_mock
    ):
        response = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            "5.6.7.8:10001"
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ):
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
        builder.response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            "evil.com:10001"
        )
        with pytest.raises(ValueError, match="Invalid Ray client endpoint"):
            builder.connect()

        ray_client_connect_mock.assert_not_called()

    @pytest.mark.usefixtures("ray_client_init_mock")
    def test_connect_rejects_untrusted_dashboard_uri_before_connecting(
        self, ray_client_connect_mock
    ):
        response = copy.deepcopy(
            tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL_BYOSA
        )
        response.resource_runtime.access_uris["RAY_DASHBOARD_URI"] = (
            "example.com/?note=aiplatform-training.googleusercontent.com"
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ), mock.patch.object(
            vertex_ray.util._validation_utils, "get_bearer_token"
        ) as get_bearer_token_mock:
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
            with pytest.raises(ValueError, match="Invalid dashboard URI"):
                builder.connect()

        get_bearer_token_mock.assert_not_called()
        ray_client_connect_mock.assert_not_called()

    @pytest.mark.usefixtures("ray_client_init_mock")
    def test_connect_rejects_untrusted_shell_uri_before_connecting(
        self, ray_client_connect_mock
    ):
        response = copy.deepcopy(
            tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL_BYOSA
        )
        response.resource_runtime.access_uris[
            "RAY_HEAD_NODE_INTERACTIVE_SHELL_URI"
        ] = "example.com/?note=aiplatform-training.googleusercontent.com"
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ), mock.patch.object(
            vertex_ray.util._validation_utils, "get_bearer_token"
        ) as get_bearer_token_mock:
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
            with pytest.raises(ValueError, match="Invalid interactive shell URI"):
                builder.connect()

        get_bearer_token_mock.assert_not_called()
        ray_client_connect_mock.assert_not_called()

    @pytest.mark.parametrize(
        "untrusted_private_address",
        [
            "evil.com:10001",
            "https://1.2.3.4:10001",
            "1.2.3.4:10001/path",
            "1.2.3.4",
            "",
        ],
    )
    def test_init_rejects_untrusted_private_address(
        self, untrusted_private_address, ray_client_init_mock
    ):
        response = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        response.resource_runtime.access_uris["RAY_HEAD_NODE_INTERNAL_IP"] = (
            untrusted_private_address
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ):
            with pytest.raises(ValueError, match="Invalid Ray head node internal IP"):
                vertex_ray.ClientBuilder(
                    tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
                )

        ray_client_init_mock.assert_not_called()

    def test_init_rejects_untrusted_private_address_with_public_endpoint(
        self, ray_client_init_mock
    ):
        response = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        response.resource_runtime.access_uris["RAY_HEAD_NODE_INTERNAL_IP"] = (
            "evil.com"
        )
        response.resource_runtime.access_uris["RAY_CLIENT_ENDPOINT"] = (
            "5.6.7.8:10001"
        )
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ):
            with pytest.raises(ValueError, match="Invalid Ray head node internal IP"):
                vertex_ray.ClientBuilder(
                    tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
                )

        ray_client_init_mock.assert_not_called()

    @pytest.mark.usefixtures("ray_client_init_mock")
    def test_connect_rejects_untrusted_private_address(
        self, ray_client_connect_mock
    ):
        response = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        with mock.patch.object(
            vertex_ray.util._gapic_utils,
            "get_persistent_resource",
            return_value=response,
        ):
            builder = vertex_ray.ClientBuilder(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )
        builder.response.resource_runtime.access_uris[
            "RAY_HEAD_NODE_INTERNAL_IP"
        ] = "evil.com:10001"
        with pytest.raises(ValueError, match="Invalid Ray head node internal IP"):
            builder.connect()

        ray_client_connect_mock.assert_not_called()
