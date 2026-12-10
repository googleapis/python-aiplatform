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

from google.cloud.aiplatform import vertex_ray
import test_constants as tc
import pytest


class TestUtils:
    def test_get_persistent_resource_success(self, persistent_client_mock):
        response = vertex_ray.util._gapic_utils.get_persistent_resource(
            tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
        )

        persistent_client_mock.assert_called_once()
        assert response == tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL

    def test_get_persistent_resource_stopping(self, persistent_client_stopping_mock):
        with pytest.raises(RuntimeError) as e:
            vertex_ray.util._gapic_utils.get_persistent_resource(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )

        persistent_client_stopping_mock.assert_called_once()
        e.match(regexp=r"Cluster .* is stopping.")

    def test_get_persistent_resource_error(self, persistent_client_error_mock):
        with pytest.raises(RuntimeError) as e:
            vertex_ray.util._gapic_utils.get_persistent_resource(
                tc.ClusterConstants.TEST_VERTEX_RAY_PR_ADDRESS
            )

        persistent_client_error_mock.assert_called_once()
        e.match(regexp=r"Cluster .* encountered an error.")

    @pytest.mark.parametrize(
        "address",
        [
            tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS,
            "1234abcd-dot-europe-west4.aiplatform-training.googleusercontent.com",
            "A1B2-dot-US-CENTRAL1.aiplatform-training.googleusercontent.com",
            "sub.1234abcd-dot-us-central1.aiplatform-training.googleusercontent.com",
        ],
    )
    def test_valid_dashboard_address_accepts_trusted_hosts(self, address):
        assert vertex_ray.util._validation_utils.valid_dashboard_address(address)
        assert vertex_ray.util._validation_utils.valid_interactive_shell_uri(address)

    @pytest.mark.parametrize(
        "address",
        [
            None,
            "",
            "example.com/?note=aiplatform-training.googleusercontent.com",
            "example.com/aiplatform-training.googleusercontent.com",
            "example.com#aiplatform-training.googleusercontent.com",
            "aiplatform-training.googleusercontent.com@example.com",
            "example.com@48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com",
            "evilaiplatform-training.googleusercontent.com",
            "aiplatform-training.googleusercontent.com",
            ".aiplatform-training.googleusercontent.com",
            "https://48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com",
            "48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com:443",
            "48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com/",
            "48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com\\@example.com",
            "foo..aiplatform-training.googleusercontent.com",
            'evil.com" onclick="alert(1).aiplatform-training.googleusercontent.com',
            "48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com\n",
            " 48b400ad-dot-us-central1.aiplatform-training.googleusercontent.com",
        ],
    )
    def test_valid_dashboard_address_rejects_untrusted_addresses(self, address):
        assert not vertex_ray.util._validation_utils.valid_dashboard_address(address)
        assert not vertex_ray.util._validation_utils.valid_interactive_shell_uri(
            address
        )

    @pytest.mark.parametrize(
        "endpoint",
        [
            tc.ClusterConstants.TEST_VERTEX_RAY_CLIENT_ENDPOINT,
            "88888.us-central1-1234567.ray.vertexai.goog:443",
            "88888.us-central1-1234567.staging-ray.vertexai.goog:443",
            "88888.us-central1-1234567.autopush-ray.vertexai.goog:443",
            "88888.us-central1-1234567.ray.vertexai.goog",
        ],
    )
    def test_valid_client_endpoint_accepts_trusted_endpoints(self, endpoint):
        assert vertex_ray.util._validation_utils.valid_client_endpoint(endpoint)

    @pytest.mark.parametrize(
        "endpoint",
        [
            None,
            "",
            "example.com:443",
            "example.com/?note=.ray.vertexai.goog",
            "example.com/ray.vertexai.goog:443",
            "example.com#ray.vertexai.goog:443",
            "ray.vertexai.goog@example.com:443",
            "example.com@88888.us-central1-1234567.ray.vertexai.goog:443",
            "evil-ray.vertexai.goog:443",
            "ray.vertexai.goog:443",
            ".ray.vertexai.goog:443",
            "https://88888.us-central1-1234567.ray.vertexai.goog:443",
            "88888.us-central1-1234567.ray.vertexai.goog:0",
            "88888.us-central1-1234567.ray.vertexai.goog:99999",
            "88888.us-central1-1234567.ray.vertexai.goog:",
            "88888.us-central1-1234567.ray.vertexai.goog:+443",
            "5.6.7.8:10001",
            "88888.us-central1-1234567.ray.vertexai.goog:443\n",
        ],
    )
    def test_valid_client_endpoint_rejects_untrusted_endpoints(self, endpoint):
        assert not vertex_ray.util._validation_utils.valid_client_endpoint(endpoint)

    @pytest.mark.parametrize("state", ["PROVISIONING", "STOPPING", "ERROR"])
    def test_persistent_resource_to_cluster_hides_dashboard_when_not_running(
        self, state
    ):
        pr = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        pr.state = state

        cluster = vertex_ray.util._gapic_utils.persistent_resource_to_cluster(pr)

        assert cluster is not None
        assert cluster.state == state
        assert cluster.dashboard_address is None

    def test_persistent_resource_to_cluster_ignores_untrusted_dashboard_uri(self):
        pr = copy.deepcopy(tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL)
        pr.resource_runtime.access_uris["RAY_DASHBOARD_URI"] = (
            "example.com/?note=aiplatform-training.googleusercontent.com"
        )

        cluster = vertex_ray.util._gapic_utils.persistent_resource_to_cluster(pr)

        assert cluster is not None
        assert cluster.state == "RUNNING"
        assert cluster.dashboard_address is None

    def test_persistent_resource_to_cluster_keeps_trusted_dashboard_when_running(self):
        cluster = vertex_ray.util._gapic_utils.persistent_resource_to_cluster(
            tc.ClusterConstants.TEST_RESPONSE_RUNNING_1_POOL
        )

        assert cluster is not None
        assert (
            cluster.dashboard_address
            == tc.ClusterConstants.TEST_VERTEX_RAY_DASHBOARD_ADDRESS
        )

    @pytest.mark.parametrize(
        "endpoint",
        [
            "5.6.7.8:10001",
            "10.128.0.5:10001",
            "192.168.1.10:443",
        ],
    )
    def test_valid_private_client_endpoint_accepts_ipv4_port(self, endpoint):
        assert vertex_ray.util._validation_utils.valid_private_client_endpoint(endpoint)

    @pytest.mark.parametrize(
        "endpoint",
        [
            None,
            "",
            "evil.com:10001",
            "https://5.6.7.8:10001",
            "5.6.7.8:10001/path",
            "5.6.7.8",
            "5.6.7.8:0",
            "5.6.7.8:99999",
            "5.6.7.8:+10001",
            "5.6.7.8:010001",
            "1.2.3.4:10001@evil.com:10001",
            "5.6.7.8:10001\n",
        ],
    )
    def test_valid_private_client_endpoint_rejects_invalid_values(self, endpoint):
        assert not vertex_ray.util._validation_utils.valid_private_client_endpoint(
            endpoint
        )
