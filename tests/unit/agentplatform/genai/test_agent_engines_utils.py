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
"""Unit tests for Agent Engine and Runtime utility modules."""

import importlib.util
import sys
import types
import typing
from typing import Any
from unittest import mock

from agentplatform._genai import _runtimes_utils
from vertexai._genai import _agent_engines_utils
import pytest


class _FakeBaseAgent:
    """Stub BaseAgent class for testing optional google.adk imports."""


def _load_module_with_sys_modules(
    module: types.ModuleType,
    sys_modules_overrides: dict[str, Any],
) -> types.ModuleType:
    """Executes a fresh copy of `module` with patched `sys.modules`."""
    spec = importlib.util.find_spec(module.__name__)
    assert spec is not None and spec.loader is not None
    fresh_module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, sys_modules_overrides):
        spec.loader.exec_module(fresh_module)
    return fresh_module


def _contains_type_alias_argument(annotation: Any) -> bool:
    """Returns True if `TypeAlias` appears as a nested type argument."""
    type_alias = getattr(typing, "TypeAlias", None)
    if type_alias is None:
        return False
    for arg in typing.get_args(annotation):
        if arg is type_alias or _contains_type_alias_argument(arg):
            return True
    return False


@pytest.mark.parametrize(
    "module",
    [_agent_engines_utils, _runtimes_utils],
    ids=["vertexai_agent_engines_utils", "agentplatform_runtimes_utils"],
)
class TestAdkAgentTypeAnnotation:
    """Regression tests for Python 3.10 TypeAlias compatibility."""

    def test_loads_with_adk_installed_without_type_alias_argument(self, module):
        """Verifies ADKAgent binds BaseAgent without Optional[TypeAlias]."""
        fake_adk = types.ModuleType("google.adk")
        fake_adk_agents = types.ModuleType("google.adk.agents")
        fake_adk_agents.BaseAgent = _FakeBaseAgent  # type: ignore[attr-defined]
        fake_adk.agents = fake_adk_agents  # type: ignore[attr-defined]

        fresh = _load_module_with_sys_modules(
            module,
            {
                "google.adk": fake_adk,
                "google.adk.agents": fake_adk_agents,
            },
        )

        assert fresh.ADKAgent is _FakeBaseAgent
        assert fresh.__annotations__["ADKAgent"] is Any
        for name, annotation in fresh.__annotations__.items():
            assert not _contains_type_alias_argument(annotation), (
                f"{module.__name__}.{name} uses TypeAlias as a type argument: "
                f"{annotation!r}"
            )

    def test_falls_back_to_none_without_adk(self, module):
        """Verifies ADKAgent falls back to None when google.adk is absent."""
        fresh = _load_module_with_sys_modules(
            module,
            {
                "google.adk": None,
                "google.adk.agents": None,
            },
        )

        assert fresh.ADKAgent is None
