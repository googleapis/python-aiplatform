# -*- coding: utf-8 -*-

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

import importlib
import os
from typing import Optional
from unittest import mock
from unittest.mock import patch

import pytest

import google.auth
from google.auth import credentials
from google.cloud import aiplatform
import vertexai
from google.cloud.aiplatform import initializer
from google.cloud.aiplatform.metadata.metadata import _experiment_tracker
from google.cloud.aiplatform.constants import base as constants
from google.cloud.aiplatform import utils
from google.cloud.aiplatform.utils import resource_manager_utils
from google.cloud.aiplatform.compat.services import (
    model_service_client,
    prediction_service_client_v1beta1,
)
import constants as test_constants

try:
    from google.auth.aio import credentials as async_credentials
except ImportError:
    async_credentials = None

_TEST_PROJECT = test_constants.ProjectConstants._TEST_PROJECT
_TEST_PROJECT_2 = "test-project-2"
_TEST_LOCATION = test_constants.ProjectConstants._TEST_LOCATION
_TEST_LOCATION_2 = "europe-west4"
_TEST_INVALID_LOCATION = "test-invalid-location"
_TEST_EXPERIMENT = "test-experiment"
_TEST_DESCRIPTION = "test-description"
_TEST_STAGING_BUCKET = "test-bucket"
_TEST_NETWORK = "projects/12345/global/networks/myVPC"
_TEST_SERVICE_ACCOUNT = "test-service-account@test-project.iam.gserviceaccount.com"

# tensorboard
_TEST_TENSORBOARD_ID = "1028944691210842416"
_TEST_TENSORBOARD_NAME = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}/tensorboards/{_TEST_TENSORBOARD_ID}"


@pytest.mark.usefixtures("google_auth_mock")
class TestInit:
    def setup_method(self):
        importlib.reload(initializer)

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    def test_init_project_sets_project(self):
        initializer.global_config.init(project=_TEST_PROJECT)
        assert initializer.global_config.project == _TEST_PROJECT

    def test_not_init_project_gets_default_project(self, monkeypatch):
        def mock_auth_default(scopes=None, **kwargs):
            return None, _TEST_PROJECT

        monkeypatch.setattr(google.auth, "default", mock_auth_default)
        monkeypatch.setattr(
            resource_manager_utils,
            "get_project_id",
            lambda **kwargs: _TEST_PROJECT,
        )
        assert initializer.global_config.project == _TEST_PROJECT

    def test_infer_project_id(self):
        cloud_project_number = "123"

        def mock_get_project_id(project_number: str, **_):
            assert project_number == cloud_project_number
            return _TEST_PROJECT

        with mock.patch.object(
            target=resource_manager_utils,
            attribute="get_project_id",
            new=mock_get_project_id,
        ), mock.patch.dict(
            os.environ, {"CLOUD_ML_PROJECT_ID": cloud_project_number}, clear=True
        ):
            assert initializer.global_config.project == _TEST_PROJECT

    def test_infer_project_id_with_precedence(self):
        lower_precedence_cloud_project_number = "456"
        higher_precedence_cloud_project_number = "123"

        def mock_get_project_id(project_number: str, **_):
            assert project_number == higher_precedence_cloud_project_number
            return _TEST_PROJECT

        with mock.patch.object(
            target=resource_manager_utils,
            attribute="get_project_id",
            new=mock_get_project_id,
        ), mock.patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": higher_precedence_cloud_project_number,
                "CLOUD_ML_PROJECT_ID": lower_precedence_cloud_project_number,
            },
            clear=True,
        ):
            assert initializer.global_config.project == _TEST_PROJECT

    def test_init_location_sets_location(self):
        initializer.global_config.init(location=_TEST_LOCATION)
        assert initializer.global_config.location == _TEST_LOCATION

    def test_not_init_location_gets_env_location(self):
        os.environ["CLOUD_ML_REGION"] = _TEST_LOCATION_2
        assert initializer.global_config.location == _TEST_LOCATION_2
        del os.environ["CLOUD_ML_REGION"]

    def test_not_init_location_gets_default_location(self):
        assert initializer.global_config.location == constants.DEFAULT_REGION

    def test_init_location_with_invalid_location_raises(self):
        with pytest.raises(ValueError):
            initializer.global_config.init(location=_TEST_INVALID_LOCATION)

    def test_init_network_sets_network(self):
        initializer.global_config.init(network=_TEST_NETWORK)
        assert initializer.global_config.network == _TEST_NETWORK

    def test_init_service_account_sets_service_account(self):
        initializer.global_config.init(service_account=_TEST_SERVICE_ACCOUNT)
        assert initializer.global_config.service_account == _TEST_SERVICE_ACCOUNT

    def test_enforce_bucket_ownership_defaults_to_false(self):
        with patch.dict(
            os.environ, {initializer._ENFORCE_BUCKET_OWNERSHIP_ENV_VAR: ""}
        ):
            assert initializer.global_config.enforce_bucket_ownership is False

    def test_init_enforce_bucket_ownership_sets_enforce_bucket_ownership(self):
        initializer.global_config.init(enforce_bucket_ownership=True)
        assert initializer.global_config.enforce_bucket_ownership is True

    def test_enforce_bucket_ownership_from_env_var(self):
        with patch.dict(
            os.environ, {initializer._ENFORCE_BUCKET_OWNERSHIP_ENV_VAR: "true"}
        ):
            assert initializer.global_config.enforce_bucket_ownership is True
            initializer.global_config.init(enforce_bucket_ownership=False)
            assert initializer.global_config.enforce_bucket_ownership is False

    @patch.object(_experiment_tracker, "set_experiment")
    def test_init_experiment_sets_experiment(self, set_experiment_mock):
        initializer.global_config.init(experiment=_TEST_EXPERIMENT)
        set_experiment_mock.assert_called_once_with(
            experiment=_TEST_EXPERIMENT,
            description=None,
            backing_tensorboard=None,
        )

    @patch.object(_experiment_tracker, "set_experiment")
    def test_init_experiment_sets_experiment_with_description(
        self, set_experiment_mock
    ):
        initializer.global_config.init(
            experiment=_TEST_EXPERIMENT, experiment_description=_TEST_DESCRIPTION
        )
        set_experiment_mock.assert_called_once_with(
            experiment=_TEST_EXPERIMENT,
            description=_TEST_DESCRIPTION,
            backing_tensorboard=None,
        )

    @patch.object(_experiment_tracker, "set_tensorboard")
    def test_init_with_experiment_tensorboard_id_sets_global_tensorboard(
        self, set_tensorboard_mock
    ):
        creds = credentials.AnonymousCredentials()
        initializer.global_config.init(
            experiment_tensorboard=_TEST_TENSORBOARD_ID,
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=creds,
        )

        set_tensorboard_mock.assert_called_once_with(
            tensorboard=_TEST_TENSORBOARD_ID,
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=creds,
        )

    @patch.object(_experiment_tracker, "set_tensorboard")
    def test_init_with_experiment_tensorboard_resource_sets_global_tensorboard(
        self, set_tensorboard_mock
    ):
        initializer.global_config.init(experiment_tensorboard=_TEST_TENSORBOARD_NAME)

        set_tensorboard_mock.assert_called_once_with(
            tensorboard=_TEST_TENSORBOARD_NAME,
            project=None,
            location=None,
            credentials=None,
        )

    @patch.object(_experiment_tracker, "set_experiment")
    def test_init_experiment_without_tensorboard_uses_global_tensorboard(
        self, set_experiment_mock
    ):
        initializer.global_config.tensorboard = _TEST_TENSORBOARD_NAME

        initializer.global_config.init(
            experiment=_TEST_EXPERIMENT,
        )

        set_experiment_mock.assert_called_once_with(
            experiment=_TEST_EXPERIMENT,
            description=None,
            backing_tensorboard=None,
        )

        assert initializer.global_config.tensorboard == _TEST_TENSORBOARD_NAME

    @patch.object(_experiment_tracker, "set_tensorboard")
    @patch.object(_experiment_tracker, "set_experiment")
    def test_init_experiment_tensorboard_false_does_not_set_tensorboard(
        self, set_experiment_mock, set_tensorboard_mock
    ):
        initializer.global_config.tensorboard = _TEST_TENSORBOARD_NAME

        initializer.global_config.init(
            experiment=_TEST_EXPERIMENT,
            experiment_tensorboard=False,
        )

        set_tensorboard_mock.assert_not_called()

        set_experiment_mock.assert_called_once_with(
            experiment=_TEST_EXPERIMENT,
            description=None,
            backing_tensorboard=False,
        )

    def test_init_experiment_description_fail_without_experiment(self):
        with pytest.raises(ValueError):
            initializer.global_config.init(experiment_description=_TEST_DESCRIPTION)

    def test_init_staging_bucket_sets_staging_bucket(self):
        initializer.global_config.init(staging_bucket=_TEST_STAGING_BUCKET)
        assert initializer.global_config.staging_bucket == _TEST_STAGING_BUCKET

    def test_init_credentials_sets_credentials(self):
        creds = credentials.AnonymousCredentials()
        initializer.global_config.init(credentials=creds)
        assert initializer.global_config.credentials is creds

    def test_common_location_path_returns_parent(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        true_resource_parent = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
        assert true_resource_parent == initializer.global_config.common_location_path()

    def test_common_location_path_overrides(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        true_resource_parent = (
            f"projects/{_TEST_PROJECT_2}/locations/{_TEST_LOCATION_2}"
        )
        assert true_resource_parent == initializer.global_config.common_location_path(
            project=_TEST_PROJECT_2, location=_TEST_LOCATION_2
        )

    def test_create_client_returns_client(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )
        assert client._client_class is model_service_client.ModelServiceClient
        assert isinstance(client, utils.ModelClientWithOverride)
        assert (
            client._transport._host == f"{_TEST_LOCATION}-{constants.API_BASE_PATH}:443"
        )

    def test_create_client_with_default_api_transport(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )
        assert client._client_class is model_service_client.ModelServiceClient
        assert isinstance(client, utils.ModelClientWithOverride)
        assert client._api_transport is None

    @pytest.mark.parametrize("api_transport", ["grpc", "rest", None])
    def test_create_client_with_api_transport_override(self, api_transport):
        initializer.global_config.init(
            project=_TEST_PROJECT, location=_TEST_LOCATION, api_transport=api_transport
        )
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )
        assert client._client_class is model_service_client.ModelServiceClient
        assert isinstance(client, utils.ModelClientWithOverride)
        assert client._api_transport == (
            api_transport if api_transport == "rest" else None
        )

    @pytest.mark.parametrize("api_transport", ["grpc_asyncio", "unsupported"])
    def test_create_client_with_invalid_api_transport_override(self, api_transport):
        with pytest.raises(ValueError):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=_TEST_LOCATION,
                api_transport=api_transport,
            )

    def test_create_client_with_global_location(self):
        initializer.global_config.init(project=_TEST_PROJECT, location="global")
        client = initializer.global_config.create_client(
            client_class=utils.PredictionClientWithOverride
        )
        assert initializer.global_config.location == "global"
        assert initializer.global_config._api_transport == "rest"
        assert isinstance(client, utils.PredictionClientWithOverride)
        assert client._transport._host == f"https://{constants.API_BASE_PATH}"

    def test_create_client_with_mrep_location(self):
        initializer.global_config.init(project=_TEST_PROJECT, location="us")
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )
        assert initializer.global_config.location == "us"
        assert client._transport._host == "aiplatform.us.rep.googleapis.com:443"

    def test_create_client_with_mrep_location_prediction_client(self):
        initializer.global_config.init(project=_TEST_PROJECT, location="us")
        client = initializer.global_config.create_client(
            client_class=utils.PredictionClientWithOverride,
            prediction_client=True,
        )
        assert client._transport._host == "aiplatform.us.rep.googleapis.com:443"

    def test_create_client_with_mrep_location_and_rep_base_path_override(self):
        initializer.global_config.init(project=_TEST_PROJECT, location="us")
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride,
            api_base_path_override="aiplatform.us.rep.googleapis.com",
        )
        assert client._transport._host == "aiplatform.us.rep.googleapis.com:443"

    def test_create_client_with_global_location_and_api_endpoint(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="global",
            api_endpoint="test.aiplatform.googleapis.com",
        )
        client = initializer.global_config.create_client(
            client_class=utils.PredictionClientWithOverride
        )
        assert initializer.global_config.location == "global"
        assert isinstance(client, utils.PredictionClientWithOverride)
        assert client._transport._host == "https://test.aiplatform.googleapis.com"

    def test_create_client_with_global_location_and_grpc_transport(self):
        initializer.global_config.init(
            project=_TEST_PROJECT, location="global", api_transport="grpc"
        )
        client = initializer.global_config.create_client(
            client_class=utils.PredictionClientWithOverride
        )
        assert initializer.global_config.location == "global"
        assert initializer.global_config._api_transport == "grpc"
        assert isinstance(client, utils.PredictionClientWithOverride)
        assert client._transport._host == f"{constants.API_BASE_PATH}:443"

    def test_create_client_with_api_key_and_grpc_transport(self):
        with pytest.raises(ValueError):
            initializer.global_config.init(api_key="test_api_key", api_transport="grpc")

    def test_create_client_overrides(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        creds = credentials.AnonymousCredentials()
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride,
            credentials=creds,
            location_override=_TEST_LOCATION_2,
            prediction_client=True,
        )
        assert isinstance(client, utils.ModelClientWithOverride)
        assert (
            client._transport._host
            == f"{_TEST_LOCATION_2}-{constants.API_BASE_PATH}:443"
        )
        assert client._transport._credentials == creds

    def test_create_client_user_agent(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )

        user_agent = client._client_info.to_user_agent()
        assert "model-builder/" in user_agent
        assert "google.cloud.aiplatform" in user_agent

    def test_create_client_user_agent_top_level_method(self):
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)

        class SomeClass:
            # Overriding the module since the top level method code skips test namespaces.
            __module__ = "vertexai"

            def __init__(self):
                self._client = initializer.global_config.create_client(
                    client_class=utils.ModelClientWithOverride
                )

        user_agent = SomeClass()._client._client_info.to_user_agent()
        assert (
            f"+{initializer._TOP_GOOGLE_CONSTRUCTOR_METHOD_TAG}+vertexai.SomeClass.__init__"
            in user_agent
        )

    def test_create_client_appended_user_agent(self):
        appended_user_agent = ["fake_user_agent", "another_fake_user_agent"]
        initializer.global_config.init(project=_TEST_PROJECT, location=_TEST_LOCATION)
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride,
            appended_user_agent=appended_user_agent,
        )

        user_agent = client._client_info.to_user_agent()
        assert " " + appended_user_agent[0] in user_agent
        assert " " + appended_user_agent[1] in user_agent

    def test_set_api_endpoint(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            api_endpoint="test.googleapis.com",
        )

        assert initializer.global_config.api_endpoint == "test.googleapis.com"

    def test_not_set_api_endpoint(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
        )

        assert initializer.global_config.api_endpoint is None

    @pytest.mark.parametrize(
        "init_location, location_override, api_endpoint, expected_endpoint",
        [
            ("us-central1", None, None, "us-central1-aiplatform.googleapis.com"),
            (
                "us-central1",
                "europe-west4",
                None,
                "europe-west4-aiplatform.googleapis.com",
            ),
            ("asia-east1", None, None, "asia-east1-aiplatform.googleapis.com"),
            (
                "asia-southeast1",
                "australia-southeast1",
                None,
                "australia-southeast1-aiplatform.googleapis.com",
            ),
            (
                "asia-east1",
                None,
                "us-central1-aiplatform.googleapis.com",
                "us-central1-aiplatform.googleapis.com",
            ),
            (
                "us-central1",
                None,
                "test.aiplatform.googleapis.com",
                "test.aiplatform.googleapis.com",
            ),
            (
                "global",
                None,
                "test.aiplatform.googleapis.com",
                "test.aiplatform.googleapis.com",
            ),
        ],
    )
    def test_get_client_options(
        self,
        init_location: str,
        location_override: Optional[str],
        api_endpoint: Optional[str],
        expected_endpoint: str,
    ):
        initializer.global_config.init(
            location=init_location, api_endpoint=api_endpoint
        )

        assert (
            initializer.global_config.get_client_options(
                location_override=location_override
            ).api_endpoint
            == expected_endpoint
        )

    def test_get_client_options_with_api_override(self):
        initializer.global_config.init(location="asia-east1")

        client_options = initializer.global_config.get_client_options(
            api_base_path_override="override.googleapis.com"
        )

        assert client_options.api_endpoint == "asia-east1-override.googleapis.com"

    def test_get_client_options_with_unsupported_location_override_raises(self):
        initializer.global_config.init(project=_TEST_PROJECT, location="us-central1")

        with pytest.raises(ValueError, match="Unsupported region"):
            initializer.global_config.get_client_options(
                location_override="not-a-region"
            )

    @pytest.mark.parametrize("env_var", ["GOOGLE_CLOUD_REGION", "CLOUD_ML_REGION"])
    def test_get_client_options_location_override_skips_env_region_validation(
        self, env_var: str
    ):
        with mock.patch.dict(os.environ, {env_var: "u-test-region1"}, clear=True):
            initializer.global_config.init(project=_TEST_PROJECT)
            opts = initializer.global_config.get_client_options(
                location_override=_TEST_LOCATION_2
            )
            assert opts.api_endpoint == f"{_TEST_LOCATION_2}-aiplatform.googleapis.com"
            assert opts.universe_domain == constants.DEFAULT_UNIVERSE_DOMAIN

    def test_get_resource_type(self):
        initializer.global_config.init()
        os.environ["VERTEX_PRODUCT"] = "COLAB_ENTERPRISE"
        assert initializer.global_config.get_resource_type().value == (
            "COLAB_ENTERPRISE"
        )

        initializer.global_config.init()
        os.environ["VERTEX_PRODUCT"] = "WORKBENCH_INSTANCE"
        assert initializer.global_config.get_resource_type().value == (
            "WORKBENCH_INSTANCE"
        )

        initializer.global_config.init()
        os.environ["VERTEX_PRODUCT"] = "WORKBENCH_CUSTOM_CONTAINER"
        assert initializer.global_config.get_resource_type().value == (
            "WORKBENCH_CUSTOM_CONTAINER"
        )

    def test_init_with_only_creds_does_not_override_set_project(self):
        assert initializer.global_config.project is not _TEST_PROJECT_2
        initializer.global_config.init(project=_TEST_PROJECT_2)

        creds = credentials.AnonymousCredentials()
        initializer.global_config.init(credentials=creds)

        assert initializer.global_config.project == _TEST_PROJECT_2

    def test_init_with_only_project_does_not_override_set_creds(self):
        creds = credentials.AnonymousCredentials()
        assert initializer.global_config.credentials is not creds
        initializer.global_config.init(credentials=creds)

        initializer.global_config.init(project=_TEST_PROJECT_2)
        assert initializer.global_config.credentials is creds

    def test_create_client_with_request_metadata_model_service(self):
        global_metadata = [
            ("global_param", "value1"),
        ]
        request_metadata = [
            ("request_param", "value2"),
        ]
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            request_metadata=global_metadata,
            api_transport="rest",
        )
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )
        model_name = client.model_path(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            model="model_id",
        )
        with patch("requests.sessions.Session.get") as mock_get:
            mock_get.return_value.status_code = 200
            mock_get.return_value.content = "{}"
            client.get_model(name=model_name, metadata=request_metadata)
            call_kwargs = mock_get.call_args_list[0][1]
            headers = call_kwargs["headers"]
            for metadata_key in ["global_param", "request_param"]:
                assert metadata_key in headers

    def test_create_client_with_request_metadata_prediction_service(self):
        global_metadata = [
            ("global_param", "value1"),
        ]
        request_metadata = [
            ("request_param", "value2"),
        ]
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            request_metadata=global_metadata,
            api_transport="rest",
        )
        client = initializer.global_config.create_client(
            client_class=prediction_service_client_v1beta1.PredictionServiceClient
        )
        model_name = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}/publishers/google/models/gemini-1.0-pro"
        with patch("requests.sessions.Session.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.content = "{}"
            client.generate_content(model=model_name, metadata=request_metadata)
            call_kwargs = mock_post.call_args_list[0][1]
            headers = call_kwargs["headers"]
            for metadata_key in ["global_param", "request_param"]:
                assert metadata_key in headers

    def test_init_universe_domain_sets_and_defaults_transport_to_rest(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
        )
        assert initializer.global_config.universe_domain == "example.com"
        assert (
            initializer.global_config.get_effective_universe_domain()
            == "example.com"
        )
        assert initializer.global_config.location == "u-test-region1"
        assert initializer.global_config._api_transport == "rest"

    def test_vertexai_init_accepts_custom_universe_domain(self):
        # Bind aiplatform/vertexai init to the reloaded global_config for this test.
        with mock.patch.object(
            aiplatform, "init", initializer.global_config.init
        ), mock.patch.object(vertexai, "init", initializer.global_config.init):
            vertexai.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                universe_domain="example.com",
            )
            assert initializer.global_config.universe_domain == "example.com"
            assert initializer.global_config.location == "u-test-region1"

    @pytest.mark.parametrize("empty_universe", ["", "   "])
    def test_init_empty_universe_domain_raises(self, empty_universe):
        with pytest.raises(ValueError, match="universe_domain cannot be empty"):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=_TEST_LOCATION,
                universe_domain=empty_universe,
            )

    def test_get_effective_universe_domain_precedence_and_no_default_auth(self):
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "cred.example.com"

        with mock.patch.object(
            google.auth, "default", side_effect=AssertionError("should not load")
        ), mock.patch.dict(os.environ, {}, clear=True):
            assert (
                initializer.global_config.get_effective_universe_domain()
                == constants.DEFAULT_UNIVERSE_DOMAIN
            )
            assert (
                initializer.global_config.get_effective_universe_domain(
                    credentials=tpc_creds
                )
                == "cred.example.com"
            )

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": "env.example.com"}, clear=True
        ):
            assert (
                initializer.global_config.get_effective_universe_domain(
                    credentials=tpc_creds
                )
                == "env.example.com"
            )
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                universe_domain="init.example.com",
            )
            assert (
                initializer.global_config.get_effective_universe_domain(
                    credentials=tpc_creds
                )
                == "init.example.com"
            )
            assert (
                initializer.global_config.get_effective_universe_domain(
                    universe_domain="arg.example.com",
                    credentials=tpc_creds,
                )
                == "arg.example.com"
            )

    def test_missing_location_raises_under_custom_universe(self):
        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": "example.com"}, clear=True
        ):
            initializer.global_config.init(project=_TEST_PROJECT)
            with pytest.raises(ValueError, match="No location found"):
                _ = initializer.global_config.location

    def test_missing_location_keeps_default_on_googleapis(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN,
            )
            assert initializer.global_config.location == constants.DEFAULT_REGION

    @pytest.mark.parametrize(
        "init_location, location_override, api_path_override, expected_endpoint",
        [
            ("u-test-region1", None, None, "u-test-region1-aiplatform.example.com"),
            ("global", None, None, "aiplatform.example.com"),
            ("global", None, "custom-global.example.com", "custom-global.example.com"),
            ("u-test-region1", "global", None, "aiplatform.example.com"),
            ("global", "u-test-region1", None, "u-test-region1-aiplatform.example.com"),
            ("us", None, None, "aiplatform.us.rep.example.com"),
        ],
    )
    def test_get_client_options_custom_universe(
        self,
        init_location: str,
        location_override: Optional[str],
        api_path_override: Optional[str],
        expected_endpoint: str,
    ):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=init_location,
            universe_domain="example.com",
        )
        opts = initializer.global_config.get_client_options(
            location_override=location_override,
            api_path_override=api_path_override,
        )
        assert opts.api_endpoint == expected_endpoint
        assert opts.universe_domain == "example.com"

    def test_get_client_options_custom_universe_global_with_api_override(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="global",
            universe_domain="example.com",
        )

        opts = initializer.global_config.get_client_options(
            api_base_path_override="override.example.com"
        )

        assert opts.api_endpoint == "override.example.com"

    def test_get_storage_client_options_custom_and_default_universe(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            assert initializer.global_config.get_storage_client_options() is None

        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
        )
        opts = initializer.global_config.get_storage_client_options()
        assert opts is not None
        assert opts.universe_domain == "example.com"
        assert opts.api_endpoint == "https://storage.example.com"

    @pytest.mark.parametrize("api_transport", [None, "rest", "grpc"])
    def test_create_client_custom_universe_transport_and_scopes(self, api_transport):
        class _FakeScopedCredentials(
            credentials.Scoped, credentials.AnonymousCredentials
        ):
            def __init__(self, universe_domain: str, scopes=None):
                super().__init__()
                self._universe_domain = universe_domain
                self._scopes = scopes

            @property
            def requires_scopes(self):
                return not self._scopes

            def with_scopes(self, scopes, default_scopes=None):
                return _FakeScopedCredentials(
                    universe_domain=self._universe_domain,
                    scopes=list(scopes),
                )

        unscoped_creds = _FakeScopedCredentials(universe_domain="example.com")
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
            credentials=unscoped_creds,
            api_transport=api_transport,
        )
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride,
        )
        expected_transport = "grpc" if api_transport == "grpc" else "rest"
        if expected_transport == "rest":
            assert client._api_transport == "rest"
            assert (
                client._transport._host
                == "https://u-test-region1-aiplatform.example.com"
            )
        else:
            assert client._api_transport is None
            assert (
                client._transport._host
                == "u-test-region1-aiplatform.example.com:443"
            )
        assert client._transport._credentials.scopes == constants.DEFAULT_AUTHED_SCOPES

    def test_universe_domain_parity_guard_rejects_mismatch(self):
        gdu_creds = credentials.AnonymousCredentials()
        gdu_creds._universe_domain = constants.DEFAULT_UNIVERSE_DOMAIN
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        with pytest.raises(ValueError, match="does not match credentials"):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                universe_domain="example.com",
                credentials=gdu_creds,
            )

        with pytest.raises(ValueError, match="does not match credentials"):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=_TEST_LOCATION,
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN,
                credentials=tpc_creds,
            )

        with pytest.raises(ValueError, match="does not match credentials"):
            initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
                credentials=gdu_creds,
                location_override="u-test-region1",
                universe_domain="example.com",
            )

        with pytest.raises(ValueError, match="does not match credentials"):
            initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
                credentials=tpc_creds,
                location_override=_TEST_LOCATION,
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN,
            )

    def test_init_custom_universe_does_not_call_google_auth_default(self):
        with mock.patch.object(
            google.auth, "default", side_effect=AssertionError("should not load")
        ):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                universe_domain="example.com",
            )
            assert initializer.global_config.universe_domain == "example.com"

    def test_explicit_googleapis_universe_still_validates_region(self):
        with pytest.raises(ValueError, match="Unsupported region"):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN,
            )

    def test_get_client_options_api_key_custom_universe(self):
        """Verify api_key propagates alongside custom-universe endpoints."""
        with mock.patch.dict(os.environ, {}, clear=True):
            opts = initializer.global_config.get_client_options(
                api_key="test-api-key",
                universe_domain="example.com",
            )
            assert opts.api_endpoint == "aiplatform.example.com"
            assert opts.api_key == "test-api-key"
            assert opts.universe_domain == "example.com"

            regional_opts = initializer.global_config.get_client_options(
                location_override="u-test-region1",
                api_key="test-api-key",
                universe_domain="example.com",
            )
            assert regional_opts.api_endpoint == "u-test-region1-aiplatform.example.com"
            assert regional_opts.api_key == "test-api-key"
            assert regional_opts.universe_domain == "example.com"

    @pytest.mark.parametrize(
        "universe_arg, env_vars",
        [
            ("example.com", {}),
            (None, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": "example.com"}),
            (None, {}),
        ],
    )
    def test_create_client_custom_universe_without_init_defaults_to_rest(
        self,
        universe_arg: Optional[str],
        env_vars,
    ):
        """Verify create_client defaults to REST on custom universes without init."""
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        with mock.patch.dict(os.environ, env_vars, clear=True):
            assert initializer.global_config._api_transport is None
            client = initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
                credentials=tpc_creds,
                location_override="u-test-region1",
                universe_domain=universe_arg,
            )
            assert initializer.global_config._api_transport is None
            assert client._api_transport == "rest"
            assert (
                client._transport._host
                == "https://u-test-region1-aiplatform.example.com"
            )

    @pytest.mark.parametrize(
        "init_location, location_override, api_path_override, expected_endpoint",
        [
            ("global", "us-central1", None, "aiplatform.googleapis.com"),
            ("global", None, "custom.googleapis.com", "aiplatform.googleapis.com"),
            ("us-central1", "global", None, "global-aiplatform.googleapis.com"),
        ],
    )
    def test_get_client_options_googleapis_preserves_global_semantics(
        self,
        init_location: str,
        location_override: Optional[str],
        api_path_override: Optional[str],
        expected_endpoint: str,
    ):
        """Verify googleapis.com keeps existing global-location endpoint behavior."""
        with mock.patch.dict(os.environ, {}, clear=True):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=init_location,
            )
            opts = initializer.global_config.get_client_options(
                location_override=location_override,
                api_path_override=api_path_override,
            )
            assert opts.api_endpoint == expected_endpoint
            assert opts.universe_domain == constants.DEFAULT_UNIVERSE_DOMAIN

    def test_create_client_googleapis_does_not_scope_credentials(self):
        """Verify googleapis.com create_client leaves credentials untouched."""

        class _UnscopedGduCredentials(
            credentials.Scoped, credentials.AnonymousCredentials
        ):
            def __init__(self):
                super().__init__()
                self._universe_domain = constants.DEFAULT_UNIVERSE_DOMAIN
                self.with_scopes_called = False

            @property
            def requires_scopes(self):
                return True

            def with_scopes(self, scopes, default_scopes=None):
                self.with_scopes_called = True
                return self

        gdu_creds = _UnscopedGduCredentials()
        with mock.patch.dict(os.environ, {}, clear=True):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=_TEST_LOCATION,
                credentials=gdu_creds,
            )
            client = initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
            )
            assert not gdu_creds.with_scopes_called
            assert client._transport._credentials is gdu_creds

    def test_get_client_options_projectless_custom_universe_without_api_key_raises(
        self,
    ):
        with mock.patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="No location found"):
                initializer.global_config.get_client_options(
                    universe_domain="example.com"
                )

            initializer.global_config.init(universe_domain="example.com")
            with pytest.raises(ValueError, match="No location found"):
                initializer.global_config.get_client_options()

            initializer.global_config.init(
                universe_domain="example.com",
                api_key="test-api-key",
            )
            opts = initializer.global_config.get_client_options()
            assert opts.api_endpoint == "aiplatform.example.com"
            assert opts.universe_domain == "example.com"

    def test_per_call_custom_universe_without_location_raises(self):
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        with mock.patch.dict(os.environ, {}, clear=True):
            initializer.global_config.init(project=_TEST_PROJECT)
            with pytest.raises(ValueError, match="No location found"):
                initializer.global_config.get_client_options(
                    universe_domain="example.com"
                )

            with pytest.raises(ValueError, match="No location found"):
                initializer.global_config.create_client(
                    client_class=utils.ModelClientWithOverride,
                    credentials=tpc_creds,
                )

    @pytest.mark.parametrize("env_var", ["GOOGLE_CLOUD_REGION", "CLOUD_ML_REGION"])
    def test_per_call_custom_universe_reads_env_region(self, env_var: str):
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        with mock.patch.dict(os.environ, {env_var: "u-test-region1"}, clear=True):
            initializer.global_config.init(project=_TEST_PROJECT)
            opts = initializer.global_config.get_client_options(
                universe_domain="example.com"
            )
            assert opts.api_endpoint == "u-test-region1-aiplatform.example.com"
            assert opts.universe_domain == "example.com"

            client = initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
                credentials=tpc_creds,
            )
            assert client._api_transport == "rest"
            assert (
                client._transport._host
                == "https://u-test-region1-aiplatform.example.com"
            )

    def test_get_client_options_env_global_region_custom_and_googleapis(self):
        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_REGION": "global"}, clear=True
        ):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                universe_domain="example.com",
            )
            opts = initializer.global_config.get_client_options()
            assert opts.api_endpoint == "aiplatform.example.com"
            assert opts.universe_domain == "example.com"

            override_opts = initializer.global_config.get_client_options(
                api_path_override="custom-global.example.com"
            )
            assert override_opts.api_endpoint == "custom-global.example.com"

            gdu_opts = initializer.global_config.get_client_options(
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN
            )
            assert gdu_opts.api_endpoint == "global-aiplatform.googleapis.com"
            assert gdu_opts.universe_domain == constants.DEFAULT_UNIVERSE_DOMAIN

    def test_get_client_options_per_call_googleapis_override_after_custom_init(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            universe_domain="example.com",
        )
        with mock.patch.dict(os.environ, {}, clear=True):
            opts = initializer.global_config.get_client_options(
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN
            )
            assert opts.api_endpoint == "us-central1-aiplatform.googleapis.com"
            assert opts.universe_domain == constants.DEFAULT_UNIVERSE_DOMAIN

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_REGION": "u-test-region1"}, clear=True
        ):
            with pytest.raises(ValueError, match="Unsupported region"):
                initializer.global_config.get_client_options(
                    universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN
                )

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_REGION": _TEST_LOCATION_2}, clear=True
        ):
            opts = initializer.global_config.get_client_options(
                universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN
            )
            assert (
                opts.api_endpoint
                == f"{_TEST_LOCATION_2}-aiplatform.googleapis.com"
            )
            assert opts.universe_domain == constants.DEFAULT_UNIVERSE_DOMAIN

    @pytest.mark.parametrize(
        "followup_kwargs",
        [
            {"project": _TEST_PROJECT, "experiment": _TEST_EXPERIMENT},
            {"experiment": _TEST_EXPERIMENT},
            {"staging_bucket": _TEST_STAGING_BUCKET},
            {"api_key": "test-api-key"},
        ],
    )
    def test_init_custom_universe_preserves_explicit_grpc_across_reinit(
        self, followup_kwargs
    ):
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
            credentials=tpc_creds,
            api_transport="grpc",
        )
        with mock.patch.object(_experiment_tracker, "set_experiment", autospec=True):
            initializer.global_config.init(**followup_kwargs)

        assert initializer.global_config._api_transport == "grpc"
        client = initializer.global_config.create_client(
            client_class=utils.ModelClientWithOverride
        )
        assert client._api_transport is None
        assert (
            client._transport._host == "u-test-region1-aiplatform.example.com:443"
        )

    def test_init_custom_universe_projectless_grpc_with_api_key_and_project(self):
        initializer.global_config.init(
            universe_domain="example.com",
            api_transport="grpc",
        )
        initializer.global_config.init(
            project=_TEST_PROJECT,
            api_key="test-api-key",
        )
        assert initializer.global_config._api_transport == "grpc"

    def test_init_custom_universe_projectless_grpc_switches_to_rest_for_api_key(self):
        initializer.global_config.init(
            universe_domain="example.com",
            api_transport="grpc",
        )
        initializer.global_config.init(api_key="test-api-key")
        assert initializer.global_config._api_transport == "rest"

    def test_init_switch_from_gdu_default_to_custom_universe_sets_rest(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
        )
        assert initializer.global_config._api_transport is None
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
        )
        assert initializer.global_config._api_transport == "rest"

    def test_init_custom_universe_global_location_followup_sets_rest(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
            api_transport="grpc",
        )
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="global",
        )
        assert initializer.global_config._api_transport == "rest"

    def test_init_googleapis_projectless_followup_preserves_rest_behavior(self):
        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            api_transport="grpc",
        )
        initializer.global_config.init(staging_bucket=_TEST_STAGING_BUCKET)
        assert initializer.global_config._api_transport == "rest"

    def test_set_async_rest_credentials_rejects_gdu_default_and_explicit_grpc(self):
        sync_creds = credentials.AnonymousCredentials()

        with mock.patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="when using REST transport"):
                initializer._set_async_rest_credentials(sync_creds)

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": "example.com"}, clear=True
        ):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                api_transport="grpc",
            )
            with pytest.raises(ValueError, match="when using REST transport"):
                initializer._set_async_rest_credentials(sync_creds)

    def test_set_async_rest_credentials_env_only_custom_universe(self):
        sync_creds = credentials.AnonymousCredentials()

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": "example.com"}, clear=True
        ):
            assert initializer.global_config._api_transport is None
            with pytest.raises(
                ValueError,
                match="Async REST transport requires async credentials",
            ):
                initializer._set_async_rest_credentials(sync_creds)

            if initializer._HAS_ASYNC_CRED_DEPS and async_credentials is not None:
                async_creds = async_credentials.AnonymousCredentials()
                initializer._set_async_rest_credentials(async_creds)
                assert initializer.global_config._async_rest_credentials is async_creds

    def test_create_client_lazy_adc_parity_mismatch_rolls_back_and_recovers(self):
        gdu_creds = credentials.AnonymousCredentials()
        gdu_creds._universe_domain = constants.DEFAULT_UNIVERSE_DOMAIN
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        initializer.global_config.init(
            project=_TEST_PROJECT,
            location="u-test-region1",
            universe_domain="example.com",
        )
        with mock.patch.object(
            google.auth, "default", return_value=(gdu_creds, "gdu-project")
        ) as mock_default:
            with pytest.raises(ValueError, match="does not match credentials"):
                initializer.global_config.create_client(
                    client_class=utils.ModelClientWithOverride
                )
            mock_default.assert_called_once()
        assert initializer.global_config._credentials is None
        assert initializer.global_config._project == _TEST_PROJECT

        with mock.patch.object(
            google.auth, "default", return_value=(tpc_creds, _TEST_PROJECT)
        ) as mock_default:
            client = initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride
            )
            mock_default.assert_called_once()
            assert client._api_transport == "rest"

    def test_create_client_lazy_adc_parity_mismatch_without_init_rolls_back_project(
        self,
    ):
        gdu_creds = credentials.AnonymousCredentials()
        gdu_creds._universe_domain = constants.DEFAULT_UNIVERSE_DOMAIN

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": "example.com"}, clear=True
        ), mock.patch.object(
            google.auth, "default", return_value=(gdu_creds, "gdu-project")
        ) as mock_default:
            with pytest.raises(ValueError, match="does not match credentials"):
                initializer.global_config.create_client(
                    client_class=utils.ModelClientWithOverride,
                    location_override="u-test-region1",
                )
            mock_default.assert_called_once()
        assert initializer.global_config._credentials is None
        assert initializer.global_config._project is None

    def test_create_client_parity_mismatch_preserves_precached_credentials(self):
        gdu_creds = credentials.AnonymousCredentials()
        gdu_creds._universe_domain = constants.DEFAULT_UNIVERSE_DOMAIN

        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=gdu_creds,
        )
        with pytest.raises(ValueError, match="does not match credentials"):
            initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
                location_override="u-test-region1",
                universe_domain="example.com",
            )
        assert initializer.global_config._credentials is gdu_creds

    def test_create_client_lazy_tpc_adc_parity_mismatch_on_googleapis(self):
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        initializer.global_config.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            universe_domain=constants.DEFAULT_UNIVERSE_DOMAIN,
        )
        with mock.patch.object(
            google.auth, "default", return_value=(tpc_creds, _TEST_PROJECT)
        ) as mock_default:
            with pytest.raises(ValueError, match="does not match credentials"):
                initializer.global_config.create_client(
                    client_class=utils.ModelClientWithOverride
                )
            mock_default.assert_called_once()
        assert initializer.global_config._credentials is None

    @pytest.mark.parametrize(
        "invalid_universe",
        [
            "foo@attacker.com",
            "https://example.com",
            "example.com/path",
            "example.com?a=b",
            "example.com#frag",
            "example.com extra",
            "example.com:443",
            ".example.com",
            "example..com",
        ],
    )
    def test_invalid_universe_domain_syntax_raises(self, invalid_universe):
        with pytest.raises(ValueError, match="Invalid universe_domain"):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=_TEST_LOCATION,
                universe_domain=invalid_universe,
            )
        assert initializer.global_config.universe_domain is None

        with pytest.raises(ValueError, match="Invalid universe_domain"):
            initializer.global_config.get_effective_universe_domain(
                universe_domain=invalid_universe
            )

        with mock.patch.dict(
            os.environ, {"GOOGLE_CLOUD_UNIVERSE_DOMAIN": invalid_universe}, clear=True
        ):
            with pytest.raises(ValueError, match="Invalid universe_domain"):
                initializer.global_config.get_effective_universe_domain()

        bad_creds = credentials.AnonymousCredentials()
        bad_creds._universe_domain = invalid_universe
        with mock.patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="Invalid universe_domain"):
                initializer.global_config.get_effective_universe_domain(
                    credentials=bad_creds
                )

    def test_create_client_invalid_lazy_adc_universe_rolls_back(self):
        bad_creds = credentials.AnonymousCredentials()
        bad_creds._universe_domain = "foo@attacker.com"

        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
            google.auth, "default", return_value=(bad_creds, "bad-project")
        ) as mock_default:
            with pytest.raises(ValueError, match="Invalid universe_domain"):
                initializer.global_config.create_client(
                    client_class=utils.ModelClientWithOverride,
                    location_override=_TEST_LOCATION,
                )
            mock_default.assert_called_once()
        assert initializer.global_config._credentials is None
        assert initializer.global_config._project is None

    def test_mixed_case_googleapis_universe_treated_as_default(self):
        gdu_creds = credentials.AnonymousCredentials()
        gdu_creds._universe_domain = constants.DEFAULT_UNIVERSE_DOMAIN

        with mock.patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="Unsupported region"):
                initializer.global_config.init(
                    project=_TEST_PROJECT,
                    location="u-test-region1",
                    universe_domain="Googleapis.com",
                )

            initializer.global_config.init(
                project=_TEST_PROJECT,
                location=_TEST_LOCATION,
                universe_domain="Googleapis.com",
                credentials=gdu_creds,
            )
            assert (
                initializer.global_config.universe_domain
                == constants.DEFAULT_UNIVERSE_DOMAIN
            )
            assert (
                initializer.global_config.get_effective_universe_domain()
                == constants.DEFAULT_UNIVERSE_DOMAIN
            )
            assert initializer.global_config._api_transport is None
            assert not initializer.global_config.is_custom_universe_or_endpoint()
            assert initializer.global_config.get_storage_client_options() is None
            opts = initializer.global_config.get_client_options()
            assert opts.api_endpoint == f"{_TEST_LOCATION}-aiplatform.googleapis.com"
            assert opts.universe_domain == constants.DEFAULT_UNIVERSE_DOMAIN

    def test_universe_domain_parity_case_insensitive_custom_universe(self):
        tpc_creds = credentials.AnonymousCredentials()
        tpc_creds._universe_domain = "example.com"

        with mock.patch.dict(os.environ, {}, clear=True):
            initializer.global_config.init(
                project=_TEST_PROJECT,
                location="u-test-region1",
                universe_domain="Example.COM",
                credentials=tpc_creds,
            )
            assert initializer.global_config.universe_domain == "example.com"
            assert (
                initializer.global_config.get_effective_universe_domain()
                == "example.com"
            )
            storage_opts = initializer.global_config.get_storage_client_options()
            assert storage_opts is not None
            assert storage_opts.universe_domain == "example.com"
            assert storage_opts.api_endpoint == "https://storage.example.com"
            client = initializer.global_config.create_client(
                client_class=utils.ModelClientWithOverride,
                universe_domain="EXAMPLE.COM",
            )
            assert client._api_transport == "rest"
            assert (
                client._transport._host
                == "https://u-test-region1-aiplatform.example.com"
            )


class TestThreadPool:
    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @pytest.mark.parametrize(
        "cpu_count, expected", [(4, 20), (32, 32), (None, 4), (2, 10)]
    )
    def test_max_workers(self, cpu_count, expected):
        with mock.patch.object(os, "cpu_count") as cpu_count_mock:
            cpu_count_mock.return_value = cpu_count
            importlib.reload(initializer)
            assert initializer.global_pool._max_workers == expected
