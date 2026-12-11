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
# pylint: disable=protected-access,bad-continuation,missing-function-docstring

from tests.unit.agentplatform.genai.replays import pytest_helper
from agentplatform import types
from agentplatform._genai import _evals_common
from agentplatform._genai import _gcs_utils
from google.genai import types as genai_types
import pandas as pd
import pytest
from unittest import mock
import uuid

GCS_DEST = "gs://lakeyk-limited-bucket/eval_run_output"
GENERAL_QUALITY_METRIC = types.EvaluationRunMetric(
    metric="general_quality_v1",
    metric_config=types.UnifiedMetric(
        predefined_metric_spec=genai_types.PredefinedMetricSpec(
            metric_spec_name="general_quality_v1",
        )
    ),
)
FINAL_RESPONSE_QUALITY_METRIC = types.EvaluationRunMetric(
    metric="final_response_quality_v1",
    metric_config=types.UnifiedMetric(
        predefined_metric_spec=genai_types.PredefinedMetricSpec(
            metric_spec_name="final_response_quality_v1",
        )
    ),
)
LLM_METRIC = types.EvaluationRunMetric(
    metric="llm_metric",
    metric_config=types.UnifiedMetric(
        llm_based_metric_spec=genai_types.LLMBasedMetricSpec(
            metric_prompt_template=(
                "\nEvaluate the fluency of the response. Provide a score from" " 1-5."
            )
        )
    ),
)
EXACT_MATCH_COMPUTATION_BASED_METRIC = types.EvaluationRunMetric(
    metric="exact_match",
    metric_config=types.UnifiedMetric(
        computation_based_metric_spec=genai_types.ComputationBasedMetricSpec(
            type=genai_types.ComputationBasedMetricType.EXACT_MATCH,
        )
    ),
)
BLEU_COMPUTATION_BASED_METRIC = types.EvaluationRunMetric(
    metric="exact_match_2",
    metric_config=types.UnifiedMetric(
        computation_based_metric_spec=genai_types.ComputationBasedMetricSpec(
            type=genai_types.ComputationBasedMetricType.BLEU,
            parameters={"use_effective_order": True},
        )
    ),
)
INFERENCE_CONFIG = types.EvaluationRunInferenceConfig(
    model="projects/977012026409/locations/us-central1/publishers/google/models/gemini-2.5-flash"
)
TOOL = genai_types.Tool(
    function_declarations=[
        genai_types.FunctionDeclaration(
            name="get_weather",
            description="Get weather in a location",
            parameters={
                "type": "object",
                "properties": {"location": {"type": "string"}},
            },
        )
    ]
)
AGENT_RESOURCE_NAME = "projects/123/locations/us-central1/reasoningEngines/456"
AGENT_INFO = types.evals.AgentInfo(
    name="agent-1",
    agents={
        "agent-1": types.evals.AgentConfig(
            agent_id="agent-1",
            instruction="agent-1 instruction",
            tools=[TOOL],
        )
    },
    root_agent_id="agent-1",
)
DEFAULT_PROMPT_TEMPLATE = "{prompt}"
INPUT_DF_WITH_CONTEXT_AND_HISTORY = pd.DataFrame(
    {
        "prompt": ["prompt1", "prompt2"],
        "reference": ["reference1", "reference2"],
        "response": ["response1", "response2"],
        "context": ["context1", "context2"],
        "conversation_history": ["history1", "history2"],
    }
)
CANDIDATE_NAME = "candidate_1"
MODEL_NAME = "projects/977012026409/locations/us-central1/publishers/google/models/gemini-2.5-flash"
EVAL_SET_NAME = (
    "projects/977012026409/locations/us-central1/evaluationSets/1936778737211146240"
)
# The Harbor test is recorded against autopush, which serves Harbor runs.
_AUTOPUSH_BASE_URL = "https://us-central1-autopush-aiplatform.sandbox.googleapis.com/"
_HARBOR_EVAL_SET_NAME = (
    "projects/977012026409/locations/us-central1/evaluationSets/5860410170185613312"
)
_HARBOR_DEST = "gs://agent-eval-fishfood/sdk-replay/create-eval-run-harbor"
# The service creates a Harbor run only if the caller can act as this service
# account, so the test needs a real one.
_HARBOR_SERVICE_ACCOUNT = "977012026409-compute@developer.gserviceaccount.com"
_HARBOR_NETWORK_SPEC = types.NetworkSpec(
    network="projects/model-evaluation-dev/global/networks/harbor-e2e-network",
    subnetwork=(
        "projects/model-evaluation-dev/regions/us-central1/subnetworks/"
        "harbor-e2e-us-central1"
    ),
)
_HARBOR_DATASET_GCS_URI = (
    "gs://agent-eval-fishfood/harbor-swebench-verified-mini/import/"
    "swebench-verified-mini"
)


def test_create_eval_run_data_source_evaluation_set(client):
    """Tests that create_evaluation_run() creates a correctly structured EvaluationRun."""
    client._api_client._http_options.api_version = "v1beta1"
    evaluation_run = client.evals.create_evaluation_run(
        name="test4",
        display_name="test4",
        dataset=types.EvaluationRunDataSource(evaluation_set=EVAL_SET_NAME),
        dest=GCS_DEST,
        metrics=[
            GENERAL_QUALITY_METRIC,
            types.RubricMetric.FINAL_RESPONSE_QUALITY(version="v1"),
            LLM_METRIC,
            EXACT_MATCH_COMPUTATION_BASED_METRIC,
            BLEU_COMPUTATION_BASED_METRIC,
        ],
        agent_info=AGENT_INFO,
        agent=AGENT_RESOURCE_NAME,
        labels={"label1": "value1"},
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test4"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
    assert evaluation_run.data_source.evaluation_set == EVAL_SET_NAME
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[
            GENERAL_QUALITY_METRIC,
            FINAL_RESPONSE_QUALITY_METRIC,
            LLM_METRIC,
            EXACT_MATCH_COMPUTATION_BASED_METRIC,
            BLEU_COMPUTATION_BASED_METRIC,
        ],
    )
    assert evaluation_run.inference_configs[
        AGENT_INFO.name
    ] == types.EvaluationRunInferenceConfig(
        agent_configs=AGENT_INFO.agents,
        agent_run_config=types.AgentRunConfig(
            agent_engine=AGENT_RESOURCE_NAME,
            user_simulator_config={"max_turn": 5},
        ),
    )
    assert evaluation_run.labels == {
        "vertex-ai-evaluation-agent-engine-id": "456",
        "label1": "value1",
    }
    assert evaluation_run.error is None


def test_create_eval_run_data_source_bigquery_request_set(client):
    """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with BigQueryRequestSet."""
    evaluation_run = client.evals.create_evaluation_run(
        name="test5",
        display_name="test5",
        dataset=types.EvaluationRunDataSource(
            bigquery_request_set=types.BigQueryRequestSet(
                uri="bq://lakeyk-test-limited.inference_batch_prediction_input.1317387725199900672_1b",
                prompt_column="request",
                candidate_response_columns={
                    "baseline_model_response": "baseline_model_response",
                    "checkpoint_1": "checkpoint_1",
                    "checkpoint_2": "checkpoint_2",
                },
            )
        ),
        labels={"label1": "value1"},
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test5"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
    assert evaluation_run.data_source.bigquery_request_set == (
        types.BigQueryRequestSet(
            uri="bq://lakeyk-test-limited.inference_batch_prediction_input.1317387725199900672_1b",
            prompt_column="request",
            candidate_response_columns={
                "baseline_model_response": "baseline_model_response",
                "checkpoint_1": "checkpoint_1",
                "checkpoint_2": "checkpoint_2",
            },
        )
    )
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert evaluation_run.inference_configs is None
    assert evaluation_run.labels == {
        "label1": "value1",
    }
    assert evaluation_run.error is None


def test_create_eval_run_with_user_simulator_config(client):
    """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with user_simulator_config."""
    client._api_client._http_options.api_version = "v1beta1"
    evaluation_run = client.evals.create_evaluation_run(
        name="test_user_simulator_config",
        display_name="test_user_simulator_config",
        dataset=types.EvaluationRunDataSource(
            evaluation_set="projects/977012026409/locations/us-central1/evaluationSets/3885168317211607040"
        ),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
        agent_info=AGENT_INFO,
        agent=AGENT_RESOURCE_NAME,
        user_simulator_config=types.evals.UserSimulatorConfig(
            max_turn=5,
        ),
        labels={"label1": "value1"},
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_user_simulator_config"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
    assert (
        evaluation_run.data_source.evaluation_set
        == "projects/977012026409/locations/us-central1/evaluationSets/3885168317211607040"
    )
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert evaluation_run.inference_configs[
        AGENT_INFO.name
    ] == types.EvaluationRunInferenceConfig(
        agent_configs=AGENT_INFO.agents,
        agent_run_config=types.AgentRunConfig(
            agent_engine=AGENT_RESOURCE_NAME,
            user_simulator_config=types.evals.UserSimulatorConfig(max_turn=5),
        ),
    )
    assert evaluation_run.labels == {
        "vertex-ai-evaluation-agent-engine-id": "456",
        "label1": "value1",
    }
    assert evaluation_run.error is None


def test_create_eval_run_with_inference_configs(client):
    """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with inference_configs."""
    client._api_client._http_options.api_version = "v1beta1"
    inference_config = types.EvaluationRunInferenceConfig(
        model=MODEL_NAME,
        prompt_template=types.EvaluationRunPromptTemplate(
            prompt_template="test prompt template"
        ),
    )
    evaluation_run = client.evals.create_evaluation_run(
        name="test_inference_config",
        display_name="test_inference_config",
        dataset=types.EvaluationRunDataSource(evaluation_set=EVAL_SET_NAME),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
        inference_configs={"model_1": inference_config},
        labels={"label1": "value1"},
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_inference_config"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
    assert evaluation_run.data_source.evaluation_set == EVAL_SET_NAME
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert evaluation_run.inference_configs["model_1"] == inference_config
    assert evaluation_run.labels == {
        "label1": "value1",
    }
    assert evaluation_run.error is None


def test_create_eval_run_with_allow_cross_region_model(client):
    """Tests that create_evaluation_run() works with allow_cross_region_model in config."""
    client._api_client._http_options.api_version = "v1beta1"
    inference_config = types.EvaluationRunInferenceConfig(
        model=MODEL_NAME,
        prompt_template=types.EvaluationRunPromptTemplate(
            prompt_template="test prompt template"
        ),
    )
    evaluation_run = client.evals.create_evaluation_run(
        name="test_inference_config",
        display_name="test_inference_config",
        dataset=types.EvaluationRunDataSource(evaluation_set=EVAL_SET_NAME),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
        inference_configs={"model_1": inference_config},
        labels={"label1": "value1"},
        config={"allow_cross_region_model": True},
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_inference_config"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert evaluation_run.error is None


@mock.patch.object(
    _evals_common, "_local_timestamp", return_value="1/1/2026, 12:00:00 AM"
)
@mock.patch("uuid.uuid4")
def test_create_eval_run_with_metric_resource_name(
    mock_uuid4, mock_local_timestamp, client
):
    """Tests create_evaluation_run with metric_resource_name."""
    mock_uuid4.side_effect = [
        uuid.UUID("d392c573-9e81-4a30-b984-8a6aa4656369"),
        uuid.UUID("49128576-accd-459e-aace-41391e163b3c"),
        uuid.UUID("9bcc726e-d2cf-448c-967b-f49480d8c1c2"),
    ]
    client._api_client._http_options.api_version = "v1beta1"
    client._api_client._http_options.base_url = (
        "https://us-central1-staging-aiplatform.sandbox.googleapis.com/"
    )
    metric_resource_name = "projects/977012026409/locations/us-central1/evaluationMetrics/6048334299558576128"
    metric = types.EvaluationRunMetric(
        metric="my_custom_metric",
        metric_resource_name=metric_resource_name,
    )
    evaluation_run = client.evals.create_evaluation_run(
        dataset=types.EvaluationDataset(
            eval_dataset_df=INPUT_DF_WITH_CONTEXT_AND_HISTORY
        ),
        metrics=[metric],
        dest=GCS_DEST,
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.evaluation_config.metrics[0].metric == "my_custom_metric"


# Recorded against staging in ucaip-e2e-test, whose bucket the staging service
# agent can read; staging runs the extra_context backend changes.
@mock.patch.object(
    _evals_common, "_local_timestamp", return_value="1/1/2026, 12:00:00 AM"
)
@mock.patch("uuid.uuid4")
def test_create_eval_run_with_extra_context(
    mock_uuid4, unused_mock_local_timestamp, client
):
    """Tests that custom dataframe columns are sent as extra_context."""
    mock_uuid4.return_value = uuid.UUID("5f0e8a2c-6a1b-4c3d-9e7f-1a2b3c4d5e6f")
    client._api_client._http_options.api_version = "v1beta1"
    client._api_client._http_options.base_url = (
        "https://us-central1-staging-aiplatform.sandbox.googleapis.com/"
    )
    schema_metric = types.EvaluationRunMetric(
        metric="schema_check",
        metric_config=types.UnifiedMetric(
            llm_based_metric_spec=genai_types.LLMBasedMetricSpec(
                metric_prompt_template=(
                    "Schema: {golden_schema}\nResponse: {response}\nScore 1 if the"
                    " response only uses tables defined in the schema, else 0."
                    ' Reply with a JSON object with keys "score" and'
                    ' "explanation".'
                )
            )
        ),
    )
    with mock.patch.object(
        _gcs_utils.GcsUtils,
        "upload_json_to_prefix",
        autospec=True,
        side_effect=_gcs_utils.GcsUtils.upload_json_to_prefix,
    ) as mock_upload:
        evaluation_run = client.evals.create_evaluation_run(
            dataset=types.EvaluationDataset(
                eval_dataset_df=pd.DataFrame(
                    {
                        "prompt": ["List the ids of all users."],
                        "response": ["SELECT id FROM users"],
                        "golden_schema": ["CREATE TABLE users (id INT, name STRING)"],
                    }
                )
            ),
            metrics=[schema_metric],
            dest="gs://eval-task-e2e-test/sdk_extra_context",
        )
    uploaded_request = mock_upload.call_args.kwargs["data"]
    assert uploaded_request["extraContext"] == {
        "golden_schema": {
            "parts": [{"text": "CREATE TABLE users (id INT, name STRING)"}]
        }
    }
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert evaluation_run.error is None
    assert evaluation_run.evaluation_config.metrics[0].metric == "schema_check"


# Dataframe tests fail in replay mode because of UUID generation mismatch.
# def test_create_eval_run_data_source_evaluation_dataset(client):
#     """Tests that create_evaluation_run() creates a correctly structured
#     EvaluationRun with EvaluationDataset.
#     """
#     input_df = pd.DataFrame(
#         {
#             "prompt": ["prompt1", "prompt2"],
#             "reference": ["reference1", "reference2"],
#             "response": ["response1", "response2"],
#             "intermediate_events": [
#                 [
#                     {
#                         "content": {
#                             "parts": [
#                                 {"text": "first user input"},
#                             ],
#                             "role": "user",
#                         },
#                     },
#                     {
#                         "content": {
#                             "parts": [
#                                 {"text": "first model response"},
#                             ],
#                             "role": "model",
#                         },
#                     },
#                 ],
#                 [
#                     {
#                         "content": {
#                             "parts": [
#                                 {"text": "second user input"},
#                             ],
#                             "role": "user",
#                         },
#                     },
#                     {
#                         "content": {
#                             "parts": [
#                                 {"text": "second model response"},
#                             ],
#                             "role": "model",
#                         },
#                     },
#                 ],
#             ],
#         }
#     )
#     evaluation_run = client.evals.create_evaluation_run(
#         name="test6",
#         display_name="test6",
#         dataset=types.EvaluationDataset(
#             candidate_name=CANDIDATE_NAME,
#             eval_dataset_df=input_df,
#         ),
#         dest=GCS_DEST,
#         metrics=[GENERAL_QUALITY_METRIC],
#     )
#     assert isinstance(evaluation_run, types.EvaluationRun)
#     assert evaluation_run.display_name == "test6"
#     assert evaluation_run.state == types.EvaluationRunState.PENDING
#     assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
#     # Check evaluation set
#     assert evaluation_run.data_source.evaluation_set
#     eval_set = client.evals.get_evaluation_set(
#         name=evaluation_run.data_source.evaluation_set
#     )
#     assert len(eval_set.evaluation_items) == 2
#     # Check evaluation items
#     for i, eval_item_name in enumerate(eval_set.evaluation_items):
#         eval_item = client.evals.get_evaluation_item(name=eval_item_name)
#         assert eval_item.evaluation_item_type == types.EvaluationItemType.REQUEST
#         assert eval_item.evaluation_request.prompt.text == input_df.iloc[i]["prompt"]
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].text
#             == input_df.iloc[i]["response"]
#         )
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].events[0].parts[0].text
#             == input_df.iloc[i]["intermediate_events"][0]["content"]["parts"][0]["text"]
#         )
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].events[0].role
#             == input_df.iloc[i]["intermediate_events"][0]["content"]["role"]
#         )
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].events[1].parts[0].text
#             == input_df.iloc[i]["intermediate_events"][1]["content"]["parts"][0]["text"]
#         )
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].events[1].role
#             == input_df.iloc[i]["intermediate_events"][1]["content"]["role"]
#         )
#     assert evaluation_run.error is None

# def test_create_eval_run_data_source_evaluation_dataset_inference_config(client):
#     """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with EvaluationDataset."""
#     input_df = pd.DataFrame(
#         {
#             "prompt": ["prompt1", "prompt2"],
#             "reference": ["reference1", "reference2"],
#         }
#     )
#     evaluation_run = client.evals.create_evaluation_run(
#         name="test9",
#         display_name="test9",
#         dataset=types.EvaluationDataset(
#             candidate_name="candidate_1",
#             eval_dataset_df=input_df,
#         ),
#         dest=GCS_DEST,
#         metrics=[GENERAL_QUALITY_METRIC],
#         inference_configs={"candidate_1": INFERENCE_CONFIG},
#     )
#     assert isinstance(evaluation_run, types.EvaluationRun)
#     assert evaluation_run.display_name == "test9"
#     assert evaluation_run.state == types.EvaluationRunState.PENDING
#     assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
#     # Check evaluation set
#     assert evaluation_run.data_source.evaluation_set
#     eval_set = client.evals.get_evaluation_set(
#         name=evaluation_run.data_source.evaluation_set
#     )
#     assert len(eval_set.evaluation_items) == 2
#     assert evaluation_run.inference_configs["candidate_1"] == INFERENCE_CONFIG
#     # Check evaluation items
#     for i, eval_item_name in enumerate(eval_set.evaluation_items):
#         eval_item = client.evals.get_evaluation_item(name=eval_item_name)
#         assert eval_item.evaluation_item_type == types.EvaluationItemType.REQUEST
#         assert eval_item.evaluation_request.prompt.text == input_df.iloc[i]["prompt"]
#         assert eval_item.evaluation_request.candidate_responses == []
#     assert evaluation_run.error is None

# def test_create_eval_run_data_source_evaluation_dataset_with_inference_configs_and_prompt_template_data(
#     client,
# ):
#     """Tests that create_evaluation_run() creates a correctly structured
#     EvaluationRun with EvaluationDataset and inference_configs.
#     Prompt template data is inferred from the dataset and a default prompt
#     template should be used.
#     """
#     evaluation_run = client.evals.create_evaluation_run(
#         name="test9",
#         display_name="test9",
#         dataset=types.EvaluationDataset(
#             candidate_name=CANDIDATE_NAME,
#             eval_dataset_df=INPUT_DF_WITH_CONTEXT_AND_HISTORY,
#         ),
#         dest=GCS_DEST,
#         metrics=[GENERAL_QUALITY_METRIC],
#         inference_configs={
#             CANDIDATE_NAME: types.EvaluationRunInferenceConfig(
#                 model=MODEL_NAME,
#             )
#         },
#     )
#     assert isinstance(evaluation_run, types.EvaluationRun)
#     assert evaluation_run.display_name == "test9"
#     assert evaluation_run.state == types.EvaluationRunState.PENDING
#     assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
#     assert evaluation_run.inference_configs[
#         CANDIDATE_NAME
#     ] == types.EvaluationRunInferenceConfig(
#         model=MODEL_NAME,
#         prompt_template=types.EvaluationRunPromptTemplate(
#             prompt_template=DEFAULT_PROMPT_TEMPLATE
#         ),
#     )
#     # Check evaluation set
#     assert evaluation_run.data_source.evaluation_set
#     eval_set = client.evals.get_evaluation_set(
#         name=evaluation_run.data_source.evaluation_set
#     )
#     assert len(eval_set.evaluation_items) == 2
#     # Check evaluation items
#     for i, eval_item_name in enumerate(eval_set.evaluation_items):
#         eval_item = client.evals.get_evaluation_item(name=eval_item_name)
#         assert eval_item.evaluation_item_type == types.EvaluationItemType.REQUEST
#         assert (
#             eval_item.evaluation_request.prompt.prompt_template_data.values[
#                 "prompt"
#             ]
#             == genai_types.Content(
#                 parts=[
#                     genai_types.Part(
#                         text=INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i]["prompt"]
#                     )
#                 ],
#                 role="user",
#             )
#         )
#         assert (
#             eval_item.evaluation_request.prompt.prompt_template_data.values[
#                 "context"
#             ]
#             == genai_types.Content(
#                 parts=[
#                     genai_types.Part(
#                         text=INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i]["context"]
#                     )
#                 ],
#                 role="user",
#             )
#         )
#         assert (
#             eval_item.evaluation_request.prompt.prompt_template_data.values[
#                 "conversation_history"
#             ]
#             == genai_types.Content(
#                 parts=[
#                     genai_types.Part(
#                         text=(
#                             INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i][
#                                 "conversation_history"
#                             ]
#                         )
#                     )
#                 ],
#                 role="user",
#             )
#         )
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].text
#             == INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i]["response"]
#         )
#     assert evaluation_run.error is None

# def test_create_eval_run_data_source_evaluation_dataset_inference_config(client):
#     """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with EvaluationDataset."""
#     input_df = pd.DataFrame(
#         {
#             "prompt": ["prompt1", "prompt2"],
#             "reference": ["reference1", "reference2"],
#         }
#     )
#     evaluation_run = client.evals.create_evaluation_run(
#         name="test9",
#         display_name="test9",
#         dataset=types.EvaluationDataset(
#             candidate_name="candidate_1",
#             eval_dataset_df=input_df,
#         ),
#         dest=GCS_DEST,
#         metrics=[GENERAL_QUALITY_METRIC],
#         inference_configs={"candidate_1": INFERENCE_CONFIG},
#     )
#     assert isinstance(evaluation_run, types.EvaluationRun)
#     assert evaluation_run.display_name == "test9"
#     assert evaluation_run.state == types.EvaluationRunState.PENDING
#     assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
#     # Check evaluation set
#     assert evaluation_run.data_source.evaluation_set
#     eval_set = client.evals.get_evaluation_set(
#         name=evaluation_run.data_source.evaluation_set
#     )
#     assert len(eval_set.evaluation_items) == 2
#     assert evaluation_run.inference_configs["candidate_1"] == INFERENCE_CONFIG
#     # Check evaluation items
#     for i, eval_item_name in enumerate(eval_set.evaluation_items):
#         eval_item = client.evals.get_evaluation_item(name=eval_item_name)
#         assert eval_item.evaluation_item_type == types.EvaluationItemType.REQUEST
#         assert eval_item.evaluation_request.prompt.text == input_df.iloc[i]["prompt"]
#         assert eval_item.evaluation_request.candidate_responses == []
#     assert evaluation_run.error is None


# def test_create_eval_run_data_source_evaluation_dataset_with_agent_info_and_prompt_template_data(
#     client,
# ):
#     """Tests that create_evaluation_run() creates a correctly structured
#     EvaluationRun with EvaluationDataset and agent_info.
#     Prompt template data is inferred from the dataset and a default prompt
#     template should be used.
#     """
#     evaluation_run = client.evals.create_evaluation_run(
#         name="test9",
#         display_name="test9",
#         dataset=types.EvaluationDataset(
#             candidate_name=CANDIDATE_NAME,
#             eval_dataset_df=INPUT_DF_WITH_CONTEXT_AND_HISTORY,
#         ),
#         dest=GCS_DEST,
#         metrics=[GENERAL_QUALITY_METRIC],
#         agent_info=AGENT_INFO,
#     )
#     assert isinstance(evaluation_run, types.EvaluationRun)
#     assert evaluation_run.display_name == "test9"
#     assert evaluation_run.state == types.EvaluationRunState.PENDING
#     assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
#     assert evaluation_run.inference_configs[
#         AGENT_INFO.name
#     ] == types.EvaluationRunInferenceConfig(
#         agent_config=types.EvaluationRunAgentConfig(
#             developer_instruction=genai_types.Content(
#                 parts=[genai_types.Part(text=AGENT_INFO.instruction)]
#             ),
#             tools=[TOOL],
#         ),
#         prompt_template=types.EvaluationRunPromptTemplate(
#             prompt_template=DEFAULT_PROMPT_TEMPLATE
#         ),
#     )
#     # Check evaluation set
#     assert evaluation_run.data_source.evaluation_set
#     eval_set = client.evals.get_evaluation_set(
#         name=evaluation_run.data_source.evaluation_set
#     )
#     assert len(eval_set.evaluation_items) == 2
#     # Check evaluation items
#     for i, eval_item_name in enumerate(eval_set.evaluation_items):
#         eval_item = client.evals.get_evaluation_item(name=eval_item_name)
#         assert eval_item.evaluation_item_type == types.EvaluationItemType.REQUEST
#         assert (
#             eval_item.evaluation_request.prompt.prompt_template_data.values[
#                 "prompt"
#             ]
#             == genai_types.Content(
#                 parts=[
#                     genai_types.Part(
#                         text=INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i]["prompt"]
#                     )
#                 ],
#                 role="user",
#             )
#         )
#         assert (
#             eval_item.evaluation_request.prompt.prompt_template_data.values[
#                 "context"
#             ]
#             == genai_types.Content(
#                 parts=[
#                     genai_types.Part(
#                         text=INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i]["context"]
#                     )
#                 ],
#                 role="user",
#             )
#         )
#         assert (
#             eval_item.evaluation_request.prompt.prompt_template_data.values[
#                 "conversation_history"
#             ]
#             == genai_types.Content(
#                 parts=[
#                     genai_types.Part(
#                         text=(
#                             INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i][
#                                 "conversation_history"
#                             ]
#                         )
#                     )
#                 ],
#                 role="user",
#             )
#         )
#         assert (
#             eval_item.evaluation_request.candidate_responses[0].text
#             == INPUT_DF_WITH_CONTEXT_AND_HISTORY.iloc[i]["response"]
#         )
#     assert evaluation_run.error is None
@mock.patch("uuid.uuid4")
def test_create_eval_run_with_interactions_data_source(mock_uuid4, client):
    """Tests create_evaluation_run() with EvalCases using interactions_data_source.

    The SDK resolves each interaction client-side (GET interactions/{id} and
    GET agents/{id}) before uploading the EvalCases to the evaluation pipeline.
    """
    mock_uuid4.return_value = uuid.UUID("a1b2c3d4-e5f6-7890-abcd-ef1234567890")
    client._api_client._http_options.api_version = "v1beta1"
    interaction_id = "ChBjYjdiNWIzYTMzMGQ2MjE1EAgaATAqBG1haW4"
    gemini_agent = (
        "projects/model-evaluation-dev/locations/global/agents/test-agent-eval"
    )
    eval_case = types.EvalCase(
        interactions_data_source=types.InteractionsDataSource(
            interaction=(
                f"projects/model-evaluation-dev/locations/global"
                f"/interactions/{interaction_id}"
            ),
            gemini_agent_config=types.GeminiAgentConfig(
                gemini_agent=gemini_agent,
            ),
        )
    )
    evaluation_run = client.evals.create_evaluation_run(
        name="test_interactions_data_source",
        display_name="test_interactions_data_source",
        dataset=types.EvaluationDataset(eval_cases=[eval_case]),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert evaluation_run.error is None


_KMS_KEY = (
    "projects/977012026409/locations/us-central1"
    "/keyRings/test-kr/cryptoKeys/test-key"
)


def test_create_eval_run_with_cmek(client):
    """CMEK: encryption_spec is forwarded in the request and returned on the resource."""
    client._api_client._http_options.api_version = "v1beta1"
    evaluation_run = client.evals.create_evaluation_run(
        name="test_cmek",
        display_name="test_cmek",
        dataset=types.EvaluationRunDataSource(evaluation_set=EVAL_SET_NAME),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
        encryption_spec=genai_types.EncryptionSpec(kms_key_name=_KMS_KEY),
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_cmek"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert evaluation_run.encryption_spec is not None
    assert evaluation_run.encryption_spec.kms_key_name == _KMS_KEY
    assert evaluation_run.error is None


def test_create_eval_run_with_red_teaming_config(client):
    """Tests that create_evaluation_run() with red_teaming_config sends analysisConfigs."""
    evaluation_run = client.evals.create_evaluation_run(
        name="test_red_teaming",
        display_name="test_red_teaming",
        dataset=types.EvaluationRunDataSource(evaluation_set=EVAL_SET_NAME),
        dest=GCS_DEST,
        metrics=[],
        red_teaming_config=types.RedTeamingAnalysisConfig(
            attack_categories=["FINANCIAL_OR_CREDENTIAL_PHISHING"],
            vulnerable_tools=[
                types.VulnerableTool(
                    tool_name="search_flights",
                    json_paths=["$.flights[0].description"],
                ),
            ],
        ),
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_red_teaming"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert evaluation_run.analysis_configs is not None
    assert len(evaluation_run.analysis_configs) == 1
    rt_config = evaluation_run.analysis_configs[0].red_teaming_analysis_config
    assert rt_config.attack_categories == ["FINANCIAL_OR_CREDENTIAL_PHISHING"]
    assert rt_config.vulnerable_tools[0].tool_name == "search_flights"
    assert evaluation_run.error is None


def test_create_eval_run_with_harbor_run_config(client):
    """Tests create_evaluation_run() with a Harbor coding agent and no metrics."""
    client._api_client._http_options.api_version = "v1beta1"
    client._api_client._http_options.base_url = _AUTOPUSH_BASE_URL

    evaluation_run = client.evals.create_evaluation_run(
        display_name="test_harbor_run_config",
        dataset=types.EvaluationRunDataSource(evaluation_set=_HARBOR_EVAL_SET_NAME),
        dest=_HARBOR_DEST,
        inference_configs={
            "antigravity-cli": types.EvaluationRunInferenceConfig(
                harbor_run_config=types.HarborRunConfig(
                    coding_agent=types.HarborCodingAgent(
                        agent="antigravity-cli",
                        agent_model="gemini-3.8-flash",
                        agent_model_config=genai_types.GenerationConfig(
                            thinking_config=genai_types.ThinkingConfig(
                                thinking_level=genai_types.ThinkingLevel.HIGH
                            )
                        ),
                    ),
                    batch_job_config=types.HarborBatchJobConfig(
                        network_spec=_HARBOR_NETWORK_SPEC
                    ),
                )
            )
        },
        service_account=_HARBOR_SERVICE_ACCOUNT,
    )

    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_harbor_run_config"
    assert evaluation_run.service_account == _HARBOR_SERVICE_ACCOUNT
    assert not evaluation_run.evaluation_config.metrics
    inference_config = evaluation_run.inference_configs["antigravity-cli"]
    coding_agent = inference_config.harbor_run_config.coding_agent
    assert coding_agent.agent_model.endswith(
        "/locations/global/publishers/google/models/gemini-3.8-flash"
    )
    assert (
        coding_agent.agent_model_config.thinking_config.thinking_level
        == genai_types.ThinkingLevel.HIGH
    )
    assert (
        inference_config.harbor_run_config.batch_job_config.network_spec
        == _HARBOR_NETWORK_SPEC
    )
    assert inference_config.harbor_run_config.harbor_output_config == (
        genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=_HARBOR_DEST)
        )
    )
    assert evaluation_run.error is None


def test_create_eval_run_with_harbor_dataset(client):
    """Tests create_evaluation_run() with a Harbor dataset to import first."""
    client._api_client._http_options.api_version = "v1beta1"
    client._api_client._http_options.base_url = _AUTOPUSH_BASE_URL

    evaluation_run = client.evals.create_evaluation_run(
        display_name="test_harbor_dataset",
        dataset=types.EvaluationRunDataSource(
            harbor_dataset=types.HarborDataset(gcs_uri=_HARBOR_DATASET_GCS_URI)
        ),
        dest=_HARBOR_DEST,
        inference_configs={
            "antigravity-cli": types.EvaluationRunInferenceConfig(
                harbor_run_config=types.HarborRunConfig(
                    coding_agent=types.HarborCodingAgent(
                        agent="antigravity-cli",
                        agent_model="gemini-3.8-flash",
                        agent_model_config=genai_types.GenerationConfig(
                            thinking_config=genai_types.ThinkingConfig(
                                thinking_level=genai_types.ThinkingLevel.HIGH
                            )
                        ),
                    ),
                    batch_job_config=types.HarborBatchJobConfig(
                        network_spec=_HARBOR_NETWORK_SPEC
                    ),
                )
            )
        },
        service_account=_HARBOR_SERVICE_ACCOUNT,
    )

    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.data_source.evaluation_set.startswith(
        "projects/977012026409/locations/us-central1/evaluationSets/"
    )
    assert evaluation_run.data_source.evaluation_set != _HARBOR_EVAL_SET_NAME
    harbor_run_config = evaluation_run.inference_configs[
        "antigravity-cli"
    ].harbor_run_config
    assert harbor_run_config.harbor_output_config == genai_types.OutputConfig(
        gcs_destination=genai_types.GcsDestination(output_uri_prefix=_HARBOR_DEST)
    )
    assert evaluation_run.error is None


pytest_plugins = ("pytest_asyncio",)


@pytest.mark.asyncio
async def test_create_eval_run_async(client):
    """Tests that create_evaluation_run() returns a correctly structured EvaluationRun."""
    evaluation_run = await client.aio.evals.create_evaluation_run(
        name="test8",
        display_name="test8",
        dataset=types.EvaluationRunDataSource(
            bigquery_request_set=types.BigQueryRequestSet(
                uri="bq://lakeyk-test-limited.inference_batch_prediction_input.1317387725199900672_1b",
                prompt_column="request",
                candidate_response_columns={
                    "baseline_model_response": "baseline_model_response",
                    "checkpoint_1": "checkpoint_1",
                    "checkpoint_2": "checkpoint_2",
                },
            )
        ),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test8"
    assert evaluation_run.data_source.bigquery_request_set == types.BigQueryRequestSet(
        uri="bq://lakeyk-test-limited.inference_batch_prediction_input.1317387725199900672_1b",
        prompt_column="request",
        candidate_response_columns={
            "baseline_model_response": "baseline_model_response",
            "checkpoint_1": "checkpoint_1",
            "checkpoint_2": "checkpoint_2",
        },
    )
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert evaluation_run.error is None
    assert evaluation_run.inference_configs is None
    assert evaluation_run.error is None
    assert evaluation_run.labels is None
    assert evaluation_run.error is None


@pytest.mark.asyncio
async def test_create_eval_run_async_with_user_simulator_config(client):
    """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with user_simulator_config asynchronously."""
    client._api_client._http_options.api_version = "v1beta1"
    evaluation_run = await client.aio.evals.create_evaluation_run(
        name="test_user_simulator_config_async",
        display_name="test_user_simulator_config_async",
        dataset=types.EvaluationRunDataSource(
            evaluation_set="projects/977012026409/locations/us-central1/evaluationSets/3885168317211607040"
        ),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
        agent_info=AGENT_INFO,
        agent=AGENT_RESOURCE_NAME,
        user_simulator_config=types.evals.UserSimulatorConfig(
            max_turn=5,
        ),
        labels={"label1": "value1"},
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_user_simulator_config_async"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
    assert (
        evaluation_run.data_source.evaluation_set
        == "projects/977012026409/locations/us-central1/evaluationSets/3885168317211607040"
    )
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert evaluation_run.inference_configs[
        AGENT_INFO.name
    ] == types.EvaluationRunInferenceConfig(
        agent_configs=AGENT_INFO.agents,
        agent_run_config=types.AgentRunConfig(
            agent_engine=AGENT_RESOURCE_NAME,
            user_simulator_config=types.evals.UserSimulatorConfig(max_turn=5),
        ),
    )
    assert evaluation_run.labels == {
        "label1": "value1",
        "vertex-ai-evaluation-agent-engine-id": "456",
    }
    assert evaluation_run.error is None


@pytest.mark.asyncio
async def test_create_eval_run_async_with_inference_configs(client):
    """Tests that create_evaluation_run() creates a correctly structured EvaluationRun with inference_configs asynchronously."""
    client._api_client._http_options.api_version = "v1beta1"
    inference_config = types.EvaluationRunInferenceConfig(
        model=MODEL_NAME,
        prompt_template=types.EvaluationRunPromptTemplate(
            prompt_template="Test the {prompt}"
        ),
    )
    evaluation_run = await client.aio.evals.create_evaluation_run(
        name="test_inference_config_async",
        display_name="test_inference_config_async",
        dataset=types.EvaluationRunDataSource(evaluation_set=EVAL_SET_NAME),
        dest=GCS_DEST,
        metrics=[GENERAL_QUALITY_METRIC],
        inference_configs={"model_1": inference_config},
        labels={"label1": "value1"},
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    assert evaluation_run.display_name == "test_inference_config_async"
    assert evaluation_run.state == types.EvaluationRunState.PENDING
    assert isinstance(evaluation_run.data_source, types.EvaluationRunDataSource)
    assert evaluation_run.data_source.evaluation_set == EVAL_SET_NAME
    assert evaluation_run.evaluation_config == types.EvaluationRunConfig(
        output_config=genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=GCS_DEST)
        ),
        metrics=[GENERAL_QUALITY_METRIC],
    )
    assert evaluation_run.inference_configs["model_1"] == inference_config
    assert evaluation_run.labels == {
        "label1": "value1",
    }
    assert evaluation_run.error is None


def test_create_eval_run_with_gemini_agent(client):
    gemini_agent = (
        "projects/model-evaluation-dev/locations/global/agents/"
        "test-agent-eval"
    )
    eval_set = (
        "projects/model-evaluation-dev/locations/global/evaluationSets/"
        "4227422097682464768"
    )
    evaluation_run = client.evals.create_evaluation_run(
        name="test_gemini_agent",
        display_name="test_gemini_agent",
        dataset=types.EvaluationRunDataSource(evaluation_set=eval_set),
        dest=GCS_DEST,
        metrics=[FINAL_RESPONSE_QUALITY_METRIC],
        agent_info=types.evals.AgentInfo(name="gemini-agent"),
        agent=gemini_agent,
        user_simulator_config=types.evals.UserSimulatorConfig(max_turn=3),
    )
    assert isinstance(evaluation_run, types.EvaluationRun)
    inference_config = evaluation_run.inference_configs["gemini-agent"]
    assert (
        inference_config.agent_run_config.gemini_agent_config.gemini_agent
        == gemini_agent
    )


pytestmark = pytest_helper.setup(
    file=__file__,
    globals_for_file=globals(),
    test_method="evals.create_evaluation_run",
)
