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
"""Constants for evals module."""

SUPPORTED_PREDEFINED_METRICS = frozenset(
    {
        # v1 metrics (kept for backward compatibility).
        "general_quality_v1",
        "text_quality_v1",
        "instruction_following_v1",
        "grounding_v1",
        "safety_v1",
        "multi_turn_general_quality_v1",
        "multi_turn_text_quality_v1",
        "multi_turn_tool_use_quality_v1",
        "multi_turn_trajectory_quality_v1",
        "multi_turn_task_success_v1",
        "final_response_match_v2",
        "final_response_reference_free_v1",
        "final_response_quality_v1",
        "hallucination_v1",
        "tool_use_quality_v1",
        "gecko_text2image_v1",
        "gecko_text2video_v1",
        # v2/v3 metrics backed by Gemini 3.5 Flash.
        "general_quality_v2",
        "instruction_following_v2",
        "text_quality_v2",
        "grounding_v2",
        "hallucination_v2",
        "safety_v3",
        "multi_turn_general_quality_v2",
        "multi_turn_text_quality_v2",
        "tool_use_quality_v2",
        "final_response_quality_v2",
        "final_response_match_v3",
        "final_response_reference_free_v2",
        "gecko_text2image_v2",
        "gecko_text2video_v2",
        # Latest predefined metrics, backed by Gemini 4.
        "general_quality_v3",
        "instruction_following_v3",
        "text_quality_v3",
        "grounding_v3",
        "hallucination_v3",
        "safety_v4",
        "multi_turn_general_quality_v3",
        "multi_turn_text_quality_v3",
        "multi_turn_task_success_v2",
        "multi_turn_tool_use_quality_v2",
        "multi_turn_trajectory_quality_v3",
        "tool_use_quality_v3",
        "final_response_quality_v3",
        "final_response_match_v4",
        "final_response_reference_free_v3",
        "gecko_text2image_v3",
        "gecko_text2video_v3",
    }
)

# Maps the SDK-facing base metric name to the latest API spec name.
# RubricMetric properties and string names without a version (e.g.
# types.RubricMetric.GENERAL_QUALITY or "general_quality") resolve to these.
# Their judges are served on the us and eu multi-region endpoints; from other
# regions, set allow_cross_region_model to use the global endpoint, or pin an
# earlier version:
#   types.RubricMetric.GENERAL_QUALITY(version="v2")
METRIC_LATEST_SPEC_NAME: dict[str, str] = {
    "general_quality": "general_quality_v3",
    "instruction_following": "instruction_following_v3",
    "text_quality": "text_quality_v3",
    "grounding": "grounding_v3",
    "hallucination": "hallucination_v3",
    "safety": "safety_v4",
    "multi_turn_general_quality": "multi_turn_general_quality_v3",
    "multi_turn_text_quality": "multi_turn_text_quality_v3",
    "multi_turn_task_success": "multi_turn_task_success_v2",
    "multi_turn_tool_use_quality": "multi_turn_tool_use_quality_v2",
    "multi_turn_trajectory_quality": "multi_turn_trajectory_quality_v3",
    "tool_use_quality": "tool_use_quality_v3",
    "final_response_quality": "final_response_quality_v3",
    "final_response_match": "final_response_match_v4",
    "final_response_reference_free": "final_response_reference_free_v3",
    "gecko_text2image": "gecko_text2image_v3",
    "gecko_text2video": "gecko_text2video_v3",
}

SUPPORTED_VERTEX_MAAS_MODEL_PREFIXES = frozenset(
    {
        "meta/",  # Meta/Llama
        "deepseek-ai/",  # DeepSeek AI
        "qwen/",  # Qwen
        "openai/",  # OpenAI (GPT-OSS)
        "claude-",  # Anthropic (Claude)
        "mistral-",  # Mistral AI
        "jamba-",  # AI21 (Jamba)
    }
)
INTERMEDIATE_EVENTS = "intermediate_events"
RESPONSE = "response"
PROMPT = "prompt"
REFERENCE = "reference"
SESSION_INPUT = "session_inputs"
CONTEXT = "context"
CONTENT = "content"
PARTS = "parts"
USER_AUTHOR = "user"
MODEL_AUTHOR = "model"
AGENT_DATA = "agent_data"
INTERACTION_ID = "interaction_id"
STARTING_PROMPT = "starting_prompt"
CONVERSATION_PLAN = "conversation_plan"
HISTORY = "history"
CONVERSATION_HISTORY = "conversation_history"
DEFAULT_CANDIDATE_NAME = "candidate-1"

COMMON_DATASET_COLUMNS = frozenset(
    {
        INTERMEDIATE_EVENTS,
        PROMPT,
        REFERENCE,
        SESSION_INPUT,
        CONTEXT,
        HISTORY,
        CONVERSATION_HISTORY,
        STARTING_PROMPT,
        CONVERSATION_PLAN,
        AGENT_DATA,
        INTERACTION_ID,
    }
)

# HTTP status codes that are safe to retry with backoff.
RETRYABLE_STATUS_CODES = frozenset(
    {
        408,  # RequestTimeout (DEADLINE_EXCEEDED)
        409,  # Conflict / Aborted (ABORTED)
        429,  # TooManyRequests / ResourceExhausted (RESOURCE_EXHAUSTED)
        499,  # Client Closed Request (CANCELLED)
        500,  # InternalServerError (INTERNAL)
        502,  # BadGateway
        503,  # ServiceUnavailable (UNAVAILABLE)
        504,  # GatewayTimeout (DEADLINE_EXCEEDED)
        529,  # Overloaded
    }
)

# Summary metric keys of a Harbor run, after the "<candidate>/" prefix. The
# "harbor" value is the Harbor dataset metric object, for example
# {"mean": 0.5}, and "harbor_failed_items" is the number of failed tasks.
# Evaluation item results use the "harbor/<reward name>" metrics, or "harbor"
# for a task with no reward.
HARBOR_SUMMARY_METRIC = "harbor"
HARBOR_FAILED_ITEMS_SUMMARY_METRIC = "harbor_failed_items"
# The name that the evaluation result shows instead of "harbor".
HARBOR_RESULT_METRIC = "harbor_result"
# The built-in Harbor metric types. With one reward name, the dataset metric
# has one of these keys, unless a custom metric script computes it.
HARBOR_METRIC_TYPES = frozenset({"mean", "max", "min", "sum"})
