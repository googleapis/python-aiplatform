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
# pylint: disable=protected-access,bad-continuation

import importlib
import json
from unittest import mock

import agentplatform
from agentplatform._genai import (
    _prompt_optimizer_utils as agentplatform_prompt_optimizer_utils,
)
from agentplatform._genai import prompt_optimizer
from agentplatform._genai import prompts
from agentplatform._genai import types
from vertexai._genai import (
    _prompt_optimizer_utils as vertexai_prompt_optimizer_utils,
)
from google.genai import client
import pandas as pd
import pytest


_TEST_PROJECT = "test-project"
_TEST_LOCATION = "us-central1"
pytestmark = pytest.mark.usefixtures("google_auth_mock")
_TEST_PROJECT_NUMBER = "12345678"
_TEST_PARENT = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
_TEST_DISPLAY_NAME = f"{_TEST_PARENT}/customJobs/12345"
_TEST_BASE_OUTPUT_DIR = "gs://test_bucket/test_base_output_dir"


class TestPromptOptimizer:
    """Unit tests for the Prompt Optimizer client."""

    def setup_method(self):
        importlib.reload(agentplatform)
        agentplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
        )

    @pytest.mark.usefixtures("google_auth_mock")
    def test_prompt_optimizer_client(self):
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        assert test_client.prompt_optimizer is not None

    @mock.patch.object(client.Client, "_get_api_client")
    @mock.patch.object(prompt_optimizer.PromptOptimizer, "_create_custom_job_resource")
    @mock.patch.object(prompts.Prompts, "_create_custom_job_resource")
    def test_prompt_optimizer_optimize(
        self, mock_custom_job_prompts, mock_custom_job_prompt_optimizer, mock_client
    ):
        """Test that prompt_optimizer.optimize method creates a custom job."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompt_optimizer.optimize(
            method=types.PromptOptimizerMethod.VAPO,
            config=types.PromptOptimizerConfig(
                config_path="gs://ssusie-vapo-sdk-test/config.json",
                wait_for_completion=False,
                service_account="test-service-account",
            ),
        )
        mock_client.assert_called_once()
        mock_custom_job_prompts.assert_called_once()

    @mock.patch.object(client.Client, "_get_api_client")
    @mock.patch.object(prompt_optimizer.PromptOptimizer, "_create_custom_job_resource")
    @mock.patch.object(prompts.Prompts, "_create_custom_job_resource")
    def test_prompt_optimizer_optimize_nano(
        self, mock_custom_job_prompts, mock_custom_job_prompt_optimizer, mock_client
    ):
        """Test that prompt_optimizer.optimize method creates a custom job."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompt_optimizer.optimize(
            method=types.PromptOptimizerMethod.OPTIMIZATION_TARGET_GEMINI_NANO,
            config=types.PromptOptimizerConfig(
                config_path="gs://ssusie-vapo-sdk-test/config.json",
                wait_for_completion=False,
                service_account="test-service-account",
            ),
        )
        mock_client.assert_called_once()
        mock_custom_job_prompts.assert_called_once()

    @mock.patch.object(client.Client, "_get_api_client")
    @mock.patch.object(prompts.Prompts, "_custom_optimize")
    def test_prompt_optimizer_optimize_prompt(
        self, mock_custom_optimize_prompt, mock_client
    ):
        """Test that prompt_optimizer.optimize_prompt method calls optimize_prompt API."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompt_optimizer.optimize_prompt(prompt="test_prompt")
        mock_client.assert_called_once()
        mock_custom_optimize_prompt.assert_called_once()


class TestPrompts:
    """Unit tests for the Prompts client."""

    def setup_method(self):
        importlib.reload(agentplatform)
        agentplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
        )

    @pytest.mark.usefixtures("google_auth_mock")
    def test_prompt_optimizer_client(self):
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        assert test_client.prompts is not None

    @mock.patch.object(client.Client, "_get_api_client")
    @mock.patch.object(prompts.Prompts, "_create_custom_job_resource")
    def test_prompt_optimizer_optimize(self, mock_custom_job, mock_client):
        """Test that prompt_optimizer.optimize method creates a custom job."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompts.launch_optimization_job(
            method=types.PromptOptimizerMethod.VAPO,
            config=types.PromptOptimizerConfig(
                config_path="gs://ssusie-vapo-sdk-test/config.json",
                wait_for_completion=False,
                service_account="test-service-account",
            ),
        )
        mock_client.assert_called_once()
        mock_custom_job.assert_called_once()

    @mock.patch.object(client.Client, "_get_api_client")
    @mock.patch.object(prompts.Prompts, "_create_custom_job_resource")
    def test_prompt_optimizer_optimize_nano(self, mock_custom_job, mock_client):
        """Test that prompt_optimizer.optimize method creates a custom job."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompts.launch_optimization_job(
            method=types.PromptOptimizerMethod.OPTIMIZATION_TARGET_GEMINI_NANO,
            config=types.PromptOptimizerConfig(
                config_path="gs://ssusie-vapo-sdk-test/config.json",
                wait_for_completion=False,
                service_account="test-service-account",
            ),
        )
        mock_client.assert_called_once()
        mock_custom_job.assert_called_once()

    @mock.patch.object(client.Client, "_get_api_client")
    @mock.patch.object(prompts.Prompts, "_custom_optimize")
    def test_prompt_optimizer_optimize_prompt(
        self, mock_custom_optimize_prompt, mock_client
    ):
        """Test that prompt_optimizer.optimize_prompt method calls optimize_prompt API."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompts.optimize(prompt="test_prompt")
        mock_client.assert_called_once()
        mock_custom_optimize_prompt.assert_called_once()

    @mock.patch.object(prompts.Prompts, "_custom_optimize")
    def test_prompt_optimizer_optimize_few_shot(self, mock_custom_optimize_prompt):
        """Test that prompt_optimizer.optimize method for few shot optimizer."""
        df = pd.DataFrame(
            {
                "prompt": ["prompt1", "prompt2"],
                "model_response": ["response1", "response2"],
                "target_response": ["target1", "target2"],
            }
        )
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_config = types.OptimizeConfig(
            optimization_target=types.OptimizeTarget.OPTIMIZATION_TARGET_FEW_SHOT_TARGET_RESPONSE,
            examples_dataframe=df,
        )
        test_client.prompts.optimize(
            prompt="test_prompt",
            config=test_config,
        )
        mock_custom_optimize_prompt.assert_called_once()
        mock_kwargs = mock_custom_optimize_prompt.call_args.kwargs
        assert (
            mock_kwargs["config"].optimization_target == test_config.optimization_target
        )
        pd.testing.assert_frame_equal(
            mock_kwargs["config"].examples_dataframe, test_config.examples_dataframe
        )

    @mock.patch.object(prompts.Prompts, "_custom_optimize")
    def test_prompt_optimizer_optimize_prompt_with_optimization_target(
        self, mock_custom_optimize_prompt
    ):
        """Test that prompt_optimizer.optimize_prompt method calls _custom_optimize_prompt with optimization_target."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        config = types.OptimizeConfig(
            optimization_target=types.OptimizeTarget.OPTIMIZATION_TARGET_GEMINI_NANO,
        )
        test_client.prompts.optimize(
            prompt="test_prompt",
            config=config,
        )
        mock_custom_optimize_prompt.assert_called_once_with(
            content=mock.ANY,
            config=config,
        )

    @pytest.mark.asyncio
    @mock.patch.object(prompts.AsyncPrompts, "_custom_optimize")
    async def test_async_prompt_optimizer_optimize_prompt(
        self, mock_custom_optimize_prompt
    ):
        """Test that async prompt_optimizer.optimize_prompt method calls optimize_prompt API."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        await test_client.aio.prompts.optimize(prompt="test_prompt")
        mock_custom_optimize_prompt.assert_called_once()

    @pytest.mark.asyncio
    @mock.patch.object(prompts.AsyncPrompts, "_custom_optimize")
    async def test_async_prompt_optimizer_optimize_prompt_with_optimization_target(
        self, mock_custom_optimize_prompt
    ):
        """Test that async prompt_optimizer.optimize_prompt calls optimize_prompt with optimization_target."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        config = types.OptimizeConfig(
            optimization_target=types.OptimizeTarget.OPTIMIZATION_TARGET_GEMINI_NANO,
        )
        await test_client.aio.prompts.optimize(
            prompt="test_prompt",
            config=config,
        )
        mock_custom_optimize_prompt.assert_called_once_with(
            content=mock.ANY,
            config=config,
        )

    @pytest.mark.asyncio
    @mock.patch.object(prompts.AsyncPrompts, "_custom_optimize")
    async def test_async_prompt_optimizer_optimize_prompt_few_shot_target_response(
        self, mock_custom_optimize_prompt
    ):
        """Test that async prompt_optimizer.optimize_prompt calls optimize_prompt with few shot target response."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        df = pd.DataFrame(
            {
                "prompt": ["prompt1", "prompt2"],
                "model_response": ["response1", "response2"],
                "target_response": ["target1", "target2"],
            }
        )
        config = types.OptimizeConfig(
            optimization_target=types.OptimizeTarget.OPTIMIZATION_TARGET_FEW_SHOT_TARGET_RESPONSE,
            examples_dataframe=df,
        )
        await test_client.aio.prompts.optimize(
            prompt="test_prompt",
            config=config,
        )
        mock_custom_optimize_prompt.assert_called_once_with(
            content=mock.ANY,
            config=config,
        )

    @pytest.mark.asyncio
    @mock.patch.object(prompts.AsyncPrompts, "_custom_optimize")
    async def test_async_prompt_optimizer_optimize_prompt_few_shot_rubrics(
        self, mock_custom_optimize_prompt
    ):
        """Test that async prompt_optimizer.optimize_prompt calls optimize_prompt with few shot rubrics."""
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        df = pd.DataFrame(
            {
                "prompt": ["prompt1", "prompt2"],
                "model_response": ["response1", "response2"],
                "rubrics": ["rubric1", "rubric2"],
                "rubrics_evaluations": ["[True, True]", "[True, False]"],
            }
        )
        config = types.OptimizeConfig(
            optimization_target=types.OptimizeTarget.OPTIMIZATION_TARGET_FEW_SHOT_RUBRICS,
            examples_dataframe=df,
        )
        await test_client.aio.prompts.optimize(
            prompt="test_prompt",
            config=config,
        )
        mock_custom_optimize_prompt.assert_called_once_with(
            content=mock.ANY,
            config=config,
        )

    # # TODO(b/415060797): add more tests for prompt_optimizer.optimize


_UTILS_MODULES = pytest.mark.parametrize(
    "utils_module",
    [agentplatform_prompt_optimizer_utils, vertexai_prompt_optimizer_utils],
    ids=["agentplatform", "vertexai"],
)


class TestGetServiceAccount:

    @_UTILS_MODULES
    @pytest.mark.parametrize(
        "config,expected",
        [
            ({"config_path": "gs://b/c.json"}, None),
            (
                {"config_path": "gs://b/c.json", "service_account": "sa@p.com"},
                "sa@p.com",
            ),
            (
                {
                    "config_path": "gs://b/c.json",
                    "service_account_project_number": _TEST_PROJECT_NUMBER,
                },
                f"{_TEST_PROJECT_NUMBER}-compute@developer.gserviceaccount.com",
            ),
        ],
        ids=["neither", "service_account", "project_number"],
    )
    @pytest.mark.parametrize("as_dict", [True, False], ids=["dict", "model"])
    def test_get_service_account(self, utils_module, config, expected, as_dict):
        if not as_dict:
            config = types.PromptOptimizerConfig(**config)
        got = utils_module._get_service_account(config)
        assert got == expected, f"_get_service_account({config!r}) returned {got!r}"

    @_UTILS_MODULES
    def test_get_service_account_both_set_raises(self, utils_module):
        config = types.PromptOptimizerConfig(
            config_path="gs://b/c.json",
            service_account="sa@p.com",
            service_account_project_number=_TEST_PROJECT_NUMBER,
        )
        with pytest.raises(ValueError, match="Only one of service_account"):
            utils_module._get_service_account(config)


_LAUNCH_SERVICE_ACCOUNT_CASES = pytest.mark.parametrize(
    "config_kwargs,expected_service_account",
    [
        ({}, None),
        ({"service_account": "sa@p.com"}, "sa@p.com"),
        (
            {"service_account_project_number": _TEST_PROJECT_NUMBER},
            f"{_TEST_PROJECT_NUMBER}-compute@developer.gserviceaccount.com",
        ),
    ],
    ids=["neither", "service_account", "project_number"],
)


def _sent_job_spec(request_mock):
    request_mock.assert_called_once()
    _, path, request_dict, _ = request_mock.call_args.args
    assert path == "customJobs", f"unexpected request path {path!r}"
    return request_dict["jobSpec"]


class TestLaunchOptimizationJobServiceAccount:

    def setup_method(self):
        importlib.reload(agentplatform)
        agentplatform.init(project=_TEST_PROJECT, location=_TEST_LOCATION)

    @_LAUNCH_SERVICE_ACCOUNT_CASES
    @mock.patch.object(client.Client, "_get_api_client")
    def test_launch_optimization_job_service_account(
        self, mock_client, config_kwargs, expected_service_account
    ):
        api_client = mock_client.return_value
        api_client.request.return_value = mock.Mock(
            body=json.dumps({"name": f"{_TEST_PARENT}/customJobs/123"})
        )
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        test_client.prompts.launch_optimization_job(
            method=types.PromptOptimizerMethod.VAPO,
            config=types.PromptOptimizerConfig(
                config_path="gs://b/c.json",
                wait_for_completion=False,
                **config_kwargs,
            ),
        )
        job_spec = _sent_job_spec(api_client.request)
        assert (
            job_spec.get("service_account") == expected_service_account
        ), f"jobSpec sent was {job_spec!r}"
        if expected_service_account is None:
            assert "service_account" not in job_spec, f"jobSpec sent was {job_spec!r}"
            assert "serviceAccount" not in job_spec, f"jobSpec sent was {job_spec!r}"

    @pytest.mark.asyncio
    @_LAUNCH_SERVICE_ACCOUNT_CASES
    @mock.patch.object(client.Client, "_get_api_client")
    async def test_async_launch_optimization_job_service_account(
        self, mock_client, config_kwargs, expected_service_account
    ):
        api_client = mock_client.return_value
        api_client.async_request = mock.AsyncMock(
            return_value=mock.Mock(
                body=json.dumps({"name": f"{_TEST_PARENT}/customJobs/123"})
            )
        )
        test_client = agentplatform.Client(
            project=_TEST_PROJECT, location=_TEST_LOCATION
        )
        await test_client.aio.prompts.launch_optimization_job(
            method=types.PromptOptimizerMethod.VAPO,
            config=types.PromptOptimizerConfig(
                config_path="gs://b/c.json", **config_kwargs
            ),
        )
        job_spec = _sent_job_spec(api_client.async_request)
        assert (
            job_spec.get("service_account") == expected_service_account
        ), f"jobSpec sent was {job_spec!r}"
        if expected_service_account is None:
            assert "service_account" not in job_spec, f"jobSpec sent was {job_spec!r}"
            assert "serviceAccount" not in job_spec, f"jobSpec sent was {job_spec!r}"
