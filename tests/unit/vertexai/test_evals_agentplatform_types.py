# -*- coding: utf-8 -*-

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
"""Tests that `vertexai.types` metrics resolve in the `vertexai` evals client.

`vertexai.types` resolves to the agentplatform classes, so these objects reach
`vertexai._genai._evals_common` as agentplatform instances.
"""

import importlib.util
import json
from unittest import mock
import warnings

import vertexai
from vertexai._genai import _evals_common
from vertexai._genai import _evals_constant
from vertexai._genai import _evals_metric_loaders
from vertexai._genai import _transformers
from vertexai._genai import types as legacy_types
from vertexai._genai.types import common as legacy_common
from google.genai import types as genai_types
import pydantic
import pytest


@pytest.fixture(autouse=True)
def gcs_utils():
    _evals_metric_loaders.LazyLoadedPrebuiltMetric._cache.clear()
    with mock.patch.object(_evals_metric_loaders._gcs_utils, "GcsUtils") as gcs:
        yield gcs


def test_rubric_metric_resolves_to_predefined_spec_in_evaluation_run(gcs_utils):
    resolved = _evals_common._resolve_evaluation_run_metrics(
        [vertexai.types.RubricMetric.TOOL_USE_QUALITY(version="v2")], mock.Mock()
    )

    assert len(resolved) == 1
    assert isinstance(resolved[0], legacy_types.EvaluationRunMetric)
    assert resolved[0].metric == "tool_use_quality_v2"
    assert (
        resolved[0].metric_config.predefined_metric_spec.metric_spec_name
        == "tool_use_quality_v2"
    )
    gcs_utils.assert_not_called()


def test_rubric_metric_keeps_requested_version(gcs_utils):
    resolved = _evals_common._resolve_evaluation_run_metrics(
        [vertexai.types.RubricMetric.TOOL_USE_QUALITY(version="v1")], mock.Mock()
    )

    assert resolved[0].metric == "tool_use_quality_v1"
    gcs_utils.assert_not_called()


def test_rubric_metric_resolves_in_evaluate(gcs_utils):
    resolved = _evals_common._resolve_metrics(
        [vertexai.types.RubricMetric.TOOL_USE_QUALITY(version="v2")], mock.Mock()
    )

    assert len(resolved) == 1
    assert isinstance(resolved[0], legacy_types.Metric)
    assert resolved[0].name == "tool_use_quality_v2"
    gcs_utils.assert_not_called()


def test_llm_metric_resolves_in_evaluation_run():
    resolved = _evals_common._resolve_evaluation_run_metrics(
        [vertexai.types.LLMMetric(name="my_metric", prompt_template="Rate {response}")],
        mock.Mock(),
    )

    assert resolved[0].metric == "my_metric"
    assert resolved[0].metric_config is not None


def test_llm_metric_converts_to_legacy_class_in_evaluate():
    metric = vertexai.types.LLMMetric(
        name="my_metric", prompt_template="Rate {response}"
    )

    resolved = _evals_common._resolve_metrics([metric], mock.Mock())

    assert type(resolved[0]) is legacy_types.LLMMetric
    assert resolved[0].name == "my_metric"
    assert resolved[0].prompt_template == "Rate {response}"


def test_evaluation_run_metric_passes_through():
    metric = vertexai.types.EvaluationRunMetric(
        metric="my_metric",
        metric_config=vertexai.types.UnifiedMetric(
            predefined_metric_spec=genai_types.PredefinedMetricSpec(
                metric_spec_name="my_metric"
            )
        ),
    )

    resolved = _evals_common._resolve_evaluation_run_metrics([metric], mock.Mock())

    assert type(resolved[0]) is legacy_types.EvaluationRunMetric
    assert resolved[0].metric == "my_metric"


@pytest.mark.parametrize(
    "resolve",
    [
        _evals_common._resolve_evaluation_run_metrics,
        _evals_common._resolve_metrics,
    ],
)
def test_unsupported_metric_type_raises_type_error(resolve, gcs_utils):
    with pytest.raises(TypeError, match="Unsupported metric type"):
        resolve([object()], mock.Mock())
    gcs_utils.assert_not_called()


def test_legacy_metric_name_validation_lowercases_and_preserves_lowercase():
    upper_metric = legacy_types.Metric(name="UPPERCASEMetric")
    assert upper_metric.name == "uppercasemetric"

    lower_metric = legacy_types.Metric(name="already_lower")
    assert lower_metric.name == "already_lower"


def test_legacy_metric_empty_name_raises_value_error():
    with pytest.raises(ValueError, match="Metric name cannot be empty."):
        legacy_types.Metric(name="")
    with pytest.raises(ValueError, match="Metric name cannot be empty."):
        legacy_types.Metric(name=None)

    valid_metric = legacy_types.Metric(name="valid_metric")
    assert valid_metric.name == "valid_metric"


def test_legacy_common_types_import_emits_no_pydantic_212_deprecation():
    deprecated_warning = getattr(pydantic, "PydanticDeprecatedSince212", None)
    if deprecated_warning is not None:
        # Control: a classmethod after-validator must raise under this filter.
        with warnings.catch_warnings():
            warnings.simplefilter("error", deprecated_warning)
            with pytest.raises(deprecated_warning):
                pydantic.model_validator(mode="after")(
                    classmethod(lambda cls, model: model)
                )

    spec = legacy_common.__spec__
    assert spec is not None and spec.loader is not None
    isolated_module = importlib.util.module_from_spec(spec)
    with warnings.catch_warnings():
        if deprecated_warning is not None:
            warnings.simplefilter("error", deprecated_warning)
        spec.loader.exec_module(isolated_module)

    metric = isolated_module.Metric(name="TestMetric")
    assert metric.name == "testmetric"


def test_legacy_metric_validate_name_class_call():
    metric = legacy_types.Metric(name="initial")
    metric.name = "UPPERCASEMetric"
    result = legacy_types.Metric.validate_name(metric)
    assert result is metric
    assert result.name == "uppercasemetric"


def test_legacy_metric_validate_name_instance_call():
    metric = legacy_types.Metric(name="initial")
    metric.name = "MixedCaseMetric"
    result = metric.validate_name(metric)
    assert result is metric
    assert result.name == "mixedcasemetric"


def test_legacy_rubric_metric_overrides_bypass_shared_cache(gcs_utils):
    api_client = mock.Mock()
    # Warm the cache with an unparameterized metric (e.g. generate_rubrics).
    default_resolved = _evals_common._resolve_metrics(
        [vertexai.types.RubricMetric.GENERAL_QUALITY], api_client
    )[0]
    with_group = _evals_common._resolve_metrics(
        [
            vertexai.types.RubricMetric.GENERAL_QUALITY(
                rubric_group_name="custom_rubrics"
            )
        ],
        api_client,
    )[0]
    with_guidelines = _evals_common._resolve_metrics(
        [
            vertexai.types.RubricMetric.GENERAL_QUALITY(
                metric_spec_parameters={"guidelines": "Be concise."}
            )
        ],
        api_client,
    )[0]
    default_again = _evals_common._resolve_metrics(
        [vertexai.types.RubricMetric.GENERAL_QUALITY], api_client
    )[0]

    assert default_resolved.rubric_group_name is None
    assert default_resolved.metric_spec_parameters is None
    assert with_group.rubric_group_name == "custom_rubrics"
    assert with_guidelines.metric_spec_parameters == {"guidelines": "Be concise."}
    assert default_again.rubric_group_name is None
    assert default_again.metric_spec_parameters is None
    gcs_utils.assert_not_called()


def test_legacy_t_metrics_sends_rubric_group_key_and_preserves_params():
    params = {"guidelines": "Be concise."}
    metric = legacy_types.Metric(
        name="general_quality_v1",
        rubric_group_name="custom_rubrics",
        metric_spec_parameters=params,
    )

    payload = _transformers.t_metrics([metric])[0]

    assert payload["predefined_metric_spec"] == {
        "metric_spec_name": "general_quality_v1",
        "metric_spec_parameters": {
            "guidelines": "Be concise.",
            "rubric_group_key": "custom_rubrics",
        },
    }
    assert params == {"guidelines": "Be concise."}


def test_legacy_resolve_evaluation_run_metrics_forwards_params_and_rubric_group(
    gcs_utils,
):
    resolved = _evals_common._resolve_evaluation_run_metrics(
        [
            vertexai.types.RubricMetric.GENERAL_QUALITY(
                rubric_group_name="custom_rubrics"
            ),
            vertexai.types.RubricMetric.GENERAL_QUALITY(
                metric_spec_parameters={"guidelines": "Be concise."}
            ),
        ],
        mock.Mock(),
    )

    assert resolved[
        0
    ].metric_config.predefined_metric_spec.metric_spec_parameters == {
        "rubric_group_key": "custom_rubrics"
    }
    assert resolved[
        1
    ].metric_config.predefined_metric_spec.metric_spec_parameters == {
        "guidelines": "Be concise."
    }
    gcs_utils.assert_not_called()


def _mock_gcs_json_metric(gcs_utils, metric_dict):
    gcs_instance = gcs_utils.return_value
    gcs_instance.parse_gcs_path.side_effect = lambda uri: ("bucket", uri)
    gcs_instance.storage_client.bucket.return_value.blob.side_effect = (
        lambda path: mock.Mock(exists=mock.Mock(return_value=path.endswith(".json")))
    )
    gcs_instance.read_file_contents.return_value = json.dumps(metric_dict)
    return gcs_instance


def test_legacy_gcs_metric_caches_bare_and_bypasses_cache_for_overrides(gcs_utils):
    gcs_instance = _mock_gcs_json_metric(
        gcs_utils,
        {"name": "custom_gcs_metric", "prompt_template": "Rate {response}"},
    )
    api_client = mock.Mock()

    bare_first = _evals_metric_loaders.LazyLoadedPrebuiltMetric(
        name="custom_gcs_metric", version="v1"
    ).resolve(api_client=api_client)
    bare_cached = _evals_metric_loaders.LazyLoadedPrebuiltMetric(
        name="custom_gcs_metric", version="v1"
    ).resolve(api_client=api_client)
    with_override = _evals_metric_loaders.LazyLoadedPrebuiltMetric(
        name="custom_gcs_metric",
        version="v1",
        rubric_group_name="custom_rubrics",
    ).resolve(api_client=api_client)
    bare_after_override = _evals_metric_loaders.LazyLoadedPrebuiltMetric(
        name="custom_gcs_metric", version="v1"
    ).resolve(api_client=api_client)

    assert bare_first.name == "custom_gcs_metric"
    assert bare_first.rubric_group_name is None
    assert bare_cached is bare_first
    assert with_override.rubric_group_name == "custom_rubrics"
    assert bare_after_override is bare_first
    assert (
        _evals_metric_loaders.LazyLoadedPrebuiltMetric._cache["CUSTOM_GCS_METRIC@v1"]
        is bare_first
    )
    assert gcs_instance.read_file_contents.call_count == 2


def test_legacy_resolve_evaluation_run_metrics_non_predefined_gcs_metric(gcs_utils):
    _mock_gcs_json_metric(
        gcs_utils,
        {"name": "custom_gcs_metric", "prompt_template": "Rate {response}"},
    )
    metric = _evals_metric_loaders.LazyLoadedPrebuiltMetric(
        name="custom_gcs_metric", version="v1"
    )

    resolved = _evals_common._resolve_evaluation_run_metrics([metric], mock.Mock())

    assert len(resolved) == 1
    assert resolved[0].metric == "custom_gcs_metric"
    assert resolved[
        0
    ].metric_config.predefined_metric_spec == genai_types.PredefinedMetricSpec(
        metric_spec_name="custom_gcs_metric"
    )


def test_legacy_resolve_evaluation_run_metrics_string_rubric_metric(gcs_utils):
    expected_name = _evals_constant.METRIC_LATEST_SPEC_NAME["general_quality"]

    resolved = _evals_common._resolve_evaluation_run_metrics(
        ["general_quality"], mock.Mock()
    )

    assert len(resolved) == 1
    assert resolved[0].metric == expected_name
    assert (
        resolved[0].metric_config.predefined_metric_spec.metric_spec_name
        == expected_name
    )
    gcs_utils.assert_not_called()


@pytest.mark.parametrize(
    ("rubric_group_name", "metric_spec_parameters", "expected_params"),
    [
        ("custom_rubrics", None, {"rubric_group_key": "custom_rubrics"}),
        (
            "custom_rubrics",
            {"rubric_group_key": "explicit_snake"},
            {"rubric_group_key": "explicit_snake"},
        ),
        (
            "custom_rubrics",
            {"rubricGroupKey": "explicit_camel"},
            {"rubricGroupKey": "explicit_camel"},
        ),
        (None, None, None),
    ],
)
def test_legacy_t_metrics_rubric_group_key_variants(
    rubric_group_name, metric_spec_parameters, expected_params
):
    metric = legacy_types.Metric(
        name="general_quality_v1",
        rubric_group_name=rubric_group_name,
        metric_spec_parameters=metric_spec_parameters,
    )

    payload = _transformers.t_metrics([metric])[0]

    assert payload["predefined_metric_spec"] == {
        "metric_spec_name": "general_quality_v1",
        "metric_spec_parameters": expected_params,
    }
