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
"""Common utilities for evals."""

import asyncio
import collections
import concurrent.futures
import contextlib
import datetime
import json
import logging
import os
import random
import statistics
import threading
import time
from typing import Any, Callable, Iterable, Literal, Optional, Union, cast
import uuid

from google.api_core import exceptions as api_exceptions
from google.genai import errors as genai_errors
import agentplatform
from google.genai import types as genai_types
from google.genai._api_client import BaseApiClient
from google.genai._gaos.types.interactions import interaction as interaction_types
from google.genai._gaos.types.interactions import functioncallstep
from google.genai._gaos.types.interactions import functionresultstep
from google.genai._gaos.types.interactions import modeloutputstep
from google.genai._gaos.types.interactions import userinputstep

try:
    from google.genai._gaos.utils.serializers import ALLOW_UNKNOWN_UNION_VARIANTS
except (ImportError, AttributeError):
    ALLOW_UNKNOWN_UNION_VARIANTS = "speakeasy_allow_unknown_union_variants"
from google.genai.models import Models
import pandas as pd
from tqdm import tqdm
from pydantic import ValidationError

from . import _evals_builtin_tools
from . import _evals_constant
from . import _evals_data_converters
from . import _evals_metric_handlers
from . import _evals_metric_loaders
from . import _evals_utils
from . import _gcs_utils
from . import evals
from . import types
from . import _transformers as t

logger = logging.getLogger(__name__)

try:
    import litellm
except ImportError:
    litellm = None


_thread_local_data = threading.local()

MAX_WORKERS = 100
AGENT_MAX_WORKERS = 20
_MAX_INTERACTION_CHAIN_DEPTH = 10
# Default per-request timeout (milliseconds) for a user simulator model turn.
_USER_SIMULATOR_TIMEOUT_MS = 300000
# Per-request timeout (milliseconds) for individual Interactions API calls so a
# single create/poll cannot block forever.
_INTERACTION_REQUEST_TIMEOUT_MS = 60000
# Hard ceiling (seconds) for a single multi-turn simulated conversation.
_USER_SIMULATION_SCENARIO_TIMEOUT_SECONDS = 1200.0
# Expected, per-scenario failures during user simulation. These are recorded as
# an empty row so one bad scenario does not abort the whole batch; anything else
# propagates.
_USER_SIMULATION_SCENARIO_ERRORS = (
    TimeoutError,
    ValueError,
    RuntimeError,
    genai_errors.APIError,
    api_exceptions.GoogleAPICallError,
)
CONTENT = _evals_constant.CONTENT
PARTS = _evals_constant.PARTS
USER_AUTHOR = _evals_constant.USER_AUTHOR
AGENT_DATA = _evals_constant.AGENT_DATA
_DEFAULT_CANDIDATE_NAME = _evals_constant.DEFAULT_CANDIDATE_NAME


def _local_timestamp() -> str:
    """Returns the current local time as 'M/D/YYYY, H:MM:SS AM/PM'.

    Matches the Agent Platform UI's default experiment name timestamp format
    (e.g. '6/1/2026, 1:12:29 PM').
    """
    now = datetime.datetime.now()
    hour_12 = now.hour % 12 or 12
    meridiem = "AM" if now.hour < 12 else "PM"
    return (
        f"{now.month}/{now.day}/{now.year}, "
        f"{hour_12}:{now.minute:02d}:{now.second:02d} {meridiem}"
    )


@contextlib.contextmanager
def _temp_logger_level(logger_name: str, level: int) -> None:  # type: ignore[misc]
    """Temporarily sets the level of a logger."""
    logger_instance = logging.getLogger(logger_name)
    original_level = logger_instance.getEffectiveLevel()
    logger_instance.setLevel(level)
    try:
        yield
    finally:
        logger_instance.setLevel(original_level)


def _is_missing(value: Any) -> bool:
    """Returns True for None or a scalar NaN, such as a missing DataFrame cell."""
    return bool(pd.api.types.is_scalar(value) and pd.isna(value))


def _get_api_client_with_location(
    api_client: BaseApiClient, location: Optional[str]
) -> BaseApiClient:
    """Returns a new API client with the specified location."""
    if not location or location == api_client.location:
        return api_client

    logger.info(
        "Model endpoint location set to %s, overriding client location %s for"
        " this API call.",
        location,
        api_client.location,
    )
    return agentplatform.Client(  # type: ignore[no-any-return]
        project=api_client.project,
        location=location,
        credentials=api_client._credentials,
        http_options=api_client._http_options,
    )._api_client


def _get_runtime_instance(
    agent_name: str, api_client: BaseApiClient
) -> Union[types.Runtime, Any]:
    """Gets or creates an agent engine instance for the current thread."""
    if not hasattr(_thread_local_data, "runtime_instances"):
        _thread_local_data.runtime_instances = {}
    if agent_name not in _thread_local_data.runtime_instances:
        client = agentplatform.Client(
            project=api_client.project,
            location=api_client.location,
            credentials=api_client._credentials,
            http_options=api_client._http_options,
        )
        _thread_local_data.runtime_instances[agent_name] = client.runtimes.get(
            name=agent_name
        )
    return _thread_local_data.runtime_instances[agent_name]


def _is_retryable_error(e: Exception) -> bool:
    """Returns True for transient errors that are safe to retry with backoff."""
    if isinstance(e, genai_errors.APIError):
        return e.code in _evals_constant.RETRYABLE_STATUS_CODES
    return isinstance(
        e, (api_exceptions.ResourceExhausted, api_exceptions.ServiceUnavailable)
    )


def _get_retry_backoff(
    e: Exception, attempt: int, max_retries: int, operation: str
) -> Optional[float]:
    """Returns the seconds to wait before the next attempt, or None to stop.

    Retryable errors back off exponentially with jitter. Other errors fail
    fast, and the last attempt never waits.
    """
    if not _is_retryable_error(e) or attempt == max_retries - 1:
        logger.error(
            "Error during %s on attempt %d/%d: %s",
            operation,
            attempt + 1,
            max_retries,
            e,
        )
        return None
    backoff = 2**attempt + random.uniform(0, 1)
    logger.warning(
        "Retryable error during %s on attempt %d/%d: %s. Retrying in %.1f"
        " seconds...",
        operation,
        attempt + 1,
        max_retries,
        e,
        backoff,
    )
    return backoff


def _generate_content_with_retry(
    api_client: BaseApiClient,
    model: str,
    contents: Union[genai_types.ContentListUnion, genai_types.ContentListUnionDict],
    config: Optional[genai_types.GenerateContentConfig] = None,
    max_retries: int = 3,
) -> Union[genai_types.GenerateContentResponse, dict[str, Any]]:
    """Generates content using the model's generate_content with retries."""
    models_module = Models(api_client_=api_client)

    for attempt in range(max_retries):
        try:
            response = models_module.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
            if not response.candidates:
                logger.warning(
                    "Prompt blocked. Attempt %d/%d. Feedback: %s. Prompt: %s.",
                    attempt + 1,
                    max_retries,
                    response.prompt_feedback,
                    contents,
                )
                if attempt == max_retries - 1:
                    feedback_dict = {}
                    if response.prompt_feedback:
                        feedback_dict = response.prompt_feedback.model_dump(
                            mode="json", exclude_none=True
                        )
                    return {
                        "error": "Prompt blocked after retries",
                        "prompt_feedback": feedback_dict,
                    }
            else:
                candidate = response.candidates[0]
                if candidate.finish_reason not in (
                    genai_types.FinishReason.STOP,
                    genai_types.FinishReason.MAX_TOKENS,
                    genai_types.FinishReason.FINISH_REASON_UNSPECIFIED,
                ):
                    logger.warning(
                        "Generate content did not finish successfully."
                        "Finish reason: %s. Finish message: %s."
                        "Retry attempt: %d/%d",
                        candidate.finish_reason,
                        candidate.finish_message,
                        attempt + 1,
                        max_retries,
                    )
                    if attempt == max_retries - 1:
                        return {
                            "error": (
                                "Generate content unsuccessful after retries:"
                                f" {candidate.finish_reason}"
                            ),
                            "finish_reason": str(candidate.finish_reason),
                            "finish_message": candidate.finish_message or "",
                        }
                else:
                    return response
        except Exception as e:  # pylint: disable=broad-exception-caught
            backoff = _get_retry_backoff(e, attempt, max_retries, "generate_content")
            if backoff is None:
                return {"error": f"Failed on attempt {attempt + 1}/{max_retries}: {e}"}
            time.sleep(backoff)
    return {"error": f"Failed to generate content after {max_retries} retries"}


def _build_generate_content_config(
    request_dict: Union[dict[str, Any], str],
    global_config: Optional[genai_types.GenerateContentConfig] = None,
) -> genai_types.GenerateContentConfig:
    """Builds a GenerateContentConfig from the request dictionary or provided config."""
    if global_config:
        # If a global config is provided, apply it as a base config. Parts of
        # the global config can be overridden by providing configs in the
        # request.
        merged_config_dict = global_config.model_dump(exclude_none=True)
    else:
        merged_config_dict = {}

    if not isinstance(request_dict, dict):
        return genai_types.GenerateContentConfig(**merged_config_dict)

    for key in [
        "system_instruction",
        "tools",
        "tool_config",
        "safety_settings",
    ]:
        if key in request_dict:
            merged_config_dict[key] = request_dict[key]
    if "generation_config" in request_dict and isinstance(
        request_dict["generation_config"], dict
    ):
        merged_config_dict.update(request_dict["generation_config"])
    if "labels" in request_dict:
        merged_config_dict["labels"] = request_dict["labels"]

    return genai_types.GenerateContentConfig(**merged_config_dict)


def _extract_contents_for_inference(
    request_dict_or_raw_text: Any,
) -> Any:
    """Extracts contents from a request dictionary or returns the raw text."""
    if not request_dict_or_raw_text:
        raise ValueError("Prompt cannot be empty.")
    if isinstance(request_dict_or_raw_text, dict):
        contents_for_fn = request_dict_or_raw_text.get("contents", None)
        if not contents_for_fn:
            raise ValueError("Contents in the request cannot be empty.")
        return contents_for_fn
    else:
        return request_dict_or_raw_text


def _eval_cases_to_dataframe(
    eval_cases: list[types.EvalCase],
) -> pd.DataFrame:
    """Converts a list of EvalCase objects to a pandas DataFrame.

    Each EvalCase is converted to a row in the DataFrame. Structured fields
    like ``agent_data`` are preserved as-is (not flattened) so that downstream
    agent execution paths can consume them directly.

    Args:
        eval_cases: The list of EvalCase objects to convert.

    Returns:
        A DataFrame with one row per EvalCase.
    """
    rows = []
    for case in eval_cases:
        row: dict[str, Any] = {}
        if case.prompt:
            row[_evals_constant.PROMPT] = _evals_data_converters._get_content_text(
                case.prompt
            )

        if case.responses and len(case.responses) > 0 and case.responses[0].response:
            row[_evals_constant.RESPONSE] = _evals_data_converters._get_content_text(
                case.responses[0].response
            )

        if case.reference and case.reference.response:
            row[_evals_constant.REFERENCE] = _evals_data_converters._get_content_text(
                case.reference.response
            )

        if case.agent_data:
            row[AGENT_DATA] = case.agent_data

        if case.intermediate_events:
            row[_evals_constant.INTERMEDIATE_EVENTS] = [
                {CONTENT: event.content}
                for event in case.intermediate_events
                if event.content
            ]

        if case.conversation_history:
            history_parts = []
            for msg in case.conversation_history:
                if msg.content:
                    role = msg.content.role or "user"
                    text = _evals_data_converters._get_content_text(msg.content)
                    history_parts.append(f"{role}: {text}")
            if history_parts:
                row[_evals_constant.CONVERSATION_HISTORY] = "\n".join(history_parts)

        if case.user_scenario:
            if case.user_scenario.starting_prompt:
                row[_evals_constant.STARTING_PROMPT] = (
                    case.user_scenario.starting_prompt
                )
            if case.user_scenario.conversation_plan:
                row[_evals_constant.CONVERSATION_PLAN] = (
                    case.user_scenario.conversation_plan
                )

        if case.interactions_data_source:
            row["interaction"] = getattr(
                case.interactions_data_source, "interaction", None
            )
            gemini_cfg = getattr(
                case.interactions_data_source, "gemini_agent_config", None
            )
            if gemini_cfg:
                row["gemini_agent"] = getattr(gemini_cfg, "gemini_agent", None)

        rows.append(row)
    return pd.DataFrame(rows)


def _extract_prompt_from_agent_data(
    agent_data: types.evals.AgentData,
) -> tuple[genai_types.Content, list[types.evals.AgentEvent]]:
    """Extracts the last user message and prior events from agent_data.

    The last event across all turns must be authored by ``"user"``; it is
    treated as the current prompt that the agent should respond to.
    Everything before it is returned as conversation history.

    Args:
        agent_data: The AgentData containing conversation turns.

    Returns:
        A tuple of ``(last_user_content, history_events)`` where
        ``last_user_content`` is the ``Content`` of the final user event
        and ``history_events`` is the ordered list of all prior
        ``AgentEvent`` objects.

    Raises:
        ValueError: If ``agent_data`` has no turns, no events, or the last
            event is not a user event.
    """
    if not agent_data.turns:
        raise ValueError("agent_data must have at least one turn.")

    all_events: list[types.evals.AgentEvent] = []
    for turn in agent_data.turns:
        if turn.events:
            all_events.extend(turn.events)

    if not all_events:
        raise ValueError("agent_data turns contain no events.")

    last_event = all_events[-1]
    if last_event.author != USER_AUTHOR:
        raise ValueError(
            "agent_data must end with a user event, but the last event has"
            f" author='{last_event.author}'."
        )

    if not last_event.content:
        raise ValueError("The last user event in agent_data has no content.")

    return last_event.content, all_events[:-1]


def _is_n_plus_1_inference(
    agent_data: Union[types.evals.AgentData, dict[str, Any]],
) -> bool:
    """Returns True if agent_data represents an N+1 inference case.

    An N+1 case means the trace is incomplete: N prior conversation turns
    exist plus 1 final user query that the agent should respond to.  This
    is detected by checking whether the very last event across all turns
    is authored by ``"user"``.

    Returns ``False`` for completed traces (last event from the agent),
    empty traces, or invalid data.
    """
    if isinstance(agent_data, dict):
        try:
            agent_data = types.evals.AgentData.model_validate(agent_data)
        except Exception:  # pylint: disable=broad-exception-caught
            return False
    if not isinstance(agent_data, types.evals.AgentData):
        return False
    if not agent_data.turns:
        return False
    all_events: list[types.evals.AgentEvent] = []
    for turn in agent_data.turns or []:
        if turn.events:
            all_events.extend(turn.events)
    if not all_events:
        return False
    return all_events[-1].author == USER_AUTHOR


def _extract_response_from_completed_trace(
    agent_data: types.evals.AgentData,
) -> list[dict[str, Any]]:
    """Extracts all events from a completed agent trace as event dicts.

    For BYOD (bring-your-own-data) use cases where the agent trace is
    already complete, this returns all events formatted as a list of
    dicts compatible with ``_process_single_turn_agent_response``.  The
    last element is the final agent response; preceding elements become
    intermediate events.
    """
    event_dicts: list[dict[str, Any]] = []
    for turn in agent_data.turns or []:
        if not turn.events:
            continue
        for event in turn.events:
            d: dict[str, Any] = {"author": event.author or "agent"}
            if event.content:
                d[CONTENT] = event.content.model_dump(exclude_none=True)
            event_dicts.append(d)
    return event_dicts


def _resolve_dataset(
    api_client: BaseApiClient,
    dataset: Union[types.EvaluationRunDataSource, types.EvaluationDataset],
    dest: str,
    parsed_agent_info: Optional[types.evals.AgentInfo] = None,
) -> types.EvaluationRunDataSource:
    """Resolves dataset for the evaluation run."""
    if isinstance(dataset, types.EvaluationDataset):
        # Resolve EvalCases with interactions_data_source by fetching
        # each interaction and converting it to agent_data, then flowing
        # through the normal DataFrame/GCS pipeline.
        if dataset.eval_cases and _has_interactions_data_source(dataset.eval_cases):
            resolved_cases = _resolve_interactions_to_eval_cases(
                api_client, dataset.eval_cases
            )
            dataset = types.EvaluationDataset(eval_cases=resolved_cases)

        candidate_name = _get_candidate_name(dataset, parsed_agent_info)
        eval_df = dataset.eval_dataset_df
        if eval_df is None and dataset.eval_cases:
            eval_df = _eval_cases_to_dataframe(dataset.eval_cases)

        eval_set = _create_evaluation_set_from_dataframe(
            api_client,
            dest,
            eval_df,
            candidate_name,
            parsed_agent_info=parsed_agent_info,
        )
        dataset = types.EvaluationRunDataSource(evaluation_set=eval_set.name)
    return dataset


def _evaluation_set_for_harbor_dataset(
    data_source: types.EvaluationRunDataSource,
    encryption_spec: Optional[genai_types.EncryptionSpecOrDict] = None,
) -> types.EvaluationSet:
    """Returns the EvaluationSet to import the Harbor dataset of a data source into.

    The service requires a display name, so the set gets the name of the
    dataset folder. The set uses the `encryption_spec` of the run, so that a
    CMEK run does not create a set with Google-managed keys.

    Raises:
      ValueError: If the data source also sets another source, or the Harbor
        dataset has no `gcs_uri`.
    """
    if data_source.evaluation_set or data_source.bigquery_request_set:
        raise ValueError(
            "Set only one of `evaluation_set`, `bigquery_request_set`, and"
            " `harbor_dataset` in the EvaluationRunDataSource."
        )
    harbor_dataset = data_source.harbor_dataset
    if harbor_dataset is None or not harbor_dataset.gcs_uri:
        raise ValueError("`harbor_dataset.gcs_uri` must be set.")
    return types.EvaluationSet(
        display_name=harbor_dataset.gcs_uri.rstrip("/").rsplit("/", 1)[-1],
        encryption_spec=encryption_spec,
    )


def _data_source_from_harbor_import(
    operation: types.ImportEvaluationSetOperation,
    harbor_dataset: types.HarborDataset,
) -> types.EvaluationRunDataSource:
    """Returns a data source for the EvaluationSet of a completed Harbor import.

    Logs the EvaluationSet name, and a warning if some items failed to import.

    Raises:
      RuntimeError: If the operation failed, or completed without an
        EvaluationSet.
    """
    if operation.error:
        raise RuntimeError(
            f"Import operation {operation.name} failed: {operation.error}"
        )
    response = operation.response
    if response is None or not response.evaluation_set:
        raise RuntimeError(
            "The import operation completed but returned no evaluation set:"
            f" {operation!r}"
        )
    metadata = operation.metadata or {}
    failed_item_count = int(metadata.get("failedItemCount", 0))
    if failed_item_count:
        logger.warning(
            "Failed to import %d item(s) into %s. Partial failures: %s",
            failed_item_count,
            response.evaluation_set,
            metadata.get("partialFailures"),
        )
    logger.info(
        "Imported Harbor dataset %s into evaluation set %s.",
        harbor_dataset.gcs_uri,
        response.evaluation_set,
    )
    return types.EvaluationRunDataSource(evaluation_set=response.evaluation_set)


def _get_default_prompt_template(
    api_client: BaseApiClient,
    inference_config: types.EvaluationRunInferenceConfigOrDict,
    dataset: types.EvaluationRunDataSource,
) -> Any:
    """Resolves prompt template data for the evaluation run."""
    if isinstance(inference_config, dict):
        if inference_config.get("prompt_template"):
            return inference_config["prompt_template"]
    elif inference_config.prompt_template:
        return inference_config.prompt_template

    try:
        evals_module = evals.Evals(api_client_=api_client)
        eval_set = evals_module.get_evaluation_set(name=dataset.evaluation_set)
        if eval_set and eval_set.evaluation_items:
            eval_item = evals_module.get_evaluation_item(
                name=eval_set.evaluation_items[0]
            )
            if (
                eval_item
                and eval_item.evaluation_request
                and eval_item.evaluation_request.prompt
                and eval_item.evaluation_request.prompt.prompt_template_data
                and eval_item.evaluation_request.prompt.prompt_template_data.values
            ):
                template_values = (
                    eval_item.evaluation_request.prompt.prompt_template_data.values
                )
                if template_values and "prompt" in template_values:
                    return "{prompt}"
    except Exception as e:
        logger.warning("Failed to get prompt template from evaluation set: %s", e)
    return None


def _resolve_inference_configs(
    api_client: BaseApiClient,
    dataset: types.EvaluationRunDataSource,
    inference_configs: Optional[
        dict[str, types.EvaluationRunInferenceConfigOrDict]
    ] = None,
    parsed_agent_info: Optional[types.evals.AgentInfo] = None,
    dest: Optional[str] = None,
) -> Optional[dict[str, types.EvaluationRunInferenceConfigOrDict]]:
    """Resolves inference configs for the evaluation run."""
    # Resolve agent config
    if parsed_agent_info and parsed_agent_info.name:
        if inference_configs is None:
            inference_configs = {}

        # We might have used the default candidate name as a placeholder key
        # in the caller; migrate it to the agent name.
        if _DEFAULT_CANDIDATE_NAME in inference_configs:
            inference_configs[parsed_agent_info.name] = inference_configs.pop(
                _DEFAULT_CANDIDATE_NAME
            )

        if parsed_agent_info.name not in inference_configs:
            inference_configs[parsed_agent_info.name] = (
                types.EvaluationRunInferenceConfig(
                    agent_configs=parsed_agent_info.agents
                )
            )
        else:
            config = inference_configs[parsed_agent_info.name]
            if isinstance(config, dict):
                config["agent_configs"] = parsed_agent_info.agents
            else:
                config.agent_configs = parsed_agent_info.agents

    if inference_configs:
        # Harbor configs are replaced with resolved copies in this new dict, so
        # that a caller can reuse its dict with another `dest`.
        resolved_configs = dict(inference_configs)
        for candidate_name, inference_config in inference_configs.items():
            model_val = (
                inference_config.get("model")
                if isinstance(inference_config, dict)
                else inference_config.model
            )
            if model_val:
                normalized_model = _normalize_inference_model_name(
                    model_val, api_client
                )
                if isinstance(inference_config, dict):
                    inference_config["model"] = normalized_model
                else:
                    inference_config.model = normalized_model
            harbor_run_config = (
                inference_config.get("harbor_run_config")
                if isinstance(inference_config, dict)
                else inference_config.harbor_run_config
            )
            if harbor_run_config is not None:
                # Harbor tasks have no prompt, so no prompt template applies.
                resolved_configs[candidate_name] = _resolve_harbor_inference_config(
                    api_client, inference_config, dest
                )
                continue
            prompt_template_val = (
                inference_config.get("prompt_template")
                if isinstance(inference_config, dict)
                else inference_config.prompt_template
            )
            if not prompt_template_val:
                default_prompt_template = _get_default_prompt_template(
                    api_client, inference_config, dataset
                )
                if default_prompt_template:
                    prompt_template_to_set = default_prompt_template
                    if not isinstance(
                        default_prompt_template, types.EvaluationRunPromptTemplate
                    ):
                        prompt_template_to_set = types.EvaluationRunPromptTemplate(
                            prompt_template=default_prompt_template
                        )
                    if isinstance(inference_config, dict):
                        inference_config["prompt_template"] = (
                            prompt_template_to_set.model_dump(exclude_none=True)
                        )
                    else:
                        inference_config.prompt_template = (
                            prompt_template_to_set.model_dump(exclude_none=True)
                        )
        return resolved_configs
    return inference_configs


def _validate_harbor_inference_configs(
    api_client: BaseApiClient,
    inference_configs: Optional[dict[str, types.EvaluationRunInferenceConfigOrDict]],
) -> None:
    """Raises the client-side errors of the Harbor inference configs.

    Raises:
      ValueError: If a Harbor inference config is not valid.
    """
    for inference_config in (inference_configs or {}).values():
        harbor_run_config = (
            inference_config.get("harbor_run_config")
            if isinstance(inference_config, dict)
            else inference_config.harbor_run_config
        )
        if harbor_run_config is not None:
            _resolve_harbor_inference_config(api_client, inference_config, dest=None)


def _resolve_harbor_inference_config(
    api_client: BaseApiClient,
    inference_config: types.EvaluationRunInferenceConfigOrDict,
    dest: Optional[str],
) -> types.EvaluationRunInferenceConfig:
    """Returns a copy of a Harbor inference config with defaults filled in.

    The copy has a full `agent_model` name, an `agent_model_config` (empty if
    not set), and a `harbor_output_config` (`dest` if not set).
    """
    config = types.EvaluationRunInferenceConfig.model_validate(inference_config)
    harbor_run_config = config.harbor_run_config
    harbor_updates: dict[str, Any] = {}
    if harbor_run_config.coding_agent:
        coding_agent = harbor_run_config.coding_agent
        agent_model_config = coding_agent.agent_model_config
        if agent_model_config is None:
            # The service requires the field. An empty config is valid for a
            # model without thinking levels; for other models, the service
            # error lists the levels to choose from.
            agent_model_config = genai_types.GenerationConfig()
        harbor_updates["coding_agent"] = coding_agent.model_copy(
            update={
                "agent_model": _normalize_harbor_agent_model(
                    coding_agent.agent_model, api_client
                ),
                "agent_model_config": agent_model_config,
            }
        )
    if harbor_run_config.harbor_output_config is None and dest:
        harbor_updates["harbor_output_config"] = genai_types.OutputConfig(
            gcs_destination=genai_types.GcsDestination(output_uri_prefix=dest)
        )
    return config.model_copy(
        update={
            "harbor_run_config": harbor_run_config.model_copy(update=harbor_updates)
        }
    )


def _normalize_harbor_agent_model(
    agent_model: Optional[str], api_client: BaseApiClient
) -> Optional[str]:
    """Expands a short Harbor agent model name to a full model resource name.

    Accepts `publishers/{publisher}/models/{model}`, the Harbor form
    `{publisher}/{model}` for the `google` and `anthropic` publishers, and a
    model ID that starts with `gemini-` or `claude-`. The coding agent calls the
    model in the location of the name, and all supported models serve from
    `global`, so short names get `global`, not the client location. Other names
    do not change: the service rejects an unsupported model and lists the
    supported ones.
    """
    if not agent_model or agent_model.startswith("projects/"):
        return agent_model
    publisher, _, model_id = agent_model.rpartition("/")
    if agent_model.startswith("publishers/"):
        model_path = agent_model
    elif publisher in ("google", "anthropic") and model_id:
        model_path = f"publishers/{publisher}/models/{model_id}"
    elif not publisher and model_id.startswith("gemini-"):
        model_path = f"publishers/google/models/{model_id}"
    elif not publisher and model_id.startswith("claude-"):
        model_path = f"publishers/anthropic/models/{model_id}"
    else:
        return agent_model
    project = getattr(api_client, "project", None)
    if not project:
        raise ValueError(
            f"Cannot expand agent_model '{agent_model}' to a full model name"
            " because the client has no project. Set the project on the"
            " client, or pass a full name:"
            " 'projects/{project}/locations/{location}/publishers/{publisher}/models/{model}'."
        )
    return f"projects/{project}/locations/global/{model_path}"


def _is_gemini_agent_resource(agent: str) -> bool:
    """Returns True if `agent` is a Gemini Agent resource name.

    A Gemini Agent resource name has the format
    `projects/{project}/locations/{location}/agents/{agent}`, as opposed to an
    Agent Engine resource name which uses `.../reasoningEngines/{id}`.
    """
    parts = agent.split("/")
    return (
        len(parts) == 6
        and parts[0] == "projects"
        and parts[2] == "locations"
        and parts[4] == "agents"
        and bool(parts[1])
        and bool(parts[3])
        and bool(parts[5])
    )


def _step_to_agent_event(step: Any) -> Optional[types.evals.AgentEvent]:
    """Converts a typed GenAI SDK Interaction step to an AgentEvent.

    Uses ``isinstance`` checks against the GenAI SDK step classes so that
    attribute access stays in sync with SDK/proto changes.

    Args:
        step: A step from ``Interaction.steps`` (a GenAI SDK step type).

    Returns:
        An AgentEvent, or ``None`` if the step type is not handled.
    """
    if isinstance(step, userinputstep.UserInputStep):
        return _text_step_to_event(step, author="user", role="user")
    elif isinstance(step, modeloutputstep.ModelOutputStep):
        return _text_step_to_event(step, author="agent", role="model")
    elif isinstance(step, functioncallstep.FunctionCallStep):
        return _function_call_step_to_event(step)
    elif isinstance(step, functionresultstep.FunctionResultStep):
        return _function_response_step_to_event(step)
    else:
        logger.info("Skipping unhandled interaction step type: %s", type(step).__name__)
        return None


def _function_response_step_to_event(
    step: functionresultstep.FunctionResultStep,
) -> types.evals.AgentEvent:
    """Converts a FunctionResultStep to an AgentEvent."""
    result = step.result
    if isinstance(result, dict):
        result_str = json.dumps(result)
    elif isinstance(result, str):
        result_str = result
    else:
        result_str = str(result) if result is not None else ""
    return types.evals.AgentEvent(  # pytype: disable=missing-parameter
        author="user",
        content=genai_types.Content(
            role="user",
            parts=[
                genai_types.Part(
                    function_response=genai_types.FunctionResponse(
                        name=step.name or "",
                        response={"result": result_str},
                        id=step.call_id or "",
                    )
                )
            ],
        ),
    )


def _function_call_step_to_event(
    step: functioncallstep.FunctionCallStep,
) -> types.evals.AgentEvent:
    """Converts a FunctionCallStep to an AgentEvent."""
    return types.evals.AgentEvent(  # pytype: disable=missing-parameter
        author="agent",
        content=genai_types.Content(
            role="model",
            parts=[
                genai_types.Part(
                    function_call=genai_types.FunctionCall(
                        name=step.name or "",
                        args=step.arguments or {},
                        id=step.id or "",
                    )
                )
            ],
        ),
    )


def _text_step_to_event(
    step: Any, *, author: str, role: str
) -> Optional[types.evals.AgentEvent]:
    """Converts a text-bearing step (UserInputStep / ModelOutputStep) to an AgentEvent.

    Args:
        step: A GenAI SDK step with a ``content`` attribute.
        author: The event author (``"user"`` or ``"agent"``).
        role: The content role (``"user"`` or ``"model"``).

    Returns:
        An AgentEvent, or ``None`` if no text parts were found.
    """
    parts = []
    for content_item in step.content or []:
        if getattr(content_item, "text", None):
            parts.append(genai_types.Part(text=content_item.text))
    if not parts:
        return None
    return types.evals.AgentEvent(  # pytype: disable=missing-parameter
        author=author,
        content=genai_types.Content(role=role, parts=parts),
    )


def _interaction_steps_to_events(
    steps: list[Any],
) -> list[tuple[types.evals.AgentEvent, type]]:
    """Converts a list of typed Interaction steps to AgentEvents.

    Each step is mapped via ``_step_to_agent_event``. Steps whose type is
    not handled are skipped with a log message.  The originating SDK step
    class is returned alongside each event so callers can determine turn
    boundaries without inspecting event content.

    Args:
        steps: The ``steps`` list from a GenAI SDK ``Interaction`` object.

    Returns:
        A list of ``(AgentEvent, step_class)`` tuples.
    """
    events: list[tuple[types.evals.AgentEvent, type]] = []
    for step in steps:
        event = _step_to_agent_event(step)
        if event is not None:
            events.append((event, type(step)))
    return events


def _interaction_dict_to_agent_data(
    interaction: dict[str, Any],
) -> types.evals.AgentData:
    """Converts an Interaction API JSON response to an AgentData object.

    Parses the raw dict into a typed ``Interaction`` object (from the GenAI
    SDK) so that step conversion uses ``isinstance`` checks and typed
    attribute access.  Steps are grouped into ConversationTurns -- each
    ``UserInputStep`` starts a new turn, so multi-turn conversations
    produce multiple turns.

    Args:
        interaction: A dict from the Interactions API GET response.

    Returns:
        An AgentData object with one or more ConversationTurns.
    """
    # A server response, so unknown step types must degrade rather than raise.
    # `Step` is an open discriminated union: parse_open_union only falls back to
    # the Unknown variant when the validation context carries
    # ALLOW_UNKNOWN_UNION_VARIANTS, and raises without it so that a
    # user-constructed request payload surfaces its mistakes locally. This
    # payload comes off the Interactions API, so it is on the tolerant side of
    # that line. _interaction_steps_to_events already drops steps it cannot map.
    typed_interaction = interaction_types.Interaction.model_validate(
        interaction, context={ALLOW_UNKNOWN_UNION_VARIANTS: True}
    )
    all_events = _interaction_steps_to_events(typed_interaction.steps or [])

    # Group events into turns. Each UserInputStep starts a new turn.
    grouped: list[list[types.evals.AgentEvent]] = []
    for event, step_type in all_events:
        if not grouped or step_type is userinputstep.UserInputStep:
            grouped.append([])
        grouped[-1].append(event)

    # Merge leading sandbox-only turns into the first real turn.
    # Sandbox provisioning events (provision_sandbox, load_sandbox) are
    # infrastructure setup that precedes the user's first real prompt.
    while len(grouped) > 1 and _evals_builtin_tools.is_sandbox_only_turn(grouped[0]):
        grouped[1] = grouped[0] + grouped[1]
        grouped.pop(0)

    if not grouped:
        return types.evals.AgentData(  # pytype: disable=missing-parameter
            turns=[
                types.evals.ConversationTurn(  # pytype: disable=missing-parameter
                    turn_index=0, events=[]
                )
            ]
        )
    return types.evals.AgentData(  # pytype: disable=missing-parameter
        turns=[
            types.evals.ConversationTurn(  # pytype: disable=missing-parameter
                turn_index=i, events=events
            )
            for i, events in enumerate(grouped)
        ]
    )


def _merge_text_parts_in_agent_data(
    agent_data: types.evals.AgentData,
) -> None:
    """Merges consecutive text events and parts for cleaner trace display.

    The Interaction API may return multiple consecutive ``model_output``
    steps (one per paragraph) and/or multiple text content items within a
    single step.  ``_interaction_dict_to_agent_data`` maps each step to a
    separate event, and each content item to a separate ``part``, causing
    the trace renderer to display them as separate visual blocks.

    This function performs two merges:

    1. **Event merge** -- consecutive events from the same author that
       contain only text parts are collapsed into a single event.
    2. **Part merge** -- within each (possibly merged) event, consecutive
       text-only parts are collapsed into a single part.

    Mutates ``agent_data`` in place.

    Args:
        agent_data: An AgentData object to merge in place.
    """
    for turn in agent_data.turns or []:
        events = turn.events
        if not events:
            continue

        # --- Pass 1: merge consecutive text-only events from the same author ---
        merged_events: list[types.evals.AgentEvent] = []
        for event in events:
            parts = (event.content.parts if event.content else None) or []
            is_text_only = parts and all(
                p.text is not None
                and p.function_call is None
                and p.function_response is None
                for p in parts
            )
            if (
                merged_events
                and is_text_only
                and event.author == merged_events[-1].author
            ):
                prev_content = merged_events[-1].content
                prev_parts = (prev_content.parts if prev_content else None) or []
                prev_parts.extend(parts)
                continue
            merged_events.append(event)
        turn.events = merged_events

        # --- Pass 2: merge consecutive text parts within each event ---
        for event in turn.events:
            content = event.content
            if not content:
                continue
            parts = content.parts
            if not parts or len(parts) <= 1:
                continue
            merged_parts: list[genai_types.Part] = []
            text_buffer: list[str] = []
            for part in parts:
                if (
                    part.text is not None
                    and part.function_call is None
                    and part.function_response is None
                ):
                    text_buffer.append(part.text)
                else:
                    if text_buffer:
                        merged_parts.append(
                            genai_types.Part(text="\n".join(text_buffer))
                        )
                        text_buffer = []
                    merged_parts.append(part)
            if text_buffer:
                merged_parts.append(genai_types.Part(text="\n".join(text_buffer)))
            content.parts = merged_parts


_agent_tools_to_config_tools = _evals_builtin_tools.agent_tools_to_config_tools


def _fetch_agent_config_dict(
    api_client: BaseApiClient,
    agent_resource_name: str,
) -> types.evals.AgentConfig:
    """Fetches an agent's config from the Agent API and returns an AgentConfig.

    Fetches the Agent resource via ``GET agents/{id}`` and extracts the
    system instruction, description, base agent type, and tools.  Built-in
    tool types (``code_execution``, ``filesystem``, etc.) are expanded into
    concrete ``FunctionDeclaration`` names and descriptions via the
    display-only catalog in ``_evals_builtin_tools``.

    Args:
        api_client: The API client used to fetch the agent.
        agent_resource_name: Full resource name of the agent, e.g.
            ``projects/p/locations/l/agents/my-agent``.

    Returns:
        An AgentConfig with ``agent_id`` and, when available,
        ``instruction``, ``description``, ``agent_type``, and ``tools``.
    """
    parts = agent_resource_name.split("/")
    agent_location = None
    agent_short_id = "agent"

    # Expected format: projects/{project}/locations/{location}/agents/{agent_id}
    if (
        len(parts) >= 6
        and parts[0] == "projects"
        and parts[2] == "locations"
        and parts[4] == "agents"
    ):
        agent_location = parts[3]
        agent_short_id = parts[5]
    else:
        agent_short_id = parts[-1] or "agent"

    instruction: Optional[str] = None
    description: Optional[str] = None
    agent_type: Optional[str] = None
    tools: Optional[list[genai_types.Tool]] = None

    client_location = _get_resolved_location(api_client)

    if agent_location and client_location and agent_location != client_location:
        logger.warning(
            "Skipping agent config fetch for '%s' due to location mismatch. "
            "Agent location is '%s', but client location is '%s'. "
            "To fetch the agent config, configure a client with matching location.",
            agent_resource_name,
            agent_location,
            client_location,
        )
    else:
        try:
            request_path = (
                agent_resource_name if agent_location else f"agents/{agent_short_id}"
            )
            agent_resp = api_client.request("get", request_path, {}, None)
            if agent_resp.body:
                agent_dict = json.loads(agent_resp.body)
                instruction = agent_dict.get("system_instruction") or None
                description = agent_dict.get("description") or None
                agent_type = agent_dict.get("base_agent") or None
                tools = _agent_tools_to_config_tools(agent_dict.get("tools"))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Failed to fetch agent config for '%s' (continuing without it): %s",
                agent_resource_name,
                e,
            )

    return types.evals.AgentConfig(  # pytype: disable=missing-parameter
        agent_id=agent_short_id,
        instruction=instruction,
        description=description,
        agent_type=agent_type,
        tools=tools,
    )


def _get_resolved_location(api_client: Any) -> Optional[str]:
    """Returns the location configured on the API client."""
    loc = getattr(api_client, "location", None)
    if isinstance(loc, str):
        return loc
    return None


class _InteractionsRestClient:
    """Minimal Interactions API client issued through the SDK api_client.

    Calls go through `api_client.request()` (rather than the google.genai
    `_gaos` client) so that the `ReplayApiClient` records and replays them.
    Requests and responses are plain dicts.
    """

    def __init__(self, api_client: BaseApiClient):
        self._api_client = api_client

    def create(self, request_dict: dict[str, Any]) -> dict[str, Any]:
        response = self._api_client.request(
            "post",
            "interactions",
            request_dict,
            http_options={"timeout": _INTERACTION_REQUEST_TIMEOUT_MS},
        )
        return json.loads(response.body) if response.body else {}

    def get(self, interaction_id: str) -> dict[str, Any]:
        response = self._api_client.request(
            "get",
            f"interactions/{interaction_id}",
            {},
            http_options={"timeout": _INTERACTION_REQUEST_TIMEOUT_MS},
        )
        return json.loads(response.body) if response.body else {}


def _get_interactions_client(api_client: BaseApiClient) -> _InteractionsRestClient:
    """Returns an Interactions API client bound to `api_client`.

    The client issues calls through the SDK's existing `api_client` (a
    `BaseApiClient`, or a `ReplayApiClient` in tests) so that replay recording
    captures the interaction calls.

    Args:
        api_client: The API client used to issue interaction calls.

    Returns:
        An `_InteractionsRestClient`.
    """
    return _InteractionsRestClient(api_client)


def _agent_data_response_text(agent_data: types.evals.AgentData) -> Optional[str]:
    """Concatenates the text of all model-role events in an AgentData."""
    text_parts: list[str] = []
    for turn in agent_data.turns or []:
        for event in turn.events or []:
            content = event.content
            if not content or content.role != _evals_constant.MODEL_AUTHOR:
                continue
            for part in content.parts or []:
                if part.text:
                    text_parts.append(part.text)
    return "".join(text_parts) or None


_INTERACTION_TERMINAL_STATES = frozenset(
    ["completed", "failed", "cancelled", "incomplete", "budget_exceeded"]
)

_INITIAL_POLL_INTERVAL_SECONDS = 2.0
_MAX_POLL_INTERVAL_SECONDS = 30.0
_POLL_BACKOFF_MULTIPLIER = 2.0


def _await_interaction(
    interactions_client: "_InteractionsRestClient",
    interaction: dict[str, Any],
    initial_poll_interval_seconds: float = _INITIAL_POLL_INTERVAL_SECONDS,
    max_poll_interval_seconds: float = _MAX_POLL_INTERVAL_SECONDS,
    poll_backoff_multiplier: float = _POLL_BACKOFF_MULTIPLIER,
    timeout_seconds: float = 600.0,
) -> dict[str, Any]:
    """Polls a background interaction until it reaches a terminal state.

    Gemini agent interactions must run in the background (`background=True`), so
    `create` returns before the model output is ready. This polls
    `interactions.get` until the interaction reaches a terminal state and then
    returns the resolved interaction. The delay between polls grows
    exponentially (capped at `max_poll_interval_seconds`) to avoid hitting rate
    limits when evaluating large datasets.

    Args:
        interactions_client: The interactions client used to poll.
        interaction: The interaction returned by `create`.
        initial_poll_interval_seconds: Delay before the first poll.
        max_poll_interval_seconds: Upper bound for the poll interval.
        poll_backoff_multiplier: Factor the interval grows by after each poll.
        timeout_seconds: Maximum time to wait before raising.

    Returns:
        The resolved interaction once it reaches a terminal state.

    Raises:
        TimeoutError: If the interaction does not complete within the timeout.
    """
    if interaction.get("status") in _INTERACTION_TERMINAL_STATES:
        return interaction
    interaction_id = interaction.get("id")
    deadline = time.monotonic() + timeout_seconds
    poll_interval = initial_poll_interval_seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(poll_interval, remaining))
        interaction = interactions_client.get(interaction_id)
        if interaction.get("status") in _INTERACTION_TERMINAL_STATES:
            return interaction
        poll_interval = min(
            poll_interval * poll_backoff_multiplier, max_poll_interval_seconds
        )
    raise TimeoutError(
        f"Interaction {interaction_id} did not complete within"
        f" {timeout_seconds} seconds."
    )


def _run_gemini_agent_inference(
    *,
    api_client: BaseApiClient,
    gemini_agent: str,
    prompt_dataset: pd.DataFrame,
) -> pd.DataFrame:
    """Runs inference against a Gemini Agents API agent via the Interactions API.

    For each prompt row, creates an interaction against `gemini_agent` and
    collects the interaction id, response text, and agent data.

    Args:
        api_client: The API client used to issue interaction calls.
        gemini_agent: The Gemini Agents API agent resource name.
        prompt_dataset: The prompt DataFrame. The prompt is read from the
          `request` column if present, otherwise from the `prompt` column.

    Returns:
        A DataFrame with columns prompt, response, interaction_id, agent_data.
    """
    prompt_column = (
        "request" if "request" in prompt_dataset.columns else _evals_constant.PROMPT
    )
    if prompt_column not in prompt_dataset.columns:
        raise ValueError(
            "The eval dataset provided for Gemini agent inference must contain a"
            f" '{_evals_constant.PROMPT}' or 'request' column."
        )

    interactions_client = _get_interactions_client(api_client)

    # Best-effort: fetch the agent config (instruction, tools, description)
    # once, so every row's agent_data carries the agents map and the display
    # can render the System Topology section.
    agent_config = _fetch_agent_config_dict(api_client, gemini_agent)

    agent_short_id = gemini_agent.split("/")[-1]
    prompts: list[str] = []
    responses: list[Optional[str]] = []
    interaction_ids: list[Optional[str]] = []
    agent_data: list[dict[str, Any]] = []
    for prompt in tqdm(
        prompt_dataset[prompt_column].tolist(), desc="Gemini Agent Inference"
    ):
        prompts.append(prompt)
        try:
            interaction = interactions_client.create(
                {
                    "agent": agent_short_id,
                    "input": [{"type": "text", "text": prompt}],
                    "store": True,
                    "background": True,
                }
            )
            interaction = _await_interaction(interactions_client, interaction)
            agent_data_obj = _interaction_dict_to_agent_data(interaction)
            agent_data_obj.agents = {agent_config.agent_id: agent_config}
            _merge_text_parts_in_agent_data(agent_data_obj)
            responses.append(_agent_data_response_text(agent_data_obj))
            interaction_ids.append(interaction.get("id"))
            agent_data.append(agent_data_obj.model_dump(mode="json", exclude_none=True))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Gemini agent inference failed for a prompt (recording an empty"
                " row and continuing): %s",
                e,
            )
            responses.append(None)
            interaction_ids.append(None)
            agent_data.append({})

    return pd.DataFrame(
        {
            _evals_constant.PROMPT: prompts,
            _evals_constant.RESPONSE: responses,
            _evals_constant.INTERACTION_ID: interaction_ids,
            _evals_constant.AGENT_DATA: agent_data,
        }
    )


def _build_user_simulator(
    row: pd.Series,
    config: Optional[types.evals.UserSimulatorConfig],
    api_client: BaseApiClient,
) -> Any:
    """Builds an ADK `LlmBackedUserSimulator` for a scenario row.

    Reads `starting_prompt` and `conversation_plan` from the row and maps the
    SDK `UserSimulatorConfig` fields onto ADK's `LlmBackedUserSimulatorConfig`
    (`model`, `model_configuration`, `max_allowed_invocations`).

    The simulator's model runs in the caller's region. When the installed ADK
    exposes the `Gemini.client_kwargs` field, the model is pinned to
    `api_client`'s project and location; otherwise it inherits the ambient
    client configuration (the SDK client and the ADK model read the same
    environment). Either way it is never routed to a different region, and the
    environment is never mutated. A default request timeout is applied so an
    individual simulator turn cannot hang indefinitely.

    Args:
        row: A prompt DataFrame row carrying `starting_prompt` and
          `conversation_plan`.
        config: The SDK user simulator config, or None to use ADK defaults. It
          is read only, never mutated.
        api_client: The SDK API client; its project and location pin the
          simulator model's region when supported by ADK.

    Returns:
        A configured `LlmBackedUserSimulator`.

    Raises:
        ValueError: If `starting_prompt` or `conversation_plan` is missing.
    """
    from google.adk.evaluation.conversation_scenarios import ConversationScenario
    from google.adk.evaluation.simulation.llm_backed_user_simulator import (
        LlmBackedUserSimulator,
    )
    from google.adk.evaluation.simulation.llm_backed_user_simulator import (
        LlmBackedUserSimulatorConfig,
    )

    starting_prompt = row.get("starting_prompt")
    conversation_plan = row.get("conversation_plan")
    if not starting_prompt or not conversation_plan:
        raise ValueError(
            "User simulation requires 'starting_prompt' and 'conversation_plan'"
            " columns."
        )

    scenario = ConversationScenario(
        starting_prompt=starting_prompt,
        conversation_plan=conversation_plan,
        user_persona="EVALUATOR",
    )

    simulator_kwargs: dict[str, Any] = {}
    model_configuration: dict[str, Any] = {}
    if config:
        if config.model_name:
            simulator_kwargs["model"] = config.model_name
        if config.model_configuration is not None:
            model_configuration = config.model_configuration.model_dump(
                exclude_none=True
            )
        if config.max_turn is not None:
            simulator_kwargs["max_allowed_invocations"] = config.max_turn

    # Bound each simulator turn so a single model call cannot hang forever.
    http_options = model_configuration.setdefault("http_options", {})
    http_options.setdefault("timeout", _USER_SIMULATOR_TIMEOUT_MS)
    simulator_kwargs["model_configuration"] = model_configuration

    simulator = LlmBackedUserSimulator(
        conversation_scenario=scenario,
        config=LlmBackedUserSimulatorConfig(**simulator_kwargs),
    )
    # Pin the simulator's model to the api_client's project and location so the
    # simulated-user traffic stays in the caller's region (never routed
    # elsewhere). ADK builds the model's google.genai client from client_kwargs
    # when that field is available; otherwise the model inherits the ambient
    # client configuration (same region as the SDK client).
    llm = simulator._llm  # pylint: disable=protected-access
    if "client_kwargs" in getattr(type(llm), "model_fields", {}):
        setattr(
            llm,
            "client_kwargs",
            {
                "vertexai": True,
                "project": api_client.project,
                "location": api_client.location,
            },
        )
    return simulator


def _agent_events_to_adk_events(
    events: list[types.evals.AgentEvent],
) -> list[Any]:
    """Converts AgentEvents into ADK `Event`s for the user simulator.

    The user simulator's `get_next_user_message` reads only `author` and
    `content` off each event, so a minimal ADK `Event` is sufficient.

    Args:
        events: The conversation history as AgentEvents.

    Returns:
        A list of ADK `Event` objects.
    """
    from google.adk.events.event import Event as AdkEvent

    return [
        AdkEvent(
            author=event.author or _evals_constant.MODEL_AUTHOR,
            content=event.content,
            invocation_id="user_simulation",
        )
        for event in events
    ]


async def _simulate_scenario(
    *,
    api_client: BaseApiClient,
    interactions_client: "_InteractionsRestClient",
    agent_short_id: str,
    row: pd.Series,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig],
) -> tuple[Optional[str], list[types.evals.ConversationTurn]]:
    """Runs a single multi-turn simulated conversation for one scenario row.

    Drives the Interactions API turn by turn: the user simulator generates each
    user message, which is sent to the agent and chained via
    `previous_interaction_id`. Each interaction's steps are appended as
    ConversationTurns. Stops when the simulator returns a non-SUCCESS status.

    The loop cannot hang indefinitely: the turn count is bounded by the
    simulator's `max_allowed_invocations`, each simulator model call and each
    Interactions API call has a per-request timeout, and the caller wraps this
    coroutine in an overall per-scenario timeout.

    This coroutine must run inside a single event loop for the whole
    conversation: the ADK simulator's async HTTP client binds to the running
    loop, so awaiting each turn on one loop (rather than a per-turn
    ``asyncio.run``) avoids "Event loop is closed" errors on turn two onward.

    Args:
        api_client: The SDK API client; pins the simulator model's region.
        interactions_client: The Interactions API client.
        agent_short_id: The agent's short id (last path segment).
        row: The scenario row with `starting_prompt` and `conversation_plan`.
        user_simulator_config: The user simulator configuration.

    Returns:
        A tuple of (last interaction id, list of ConversationTurns).

    Raises:
        RuntimeError: If no turns are produced for the scenario.
    """
    from google.adk.evaluation.simulation.user_simulator import Status

    simulator = _build_user_simulator(row, user_simulator_config, api_client)
    turns: list[types.evals.ConversationTurn] = []
    conversation: list[types.evals.AgentEvent] = []
    previous_interaction_id: Optional[str] = None

    while True:
        next_message = await simulator.get_next_user_message(
            _agent_events_to_adk_events(conversation)
        )
        if next_message.status != Status.SUCCESS:
            break

        request: dict[str, Any] = {
            "agent": agent_short_id,
            "input": [
                {
                    "type": "text",
                    "text": _evals_data_converters._get_content_text(
                        next_message.user_message
                    ),
                }
            ],
            "store": True,
            "background": True,
        }
        if previous_interaction_id:
            request["previous_interaction_id"] = previous_interaction_id

        interaction = interactions_client.create(request)
        interaction = _await_interaction(interactions_client, interaction)
        previous_interaction_id = interaction.get("id")

        turn_data = _interaction_dict_to_agent_data(interaction)
        _merge_text_parts_in_agent_data(turn_data)
        for turn in turn_data.turns or []:
            turn.turn_index = len(turns)
            turns.append(turn)
            conversation.extend(turn.events or [])

    if not turns:
        raise RuntimeError("User simulation produced no turns for a scenario.")
    return previous_interaction_id, turns


def _run_gemini_agent_user_simulation(
    *,
    api_client: BaseApiClient,
    gemini_agent: str,
    prompt_dataset: pd.DataFrame,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
    allow_cross_region_model: bool = False,
) -> pd.DataFrame:
    """Runs multi-turn user simulation against a Gemini Agents API agent.

    For each scenario row, an ADK `LlmBackedUserSimulator` generates the user
    turns while the conversation is driven client-side through the Interactions
    API. Turns are chained with `previous_interaction_id` (stateful mode) so the
    backend maintains conversation history. The loop stops when the simulator
    signals completion (turn limit, stop signal, or no message). The simulator
    model runs in `api_client`'s project and location.

    Args:
        api_client: The API client used to issue interaction calls and to pin
          the simulator model's region.
        gemini_agent: The Gemini Agents API agent resource name.
        prompt_dataset: The scenario DataFrame. Each row must contain
          `starting_prompt` and `conversation_plan` columns.
        user_simulator_config: The user simulator configuration. `model_name`
          selects the simulator model and `max_turn` caps invocations.
        allow_cross_region_model: Accepted for API compatibility. The simulator
          always runs in `api_client`'s region and is never routed elsewhere.

    Returns:
        A DataFrame with columns starting_prompt, conversation_plan,
        interaction_id (the last interaction id of the chain), and agent_data
        (the full multi-turn trace).
    """
    del allow_cross_region_model  # Simulator always runs in the client region.
    interactions_client = _get_interactions_client(api_client)
    agent_short_id = gemini_agent.split("/")[-1]

    def _simulate_one(
        row: pd.Series,
    ) -> tuple[Optional[str], dict[str, Any]]:
        # Run the scenario's async loop in this worker thread. Using
        # ``asyncio.run`` here (rather than on the calling thread) keeps the
        # path usable from environments that already run an event loop, such as
        # Colab or Jupyter, where a top-level ``asyncio.run`` would raise
        # "asyncio.run() cannot be called from a running event loop".
        last_interaction_id, turns = asyncio.run(
            asyncio.wait_for(
                _simulate_scenario(
                    api_client=api_client,
                    interactions_client=interactions_client,
                    agent_short_id=agent_short_id,
                    row=row,
                    user_simulator_config=user_simulator_config,
                ),
                timeout=_USER_SIMULATION_SCENARIO_TIMEOUT_SECONDS,
            )
        )
        return last_interaction_id, types.evals.AgentData(
            turns=turns
        ).model_dump(  # pytype: disable=missing-parameter
            mode="json", exclude_none=True
        )

    num_rows = len(prompt_dataset)
    interaction_ids: list[Optional[str]] = [None] * num_rows
    agent_data: list[dict[str, Any]] = [{}] * num_rows
    max_workers = max(1, min(num_rows, AGENT_MAX_WORKERS))
    with tqdm(total=num_rows, desc="Gemini Agent User Simulation") as pbar:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_index = {
                executor.submit(_simulate_one, row): index
                for index, (_, row) in enumerate(prompt_dataset.iterrows())
            }
            for future in concurrent.futures.as_completed(future_to_index):
                index = future_to_index[future]
                try:
                    interaction_ids[index], agent_data[index] = future.result()
                except _USER_SIMULATION_SCENARIO_ERRORS:
                    logger.exception(
                        "Gemini agent user simulation failed for a scenario"
                        " (recording an empty row and continuing)."
                    )
                pbar.update(1)

    results_df = prompt_dataset.reset_index(drop=True).copy()
    overlap = results_df.columns.intersection(
        [_evals_constant.INTERACTION_ID, _evals_constant.AGENT_DATA]
    )
    if not overlap.empty:
        results_df = results_df.drop(columns=overlap)
    results_df[_evals_constant.INTERACTION_ID] = interaction_ids
    results_df[_evals_constant.AGENT_DATA] = agent_data
    return results_df


def _normalize_interaction_resource(
    interaction: str, agent: str, location: Optional[str]
) -> str:
    """Normalizes an interaction id into a full resource name.

    A bare interaction id is expanded to
    `projects/{project}/locations/{location}/interactions/{id}` using the
    project and location parsed from the agent resource name. Fully-qualified
    interaction resource names are returned unchanged.
    """
    if interaction.startswith("projects/"):
        return interaction
    parts = agent.split("/")
    project = parts[1]
    agent_location = parts[3] if len(parts) > 3 else (location or "global")
    return f"projects/{project}/locations/{agent_location}/interactions/{interaction}"


def _build_interaction_id_dataset(
    loaded_data: list[dict[str, Any]],
    agent: Optional[str],
    location: Optional[str],
) -> Optional[types.EvaluationDataset]:
    """Builds an EvaluationDataset from rows that carry an `interaction_id`.

    When the dataset contains an `interaction_id` column, each row is turned
    into an EvalCase whose `interactions_data_source` references the interaction
    and the Gemini agent. The backend resolves the interaction trace and agent
    config; no client-side prompt/response is required. Returns None if the
    data does not contain interaction ids.
    """
    has_interaction_id = bool(loaded_data) and any(
        _evals_constant.INTERACTION_ID in row for row in loaded_data
    )
    if not has_interaction_id:
        if agent:
            raise ValueError(
                "An `agent` was provided but the dataset does not contain an"
                " `interaction_id` column. The `agent` argument is only used to"
                " resolve an `interaction_id` dataset column (so the backend can"
                " fetch the interaction trace and Agent config). To evaluate"
                " with an agent, provide a dataset with an `interaction_id`"
                " column; otherwise omit `agent`."
            )
        return None

    if not agent:
        raise ValueError(
            "An `agent` resource name is required when the dataset contains an"
            " `interaction_id` column, so the backend can resolve the Agent"
            " config for each interaction."
        )
    if not _is_gemini_agent_resource(agent):
        raise ValueError(
            "`agent` must be a Gemini Agents API resource name of the form"
            " projects/{project}/locations/{location}/agents/{agent} when"
            f" evaluating interaction ids. Got: {agent}"
        )

    gemini_agent_config = types.GeminiAgentConfig(gemini_agent=agent)
    eval_cases = []
    for i, row in enumerate(loaded_data):
        interaction = row.get(_evals_constant.INTERACTION_ID)
        if _is_missing(interaction) or not interaction:
            raise ValueError(f"Missing `interaction_id` value for row {i}.")
        eval_cases.append(
            types.EvalCase(
                eval_case_id=f"eval_case_{i}",
                interactions_data_source=types.InteractionsDataSource(
                    interaction=_normalize_interaction_resource(
                        str(interaction), agent, location
                    ),
                    gemini_agent_config=gemini_agent_config,
                ),
            )
        )
    return types.EvaluationDataset(eval_cases=eval_cases)


# Metrics supported for Managed Agent evaluation.
_MANAGED_AGENT_SUPPORTED_METRICS = frozenset(
    {
        "safety_v1",
        "safety_v4",
        "final_response_quality_v1",
        "final_response_quality_v2",
        "final_response_quality_v3",
        "multi_turn_task_success_v1",
        "multi_turn_task_success_v2",
    }
)


def _has_interactions_data_source(
    eval_cases: list[types.EvalCase],
) -> bool:
    """Returns True if any EvalCase has interactions_data_source set."""
    return any(case.interactions_data_source is not None for case in eval_cases)


def _validate_managed_agent_metrics(
    agent: Optional[str],
    metrics: Union[list[types.Metric], list[types.EvaluationRunMetric]],
) -> None:
    """Validates metrics are supported for Managed Agent evaluation.

    When the ``agent`` parameter is a Gemini Agent resource name
    (``projects/{p}/locations/{l}/agents/{id}``), only a subset of
    metrics are supported for Preview. This function raises ValueError
    if any unsupported metrics are requested.

    Args:
        agent: The agent resource name, or None.
        metrics: The list of metrics to validate. Accepts either
            ``types.Metric`` objects (which expose a ``name`` attribute)
            or ``types.EvaluationRunMetric`` objects (which expose a
            ``metric`` attribute holding the metric name string).

    Raises:
        ValueError: If any metric is not in the supported set.
    """
    if not agent or not _is_gemini_agent_resource(agent):
        return

    unsupported = []
    for metric in metrics:
        # EvaluationRunMetric uses `.metric` (str); types.Metric uses `.name`.
        name = getattr(metric, "metric", None) or getattr(metric, "name", None)
        if name:
            name_lower = name.lower()
            if name_lower not in _MANAGED_AGENT_SUPPORTED_METRICS:
                unsupported.append(name_lower)
    if unsupported:
        raise ValueError(
            f"Metrics {unsupported} are not supported for Managed Agent"
            " evaluation. Supported metrics:"
            f" {sorted(_MANAGED_AGENT_SUPPORTED_METRICS)}."
        )


def _resolve_interactions_to_eval_cases(
    api_client: BaseApiClient,
    eval_cases: list[types.EvalCase],
) -> list[types.EvalCase]:
    """Resolves EvalCases with interactions_data_source to agent_data.

    For each EvalCase that has interactions_data_source set, fetches the
    Interaction via the SDK's interactions.get() API, converts the steps
    to AgentData, and returns a new EvalCase with agent_data populated.

    Args:
        api_client: The API client (must have an interactions module).
        eval_cases: EvalCases with interactions_data_source set.

    Returns:
        New list of EvalCases with agent_data populated from resolved
        interactions.

    Raises:
        ValueError: If eval_cases have missing interaction references.
    """
    # Validate all cases up front before making any API calls.
    for case in eval_cases:
        ids = case.interactions_data_source
        if ids is None:
            raise ValueError(
                "All eval_cases must have interactions_data_source set when"
                " using interaction resolution. Found a case without it. Do"
                " not mix interaction-based and prompt-based eval cases."
            )
        if not ids.interaction:
            raise ValueError(
                "interactions_data_source.interaction is required. Each"
                " EvalCase must reference an existing Interaction resource."
            )

    resolved_cases = []

    for case in eval_cases:
        if case.agent_data:
            resolved_cases.append(case)
            continue
        ids = case.interactions_data_source

        # Extract the interaction short ID from the resource name.
        # Handles both full resource names (projects/.../interactions/{id})
        # and bare IDs by always taking the last path component.
        interaction_id = ids.interaction.split("/")[-1]

        logger.info("Fetching interaction: %s", ids.interaction)

        current_interaction_id = interaction_id
        interactions = []
        seen_ids = set()
        for _ in range(_MAX_INTERACTION_CHAIN_DEPTH):
            if current_interaction_id in seen_ids:
                break
            seen_ids.add(current_interaction_id)
            path = f"interactions/{current_interaction_id}"
            response = api_client.request("get", path, {}, None)
            if not response.body:
                if not interactions:
                    logger.warning(
                        "Empty response fetching interaction %s.",
                        ids.interaction,
                    )
                break
            interaction_dict = json.loads(response.body)
            try:
                # Also a server response -- see _interaction_dict_to_agent_data.
                # Without the context a single step type this client does not
                # know about raised, and the except below turned that into a
                # `break`, silently truncating the interaction history.
                typed_interaction = interaction_types.Interaction.model_validate(
                    interaction_dict, context={ALLOW_UNKNOWN_UNION_VARIANTS: True}
                )
            except Exception as e:
                logger.warning("Failed to validate interaction model: %s", e)
                break

            interactions.append(typed_interaction)
            if not typed_interaction.previous_interaction_id:
                break
            current_interaction_id = typed_interaction.previous_interaction_id.split(
                "/"
            )[-1]

        if not interactions:
            agent_data = types.evals.AgentData(turns=[])  # Fallback
        else:
            interactions.reverse()  # chronological order
            all_steps = []
            for i_typed in interactions:
                all_steps.extend(i_typed.steps or [])

            combined_interaction = interactions[-1].model_dump()
            combined_interaction["steps"] = all_steps
            agent_data = _interaction_dict_to_agent_data(combined_interaction)

        # Best-effort: fetch the agent config (instruction, tools,
        # description) from the Agent API so the display can render
        # the System Topology section.
        gemini_cfg = ids.gemini_agent_config
        agent_name = gemini_cfg.gemini_agent if gemini_cfg else None
        # Without a named agent there is nothing to fetch; requesting
        # `agents/agent` only returns a 403.
        agent_config = (
            _fetch_agent_config_dict(api_client, agent_name)
            if agent_name
            else types.evals.AgentConfig(agent_id="agent")
        )
        agent_data.agents = {agent_config.agent_id: agent_config}

        # Merge consecutive text events and parts so multi-paragraph
        # responses render as a single block in the trace display.
        _merge_text_parts_in_agent_data(agent_data)

        # Preserve all original EvalCase fields; only update agent_data
        # and clear the now-resolved interactions_data_source.
        resolved_cases.append(
            case.model_copy(
                update={
                    "agent_data": agent_data,
                    "interactions_data_source": None,
                }
            )
        )

    return resolved_cases


def _resolve_interactions_for_display(
    api_client: BaseApiClient,
    dataset_list: list[types.EvaluationDataset],
) -> list[types.EvaluationDataset]:
    """Resolves Interaction traces for visualization."""
    resolved_datasets = []
    for dataset in dataset_list:
        if dataset.eval_cases and _has_interactions_data_source(dataset.eval_cases):
            try:
                resolved_cases = _resolve_interactions_to_eval_cases(
                    api_client, dataset.eval_cases
                )
                resolved_datasets.append(
                    dataset.model_copy(update={"eval_cases": resolved_cases})
                )
            except Exception as e:
                logger.warning("Failed to resolve interactions for display: %s", e)
                resolved_datasets.append(dataset)
        else:
            resolved_datasets.append(dataset)
    return resolved_datasets


def _add_evaluation_run_labels(
    labels: Optional[dict[str, str]] = None,
    agent: Optional[str] = None,
) -> Optional[dict[str, str]]:
    """Adds labels to the evaluation run."""
    if agent and "reasoningEngines/" in agent and not _is_gemini_agent_resource(agent):
        labels = labels or {}
        labels["vertex-ai-evaluation-agent-engine-id"] = agent.split(
            "reasoningEngines/"
        )[-1]
    return labels


def _get_candidate_name(
    dataset: types.EvaluationDataset,
    parsed_agent_info: Optional[types.evals.AgentInfo] = None,
) -> Optional[str]:
    """Internal helper to get candidate name."""
    if parsed_agent_info is not None and (
        dataset.candidate_name
        and parsed_agent_info
        and parsed_agent_info.name
        and dataset.candidate_name != parsed_agent_info.name
    ):
        logger.warning(
            "Evaluation dataset candidate_name and agent_info.name are different. Please make sure this is intended."
        )
    elif dataset.candidate_name is None and parsed_agent_info:
        return parsed_agent_info.name
    return dataset.candidate_name or None


def _execute_inference_concurrently(
    api_client: BaseApiClient,
    prompt_dataset: pd.DataFrame,
    progress_desc: str,
    model_or_fn: Optional[Union[str, Callable[[Any], Any]]] = None,
    gemini_config: Optional[genai_types.GenerateContentConfig] = None,
    inference_fn: Optional[Callable[..., Any]] = None,
    runtime: Optional[Union[str, types.Runtime]] = None,
    agent: Optional["LlmAgent"] = None,  # type: ignore # noqa: F821
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
) -> list[
    Union[
        genai_types.GenerateContentResponse,
        dict[str, Any],
        list[dict[str, Any]],
    ]
]:
    """Internal helper to run inference with concurrency."""
    logger.info(
        "Generating responses for %d prompts using model or function: %s",
        len(prompt_dataset),
        model_or_fn,
    )
    responses: list[
        Union[
            genai_types.GenerateContentResponse,
            dict[str, Any],
            list[dict[str, Any]],
            None,
        ]
    ] = [None] * len(prompt_dataset)
    tasks = []

    # When running with an agent and agent_data is present, we extract the
    # prompt from the structured agent_data rather than requiring a flat
    # prompt/request column.
    has_agent_data = (
        agent is not None or runtime is not None
    ) and AGENT_DATA in prompt_dataset.columns

    primary_prompt_column: Optional[str] = None
    if "request" in prompt_dataset.columns:
        primary_prompt_column = "request"
    elif "prompt" in prompt_dataset.columns:
        primary_prompt_column = "prompt"
    elif "starting_prompt" in prompt_dataset.columns:
        primary_prompt_column = "starting_prompt"
    elif not has_agent_data:
        raise ValueError(
            "Dataset must contain either 'prompt', 'request', or"
            " 'starting_prompt'."
            f" Found: {prompt_dataset.columns.tolist()}"
        )

    max_workers = AGENT_MAX_WORKERS if runtime or agent else MAX_WORKERS
    with tqdm(total=len(prompt_dataset), desc=progress_desc) as pbar:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            for index, (_, row) in enumerate(prompt_dataset.iterrows()):
                try:
                    if (
                        has_agent_data
                        and AGENT_DATA in row.index
                        and not _is_missing(row.get(AGENT_DATA))
                    ):
                        agent_data_obj = row[AGENT_DATA]
                        if isinstance(agent_data_obj, dict):
                            agent_data_obj = types.evals.AgentData.model_validate(
                                agent_data_obj
                            )
                        if _is_n_plus_1_inference(agent_data_obj):
                            last_user_content, _ = _extract_prompt_from_agent_data(
                                agent_data_obj
                            )
                            contents = _evals_data_converters._get_content_text(
                                last_user_content
                            )
                        else:
                            logger.info(
                                "Row %s has a completed agent trace"
                                " (last event is not from user)."
                                " Skipping inference and using existing"
                                " agent response.",
                                index,
                            )
                            responses[index] = _extract_response_from_completed_trace(
                                agent_data_obj
                            )
                            pbar.update(1)
                            continue
                    else:
                        if primary_prompt_column is None:
                            raise ValueError(
                                "Row has no agent_data and dataset has no"
                                " 'prompt', 'request', or 'starting_prompt'"
                                " column."
                            )
                        request_dict_or_raw_text = row[primary_prompt_column]
                        contents = _extract_contents_for_inference(
                            request_dict_or_raw_text
                        )
                except ValueError as e:
                    error_message = (
                        f"Failed to extract contents for prompt at index"
                        f" {index}: {e}. Skipping prompt."
                    )
                    logger.error(error_message)
                    responses[index] = {"error": error_message}
                    pbar.update(1)
                    continue

                if runtime or agent:

                    def agent_run_wrapper(  # type: ignore[no-untyped-def]
                        row_arg,
                        contents_arg,
                        runtime_arg,
                        agent_arg,
                        inference_fn_arg,
                        api_client_arg,
                        user_simulator_config_arg,
                    ) -> Any:
                        if runtime_arg:
                            if isinstance(runtime_arg, str):
                                runtime_instance = _get_runtime_instance(
                                    runtime_arg, api_client_arg
                                )
                            else:
                                runtime_instance = runtime_arg

                            return inference_fn_arg(
                                row=row_arg,
                                contents=contents_arg,
                                runtime=runtime_instance,
                            )
                        elif agent_arg:
                            return inference_fn_arg(
                                row=row_arg,
                                contents=contents_arg,
                                user_simulator_config=user_simulator_config_arg,
                                agent=agent_arg,
                                api_client=api_client_arg,
                            )

                    future = executor.submit(
                        agent_run_wrapper,
                        row,
                        contents,
                        runtime,
                        agent,
                        inference_fn,
                        api_client,
                        user_simulator_config,
                    )
                elif isinstance(model_or_fn, str):
                    generation_content_config = _build_generate_content_config(
                        request_dict_or_raw_text,
                        gemini_config,
                    )
                    future = executor.submit(
                        inference_fn,
                        api_client=api_client,
                        model=model_or_fn,
                        contents=contents,
                        config=generation_content_config,
                    )
                else:
                    future = executor.submit(model_or_fn, contents)
                future.add_done_callback(lambda _: pbar.update(1))
                tasks.append((future, index))

            for future, index in tasks:
                try:
                    result = future.result()
                    responses[index] = result
                except Exception as e:
                    logger.error(
                        "Error processing prompt at index %d: %s",
                        index,
                        e,
                    )
                    responses[index] = {"error": f"Inference task failed: {e}"}
    return responses  # type: ignore[return-value]


def _run_gemini_inference(
    api_client: BaseApiClient,
    model: str,
    prompt_dataset: pd.DataFrame,
    config: Optional[genai_types.GenerateContentConfig] = None,
) -> list[
    Union[
        genai_types.GenerateContentResponse,
        dict[str, Any],
        list[dict[str, Any]],
    ]
]:
    """Internal helper to run inference using Gemini model with concurrency."""
    return _execute_inference_concurrently(
        api_client=api_client,
        model_or_fn=model,
        prompt_dataset=prompt_dataset,
        progress_desc="Gemini Inference",
        gemini_config=config,
        inference_fn=_generate_content_with_retry,
    )


def _run_custom_inference(
    model_fn: Callable[[Any], Any],
    prompt_dataset: pd.DataFrame,
) -> list[Any]:
    """Internal helper to run inference using a custom function with concurrency."""
    return _execute_inference_concurrently(
        api_client=None,
        model_or_fn=model_fn,
        prompt_dataset=prompt_dataset,
        progress_desc="Custom Inference",
    )


def _convert_prompt_row_to_litellm_messages(
    row: pd.Series,
) -> list[dict[str, Any]]:
    """Converts a DataFrame row into LiteLLM's messages format by detecting the input schema."""
    messages: list[dict[str, Any]] = []
    row_dict = row.to_dict()

    # Case 1: The row is an OpenAI request body itself.
    if "messages" in row_dict and isinstance(row_dict.get("messages"), list):
        return row_dict["messages"]  # type: ignore[no-any-return]

    # Case 2: The row contains a 'request' key with an OpenAI request body.
    elif "request" in row_dict and isinstance(row_dict.get("request"), dict):
        request_body = row_dict["request"]
        if "messages" in request_body and isinstance(
            request_body.get("messages"), list
        ):
            return request_body["messages"]  # type: ignore[no-any-return]

        # Case 3: The 'request' key is in Gemini 'contents' format.
        elif "contents" in request_body and isinstance(
            request_body.get("contents"), list
        ):
            for content in request_body["contents"]:
                role = content.get("role", USER_AUTHOR)
                text_parts = [part.get("text", "") for part in content.get("parts", [])]
                messages.append({"role": role, "content": " ".join(text_parts)})
            return messages

    # Case 4: Fallback to a simple 'prompt' key with a raw string.
    elif "prompt" in row_dict and isinstance(row_dict.get("prompt"), str):
        return [{"role": USER_AUTHOR, "content": row_dict["prompt"]}]

    raise ValueError(
        "Could not determine prompt/messages format from input row. Expected"
        " OpenAI request body with a 'messages' key, or a 'request' key with"
        " OpenAI request body, or Gemini request body with a 'contents' key, or"
        f" a 'prompt' key with a raw string. Found keys: {list(row_dict.keys())}"
    )


def _call_litellm_completion(
    model: str, messages: list[dict[str, Any]]
) -> dict[str, Any]:
    """Wrapper for a single litellm.completion call."""
    try:
        response = litellm.completion(model=model, messages=messages)
        return response.model_dump()  # type: ignore[no-any-return]
    except Exception as e:
        logger.error("LiteLLM completion failed for model %s: %s", model, e)
        return {"error": str(e)}


def _run_litellm_inference(
    model: str, prompt_dataset: pd.DataFrame
) -> list[Optional[dict[str, Any]]]:
    """Runs inference using LiteLLM with concurrency."""
    logger.info(
        "Generating responses for %d prompts using LiteLLM for third party model: %s",
        len(prompt_dataset),
        model,
    )
    responses: list[Optional[dict[str, Any]]] = [None] * len(prompt_dataset)
    tasks = []

    with tqdm(total=len(prompt_dataset), desc=f"LiteLLM Inference ({model})") as pbar:
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            for index, (_, row) in enumerate(prompt_dataset.iterrows()):
                messages = _convert_prompt_row_to_litellm_messages(row)
                future = executor.submit(
                    _call_litellm_completion, model=model, messages=messages
                )
                future.add_done_callback(lambda _: pbar.update(1))
                tasks.append((future, index))

            for future, index in tasks:
                try:
                    result = future.result()
                    responses[index] = result
                except Exception as e:
                    logger.error("Error processing prompt at index %d: %s", index, e)
                    responses[index] = {"error": f"LiteLLM task failed: {e}"}

    return responses


def _is_litellm_vertex_maas_model(model: str) -> bool:
    """Checks if the model is a Vertex MAAS model to be handled by LiteLLM."""
    return any(
        model.startswith(prefix)
        for prefix in _evals_constant.SUPPORTED_VERTEX_MAAS_MODEL_PREFIXES
    )


def _is_litellm_model(model: str) -> bool:
    """Checks if the model name corresponds to a valid LiteLLM model name."""
    if litellm is None:
        return False

    try:
        litellm.get_llm_provider(model)
        return True
    except ValueError:
        return False


def _is_gemini_model(model: str) -> bool:
    """Checks if the model name corresponds to a Gemini/Vertex AI model."""
    return (
        model.startswith("gemini-")
        or model.startswith("projects/")
        or model.startswith("models/")
        or model.startswith("publishers/")
        or model.startswith("tunedModels/")
    )


def _normalize_inference_model_name(model: str, api_client: BaseApiClient) -> str:
    """Expands a model name to a fully-qualified resource name for inference.

    A short or location-less model name has no serving location for the
    Evaluation Service to route on, so it is expanded using the client's
    project and location. Already fully-qualified names pass through. Raises
    ValueError if the client is missing a project or location, or if the model
    name is not a recognized Vertex form.
    """
    if not model:
        return model

    if model.startswith("projects/"):
        return model

    project = getattr(api_client, "project", None)
    location = getattr(api_client, "location", None)
    prefix = f"projects/{project}/locations/{location}/"

    def _require_project_location() -> None:
        if not project or not location:
            raise ValueError(
                f"Cannot expand model name '{model}' to a fully-qualified"
                " resource name because the client is missing a project or"
                " location. Set project and location on the client, or pass a"
                " fully-qualified"
                " 'projects/{project}/locations/{location}/publishers/google/models/{model}'"
                " resource name."
            )

    if (
        model.startswith("publishers/")
        or model.startswith("endpoints/")
        or model.startswith("tunedModels/")
    ):
        _require_project_location()
        return f"{prefix}{model}"

    if model.startswith("models/"):
        _require_project_location()
        return f"{prefix}publishers/google/{model}"

    if "/" not in model and _is_gemini_model(model):
        _require_project_location()
        return f"{prefix}publishers/google/models/{model}"

    raise ValueError(
        f"Unrecognized model name '{model}'. Provide a Gemini model name (e.g."
        " 'gemini-2.5-flash'), or a fully-qualified publisher-model or endpoint"
        " resource name (e.g."
        " 'projects/{project}/locations/{location}/publishers/google/models/gemini-2.5-flash'"
        " or"
        " 'projects/{project}/locations/{location}/endpoints/{endpoint}')."
    )


def _run_inference_internal(
    api_client: BaseApiClient,
    model: Union[Callable[[Any], Any], str],
    prompt_dataset: pd.DataFrame,
    config: Optional[genai_types.GenerateContentConfig] = None,
) -> pd.DataFrame:
    """Runs inference on a given dataset using the specified model or function."""

    if isinstance(model, str) and _is_gemini_model(model):
        if (
            "prompt" not in prompt_dataset.columns
            and "request" not in prompt_dataset.columns
            and "starting_prompt" not in prompt_dataset.columns
        ):
            raise ValueError(
                "Prompt dataset for Gemini model must contain either 'prompt',"
                " 'request' or 'starting_prompt' column for inference. "
                f"Found columns: {prompt_dataset.columns.tolist()}"
            )

        logger.info("Running inference with Gemini model name: %s", model)
        raw_responses = _run_gemini_inference(
            api_client=api_client,
            model=model,
            prompt_dataset=prompt_dataset,
            config=config,
        )
        processed_responses = []
        for resp_item in raw_responses:
            if isinstance(resp_item, genai_types.GenerateContentResponse):
                text_response = resp_item.text
                processed_responses.append(
                    text_response
                    if text_response is not None
                    else json.dumps({"error": "Empty response text"})
                )
            elif isinstance(resp_item, dict) and "error" in resp_item:
                processed_responses.append(json.dumps(resp_item))
            else:
                error_payload = {
                    "error": "Unexpected response type from Gemini inference",
                    "response_type": str(type(resp_item)),
                    "details": str(resp_item),
                }
                processed_responses.append(json.dumps(error_payload))
        responses = processed_responses
    elif callable(model):
        logger.info("Running inference with custom callable function.")
        custom_responses_raw = _run_custom_inference(
            model_fn=model, prompt_dataset=prompt_dataset
        )
        processed_custom_responses = []
        for resp_item in custom_responses_raw:
            if isinstance(resp_item, str):
                processed_custom_responses.append(resp_item)
            elif isinstance(resp_item, dict) and "error" in resp_item:
                processed_custom_responses.append(json.dumps(resp_item))
            else:
                try:
                    processed_custom_responses.append(json.dumps(resp_item))
                except TypeError:
                    processed_custom_responses.append(str(resp_item))
        responses = processed_custom_responses
    elif isinstance(model, str):
        if litellm is None:
            raise ImportError(
                "The 'litellm' library is required to use this model."
                " Please install it using 'pip install"
                " google-cloud-aiplatform[evaluation]'."
            )

        processed_model_id = model
        if model.startswith("vertex_ai/"):
            # Already correctly prefixed for LiteLLM's Vertex AI provider
            pass
        elif _is_litellm_vertex_maas_model(model):
            processed_model_id = f"vertex_ai/{model}"
            logger.info(
                "Detected Vertex AI Model Garden managed MaaS model. "
                "Using LiteLLM ID: %s",
                processed_model_id,
            )
        elif _is_litellm_model(model):
            # Other LiteLLM supported model
            logger.info("Running inference with LiteLLM for model: %s", model)
        else:
            # Unsupported model string
            raise TypeError(
                f"Unsupported string model name: {model}. Expecting a Gemini model"
                " name (e.g., 'gemini-2.5-pro', 'projects/.../models/...') or a"
                " LiteLLM supported model name (e.g., 'openai/gpt-4o')."
                " If using a third-party model via LiteLLM, ensure the"
                " necessary environment variables are set (e.g., for OpenAI:"
                " `os.environ['OPENAI_API_KEY'] = 'Your API Key'`). See"
                " LiteLLM documentation for details:"
                " https://docs.litellm.ai/docs/set_keys#environment-variables"
            )

        logger.info("Running inference via LiteLLM for model: %s", processed_model_id)
        raw_responses = _run_litellm_inference(  # type: ignore[assignment]
            model=processed_model_id, prompt_dataset=prompt_dataset
        )
        processed_llm_responses = []
        for response_dict in raw_responses:
            if not isinstance(response_dict, dict):
                processed_llm_responses.append(
                    json.dumps(
                        {
                            "error": "Invalid LiteLLM response format",
                            "details": str(response_dict),
                        }
                    )
                )
                continue

            if "error" in response_dict:
                processed_llm_responses.append(json.dumps(response_dict))
                continue

            if (
                "choices" in response_dict
                and isinstance(response_dict["choices"], list)
                and len(response_dict["choices"]) > 0
            ):
                first_choice = response_dict["choices"][0]
                if "message" in first_choice and isinstance(
                    first_choice["message"], dict
                ):
                    message = first_choice["message"]
                    if "content" in message and isinstance(message["content"], str):
                        processed_llm_responses.append(message["content"])
                    else:
                        processed_llm_responses.append(
                            json.dumps(
                                {
                                    "error": "LiteLLM response missing 'content' in message",
                                    "details": response_dict,
                                }
                            )
                        )
                else:
                    processed_llm_responses.append(
                        json.dumps(
                            {
                                "error": "LiteLLM response missing 'message' in first choice",
                                "details": response_dict,
                            }
                        )
                    )
            else:
                processed_llm_responses.append(
                    json.dumps(
                        {
                            "error": "LiteLLM response missing 'choices'",
                            "details": response_dict,
                        }
                    )
                )
        responses = processed_llm_responses
    else:
        raise TypeError(
            f"Unsupported model type: {type(model)}. Expecting string (model"
            " name) or Callable."
        )

    if len(responses) != len(prompt_dataset):
        raise RuntimeError(
            "Critical prompt/response count mismatch: %d prompts vs %d"
            " responses. This indicates an issue in response collection."
            % (len(prompt_dataset), len(responses))
        )

    results_df_responses_only = pd.DataFrame(
        {
            _evals_constant.RESPONSE: responses,
        }
    )

    prompt_dataset_indexed = prompt_dataset.reset_index(drop=True)

    # Drop existing 'response' column to prevent duplicate column names when
    # re-running inference on a dataset that already has responses.
    if _evals_constant.RESPONSE in prompt_dataset_indexed.columns:
        logger.warning(
            "A column named '%s' already exists in the prompt dataset. "
            "The existing column will be dropped and replaced with the new "
            "inference results.",
            _evals_constant.RESPONSE,
        )
        prompt_dataset_indexed = prompt_dataset_indexed.drop(
            columns=[_evals_constant.RESPONSE]
        )

    results_df_responses_only_indexed = results_df_responses_only.reset_index(drop=True)

    results_df = pd.concat(
        [prompt_dataset_indexed, results_df_responses_only_indexed], axis=1
    )

    return results_df


async def _run_adk_user_simulation(
    row: pd.Series,
    agent: "LlmAgent",  # type: ignore # noqa: F821
    api_client: BaseApiClient,
    config: Optional[types.evals.UserSimulatorConfig] = None,
) -> list[dict[str, Any]]:
    """Runs a multi-turn user simulation using ADK's EvaluationGenerator."""
    # Lazy-import ADK dependencies to avoid top-level import failures when
    # google-adk is not installed.
    from google.adk.evaluation.eval_case import SessionInput as ADK_SessionInput
    from google.adk.evaluation.evaluation_generator import EvaluationGenerator

    user_simulator = _build_user_simulator(row, config, api_client)

    try:
        initial_session = _get_session_inputs(row)
        app_name = initial_session.app_name or "user_simulation_app"
        user_id = initial_session.user_id or "user_simulation_default_user"
        state = initial_session.state or {}
    except (KeyError, TypeError, ValueError):
        app_name = "user_simulation_app"
        user_id = "user_simulation_default_user"
        state = {}

    invocations = await EvaluationGenerator._generate_inferences_from_root_agent(  # pylint: disable=protected-access
        root_agent=agent,
        user_simulator=user_simulator,
        reset_func=getattr(agent, "reset_data", None),
        initial_session=ADK_SessionInput(
            app_name=app_name,
            user_id=user_id,
            state=state,
        ),
    )

    turns = []
    for i, invocation in enumerate(invocations):
        events = []
        if invocation.user_content:
            events.append(
                {
                    "author": "user",
                    "content": invocation.user_content.model_dump(
                        mode="json", exclude_none=True
                    ),
                    "event_time": datetime.datetime.fromtimestamp(
                        invocation.creation_timestamp, tz=datetime.timezone.utc
                    ),
                }
            )
        if invocation.intermediate_data:
            if (
                hasattr(invocation.intermediate_data, "invocation_events")
                and invocation.intermediate_data.invocation_events
            ):
                for ie in invocation.intermediate_data.invocation_events:
                    events.append(
                        {
                            "author": ie.author,
                            "content": (
                                ie.content.model_dump(mode="json", exclude_none=True)
                                if ie.content
                                else None
                            ),
                            "event_time": datetime.datetime.fromtimestamp(
                                invocation.creation_timestamp, tz=datetime.timezone.utc
                            ),
                        }
                    )
            elif hasattr(invocation.intermediate_data, "tool_uses"):
                for tool_call in invocation.intermediate_data.tool_uses:
                    events.append(
                        {
                            "author": "tool_call",
                            "content": tool_call.model_dump(
                                mode="json", exclude_none=True
                            ),
                            "event_time": datetime.datetime.fromtimestamp(
                                invocation.creation_timestamp, tz=datetime.timezone.utc
                            ),
                        }
                    )

        if invocation.final_response:
            events.append(
                {
                    "author": "agent",
                    "content": invocation.final_response.model_dump(
                        mode="json", exclude_none=True
                    ),
                    "event_time": datetime.datetime.fromtimestamp(
                        invocation.creation_timestamp, tz=datetime.timezone.utc
                    ),
                }
            )

        turns.append(
            {
                "turn_index": i,
                "turn_id": invocation.invocation_id or str(uuid.uuid4()),
                "events": events,
            }
        )

    return turns


def _apply_prompt_template(
    df: pd.DataFrame, prompt_template: types.PromptTemplate
) -> None:
    """Applies a prompt template to a DataFrame.

    The DataFrame is expected to have columns corresponding to the variables
    in the prompt_template_str. The result will be in a new 'request' column.

    Args:
        df: The input DataFrame to modify.
        prompt_template: The prompt template to apply.

    Returns:
        None. The DataFrame is modified in place.
    """
    missing_vars = [var for var in prompt_template.variables if var not in df.columns]
    if missing_vars:
        raise ValueError(
            "Missing columns in DataFrame for prompt template variables:"
            f" {', '.join(missing_vars)}. Available columns:"
            f" {', '.join(df.columns.tolist())}"
        )

    if "prompt" in df.columns:
        logger.info(
            "Templated prompts stored in 'request' and will be used for"
            " inference.Original 'prompt' column is kept but not used for"
            " inference."
        )
    elif "prompt" not in df.columns and "request" in df.columns:
        logger.info("The 'request' column will be replaced with templated prompts.")

    templated_prompts = []
    for _, row in df.iterrows():
        templated_prompts.append(prompt_template.assemble(**row.to_dict()))

    df["request"] = templated_prompts


def _load_dataframe(
    api_client: BaseApiClient, src: Union[str, pd.DataFrame]
) -> pd.DataFrame:
    """Loads and prepares the prompt dataset for inference."""
    logger.info("Loading prompt dataset from: %s", src)
    try:
        loader = _evals_utils.EvalDatasetLoader(api_client=api_client)
        dataset_list_of_dicts = loader.load(src)
        if not dataset_list_of_dicts:
            raise ValueError("Prompt dataset 'prompt_dataset' must not be empty.")
        return pd.DataFrame(dataset_list_of_dicts)
    except Exception as e:
        logger.error("Failed to load prompt dataset from source: %s. Error: %s", src, e)
        raise e


def _execute_inference(
    *,
    api_client: BaseApiClient,
    src: Union[str, pd.DataFrame],
    model: Optional[Union[Callable[[Any], Any], str]] = None,
    runtime: Optional[Union[str, types.Runtime]] = None,
    agent: Optional["LlmAgent"] = None,  # type: ignore # noqa: F821
    gemini_agent: Optional[str] = None,
    dest: Optional[str] = None,
    config: Optional[genai_types.GenerateContentConfig] = None,
    prompt_template: Optional[Union[str, types.PromptTemplateOrDict]] = None,
    location: Optional[str] = None,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
    allow_cross_region_model: bool = False,
) -> pd.DataFrame:
    """Executes inference on a given dataset using the specified model.

    Args:
        api_client: The API client.
        src: The source of the dataset. Can be a string (path to a local file, a
          GCS path, or a BigQuery table) or a Pandas DataFrame.
        model: The model to use for inference. Can be a callable function or a
          string representing a model.
        runtime: The agent engine to use for inference. Can be a resource
          name string or an `Runtime` instance.
        agent: The local agent to use for inference. Can be an ADK agent instance.
        gemini_agent: The Gemini Agents API agent resource name to run inference
          against via the Interactions API.
        dest: The destination to save the inference results. Can be a string
          representing a file path or a GCS URI.
        config: The generation configuration for the model.
        prompt_template: The prompt template to use for inference.
        location: The location to use for the inference. If not specified, the
          location configured in the client will be used.
        user_simulator_config: The configuration for the user simulator in
          multi-turn agent scraping.

    Returns:
        A pandas DataFrame containing the inference results.
    """
    if not api_client:
        raise ValueError("'api_client' instance must be provided.")
    if location:
        api_client = _get_api_client_with_location(api_client, location)

    if sum(x is not None for x in [model, runtime, agent, gemini_agent]) != 1:
        raise ValueError(
            "Exactly one of model, runtime, agent, or gemini_agent must be" " provided."
        )

    prompt_dataset = _load_dataframe(api_client, src)
    if prompt_template:
        logger.info("Applying prompt template...")
        if isinstance(prompt_template, str):
            prompt_template = types.PromptTemplate(text=prompt_template)
        elif isinstance(prompt_template, dict):
            prompt_template = types.PromptTemplate.model_validate(prompt_template)

        _apply_prompt_template(prompt_dataset, prompt_template)

    if gemini_agent:
        start_time = time.time()
        if _is_multi_turn_agent_simulation(user_simulator_config, prompt_dataset):
            logger.debug("Starting Gemini Agent user simulation process ...")
            results_df = _run_gemini_agent_user_simulation(
                api_client=api_client,
                gemini_agent=gemini_agent,
                prompt_dataset=prompt_dataset,
                user_simulator_config=user_simulator_config,
                allow_cross_region_model=allow_cross_region_model,
            )
        else:
            logger.debug("Starting Gemini Agent inference process ...")
            results_df = _run_gemini_agent_inference(
                api_client=api_client,
                gemini_agent=gemini_agent,
                prompt_dataset=prompt_dataset,
            )
        end_time = time.time()
        logger.info(
            "Gemini Agent inference completed in %.2f seconds.",
            end_time - start_time,
        )
        evaluation_dataset = types.EvaluationDataset(
            eval_dataset_df=results_df,
            candidate_name=gemini_agent.split("/")[-1],
        )
    elif model:
        start_time = time.time()
        logger.debug("Starting inference process ...")
        results_df = _run_inference_internal(
            api_client=api_client,
            model=model,
            prompt_dataset=prompt_dataset,
            config=config,
        )
        end_time = time.time()
        logger.info("Inference completed in %.2f seconds.", end_time - start_time)

        candidate_name = None
        if isinstance(model, str):
            candidate_name = model
        elif callable(model):
            candidate_name = getattr(model, "__name__", None)

        results_df = _drop_empty_columns(results_df)
        evaluation_dataset = types.EvaluationDataset(
            eval_dataset_df=results_df,
            candidate_name=candidate_name,
        )
    elif runtime or agent:
        candidate_name = None
        if runtime:
            candidate_name = "runtime_0"
        elif agent:
            agent_config = types.evals.AgentConfig.from_agent(agent)
            candidate_name = agent_config.agent_id or "agent_0"

        if (
            runtime
            and not isinstance(runtime, str)
            and not (
                hasattr(runtime, "api_client") and type(runtime).__name__ == "Runtime"
            )
        ):
            raise TypeError(
                f"Unsupported runtime type: {type(runtime)}. Expecting a"
                " string (agent engine resource name in"
                " 'projects/{project_id}/locations/{location_id}/reasoningEngines/{reasoning_engine_id}'"
                " format) or a types.Runtime instance."
            )
        if (
            _evals_constant.INTERMEDIATE_EVENTS in prompt_dataset.columns
            or _evals_constant.RESPONSE in prompt_dataset.columns
        ):
            raise ValueError(
                "The eval dataset provided for agent run should not contain"
                f" '{_evals_constant.INTERMEDIATE_EVENTS}' or"
                f" '{_evals_constant.RESPONSE}' columns, as these columns will be"
                " generated by the agent run."
            )
        start_time = time.time()
        logger.debug("Starting Agent Run process ...")
        results_df = _run_agent_internal(
            api_client=api_client,
            runtime=runtime,
            agent=agent,
            prompt_dataset=prompt_dataset,
            user_simulator_config=user_simulator_config,
            allow_cross_region_model=allow_cross_region_model,
        )
        end_time = time.time()
        logger.info("Agent Run completed in %.2f seconds.", end_time - start_time)

        results_df = _drop_empty_columns(results_df)
        evaluation_dataset = types.EvaluationDataset(
            eval_dataset_df=results_df,
            candidate_name=candidate_name,
        )
    else:
        raise ValueError("Either model, runtime or agent must be provided.")

    if dest:
        file_name = "inference_results.jsonl" if model else "agent_run_results.jsonl"
        is_gcs_path = dest.startswith(_gcs_utils.GCS_PREFIX)

        if is_gcs_path:
            full_dest_path = os.path.join(dest, file_name)
        else:
            os.makedirs(dest, exist_ok=True)
            full_dest_path = os.path.join(dest, file_name)

        logger.info("Saving inference / agent run results to: %s", full_dest_path)
        try:
            if is_gcs_path:
                _gcs_utils.GcsUtils(api_client=api_client).upload_dataframe(
                    df=results_df,
                    gcs_destination_blob_path=full_dest_path,
                    file_type="jsonl",
                )
                logger.info("Results saved to GCS: %s", full_dest_path)
                evaluation_dataset.gcs_source = genai_types.GcsSource(
                    uris=[full_dest_path]
                )
            else:
                results_df.to_json(full_dest_path, orient="records", lines=True)
                logger.info("Results saved locally to: %s", full_dest_path)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error(
                "Failed to save results to %s. Error: %s",
                full_dest_path,
                e,
                exc_info=True,
            )

    return evaluation_dataset


def _get_dataset_source(
    ds_item: types.EvaluationDataset,
) -> Union[str, pd.DataFrame]:
    """Returns the source of the dataset, either a DataFrame, GCS URI, or BigQuery URI."""
    if ds_item.eval_dataset_df is not None:
        return ds_item.eval_dataset_df
    elif ds_item.gcs_source is not None and ds_item.gcs_source.uris:
        if len(ds_item.gcs_source.uris) > 1:
            logger.warning(
                "Multiple GCS URIs in GcsSource. Using the first one: %s",
                ds_item.gcs_source.uris[0],
            )
        return ds_item.gcs_source.uris[0]
    elif ds_item.bigquery_source is not None and ds_item.bigquery_source.input_uri:
        return ds_item.bigquery_source.input_uri
    else:
        raise ValueError(
            "EvaluationDataset item has no valid source"
            " (eval_dataset_df, gcs_source with uris, or bigquery_source with"
            " input_uri)."
        )


def _resolve_dataset_inputs(
    dataset: list[types.EvaluationDataset],
    dataset_schema: Optional[Literal["GEMINI", "FLATTEN", "OPENAI"]],
    loader: "_evals_utils.EvalDatasetLoader",
    agent_info: Optional[types.evals.AgentInfo] = None,
    agent: Optional[str] = None,
    api_client: Any = None,
) -> tuple[types.EvaluationDataset, int]:
    """Loads and processes single or multiple datasets for evaluation.

    Args:
      dataset: The dataset(s) to process. Can be a single EvaluationDataset or a
        list of them.
      dataset_schema: The schema to use for the dataset(s). If None, it will be
        auto-detected.
      loader: An instance of EvalDatasetLoader to load data.
      agent_info: The agent info of the agent under evaluation.

    Returns:
      A tuple containing:
        - processed_eval_dataset: The processed EvaluationDataset containing
        evaluation cases.
        - num_response_candidates: The number of response candidates.
    """
    if not dataset:
        raise ValueError("Input dataset list cannot be empty.")

    num_response_candidates = len(dataset)
    datasets_to_process = dataset
    logger.info("Processing %s dataset(s).", num_response_candidates)

    if len(datasets_to_process) == 1 and datasets_to_process[0].eval_cases:
        return datasets_to_process[0], 1

    parsed_evaluation_datasets: list[types.EvaluationDataset] = []

    for i, ds_item in enumerate(datasets_to_process):
        if not isinstance(ds_item, types.EvaluationDataset):
            logger.error(
                "Unexpected item type in dataset list at index %d: %s. Expected"
                " types.EvaluationDataset.",
                i,
                type(ds_item),
            )
            raise TypeError(
                f"Item at index {i} is not an EvaluationDataset: {type(ds_item)}"
            )

        if ds_item.eval_cases:
            logger.info("Dataset %d already contains eval_cases.", i)
            parsed_evaluation_datasets.append(ds_item)
            continue

        ds_source_for_loader = _get_dataset_source(ds_item)
        current_loaded_data = loader.load(ds_source_for_loader)

        interaction_dataset = _build_interaction_id_dataset(
            current_loaded_data, agent, _get_resolved_location(api_client)
        )
        if interaction_dataset is not None:
            if dataset_schema:
                raise ValueError(
                    "`dataset_schema` is not supported for datasets with an"
                    " `interaction_id` column. The interaction trace and agent"
                    " config are resolved by the backend, so no client-side"
                    " schema conversion is applied. Omit `dataset_schema` when"
                    " evaluating an interaction_id dataset."
                )
            parsed_evaluation_datasets.append(interaction_dataset)
            continue

        if dataset_schema:
            current_schema = _evals_data_converters.EvalDatasetSchema(dataset_schema)
        else:
            current_schema = _evals_data_converters.auto_detect_dataset_schema(  # type: ignore[assignment]
                current_loaded_data
            )

        logger.info(
            "Dataset %d: Schema: %s. Using %s converter.",
            i,
            current_schema,
            _evals_data_converters.get_dataset_converter(
                current_schema
            ).__class__.__name__,
        )
        converter = _evals_data_converters.get_dataset_converter(current_schema)
        parsed_evaluation_datasets.append(converter.convert(current_loaded_data))

    processed_eval_dataset = _evals_data_converters.merge_evaluation_datasets(
        datasets=parsed_evaluation_datasets,
        agent_info=agent_info,
    )

    if not processed_eval_dataset.eval_cases:
        raise ValueError("No evaluation cases found in the dataset.")
    return processed_eval_dataset, num_response_candidates


def _prebuilt_evaluation_run_metric(
    resolved_metric: types.Metric,
) -> types.EvaluationRunMetric:
    """Builds the evaluation run metric for a resolved RubricMetric."""
    if resolved_metric.name in _evals_constant.SUPPORTED_PREDEFINED_METRICS:
        metric_config = t.t_metrics([resolved_metric])[0]
    else:
        metric_config = {
            "predefined_metric_spec": {"metric_spec_name": resolved_metric.name}
        }
    return types.EvaluationRunMetric(
        metric=resolved_metric.name, metric_config=metric_config
    )


def _resolve_evaluation_run_metrics(
    metrics: Optional[Union[list[types.EvaluationRunMetric], list[types.Metric]]],
    api_client: Any,
) -> list[types.EvaluationRunMetric]:
    """Resolves a list of evaluation run metric instances, loading RubricMetric if necessary."""
    if not metrics:
        return []
    resolved_metrics_list = []
    for metric_instance in metrics:
        if isinstance(metric_instance, types.EvaluationRunMetric):
            resolved_metrics_list.append(metric_instance)
        elif isinstance(
            metric_instance, _evals_metric_loaders.LazyLoadedPrebuiltMetric
        ):
            try:
                resolved_metric = metric_instance.resolve(api_client=api_client)
                if resolved_metric.name:
                    resolved_metrics_list.append(
                        _prebuilt_evaluation_run_metric(resolved_metric)
                    )
            except Exception as e:
                logger.error(
                    "Failed to resolve RubricMetric %s@%s: %s",
                    metric_instance.name,
                    metric_instance.version,
                    e,
                )
                raise
        elif isinstance(metric_instance, types.Metric):
            config_dict = t.t_metrics([metric_instance])[0]
            res_name = getattr(metric_instance, "metric_resource_name", None)
            resolved_metrics_list.append(
                types.EvaluationRunMetric(
                    metric=metric_instance.name,
                    metric_config=config_dict if config_dict else None,
                    metric_resource_name=res_name,
                )
            )
        else:
            try:
                metric_name_str = str(metric_instance)
                lazy_metric_instance = getattr(
                    _evals_metric_loaders.RubricMetric, metric_name_str.upper()
                )
                if isinstance(
                    lazy_metric_instance, _evals_metric_loaders.LazyLoadedPrebuiltMetric
                ):
                    resolved_metric = lazy_metric_instance.resolve(
                        api_client=api_client
                    )
                    if resolved_metric.name:
                        resolved_metrics_list.append(
                            _prebuilt_evaluation_run_metric(resolved_metric)
                        )
                else:
                    raise TypeError(
                        f"RubricMetric.{metric_name_str.upper()} cannot be resolved."
                    )
            except AttributeError as exc:
                raise TypeError(
                    "Unsupported metric type or invalid RubricMetric name:"
                    f" {metric_instance}"
                ) from exc
    return resolved_metrics_list


def _resolve_metrics(
    metrics: list[types.Metric], api_client: Any
) -> list[types.Metric]:
    """Resolves a list of metric instances, loading RubricMetric if necessary."""
    resolved_metrics_list = []
    for metric_instance in metrics:
        if isinstance(metric_instance, _evals_metric_loaders.LazyLoadedPrebuiltMetric):
            try:
                resolved_metrics_list.append(
                    metric_instance.resolve(api_client=api_client)
                )
            except Exception as e:
                logger.error(
                    "Failed to resolve RubricMetric %s@%s: %s",
                    metric_instance.name,
                    metric_instance.version,
                    e,
                )
                raise
        elif isinstance(metric_instance, types.Metric):
            resolved_metrics_list.append(metric_instance)
        else:
            try:
                metric_name_str = str(metric_instance)
                lazy_metric_instance = getattr(
                    _evals_metric_loaders.RubricMetric, metric_name_str.upper()
                )
                if isinstance(
                    lazy_metric_instance, _evals_metric_loaders.LazyLoadedPrebuiltMetric
                ):
                    resolved_metrics_list.append(
                        lazy_metric_instance.resolve(api_client=api_client)
                    )
                else:
                    raise TypeError(
                        f"RubricMetric.{metric_name_str.upper()} cannot be resolved."
                    )
            except AttributeError as exc:
                raise TypeError(
                    "Unsupported metric type or invalid RubricMetric name:"
                    f" {metric_instance}"
                ) from exc
    return resolved_metrics_list


def _execute_evaluation(  # type: ignore[no-untyped-def]
    *,
    api_client: Any,
    dataset: Union[types.EvaluationDataset, list[types.EvaluationDataset]],
    metrics: list[types.Metric],
    agent: Optional[str] = None,
    dataset_schema: Optional[Literal["GEMINI", "FLATTEN", "OPENAI"]] = None,
    dest: Optional[str] = None,
    location: Optional[str] = None,
    evaluation_service_qps: Optional[float] = None,
    allow_cross_region_model: Optional[bool] = None,
    **kwargs,
) -> types.EvaluationResult:
    """Evaluates a dataset using the provided metrics.

    Args:
        api_client: The API client.
        dataset: The dataset to evaluate.
        metrics: The metrics to evaluate the dataset against.
        dataset_schema: The schema of the dataset.
        dest: The destination to save the evaluation results.
        location: The location to use for the evaluation. If not specified, the
          location configured in the client will be used.
        evaluation_service_qps: The rate limit (queries per second) for calls
          to the evaluation service. Defaults to 10. Increase this value if
          your project has a higher EvaluateInstances API quota.
        allow_cross_region_model: Opt-in flag to authorize cross-region
          routing for judge models.
        **kwargs: Extra arguments to pass to evaluation, such as `agent_info`.

    Returns:
        The evaluation result.
    """

    if location:
        api_client = _get_api_client_with_location(api_client, location)

    logger.info("Preparing dataset(s) and metrics...")
    if isinstance(dataset, types.EvaluationDataset):
        dataset_list = [dataset]
    elif isinstance(dataset, list):
        for item in dataset:
            if not isinstance(item, types.EvaluationDataset):
                raise TypeError(
                    f"Unsupported dataset type: {type(item)}. "
                    "Must be EvaluationDataset."
                )
        dataset_list = dataset
    else:
        raise TypeError(
            f"Unsupported dataset type: {type(dataset)}. Must be an"
            " EvaluationDataset or a list of EvaluationDataset."
        )
    original_candidate_names = [
        ds.candidate_name or f"candidate_{i + 1}" for i, ds in enumerate(dataset_list)
    ]
    name_counts = collections.Counter(original_candidate_names)
    deduped_candidate_names = []
    current_name_counts: collections.defaultdict[Any, int] = collections.defaultdict(
        int
    )

    for name in original_candidate_names:
        if name_counts[name] > 1:
            current_name_counts[name] += 1
            deduped_candidate_names.append(f"{name} #{current_name_counts[name]}")
        else:
            deduped_candidate_names.append(name)

    loader = _evals_utils.EvalDatasetLoader(api_client=api_client)

    agent_info = kwargs.get("agent_info", None)
    validated_agent_info = None
    if agent_info:
        if isinstance(agent_info, dict):
            validated_agent_info = types.evals.AgentInfo.model_validate(agent_info)
        elif isinstance(agent_info, types.evals.AgentInfo):
            validated_agent_info = agent_info
        else:
            raise TypeError(
                "agent_info values must be of type types.evals.AgentInfo or dict,"
                f" but got {type(agent_info)}'"
            )

    processed_eval_dataset, num_response_candidates = _resolve_dataset_inputs(
        dataset=dataset_list,
        dataset_schema=dataset_schema,
        loader=loader,
        agent_info=validated_agent_info,
        agent=agent,
        api_client=api_client,
    )

    resolved_metrics = _resolve_metrics(metrics, api_client)

    # Validate metrics are supported for Managed Agent evaluation.
    _validate_managed_agent_metrics(agent, resolved_metrics)

    evaluation_run_config = _evals_metric_handlers.EvaluationRunConfig(
        evals_module=evals.Evals(api_client_=api_client),
        dataset=processed_eval_dataset,
        metrics=resolved_metrics,
        num_response_candidates=num_response_candidates,
    )

    logger.info("Running Metric Computation...")
    t1 = time.perf_counter()
    evaluation_result = _evals_metric_handlers.compute_metrics_and_aggregate(
        evaluation_run_config,
        evaluation_service_qps=evaluation_service_qps,
        allow_cross_region_model=allow_cross_region_model,
    )
    t2 = time.perf_counter()
    logger.info("Evaluation took: %f seconds", t2 - t1)

    # Resolve interactions_data_source to agent_data for display.
    # This fetches Interaction trace data client-side so that show() can
    # render the System Topology and Conversation Trace sections.
    dataset_list = _resolve_interactions_for_display(api_client, dataset_list)

    evaluation_result.evaluation_dataset = dataset_list
    evaluation_result.agent_info = validated_agent_info

    if not evaluation_result.metadata:
        evaluation_result.metadata = types.EvaluationRunMetadata()

    evaluation_result.metadata.creation_timestamp = datetime.datetime.now(
        datetime.timezone.utc
    )

    if deduped_candidate_names:
        evaluation_result.metadata.candidate_names = deduped_candidate_names

    logger.info("Evaluation run completed.")

    if dest:
        uploaded_path = _gcs_utils.GcsUtils(
            api_client=api_client
        ).upload_json_to_prefix(
            data=evaluation_result.model_dump(
                mode="json",
                exclude_none=True,
                exclude={"evaluation_dataset"},
            ),
            gcs_dest_prefix=dest,
            filename_prefix="evaluation_result",
        )
        logger.info(
            "Evaluation results uploaded successfully to GCS: %s", uploaded_path
        )
    return evaluation_result


def _get_session_inputs(row: pd.Series) -> types.evals.SessionInput:
    """Parses session inputs from a row."""
    if isinstance(row["session_inputs"], str):
        return types.evals.SessionInput.model_validate(
            json.loads(row["session_inputs"])
        )
    elif isinstance(row["session_inputs"], dict):
        return types.evals.SessionInput.model_validate(row["session_inputs"])
    elif isinstance(row["session_inputs"], types.evals.SessionInput):
        return row["session_inputs"]
    else:
        raise TypeError(
            f"Unsupported session_inputs type: {type(row['session_inputs'])}. "
            "Expecting string or dict in types.evals.SessionInput format."
        )


def _is_multi_turn_agent_simulation(
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
    prompt_dataset: pd.DataFrame = None,
) -> bool:
    """Checks if the agent run is a multi-turn user simulation."""
    return (
        user_simulator_config is not None
        or "conversation_plan" in prompt_dataset.columns
    )


def _normalize_agent_event(event: Any) -> Any:
    """Normalizes raw agent event dictionaries for AgentEvent validation."""
    if not isinstance(event, dict):
        return event
    return {
        key: value
        for key, value in event.items()
        if key in {"author", "content", "event_time", "state_delta", "active_tools"}
    }


def _normalize_conversation_turns(resp_item: Any) -> Any:
    """Normalizes raw multi-turn responses for ConversationTurn validation."""
    if not isinstance(resp_item, list):
        return resp_item

    turns = []
    for turn_index, turn in enumerate(resp_item):
        if not isinstance(turn, dict):
            turns.append(turn)
            continue

        normalized_turn = {
            key: value
            for key, value in turn.items()
            if key in {"turn_index", "turn_id", "events"}
        }
        if normalized_turn.get("turn_index") is None:
            normalized_turn["turn_index"] = turn_index
        if normalized_turn.get("turn_id") is None:
            turn_id = turn.get("turn_id") or turn.get("id") or turn.get("invocation_id")
            if turn_id is not None:
                normalized_turn["turn_id"] = turn_id

        if "events" in normalized_turn and normalized_turn["events"] is not None:
            normalized_turn["events"] = [
                _normalize_agent_event(event) for event in normalized_turn["events"]
            ]
        else:
            event = _normalize_agent_event(turn)
            if event:
                normalized_turn["events"] = [event]

        turns.append(normalized_turn)
    return turns


def _process_multi_turn_agent_response(
    resp_item: Any,
    agent_data_agents: Optional[dict[str, Any]],
) -> Optional[Union[str, dict[str, Any]]]:
    """Processes a multi-turn agent response."""
    if isinstance(resp_item, dict) and "error" in resp_item:
        return json.dumps(resp_item)
    return types.evals.AgentData(
        turns=_normalize_conversation_turns(resp_item),
        agents=agent_data_agents,
    ).model_dump(exclude_unset=True)


def _extract_final_response_text(
    events: list[dict[str, Any]],
) -> tuple[Optional[int], str]:
    """Returns the index and text of the last final response in the events.

    As in ADK's `Event.is_final_response()`, events with function calls or
    responses are not final responses, so they stay in the intermediate events.
    Thought parts are not part of the response text.
    """
    for index in range(len(events) - 1, -1, -1):
        parts = (events[index].get("content") or {}).get("parts") or []
        if any(
            part.get("function_call") or part.get("function_response") for part in parts
        ):
            continue
        texts = [
            part["text"]
            for part in parts
            if part.get("text") and not part.get("thought")
        ]
        if texts:
            return index, "".join(texts)
    return None, ""


def _process_single_turn_agent_response(
    resp_item: Any,
    agent_data_agents: Optional[dict[str, Any]],
) -> tuple[
    Optional[Union[str, dict[str, Any]]],
    list[dict[str, Any]],
    Optional[Union[str, dict[str, Any]]],
]:
    """Processes a single-turn agent response."""
    intermediate_events_row: list[dict[str, Any]] = []
    response_row: Optional[Union[str, dict[str, Any]]] = None
    agent_data_row: Optional[Union[str, dict[str, Any]]] = None

    if isinstance(resp_item, list):
        try:
            response_index, response_row = _extract_final_response_text(resp_item)
            for index, intermediate_event in enumerate(resp_item):
                if index == response_index:
                    continue
                intermediate_events_row.append(
                    {
                        "event_id": intermediate_event.get("id"),
                        "content": intermediate_event.get("content"),
                        "creation_timestamp": intermediate_event.get("timestamp"),
                        "author": intermediate_event.get("author"),
                    }
                )
                # Construct AgentData natively for single-turn runs
            agent_events = []
            for event_dict in resp_item:
                content_dict = event_dict.get("content")
                content_obj = None
                if content_dict:
                    content_obj = genai_types.Content.model_validate(content_dict)

                agent_events.append(
                    types.evals.AgentEvent(
                        author=event_dict.get("author", "model"),
                        content=content_obj,
                    )
                )

            turn = types.evals.ConversationTurn(
                turn_index=0,
                turn_id="turn_0",
                events=agent_events,
            )
            agent_data_row = types.evals.AgentData(
                turns=[turn],
                agents=agent_data_agents,
            ).model_dump(exclude_unset=True)
        except Exception as e:  # pylint: disable=broad-exception-caught
            intermediate_events_row = []
            error_payload = {
                "error": (
                    f"Failed to parse agent run response {str(resp_item)} to "
                    f"agent data: {e}"
                ),
            }
            response_row = json.dumps(error_payload)
            agent_data_row = json.dumps(error_payload)
    elif isinstance(resp_item, dict) and "error" in resp_item:
        response_row = json.dumps(resp_item)
    else:
        error_payload = {
            "error": "Unexpected response type from agent run",
            "response_type": str(type(resp_item)),
            "details": str(resp_item),
        }
        response_row = json.dumps(error_payload)

    return response_row, intermediate_events_row, agent_data_row


def _create_agent_results_dataframe(
    prompt_dataset: pd.DataFrame,
    processed_responses: list[Any],
    processed_intermediate_events: list[Any],
    processed_agent_data: list[Any],
    is_user_simulation: bool,
) -> pd.DataFrame:
    """Creates a DataFrame from the processed agent responses."""
    df_dict: dict[str, Any] = {}
    if is_user_simulation:
        df_dict[AGENT_DATA] = processed_agent_data
        if len(processed_agent_data) != len(prompt_dataset):
            raise RuntimeError(
                "Critical prompt/agent_data count mismatch: %d"
                " prompts vs %d agent_data. This indicates an issue in response"
                " collection."
                % (
                    len(prompt_dataset),
                    len(processed_agent_data),
                )
            )
    else:
        df_dict[_evals_constant.INTERMEDIATE_EVENTS] = processed_intermediate_events
        df_dict[_evals_constant.RESPONSE] = processed_responses
        df_dict[AGENT_DATA] = processed_agent_data
        if len(processed_responses) != len(prompt_dataset) or len(
            processed_responses
        ) != len(processed_intermediate_events):
            raise RuntimeError(
                "Critical prompt/response/intermediate_events count mismatch: %d"
                " prompts vs %d vs %d responses. This indicates an issue in response"
                " collection."
                % (
                    len(prompt_dataset),
                    len(processed_responses),
                    len(processed_intermediate_events),
                )
            )

    results_df_raw = pd.DataFrame(df_dict)

    prompt_dataset_indexed = prompt_dataset.reset_index(drop=True)
    results_df_responses_only_indexed = results_df_raw.reset_index(drop=True)

    # Drop columns from input that will be overwritten by results to avoid
    # duplicate columns after concatenation (e.g. agent_data).
    overlap = prompt_dataset_indexed.columns.intersection(
        results_df_responses_only_indexed.columns
    )
    if not overlap.empty:
        prompt_dataset_indexed = prompt_dataset_indexed.drop(columns=overlap)

    results_df = pd.concat(
        [prompt_dataset_indexed, results_df_responses_only_indexed], axis=1
    )
    return results_df


def _run_agent_internal(
    api_client: BaseApiClient,
    runtime: Optional[Union[str, types.Runtime]],
    agent: Optional["LlmAgent"],  # type: ignore # noqa: F821
    prompt_dataset: pd.DataFrame,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
    allow_cross_region_model: bool = False,
) -> pd.DataFrame:
    """Runs an agent."""
    raw_responses = _run_agent(
        api_client=api_client,
        runtime=runtime,
        agent=agent,
        prompt_dataset=prompt_dataset,
        user_simulator_config=user_simulator_config,
        allow_cross_region_model=allow_cross_region_model,
    )
    processed_intermediate_events = []
    processed_responses = []
    processed_agent_data = []
    agent_data_agents = None
    if agent:
        agent_data_agents = types.evals.AgentData.get_agents_map(agent)

    is_user_simulation = _is_multi_turn_agent_simulation(
        user_simulator_config, prompt_dataset
    )

    for resp_item in raw_responses:
        if is_user_simulation:
            agent_data_row = _process_multi_turn_agent_response(
                resp_item, agent_data_agents
            )
            processed_agent_data.append(agent_data_row)
        else:
            response_row, intermediate_events_row, agent_data_row = (
                _process_single_turn_agent_response(resp_item, agent_data_agents)
            )
            processed_responses.append(response_row)
            processed_intermediate_events.append(intermediate_events_row)
            processed_agent_data.append(agent_data_row)

    return _create_agent_results_dataframe(
        prompt_dataset,
        processed_responses,
        processed_intermediate_events,
        processed_agent_data,
        is_user_simulation,
    )


def _run_agent(
    api_client: BaseApiClient,
    runtime: Optional[Union[str, types.Runtime]],
    agent: Optional["LlmAgent"],  # type: ignore # noqa: F821
    prompt_dataset: pd.DataFrame,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
    allow_cross_region_model: bool = False,
) -> list[
    Union[
        list[dict[str, Any]],
        dict[str, Any],
        genai_types.GenerateContentResponse,
    ]
]:
    """Internal helper to run inference using Gemini model with concurrency.

    The simulator model (when user simulation is enabled) runs in `api_client`'s
    region; `allow_cross_region_model` is accepted for API compatibility but the
    simulator is never routed to a different region.
    """
    del allow_cross_region_model  # Simulator always runs in the client region.
    if runtime:
        return _execute_inference_concurrently(
            api_client=api_client,
            runtime=runtime,
            prompt_dataset=prompt_dataset,
            progress_desc="Agent Run",
            gemini_config=None,
            user_simulator_config=None,
            inference_fn=_execute_agent_run_with_retry,
        )
    elif agent:
        return _execute_inference_concurrently(
            api_client=api_client,
            agent=agent,
            prompt_dataset=prompt_dataset,
            progress_desc="Local Agent Run",
            gemini_config=None,
            user_simulator_config=user_simulator_config,
            inference_fn=_execute_local_agent_run_with_retry,
        )
    else:
        raise ValueError("Neither runtime nor agent is provided.")


def _create_runtime_session(
    *,
    runtime: types.Runtime,
    user_id: str,
    session_state: Optional[dict[str, Any]] = None,
) -> Any:
    """Creates a session for an agent engine and returns the session ID.

    First attempts to use the agent engine's own `create_session` operation
    (available for agents deployed via AdkApp). If the agent engine does not
    have `create_session` registered, falls back to the managed Vertex AI
    Sessions API.

    Args:
        runtime: The Runtime instance.
        user_id: The user ID for the session.
        session_state: Optional initial state for the session.

    Returns:
        The session ID string.

    Raises:
        RuntimeError: If the session could not be created via either path.
    """
    try:
        session = runtime.create_session(  # type: ignore[attr-defined]
            user_id=user_id,
            state=session_state,
        )
        return session["id"]
    except AttributeError as exc:
        # Agent engine does not have create_session registered (e.g. deployed
        # via Console, gcloud, or source code deployment without AdkApp).
        # Fall back to the managed Vertex AI Sessions API.
        logger.info(
            "Agent engine does not have 'create_session' operation registered."
            " Falling back to managed Sessions API."
        )
        if runtime.api_resource is None:
            raise RuntimeError(
                "Failed to create session: runtime.api_resource is None."
            ) from exc
        if runtime.api_client is None:
            raise RuntimeError(
                "Failed to create session: runtime.api_client is None."
            ) from exc
        from . import sessions

        operation = sessions.Sessions(runtime.api_client._api_client).create(
            name=runtime.api_resource.name,
            user_id=user_id,
            config=types.CreateRuntimeSessionConfig(
                session_state=session_state,
            ),
        )
        if operation.response and operation.response.name:
            # Session name format:
            # projects/{p}/locations/{l}/reasoningEngines/{re}/sessions/{id}
            return operation.response.name.split("/")[-1]
        elif operation.error:
            raise RuntimeError(
                f"Failed to create session via managed API: {operation.error}"
            ) from exc
        else:
            raise RuntimeError(
                "Failed to create session via managed API: "
                "operation returned no response."
            ) from exc


def _execute_agent_run_with_retry(
    row: pd.Series,
    contents: Union[genai_types.ContentListUnion, genai_types.ContentListUnionDict],
    runtime: types.Runtime,
    max_retries: int = 3,
) -> Union[list[dict[str, Any]], dict[str, Any]]:
    """Executes agent run over agent engine for a single prompt."""
    try:
        if "session_inputs" in row.index and row.get("session_inputs") is not None:
            session_inputs = _get_session_inputs(row)
            user_id = session_inputs.user_id or str(uuid.uuid4())
            session_state = session_inputs.state
        else:
            user_id = str(uuid.uuid4())
            session_state = None
    except KeyError as e:
        return {"error": f"Failed to get all required agent engine inputs: {e}"}

    try:
        session_id = _create_runtime_session(
            runtime=runtime,
            user_id=user_id,
            session_state=session_state,
        )
    except Exception as e:  # pylint: disable=broad-exception-caught
        return {"error": f"Failed to create a new session: {e}"}

    # Pre-populate remote session with agent_data history (N+1 case only).
    if (
        AGENT_DATA in row.index
        and row.get(AGENT_DATA) is not None
        and _is_n_plus_1_inference(row[AGENT_DATA])
    ):
        agent_data_obj = row[AGENT_DATA]
        if isinstance(agent_data_obj, dict):
            agent_data_obj = types.evals.AgentData.model_validate(agent_data_obj)
        _, history_events = _extract_prompt_from_agent_data(agent_data_obj)

        if runtime.api_resource is None:
            return {"error": "runtime.api_resource is None."}
        if runtime.api_client is None:
            return {"error": "runtime.api_client is None."}
        from . import sessions

        session_name = f"{runtime.api_resource.name}/sessions/{session_id}"
        base_ts = datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc)
        for i, ag_event in enumerate(history_events):
            sessions.Sessions(runtime.api_client._api_client).events.append(
                name=session_name,
                author=ag_event.author or "user",
                invocation_id="history",
                timestamp=base_ts + datetime.timedelta(seconds=i),
                config=types.AppendRuntimeSessionEventConfig(
                    content=ag_event.content,
                ),
            )

    # stream_query retry loop (shared for both agent_data and prompt paths).
    for attempt in range(max_retries):
        try:
            responses = []
            for event in runtime.stream_query(  # type: ignore[attr-defined]
                user_id=user_id,
                session_id=session_id,
                message=contents,
            ):
                if event and CONTENT in event and PARTS in event[CONTENT]:
                    responses.append(event)
            return responses
        except Exception as e:  # pylint: disable=broad-exception-caught
            backoff = _get_retry_backoff(e, attempt, max_retries, "agent engine run")
            if backoff is None:
                return {"error": f"Failed on attempt {attempt + 1}/{max_retries}: {e}"}
            time.sleep(backoff)
    return {"error": f"Failed to get agent run results after {max_retries} retries"}


def _execute_local_agent_run_with_retry(
    row: pd.Series,
    contents: Union[genai_types.ContentListUnion, genai_types.ContentListUnionDict],
    agent: "LlmAgent",  # type: ignore # noqa: F821
    api_client: BaseApiClient,
    max_retries: int = 3,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
) -> Union[list[dict[str, Any]], dict[str, Any]]:
    """Executes agent run locally for a single prompt synchronously."""
    return asyncio.run(
        _execute_local_agent_run_with_retry_async(
            row, contents, agent, api_client, max_retries, user_simulator_config
        )
    )


async def _execute_local_agent_run_with_retry_async(
    row: pd.Series,
    contents: Union[genai_types.ContentListUnion, genai_types.ContentListUnionDict],
    agent: "LlmAgent",  # type: ignore # noqa: F821
    api_client: BaseApiClient,
    max_retries: int = 3,
    user_simulator_config: Optional[types.evals.UserSimulatorConfig] = None,
) -> Union[list[dict[str, Any]], dict[str, Any]]:
    """Executes agent run locally for a single prompt asynchronously."""
    # Lazy-import ADK dependencies to avoid top-level import failures when
    # google-adk is not installed.
    from google.adk.runners import Runner
    from google.adk.sessions.in_memory_session_service import InMemorySessionService

    # Multi-turn agent scraping with user simulation.
    if user_simulator_config or "conversation_plan" in row:
        try:
            return await _run_adk_user_simulation(
                row, agent, api_client, user_simulator_config
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error("Multi-turn agent run with user simulation failed: %s", e)
            return {"error": f"Multi-turn agent run with user simulation failed: {e}"}

    if "session_inputs" in row.index and row.get("session_inputs") is not None:
        session_inputs = _get_session_inputs(row)
        user_id = session_inputs.user_id or str(uuid.uuid4())
        app_name = session_inputs.app_name or "local_agent_run"
    else:
        user_id = str(uuid.uuid4())
        app_name = "local_agent_run"
    session_id = str(uuid.uuid4())

    session_service = InMemorySessionService()
    await session_service.create_session(
        app_name=app_name, user_id=user_id, session_id=session_id
    )

    # Pre-populate session with agent_data history (N+1 case only).
    if (
        AGENT_DATA in row.index
        and row.get(AGENT_DATA) is not None
        and _is_n_plus_1_inference(row[AGENT_DATA])
    ):
        from google.adk.events.event import Event as AdkEvent

        agent_data_obj = row[AGENT_DATA]
        if isinstance(agent_data_obj, dict):
            agent_data_obj = types.evals.AgentData.model_validate(agent_data_obj)
        _, history_events = _extract_prompt_from_agent_data(agent_data_obj)
        internal_session = session_service.sessions[app_name][user_id][session_id]
        for ag_event in history_events:
            adk_event = AdkEvent(
                author=ag_event.author or "user",
                content=ag_event.content,
                invocation_id="history",
            )
            internal_session.events.append(adk_event)

    agent_runner = Runner(
        agent=agent, app_name=app_name, session_service=session_service
    )
    new_message_content = genai_types.Content(
        role=USER_AUTHOR,
        parts=[genai_types.Part(text=contents)],
    )
    # Avoid printing out warning from agent_runner.run()
    # WARNING:google_genai.types:Warning: there are non-text parts in the
    # response: ['function_call'], returning concatenated text result from
    # text parts. Check the full candidates.content.parts accessor to get
    # the full model response.
    # TODO: Update retry mechanism
    with _temp_logger_level("google_genai.types", logging.ERROR):
        for attempt in range(max_retries):
            try:
                events = []
                async for event in agent_runner.run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=new_message_content,
                ):
                    if event:
                        event = event.model_dump(exclude_none=True)
                    if event and CONTENT in event and PARTS in event[CONTENT]:
                        events.append(event)
                return events
            except Exception as e:  # pylint: disable=broad-exception-caught
                backoff = _get_retry_backoff(e, attempt, max_retries, "agent run")
                if backoff is None:
                    return {
                        "error": f"Failed on attempt {attempt + 1}/{max_retries}: {e}"
                    }
                await asyncio.sleep(backoff)
        return {"error": f"Failed to get agent run results after {max_retries} retries"}


def _convert_gcs_to_evaluation_item_result(
    api_client: BaseApiClient,
    gcs_uri: str,
) -> types.EvaluationItemResult:
    """Converts a json file to an EvaluationItemResult."""
    logger.info("Loading evaluation item result from GCS: %s", gcs_uri)
    gcs_utils = _gcs_utils.GcsUtils(api_client=api_client)
    try:
        eval_item_data = json.loads(gcs_utils.read_file_contents(gcs_uri))
        return types.EvaluationItemResult(**eval_item_data)
    except Exception as e:
        logger.error(
            "Failed to load evaluation result from GCS: %s. Error: %s",
            gcs_uri,
            e,
            exc_info=True,
        )
    return types.EvaluationItemResult()


def _convert_gcs_to_evaluation_item_request(
    api_client: BaseApiClient,
    gcs_uri: str,
) -> types.EvaluationItemRequest:
    """Converts a json file to an EvaluationItemRequest."""
    logger.info("Loading evaluation item request from GCS: %s", gcs_uri)
    gcs_utils = _gcs_utils.GcsUtils(api_client=api_client)
    try:
        eval_item_data = json.loads(gcs_utils.read_file_contents(gcs_uri))
        return types.EvaluationItemRequest(**eval_item_data)
    except Exception as e:
        logger.error(
            "Failed to load evaluation request from GCS: %s. Error: %s",
            gcs_uri,
            e,
            exc_info=True,
        )
    return types.EvaluationItemRequest()


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_harbor_metric(metric: Optional[str]) -> bool:
    return bool(metric) and (
        metric == _evals_constant.HARBOR_SUMMARY_METRIC
        or metric.startswith(f"{_evals_constant.HARBOR_SUMMARY_METRIC}/")
    )


def _is_harbor_item(eval_item: types.EvaluationItem) -> bool:
    """Returns whether an evaluation item is the result of a Harbor task."""
    response = eval_item.evaluation_response
    return eval_item.harbor_task is not None or (
        response is not None and response.harbor_task is not None
    )


def _get_result_metric_name(metric: Optional[str]) -> Optional[str]:
    """Returns the name that the evaluation result shows for a Harbor metric."""
    if not _is_harbor_metric(metric):
        return metric
    return (
        _evals_constant.HARBOR_RESULT_METRIC
        + metric[len(_evals_constant.HARBOR_SUMMARY_METRIC) :]
    )


def _get_harbor_rewards(
    eval_items: list[types.EvaluationItem],
    candidates: Iterable[str],
) -> dict[str, list[dict[str, float]]]:
    """Returns the Harbor rewards of each task, by candidate.

    Each reward dict maps a reward name to its score. A task with no reward,
    for example a failed task or a task with no Harbor result for the
    candidate, has an empty dict, as in the Harbor mean and
    `harbor_failed_items`. An item with no result, for example a result file
    that the SDK cannot read, is a task with no reward, because a run with
    Harbor candidates has only Harbor task items.
    """
    rewards_by_candidate: dict[str, list[dict[str, float]]] = {
        candidate: [] for candidate in candidates
    }
    for eval_item in eval_items:
        if not eval_item:
            continue
        response = eval_item.evaluation_response
        has_result = response is not None and bool(
            response.candidate_results or response.request
        )
        if has_result and not _is_harbor_item(eval_item):
            continue
        item_rewards: dict[str, dict[str, float]] = {
            candidate: {} for candidate in rewards_by_candidate
        }
        for result in (response.candidate_results if response else None) or []:
            candidate = result.candidate or ""
            if candidate not in item_rewards or not _is_harbor_metric(result.metric):
                continue
            if result.metric != _evals_constant.HARBOR_SUMMARY_METRIC and _is_number(
                result.score
            ):
                item_rewards[candidate][result.metric.split("/", 1)[1]] = result.score
        for candidate, reward in item_rewards.items():
            rewards_by_candidate[candidate].append(reward)
    return rewards_by_candidate


def _population_stdev(values: list[float]) -> Optional[float]:
    return statistics.pstdev(values) if values else None


def _get_harbor_aggregated_metrics(
    dataset_metric: Any,
    failed_items: Any,
    rewards: list[dict[str, float]],
) -> list[types.AggregatedMetricResult]:
    """Converts the Harbor summary metrics of one candidate.

    Harbor computes the dataset metric. With one reward name, it has one key
    that names the metric type, for example {"mean": 0.5} or {"max": 1.0}.
    With several reward names, it has one key for each reward name. A "mean"
    key gives the "harbor_result" metric. Other keys give
    "harbor_result/<key>" metrics, and `mean_score` holds the value as Harbor
    computed it.

    `stdev_score` is the population standard deviation of the task rewards, the
    same as the STANDARD_DEVIATION of other metrics. Like the Harbor mean, it
    uses 0 for a task with no reward. With one reward name and a built-in
    metric type, it uses the reward of each task. Otherwise, only a key that
    is a reward name has a standard deviation. Another key, for example from a
    custom metric script, has none. There is also no standard deviation when
    more tasks have no reward than `failed_items` counts, for example because
    the SDK cannot read a result file. Then the task rewards are not the
    rewards that Harbor used.

    Args:
      dataset_metric: The "<candidate>/harbor" summary metric value.
      failed_items: The "<candidate>/harbor_failed_items" summary metric value.
      rewards: The reward dict of each task of the candidate.

    Returns:
      The aggregated metric results, sorted by metric name.
    """
    num_cases_error = int(failed_items) if _is_number(failed_items) else None
    values = (
        {key: value for key, value in dataset_metric.items() if _is_number(value)}
        if isinstance(dataset_metric, dict)
        else {}
    )
    if not values:
        return [
            types.AggregatedMetricResult(
                metric_name=_evals_constant.HARBOR_RESULT_METRIC,
                num_cases_error=num_cases_error,
            )
        ]
    reward_names = {name for reward in rewards for name in reward}
    is_one_reward = (
        len(values) == 1
        and next(iter(values)) in _evals_constant.HARBOR_METRIC_TYPES
        and len(reward_names) <= 1
    )
    num_no_reward = sum(1 for reward in rewards if not reward)
    matches_failed_items = num_no_reward <= (num_cases_error or 0)

    def get_stdev(key: str) -> Optional[float]:
        if not matches_failed_items:
            return None
        if is_one_reward:
            return _population_stdev(
                [next(iter(reward.values()), 0) for reward in rewards]
            )
        if key in reward_names:
            return _population_stdev([reward.get(key, 0) for reward in rewards])
        return None

    if list(values) == ["mean"]:
        return [
            types.AggregatedMetricResult(
                metric_name=_evals_constant.HARBOR_RESULT_METRIC,
                mean_score=values["mean"],
                stdev_score=get_stdev("mean"),
                num_cases_error=num_cases_error,
            )
        ]
    return [
        types.AggregatedMetricResult(
            metric_name=f"{_evals_constant.HARBOR_RESULT_METRIC}/{key}",
            mean_score=value,
            stdev_score=get_stdev(key),
            num_cases_error=num_cases_error,
        )
        for key, value in sorted(values.items())
    ]


def _get_aggregated_metrics(
    results: types.EvaluationRunResults,
    eval_items: Optional[list[types.EvaluationItem]] = None,
) -> list[types.AggregatedMetricResult]:
    """Converts the summary metrics of an evaluation run.

    The Harbor metrics come first. The other metrics follow. Both groups are
    sorted by metric name and then by candidate. `eval_items` gives the task
    rewards for the standard deviation of the Harbor metrics.
    """
    if (
        not results
        or not results.summary_metrics
        or not results.summary_metrics.metrics
    ):
        return []

    harbor_metrics: dict[str, dict[str, Any]] = {}
    aggregated_metrics_dict: dict[str, dict[str, Any]] = {}
    for name, value in results.summary_metrics.metrics.items():
        candidate, _, key = name.rpartition("/")
        if key in (
            _evals_constant.HARBOR_SUMMARY_METRIC,
            _evals_constant.HARBOR_FAILED_ITEMS_SUMMARY_METRIC,
        ):
            harbor_metrics.setdefault(candidate, {})[key] = value
            continue
        result = name.rsplit("/", 1)
        full_metric_name = result[0]
        aggregated_metric_name = result[1]
        if full_metric_name not in aggregated_metrics_dict:
            aggregated_metrics_dict[full_metric_name] = {}
            aggregated_metrics_dict[full_metric_name]["sub_metric_name"] = (
                full_metric_name.split("/")[-1]
            )
        aggregated_metrics_dict[full_metric_name][aggregated_metric_name] = value

    items_sorted = sorted(
        aggregated_metrics_dict.items(),
        key=lambda item: (item[1]["sub_metric_name"], item[0]),
    )

    harbor_rewards = _get_harbor_rewards(eval_items or [], harbor_metrics)
    harbor_results: list[types.AggregatedMetricResult] = []
    # Sorts as the "<candidate>/<metric>" names of the other metrics.
    for candidate in sorted(harbor_metrics, key=lambda candidate: f"{candidate}/"):
        harbor_results.extend(
            _get_harbor_aggregated_metrics(
                harbor_metrics[candidate].get(_evals_constant.HARBOR_SUMMARY_METRIC),
                harbor_metrics[candidate].get(
                    _evals_constant.HARBOR_FAILED_ITEMS_SUMMARY_METRIC
                ),
                harbor_rewards.get(candidate, []),
            )
        )
    harbor_results.sort(key=lambda result: result.metric_name)
    return harbor_results + [
        types.AggregatedMetricResult(
            metric_name=name.split("/")[-1],
            mean_score=values.get("AVERAGE"),
            stdev_score=values.get("STANDARD_DEVIATION"),
        )
        for name, values in items_sorted
    ]


def _get_eval_case_result_from_eval_item(
    index: int,
    eval_item: types.EvaluationItem,
) -> types.EvalCaseResult:
    """Transforms EvaluationItem to EvalCaseResult."""
    metric_results = {}
    if (
        eval_item.evaluation_response
        and eval_item.evaluation_response.candidate_results
    ):
        is_harbor_item = _is_harbor_item(eval_item)
        for candidate_result in eval_item.evaluation_response.candidate_results:
            # The item error is generic when a candidate has its own error, for
            # example a Harbor verifier failure.
            error = (
                candidate_result.error
                if candidate_result.error and candidate_result.error.message
                else eval_item.error
            )
            metric_name = (
                _get_result_metric_name(candidate_result.metric)
                if is_harbor_item
                else candidate_result.metric
            )
            metric_results[metric_name] = types.EvalCaseMetricResult(
                metric_name=metric_name,
                score=candidate_result.score,
                explanation=candidate_result.explanation,
                rubric_verdicts=candidate_result.rubric_verdicts,
                error_message=error.message if error else None,
            )
    return types.EvalCaseResult(
        eval_case_index=index,
        response_candidate_results=[
            types.ResponseCandidateResult(
                response_index=0,
                metric_results=metric_results,
            )
        ],
    )


def _convert_request_to_dataset_row(
    request: types.EvaluationItemRequest,
) -> dict[str, Any]:
    """Converts an EvaluationItemRequest to a dictionary."""
    dict_row: dict[str, Any] = {}
    dict_row[_evals_constant.PROMPT] = (
        request.prompt.text if request.prompt and request.prompt.text else None
    )
    dict_row[_evals_constant.REFERENCE] = request.golden_response

    if request.prompt and request.prompt.user_scenario:
        dict_row[_evals_constant.STARTING_PROMPT] = (
            request.prompt.user_scenario.starting_prompt
        )
        dict_row[_evals_constant.CONVERSATION_PLAN] = (
            request.prompt.user_scenario.conversation_plan
        )

    intermediate_events = []
    agent_data = None
    if request.candidate_responses:
        for candidate in request.candidate_responses:
            if candidate.candidate is not None:
                dict_row[candidate.candidate] = (
                    candidate.text if candidate.text else None
                )
                if candidate.events:
                    for event in candidate.events:
                        content_dict = {"parts": event.parts, "role": event.role}
                        int_events_dict = {
                            "event_id": candidate.candidate,
                            "content": content_dict,
                        }
                        intermediate_events.append(int_events_dict)
        agent_data = request.candidate_responses[0].agent_data

    dict_row[_evals_constant.INTERMEDIATE_EVENTS] = intermediate_events
    dict_row[_evals_constant.AGENT_DATA] = (
        agent_data.model_dump() if agent_data else None
    )
    return dict_row


def _drop_empty_columns(df: "pd.DataFrame") -> "pd.DataFrame":
    """Drops columns that are all None or all empty lists/dicts."""
    if df is None or df.empty or pd is None:
        return df

    def is_empty(x: Any) -> bool:
        if isinstance(x, (list, dict)):
            return not x
        return _is_missing(x)

    cols_to_drop = [col for col in df.columns if df[col].apply(is_empty).all()]
    return df.drop(columns=cols_to_drop)


def _transform_dataframe(
    rows: list[dict[str, Any]],
) -> list[types.EvaluationDataset]:
    """Transforms rows to a list of EvaluationDatasets.

    Args:
      rows: A list of rows, each row is a dictionary of candidate name to response
        text.

    Returns:
      A list of EvaluationDatasets, one for each candidate.
    """
    df = pd.DataFrame(rows)
    candidates = [
        col for col in df.columns if col not in _evals_constant.COMMON_DATASET_COLUMNS
    ]

    eval_dfs = []
    for candidate in candidates:
        temp_df = df.rename(columns={candidate: _evals_constant.RESPONSE})
        temp_df = _drop_empty_columns(temp_df)
        eval_dfs.append(
            types.EvaluationDataset(
                candidate_name=candidate,
                eval_dataset_df=temp_df,
            )
        )
    return eval_dfs


def _get_eval_cases_eval_dfs_from_eval_items(
    eval_items: list[types.EvaluationItem],
) -> tuple[list[types.EvalCaseResult], list[types.EvaluationDataset]]:
    """Converts an EvaluationSet to a list of EvaluationCaseResults and EvaluationDatasets.

    Args:
      api_client: The API client.
      evaluation_set_name: The name of the evaluation set.

    Returns:
      A tuple of two lists:
        - eval_case_results: A list of EvalCaseResults, one for each evaluation
          item.
        - eval_dfs: A list of EvaluationDatasets, one for each candidate.
    """
    dataset_rows: list[dict[str, Any]] = []
    eval_case_results = []
    for eval_item in eval_items:
        if (
            eval_item
            and eval_item.evaluation_response
            and eval_item.evaluation_response.request
        ):
            eval_case_results.append(
                _get_eval_case_result_from_eval_item(len(dataset_rows), eval_item)
            )
            dataset_rows.append(
                _convert_request_to_dataset_row(eval_item.evaluation_response.request)
            )
    eval_dfs = _transform_dataframe(dataset_rows)
    return eval_case_results, eval_dfs


def _get_agent_info_from_inference_configs(
    candidate_names: list[str],
    inference_configs: Optional[dict[str, types.EvaluationRunInferenceConfig]] = None,
) -> Optional[types.evals.AgentInfo]:
    """Retrieves an AgentInfo from the inference configs."""
    # TODO(lakeyk): Support multiple agents.
    if not (
        inference_configs
        and candidate_names
        and candidate_names[0] in inference_configs
        and inference_configs[candidate_names[0]].agent_config
    ):
        return None
    if len(inference_configs.keys()) > 1:
        logger.warning(
            "Multiple agents are not supported yet. Displaying the first agent."
        )
    agent_config = inference_configs[candidate_names[0]].agent_config
    di = (
        agent_config.developer_instruction
        if agent_config and agent_config.developer_instruction
        else None
    )
    instruction = di.parts[0].text if di and di.parts and di.parts[0].text else None
    tools = agent_config.tools if agent_config and agent_config.tools else None

    return types.evals.AgentInfo(
        name=candidate_names[0],
        agents={
            "agent_0": types.evals.AgentConfig(
                instruction=instruction,
                tools=tools,
            )
        },
        root_agent_id="agent_0",
    )


def _get_eval_result_from_eval_items(
    results: types.EvaluationRunResults,
    eval_items: list[types.EvaluationItem],
    inference_configs: Optional[dict[str, types.EvaluationRunInferenceConfig]] = None,
) -> types.EvaluationResult:
    """Retrieves an EvaluationResult from the EvaluationRunResults.

    This function is used to convert an EvaluationRunResults object used by the
    Evaluation Management API to an EvaluationResult object. It is used to display
    the evaluation results in the UI.

    Args:
      results: The EvaluationRunResults object.
      eval_items: The list of EvaluationItems.

    Returns:
      An EvaluationResult object.
    """
    aggregated_metrics = _get_aggregated_metrics(results, eval_items)
    eval_case_results, eval_dfs = _get_eval_cases_eval_dfs_from_eval_items(eval_items)
    candidate_names = [eval_df.candidate_name for eval_df in eval_dfs]
    eval_result = types.EvaluationResult(
        summary_metrics=aggregated_metrics,
        eval_case_results=eval_case_results,
        evaluation_dataset=eval_dfs,
        metadata=types.EvaluationRunMetadata(
            candidate_names=candidate_names,
        ),
        agent_info=_get_agent_info_from_inference_configs(
            candidate_names, inference_configs
        ),
    )
    return eval_result


def _build_eval_item_map(
    eval_items: list[types.EvaluationItem],
) -> dict[str, dict[str, Any]]:
    """Builds a mapping from EvaluationItem resource name to serialized data.

    This is used by the loss analysis visualization to enrich examples with
    scenario and rubric data from the original evaluation items.

    Args:
        eval_items: The list of EvaluationItem objects.

    Returns:
        A dict mapping evaluation item resource name to the serialized
        evaluation_response dict (which the JS visualization reads as
        ``evaluation_result``).
    """
    item_map: dict[str, dict[str, Any]] = {}
    for item in eval_items:
        if item.name and item.evaluation_response:
            try:
                item_map[item.name] = item.evaluation_response.model_dump(
                    mode="json", exclude_none=True
                )
            except Exception:
                pass
    return item_map


def _convert_evaluation_run_results(
    api_client: BaseApiClient,
    evaluation_run_results: types.EvaluationRunResults,
    inference_configs: Optional[dict[str, types.EvaluationRunInferenceConfig]] = None,
) -> tuple[Optional[types.EvaluationResult], dict[str, dict[str, Any]]]:
    """Retrieves an EvaluationResult and item map from EvaluationRunResults.

    Returns:
        A tuple of (EvaluationResult, eval_item_map). The eval_item_map maps
        evaluation item resource names to their serialized evaluation response
        data, used for enriching loss analysis visualization.
    """
    if not evaluation_run_results or not evaluation_run_results.evaluation_set:
        return None, {}

    evals_module = evals.Evals(api_client_=api_client)
    eval_set = evals_module.get_evaluation_set(
        name=evaluation_run_results.evaluation_set
    )

    eval_items = []
    if eval_set and eval_set.evaluation_items:
        eval_items = [
            evals_module.get_evaluation_item(name=item_name)
            for item_name in eval_set.evaluation_items
        ]
    eval_result = _get_eval_result_from_eval_items(
        evaluation_run_results, eval_items, inference_configs
    )
    eval_item_map = _build_eval_item_map(eval_items)
    return eval_result, eval_item_map


async def _convert_evaluation_run_results_async(
    api_client: BaseApiClient,
    evaluation_run_results: types.EvaluationRunResults,
    inference_configs: Optional[dict[str, types.EvaluationRunInferenceConfig]] = None,
) -> tuple[Optional[types.EvaluationResult], dict[str, dict[str, Any]]]:
    """Retrieves an EvaluationResult and item map from EvaluationRunResults."""
    if not evaluation_run_results or not evaluation_run_results.evaluation_set:
        return None, {}

    evals_module = evals.AsyncEvals(api_client_=api_client)
    eval_set = await evals_module.get_evaluation_set(
        name=evaluation_run_results.evaluation_set
    )

    eval_items = []
    if eval_set and eval_set.evaluation_items:
        tasks = [
            evals_module.get_evaluation_item(name=eval_item)
            for eval_item in eval_set.evaluation_items
        ]
        eval_items = await asyncio.gather(*tasks)
    eval_result = _get_eval_result_from_eval_items(
        evaluation_run_results, eval_items, inference_configs
    )
    eval_item_map = _build_eval_item_map(eval_items)
    return eval_result, eval_item_map


def _get_content(row: dict[str, Any], column: str) -> Optional[genai_types.Content]:
    if isinstance(row[column], str):
        return genai_types.Content(
            parts=[genai_types.Part(text=row[column])],
            role=_evals_constant.USER_AUTHOR,
        )
    elif isinstance(row[column], genai_types.Content):
        return cast(genai_types.Content, row[column])
    else:
        raise ValueError(
            f"{column} must be a string or a Content object. Got {type(row[column])}."
        )


# Columns mapped to EvaluationItemRequest fields; all others go to extra_context.
_EVALUATION_SET_STANDARD_COLUMNS = _evals_constant.COMMON_DATASET_COLUMNS | {
    _evals_constant.RESPONSE,
    "interaction",
    "gemini_agent",
}


def _to_extra_context_content(value: Any) -> Optional[genai_types.Content]:
    if isinstance(value, str):
        return genai_types.Content(parts=[genai_types.Part(text=value)])
    if isinstance(value, genai_types.Content):
        return value
    parts = []
    for content in _evals_metric_handlers._value_to_content_list(value):
        parts.extend(content.parts or [])
    return genai_types.Content(parts=parts) if parts else None


def _get_extra_context(row: "pd.Series") -> Optional[dict[str, genai_types.Content]]:
    extra_context = {}
    for column, value in row.items():
        if column in _EVALUATION_SET_STANDARD_COLUMNS or _is_missing(value):
            continue
        content = _to_extra_context_content(value)
        if content:
            extra_context[str(column)] = content
    return extra_context or None


def _create_evaluation_set_from_dataframe(
    api_client: BaseApiClient,
    gcs_dest_prefix: str,
    eval_df: pd.DataFrame,
    candidate_name: Optional[str] = None,
    parsed_agent_info: Optional[types.evals.AgentInfo] = None,
) -> Union[types.EvaluationSet, Any]:
    """Converts a dataframe to an EvaluationSet."""
    eval_item_requests = []
    for _, row in eval_df.iterrows():
        intermediate_events = []
        if (
            _evals_constant.INTERMEDIATE_EVENTS in row
            and isinstance(row[_evals_constant.INTERMEDIATE_EVENTS], list)
            and len(row[_evals_constant.INTERMEDIATE_EVENTS]) > 0
        ):
            for event in row[_evals_constant.INTERMEDIATE_EVENTS]:
                if CONTENT in event:
                    intermediate_events.append(event[CONTENT])

        agent_data_obj = None
        if _evals_constant.AGENT_DATA in row:
            agent_data_val = row[AGENT_DATA]
            if isinstance(agent_data_val, str):
                try:
                    agent_data_val = json.loads(agent_data_val)
                except json.JSONDecodeError:
                    pass
            if isinstance(agent_data_val, dict):
                try:
                    agent_data_obj = types.evals.AgentData.model_validate(
                        agent_data_val
                    )
                except ValidationError:
                    pass
            elif isinstance(agent_data_val, types.evals.AgentData):
                agent_data_obj = agent_data_val

        # When agent_data exists but has no agents map (e.g. from remote
        # runtime inference), inject the agents map from agent_info so
        # the server-side autorater can access tool definitions and
        # instructions.
        if (
            agent_data_obj
            and not agent_data_obj.agents
            and parsed_agent_info
            and parsed_agent_info.agents
        ):
            agent_data_obj.agents = parsed_agent_info.agents

        candidate_responses = []
        if _evals_constant.RESPONSE in row or agent_data_obj or intermediate_events:
            # Resolve the oneof conflict: prioritize agent_data over flat text
            response_text = row.get(_evals_constant.RESPONSE) or None
            if _is_missing(response_text):
                response_text = None

            if agent_data_obj and response_text:
                logger.info(
                    "Both 'response' and 'agent_data' columns found in the evaluation"
                    " dataset. Prioritizing 'agent_data' and omitting 'response' text"
                    " to satisfy CandidateResponse protobuf oneof constraints."
                )
                response_text = None

            candidate_responses.append(
                types.CandidateResponse(
                    candidate=candidate_name or "Candidate 1",
                    text=response_text,
                    events=intermediate_events or None,
                    agent_data=agent_data_obj,
                )
            )

        prompt = None
        # Determine which history column name is present, preferring
        # "conversation_history" over "history" if both exist.
        history_col = None
        if _evals_constant.CONVERSATION_HISTORY in row:
            history_col = _evals_constant.CONVERSATION_HISTORY
        elif _evals_constant.HISTORY in row:
            history_col = _evals_constant.HISTORY

        if (
            _evals_constant.STARTING_PROMPT in row
            and _evals_constant.CONVERSATION_PLAN in row
        ):
            prompt = types.EvaluationPrompt(
                user_scenario=types.evals.UserScenario(
                    starting_prompt=row[_evals_constant.STARTING_PROMPT],
                    conversation_plan=row[_evals_constant.CONVERSATION_PLAN],
                )
            )
        elif _evals_constant.CONTEXT in row or history_col:
            values = {}
            if _evals_constant.CONTEXT in row:
                values[_evals_constant.CONTEXT] = _get_content(
                    row, _evals_constant.CONTEXT
                )
            if history_col:
                values[_evals_constant.CONVERSATION_HISTORY] = _get_content(
                    row, history_col
                )
            if _evals_constant.PROMPT in row:
                values[_evals_constant.PROMPT] = _get_content(
                    row, _evals_constant.PROMPT
                )
            prompt = types.EvaluationPrompt(
                prompt_template_data=types.PromptTemplateData(values=values)
            )
        elif not _is_missing(row.get(_evals_constant.PROMPT)):
            prompt = types.EvaluationPrompt(text=row[_evals_constant.PROMPT])

        eval_item_requests.append(
            types.EvaluationItemRequest(
                prompt=prompt or None,
                golden_response=(
                    types.CandidateResponse(text=row[_evals_constant.REFERENCE])
                    if not _is_missing(row.get(_evals_constant.REFERENCE))
                    else None
                ),
                candidate_responses=(
                    candidate_responses if candidate_responses else None
                ),
                extra_context=_get_extra_context(row),
            )
        )
    logger.info("Writing evaluation item requests to GCS.")
    gcs_utils = _gcs_utils.GcsUtils(api_client=api_client)
    evals_module = evals.Evals(api_client_=api_client)
    eval_items = []
    for eval_item_request in eval_item_requests:
        gcs_uri = gcs_utils.upload_json_to_prefix(
            data=eval_item_request.model_dump(
                mode="json", by_alias=True, exclude_none=True
            ),
            gcs_dest_prefix=gcs_dest_prefix,
            filename_prefix="request",
        )
        eval_item = evals_module.create_evaluation_item(
            evaluation_item_type=types.EvaluationItemType.REQUEST,
            gcs_uri=gcs_uri,
            display_name="sdk-generated-eval-item",
        )
        eval_items.append(eval_item.name)
    logger.info("Creating evaluation set from GCS URIs")
    evaluation_set = evals_module.create_evaluation_set(
        evaluation_items=eval_items,
    )

    return evaluation_set
