# Copyright 2024 Google LLC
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
import asyncio
import base64
import contextlib
import importlib
import json
import os
import re
import sys
from typing import Optional
from unittest import mock
import uuid

import cloudpickle
from google import auth
from google.adk.artifacts.in_memory_artifact_service import (
    InMemoryArtifactService,
)
from google.adk.events.event import Event
from google.adk.events.event_actions import EventActions
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.sessions.base_session_service import BaseSessionService
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.api_core import exceptions as api_exceptions
from google.api_core import operation as ga_operation
from google.auth import credentials as auth_credentials
from google.auth.transport import mtls
from google.cloud import storage
from google.cloud import aiplatform
import vertexai
from google.cloud.aiplatform import base
from google.cloud.aiplatform import initializer
from google.cloud.aiplatform_v1 import types as aip_types
from google.cloud.aiplatform_v1.services import reasoning_engine_service
from vertexai import agent_engines
from vertexai.agent_engines import _agent_engines
from vertexai.agent_engines import _utils
from vertexai.agent_engines.templates import adk as adk_template
from google.genai import errors as genai_errors
from google.genai import types
import pytest
import requests


try:
    from google.adk.agents import llm_agent

    Agent = llm_agent.Agent
except ImportError:

    class Agent:
        def __init__(self, name: str, model: str):
            self.name = name
            self.model = model


_TEST_LOCATION = "us-central1"
_TEST_PROJECT = "test-project"
_TEST_PROJECT_ID = "test-project-id"
_TEST_PROJECT_NUMBER = "123456789"
_TEST_API_KEY = "test-api-key"
_TEST_MODEL = "gemini-2.0-flash"
_TEST_USER_ID = "test_user_id"
_TEST_AGENT_NAME = "test_agent"
_TEST_AGENT = Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
_TEST_SESSION_EVENTS = [
    {
        "author": "user",
        "content": {
            "parts": [
                {
                    "text": "What is the exchange rate from US dollars to "
                    "Swedish krona on 2025-09-25?"
                }
            ],
            "role": "user",
        },
        "id": "8967297909049524224",
        "invocationId": "e-308f65d7-a99f-41e3-b80d-40feb5f1b065",
        "timestamp": 1765832134.629513,
    },
    {
        "author": "currency_exchange_agent",
        "content": {
            "parts": [
                {
                    "functionCall": {
                        "args": {
                            "currency_date": "2025-09-25",
                            "currency_from": "USD",
                            "currency_to": "SEK",
                        },
                        "id": "adk-136738ad-9e57-4cfb-8e23-b0f3e50a37d7",
                        "name": "get_exchange_rate",
                    }
                }
            ],
            "role": "model",
        },
        "id": "3155402589927899136",
        "invocationId": "e-308f65d7-a99f-41e3-b80d-40feb5f1b065",
        "timestamp": 1765832134.723713,
    },
    {
        "author": "currency_exchange_agent",
        "content": {
            "parts": [
                {
                    "functionResponse": {
                        "id": "adk-136738ad-9e57-4cfb-8e23-b0f3e50a37d7",
                        "name": "get_exchange_rate",
                        "response": {
                            "amount": 1,
                            "base": "USD",
                            "date": "2025-09-25",
                            "rates": {"SEK": 9.4118},
                        },
                    }
                }
            ],
            "role": "user",
        },
        "id": "1678221912150376448",
        "invocationId": "e-308f65d7-a99f-41e3-b80d-40feb5f1b065",
        "timestamp": 1765832135.764961,
    },
    {
        "author": "currency_exchange_agent",
        "content": {
            "parts": [
                {
                    "text": "The exchange rate from US dollars to Swedish "
                    "krona on 2025-09-25 is 1 USD to 9.4118 SEK."
                }
            ],
            "role": "model",
        },
        "id": "2470855446567583744",
        "invocationId": "e-308f65d7-a99f-41e3-b80d-40feb5f1b065",
        "timestamp": 1765832135.853299,
    },
]
_TEST_SESSION = {
    "id": "ca18c25a-644b-4e13-9b24-78c150ec3eb9",
    "app_name": "default_app_name",
    "user_id": _TEST_USER_ID,
    "events": [
        {
            "author": "user",
            "content": {
                "parts": [{"text": "My cat's name is Garfield"}],
                "role": "user",
            },
        },
        {
            "author": "my_personal_agent",
            "content": {
                "parts": [{"text": "Okay, good to know!"}],
                "role": "model",
            },
        },
    ],
}
_TEST_SEARCH_MEMORY_QUERY = "What is my cat's name"
_TEST_RUN_CONFIG = {
    "save_input_blobs_as_artifacts": False,
    "support_cfc": False,
    "streaming_mode": "sse",
    "max_llm_calls": 500,
}
_TEST_STAGING_BUCKET = "gs://test-bucket"
_TEST_CREDENTIALS = mock.Mock(spec=auth_credentials.AnonymousCredentials())
_TEST_PARENT = f"projects/{_TEST_PROJECT}/locations/{_TEST_LOCATION}"
_TEST_RESOURCE_ID = "1028944691210842416"
_TEST_AGENT_ENGINE_RESOURCE_NAME = (
    f"{_TEST_PARENT}/reasoningEngines/{_TEST_RESOURCE_ID}"
)
_TEST_AGENT_ENGINE_DISPLAY_NAME = "Agent Engine Display Name"
_TEST_GCS_DIR_NAME = _agent_engines._DEFAULT_GCS_DIR_NAME
_TEST_BLOB_FILENAME = _agent_engines._BLOB_FILENAME
_TEST_REQUIREMENTS_FILE = _agent_engines._REQUIREMENTS_FILE
_TEST_EXTRA_PACKAGES_FILE = _agent_engines._EXTRA_PACKAGES_FILE
_TEST_AGENT_ENGINE_GCS_URI = "{}/{}/{}".format(
    _TEST_STAGING_BUCKET,
    _TEST_GCS_DIR_NAME,
    _TEST_BLOB_FILENAME,
)
_TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI = "{}/{}/{}".format(
    _TEST_STAGING_BUCKET,
    _TEST_GCS_DIR_NAME,
    _TEST_EXTRA_PACKAGES_FILE,
)
_TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI = "{}/{}/{}".format(
    _TEST_STAGING_BUCKET,
    _TEST_GCS_DIR_NAME,
    _TEST_REQUIREMENTS_FILE,
)
_TEST_AGENT_ENGINE_PACKAGE_SPEC = aip_types.ReasoningEngineSpec.PackageSpec(
    python_version=f"{sys.version_info.major}.{sys.version_info.minor}",
    pickle_object_gcs_uri=_TEST_AGENT_ENGINE_GCS_URI,
    dependency_files_gcs_uri=_TEST_AGENT_ENGINE_DEPENDENCY_FILES_GCS_URI,
    requirements_gcs_uri=_TEST_AGENT_ENGINE_REQUIREMENTS_GCS_URI,
)
_ADK_AGENT_FRAMEWORK = adk_template.AdkApp.agent_framework
_TEST_AGENT_ENGINE_OBJ = aip_types.ReasoningEngine(
    name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
    display_name=_TEST_AGENT_ENGINE_DISPLAY_NAME,
    spec=aip_types.ReasoningEngineSpec(
        package_spec=_TEST_AGENT_ENGINE_PACKAGE_SPEC,
        agent_framework=_ADK_AGENT_FRAMEWORK,
    ),
)

GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY = (
    "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"
)


@pytest.fixture(scope="module")
def google_auth_mock():
    with mock.patch.object(auth, "default") as google_auth_mock:
        credentials_mock = mock.Mock()
        credentials_mock.with_quota_project.return_value = None
        google_auth_mock.return_value = (
            credentials_mock,
            _TEST_PROJECT,
        )
        yield google_auth_mock


@pytest.fixture
def vertexai_init_mock():
    with mock.patch.object(vertexai, "init") as vertexai_init_mock:
        yield vertexai_init_mock


@pytest.fixture
def otlp_span_exporter_mock():
    with mock.patch(
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter"
    ) as otlp_span_exporter_mock:
        yield otlp_span_exporter_mock


@pytest.fixture
def tracer_provider_mock():
    import opentelemetry.sdk.trace

    with mock.patch.object(
        opentelemetry.sdk.trace, "TracerProvider"
    ) as tracer_provider_mock:
        yield tracer_provider_mock


@pytest.fixture
def trace_provider_force_flush_mock():
    import opentelemetry.trace
    import opentelemetry.sdk.trace

    with mock.patch.object(
        opentelemetry.trace, "get_tracer_provider"
    ) as get_tracer_provider_mock:
        get_tracer_provider_mock.return_value = mock.Mock(
            spec=opentelemetry.sdk.trace.TracerProvider()
        )
        yield get_tracer_provider_mock.return_value.force_flush


@pytest.fixture
def logger_provider_force_flush_mock():
    import opentelemetry._logs
    import opentelemetry.sdk._logs

    with mock.patch.object(
        opentelemetry._logs, "get_logger_provider"
    ) as get_logger_provider_mock:
        get_logger_provider_mock.return_value = mock.Mock(
            spec=opentelemetry.sdk._logs.LoggerProvider()
        )
        yield get_logger_provider_mock.return_value.force_flush


@pytest.fixture
def default_instrumentor_builder_mock():
    with mock.patch(
        "google.cloud.aiplatform.vertexai.agent_engines.templates.adk._default_instrumentor_builder"
    ) as default_instrumentor_builder_mock:
        yield default_instrumentor_builder_mock


@pytest.fixture
def simple_span_processor_mock():
    with mock.patch(
        "opentelemetry.sdk.trace.export.SimpleSpanProcessor"
    ) as simple_span_processor_mock:
        yield simple_span_processor_mock


@pytest.fixture
def adk_version_mock():
    with mock.patch(
        "google.cloud.aiplatform.vertexai.agent_engines.templates.adk.get_adk_version"
    ) as adk_version_mock:
        yield adk_version_mock


@pytest.fixture
def is_version_sufficient_mock():
    with mock.patch(
        "google.cloud.aiplatform.vertexai.agent_engines.templates.adk.is_version_sufficient"
    ) as is_version_sufficient_mock:
        is_version_sufficient_mock.return_value = True


@pytest.fixture
def get_project_id_mock():
    with mock.patch(
        "google.cloud.aiplatform.aiplatform.utils.resource_manager_utils.get_project_id"
    ) as get_project_id_mock:
        get_project_id_mock.return_value = _TEST_PROJECT_ID
        yield get_project_id_mock


@pytest.fixture
def warn_if_telemetry_api_disabled_mock():
    with mock.patch(
        "google.cloud.aiplatform.vertexai.agent_engines.templates.adk._warn_if_telemetry_api_disabled"
    ) as warn_if_telemetry_api_disabled_mock:
        yield warn_if_telemetry_api_disabled_mock


class _MockRunner:
    def run(self, *args, **kwargs):
        from google.adk.events import event

        yield event.Event(
            **{
                "author": "currency_exchange_agent",
                "content": {
                    "parts": [
                        {
                            "thought_signature": b"test_signature",
                            "function_call": {
                                "args": {
                                    "currency_date": "2025-04-03",
                                    "currency_from": "USD",
                                    "currency_to": "SEK",
                                },
                                "id": "af-c5a57692-9177-4091-a3df-098f834ee849",
                                "name": "get_exchange_rate",
                            },
                        }
                    ],
                    "role": "model",
                },
                "id": "9aaItGK9",
                "invocation_id": "e-6543c213-6417-484b-9551-b67915d1d5f7",
            }
        )

    async def run_async(self, *args, **kwargs):
        from google.adk.events import event

        yield event.Event(
            **{
                "author": "currency_exchange_agent",
                "content": {
                    "parts": [
                        {
                            "thought_signature": b"test_signature",
                            "function_call": {
                                "args": {
                                    "currency_date": "2025-04-03",
                                    "currency_from": "USD",
                                    "currency_to": "SEK",
                                },
                                "id": "af-c5a57692-9177-4091-a3df-098f834ee849",
                                "name": "get_exchange_rate",
                            },
                        }
                    ],
                    "role": "model",
                },
                "id": "9aaItGK9",
                "invocation_id": "e-6543c213-6417-484b-9551-b67915d1d5f7",
            }
        )


class _SessionReadingRunner:
    """Records which events the session holds when the run starts."""

    def __init__(self, session_service, app_name):
        self._session_service = session_service
        self._app_name = app_name
        self.seen_event_ids = None

    async def run_async(self, *, user_id, session_id, **kwargs):
        session = await self._session_service.get_session(
            app_name=self._app_name, user_id=user_id, session_id=session_id
        )
        self.seen_event_ids = [event.id for event in session.events]
        async for event in _MockRunner().run_async():
            yield event


class _SessionStateCapturingPlugin(BasePlugin):
    """Captures session state on user message and short-circuits the run."""

    def __init__(self):
        super().__init__(name="session_state_capturing_plugin")
        self.user_message_session_states = []

    async def on_user_message_callback(
        self, *, invocation_context, user_message
    ):
        del user_message
        self.user_message_session_states.append(
            dict(invocation_context.session.state)
        )
        return None

    async def before_run_callback(self, *, invocation_context):
        del invocation_context
        return types.Content(
            role="model",
            parts=[types.Part(text="Sweden")],
        )


@pytest.mark.usefixtures("google_auth_mock")
class TestAdkApp:
    def test_adk_version(self):
        with mock.patch(
            "google.cloud.aiplatform.vertexai.agent_engines.templates.adk.get_adk_version",
            return_value="0.5.0",
        ):
            with pytest.raises(
                ValueError,
                match=(
                    "Unsupported google-adk version: 0.5.0, please use"
                    " google-adk>=1.5.0 for AdkApp deployment on Agent Engine."
                ),
            ):
                agent_engines.AdkApp(agent=_TEST_AGENT)

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(vertexai)
        vertexai.init(project=_TEST_PROJECT, location=_TEST_LOCATION)

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    def test_initialization(self):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("project") == _TEST_PROJECT
        assert app._tmpl_attrs.get("location") == _TEST_LOCATION
        assert app._tmpl_attrs.get("runner") is None

    def test_set_up(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        assert app._tmpl_attrs.get("runner") is not None

    def test_clone(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert app._tmpl_attrs.get("runner") is not None
        app_clone = app.clone()
        assert app._tmpl_attrs.get("runner") is not None
        assert app_clone._tmpl_attrs.get("runner") is None
        app_clone.set_up()
        assert app_clone._tmpl_attrs.get("runner") is not None

    def test_register_operations(self):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        for operations in app.register_operations().values():
            for operation in operations:
                assert operation in dir(app)

    def test_stream_query(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        events = list(
            app.stream_query(
                user_id=_TEST_USER_ID,
                message="test message",
            )
        )
        assert len(events) == 1

    def test_stream_query_with_content(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        events = list(
            app.stream_query(
                user_id=_TEST_USER_ID,
                message=types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            text="test message with content",
                        )
                    ],
                ).model_dump(),
            )
        )
        assert len(events) == 1

    @pytest.mark.asyncio
    async def test_async_stream_query(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        events = []
        async for event in app.async_stream_query(
            user_id=_TEST_USER_ID,
            message="test message",
        ):
            events.append(event)
        assert len(events) == 1

    @pytest.mark.asyncio
    async def test_async_stream_query_replays_session_events_then_deletes_session(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        runner = _SessionReadingRunner(
            app._tmpl_attrs["session_service"], app._app_name()
        )
        app._tmpl_attrs["runner"] = runner
        events = [
            event
            async for event in app.async_stream_query(
                user_id=_TEST_USER_ID,
                session_events=_TEST_SESSION_EVENTS,
                message="on the day after that?",
            )
        ]
        assert len(events) == 1
        assert runner.seen_event_ids == [e["id"] for e in _TEST_SESSION_EVENTS]
        assert not app.list_sessions(user_id=_TEST_USER_ID).sessions

    @pytest.mark.asyncio
    async def test_async_stream_query_deletes_session_when_replay_fails(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        with pytest.raises(ValueError):
            async for _ in app.async_stream_query(
                user_id=_TEST_USER_ID,
                session_events=[123],
                message="test message",
            ):
                pass
        assert not app.list_sessions(user_id=_TEST_USER_ID).sessions

    @pytest.mark.asyncio
    async def test_async_stream_query_keeps_session_without_session_events(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        async for _ in app.async_stream_query(
            user_id=_TEST_USER_ID,
            message="test message",
        ):
            pass
        assert len(app.list_sessions(user_id=_TEST_USER_ID).sessions) == 1

    @pytest.mark.asyncio
    async def test_async_stream_query_warns_when_session_delete_fails(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        with mock.patch.object(
            app._tmpl_attrs["session_service"],
            "delete_session",
            side_effect=RuntimeError("delete failed"),
        ), mock.patch.object(adk_template, "_warn") as warn_mock:
            events = [
                event
                async for event in app.async_stream_query(
                    user_id=_TEST_USER_ID,
                    session_events=[],
                    message="test message",
                )
            ]
        assert len(events) == 1
        warn_mock.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_stream_query_passes_run_config(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        runner_kwargs = {}

        async def run_async(**kwargs):
            runner_kwargs.update(kwargs)
            async for event in _MockRunner().run_async():
                yield event

        app._tmpl_attrs["runner"] = mock.Mock(run_async=run_async)
        events = [
            event
            async for event in app.async_stream_query(
                user_id=_TEST_USER_ID,
                message="test message",
                run_config={"max_llm_calls": 5},
            )
        ]
        assert len(events) == 1
        assert runner_kwargs["run_config"].max_llm_calls == 5

    def test_set_up_runner_auto_create_session_enabled(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        """The main runner opts into auto-creating missing sessions (b/537477760)."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert app._tmpl_attrs.get("runner").auto_create_session is True

    @pytest.mark.asyncio
    async def test_runner_auto_creates_missing_session(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        from google.adk.runners import Runner

        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert app._tmpl_attrs.get("runner").auto_create_session is True

        app_name = app._tmpl_attrs.get("app_name")
        session_service = InMemorySessionService()
        runner = Runner(
            agent=_TEST_AGENT,
            app_name=app_name,
            session_service=session_service,
            auto_create_session=app._tmpl_attrs.get("runner").auto_create_session,
        )
        missing_session_id = "0000000000000000000"

        # Sanity: the session does not exist yet.
        assert (
            await session_service.get_session(
                app_name=app_name,
                user_id=_TEST_USER_ID,
                session_id=missing_session_id,
            )
            is None
        )

        session = await runner._get_or_create_session(
            user_id=_TEST_USER_ID,
            session_id=missing_session_id,
        )

        assert session is not None
        assert session.id == missing_session_id
        assert (
            await session_service.get_session(
                app_name=app_name,
                user_id=_TEST_USER_ID,
                session_id=missing_session_id,
            )
            is not None
        )

    @pytest.mark.asyncio
    @mock.patch.dict(
        os.environ,
        {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
    )
    async def test_async_stream_query_force_flush_otel(
        self,
        trace_provider_force_flush_mock: mock.Mock,
        logger_provider_force_flush_mock: mock.Mock,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        async for _ in app.async_stream_query(
            user_id=_TEST_USER_ID,
            message="test message",
        ):
            pass

        trace_provider_force_flush_mock.assert_called_once()
        logger_provider_force_flush_mock.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_stream_query_with_content(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        events = []
        async for event in app.async_stream_query(
            user_id=_TEST_USER_ID,
            message=types.Content(
                role="user",
                parts=[
                    types.Part(
                        text="test message with content",
                    )
                ],
            ).model_dump(),
        ):
            events.append(event)
        assert len(events) == 1

    @pytest.mark.asyncio
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock", "get_project_id_mock"
    )
    async def test_async_stream_query_with_multimodal_content(self):
        """Tests async_stream_query with a multimodal Content dictionary."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        runner_kwargs = {}

        async def run_async(**kwargs):
            runner_kwargs.update(kwargs)
            async for event in _MockRunner().run_async():
                yield event

        app._tmpl_attrs["runner"] = mock.Mock(run_async=run_async)
        video_message = {
            "role": "user",
            "parts": [
                {
                    "file_data": {
                        "file_uri": (
                            "gs://cloud-samples-data/generative-ai/video/pixel8.mp4"
                        ),
                        "mime_type": "video/mp4",
                    },
                },
                {
                    "text": "Describe the attached media in 5 words!",
                },
            ],
        }
        events = []
        async for event in app.async_stream_query(
            user_id=_TEST_USER_ID,
            message=video_message,
        ):
            events.append(event)
        assert len(events) == 1
        expected_content = types.Content(
            role="user",
            parts=[
                types.Part(
                    file_data=types.FileData(
                        file_uri=(
                            "gs://cloud-samples-data/generative-ai/video/pixel8.mp4"
                        ),
                        mime_type="video/mp4",
                    ),
                ),
                types.Part(
                    text="Describe the attached media in 5 words!",
                ),
            ],
        )
        assert runner_kwargs["new_message"] == expected_content

        # Also verify the REST / requests JSON payload round-trips through
        # StreamQueryReasoningEngineRequest into async_stream_query.
        rest_request = aip_types.StreamQueryReasoningEngineRequest.from_json(
            json.dumps({
                "class_method": "async_stream_query",
                "input": {
                    "user_id": _TEST_USER_ID,
                    "message": video_message,
                },
            })
        )
        assert rest_request.class_method == "async_stream_query"
        runner_kwargs.clear()
        rest_events = [
            event
            async for event in getattr(app, rest_request.class_method)(
                **_utils.to_dict(rest_request)["input"]
            )
        ]
        assert len(rest_events) == 1
        assert runner_kwargs["new_message"] == expected_content

    @pytest.mark.asyncio
    async def test_streaming_agent_run_with_events(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        app._tmpl_attrs["in_memory_runner"] = _MockRunner()
        request_json = json.dumps(
            {
                "authorizations": {
                    "test_user_id1": {"access_token": "test_access_token"},
                    "test_user_id2": {"accessToken": "test-access-token"},
                },
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
            }
        )
        events = []
        async for event in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            events.append(event)
        assert len(events) == 1

    @pytest.mark.asyncio
    async def test_streaming_agent_run_with_events_existing_session(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()

        # Pre-create a session in the real in-memory session service
        await app.async_create_session(
            user_id=_TEST_USER_ID, session_id="test_session_id"
        )

        # Mock the main runner
        runner_mock = mock.Mock()

        # Define an async generator for run_async mock return value
        async def mock_run_async(*args, **kwargs):
            from google.adk.events import event

            yield event.Event(
                **{
                    "author": "currency_exchange_agent",
                    "content": {
                        "parts": [{"text": "Sweden"}],
                        "role": "model",
                    },
                    "id": "9aaItGK9",
                    "invocation_id": "e-6543c213-6417-484b-9551-b67915d1d5f7",
                }
            )

        spy = mock.MagicMock(side_effect=mock_run_async)
        runner_mock.run_async = spy
        app._tmpl_attrs["runner"] = runner_mock

        request_json = json.dumps(
            {
                "authorizations": {
                    "test_user_id1": {"access_token": "test_access_token"},
                },
                "user_id": _TEST_USER_ID,
                "session_id": "test_session_id",
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
            }
        )

        events = []
        async for event in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            events.append(event)

        assert len(events) == 1

        # Assert that run_async was called with the expected state_delta!
        spy.assert_called_once_with(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
            new_message=mock.ANY,
            state_delta={"temp:test_user_id1": "test_access_token"},
            run_config=None,
        )

    @pytest.mark.asyncio
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_fallback_session_preserves_upstream_session_id(
        self,
    ):
        """Seeds agent_engine:upstream_session_id in session.state on fallback."""
        plugin = _SessionStateCapturingPlugin()
        app = agent_engines.AdkApp(agent=_TEST_AGENT, plugins=[plugin])
        app.set_up()

        real_runner = app._tmpl_attrs[  # pylint: disable=protected-access
            "runner"
        ]
        run_async_spy = mock.MagicMock(wraps=real_runner.run_async)
        real_runner.run_async = run_async_spy

        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "session_id": "ge_originating_session_123",
                "message": {
                    "parts": [
                        {"text": "What is the exchange rate from USD to SEK?"}
                    ],
                    "role": "user",
                },
            }
        )

        events = []
        async for event in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            events.append(event)

        assert len(events) == 1
        run_async_spy.assert_called_once()
        created_session_id = run_async_spy.call_args.kwargs["session_id"]
        assert created_session_id != "ge_originating_session_123"
        assert run_async_spy.call_args.kwargs["state_delta"] is None
        assert plugin.user_message_session_states == [
            {"agent_engine:upstream_session_id": "ge_originating_session_123"}
        ]
        session = await app.async_get_session(
            user_id=_TEST_USER_ID,
            session_id=created_session_id,
        )
        assert session.state == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }

    @pytest.mark.asyncio
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_fallback_session_with_authorizations(
        self,
    ):
        """Persists upstream_session_id in session.state while keeping tokens temp."""
        plugin = _SessionStateCapturingPlugin()
        app = agent_engines.AdkApp(agent=_TEST_AGENT, plugins=[plugin])
        app.set_up()

        session_service = app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ]
        create_session_spy = mock.AsyncMock(
            wraps=session_service.create_session
        )
        session_service.create_session = create_session_spy

        real_runner = app._tmpl_attrs[  # pylint: disable=protected-access
            "runner"
        ]
        run_async_spy = mock.MagicMock(wraps=real_runner.run_async)
        real_runner.run_async = run_async_spy

        request_json = json.dumps(
            {
                "authorizations": {
                    "test_user_id1": {"access_token": "test_access_token"},
                },
                "user_id": _TEST_USER_ID,
                "session_id": "ge_originating_session_123",
                "message": {
                    "parts": [
                        {"text": "What is the exchange rate from USD to SEK?"}
                    ],
                    "role": "user",
                },
            }
        )

        events = []
        async for event in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            events.append(event)

        assert len(events) == 1
        create_session_spy.assert_called_once()
        assert create_session_spy.call_args.kwargs.get("state") == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }
        run_async_spy.assert_called_once()
        created_session_id = run_async_spy.call_args.kwargs["session_id"]
        assert created_session_id != "ge_originating_session_123"
        assert run_async_spy.call_args.kwargs["state_delta"] == {
            "temp:test_user_id1": "test_access_token"
        }
        assert plugin.user_message_session_states == [
            {"agent_engine:upstream_session_id": "ge_originating_session_123"}
        ]
        session = await app.async_get_session(
            user_id=_TEST_USER_ID,
            session_id=created_session_id,
        )
        assert session.state == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }
        assert "test_access_token" not in json.dumps(session.state)

    @pytest.mark.asyncio
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_existing_session_omits_upstream_session_id(
        self,
    ):
        """Does not add agent_engine:upstream_session_id when get_session succeeds."""
        plugin = _SessionStateCapturingPlugin()
        app = agent_engines.AdkApp(agent=_TEST_AGENT, plugins=[plugin])
        app.set_up()

        await app.async_create_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )

        real_runner = app._tmpl_attrs[  # pylint: disable=protected-access
            "runner"
        ]
        run_async_spy = mock.MagicMock(wraps=real_runner.run_async)
        real_runner.run_async = run_async_spy

        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "session_id": "test_session_id",
                "message": {
                    "parts": [
                        {"text": "What is the exchange rate from USD to SEK?"}
                    ],
                    "role": "user",
                },
            }
        )

        events = []
        async for event in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            events.append(event)

        assert len(events) == 1
        run_async_spy.assert_called_once()
        assert run_async_spy.call_args.kwargs["session_id"] == "test_session_id"
        assert run_async_spy.call_args.kwargs["state_delta"] is None
        assert plugin.user_message_session_states == [{}]
        session = await app.async_get_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )
        assert "agent_engine:upstream_session_id" not in session.state
        assert not session.state

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "status_code,status_name",
        [
            (401, "UNAUTHENTICATED"),
            (403, "PERMISSION_DENIED"),
            (429, "RESOURCE_EXHAUSTED"),
        ],
    )
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_reraises_non_fallback_client_error(
        self,
        status_code: int,
        status_name: str,
    ):
        """Re-raises 401/403/429 ClientError from get_session without fallback."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()

        error = genai_errors.ClientError(
            status_code,
            {
                "error": {
                    "code": status_code,
                    "message": "Session request rejected.",
                    "status": status_name,
                }
            },
        )
        session_service = app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ]
        session_service.get_session = mock.AsyncMock(side_effect=error)
        create_session_spy = mock.AsyncMock(
            wraps=session_service.create_session
        )
        session_service.create_session = create_session_spy

        mock_runner = _MockRunner()
        run_async_spy = mock.MagicMock(wraps=mock_runner.run_async)
        mock_runner.run_async = run_async_spy
        app._tmpl_attrs["runner"] = (  # pylint: disable=protected-access
            mock_runner
        )

        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "session_id": "test_session_id",
                "message": {
                    "parts": [
                        {"text": "What is the exchange rate from USD to SEK?"}
                    ],
                    "role": "user",
                },
            }
        )

        with pytest.raises(genai_errors.ClientError) as exc_info:
            async for _ in app.streaming_agent_run_with_events(
                request_json=request_json,
            ):
                pass
        assert exc_info.value is error
        create_session_spy.assert_not_called()
        run_async_spy.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "status_code,status_name",
        [
            (400, "INVALID_ARGUMENT"),
            (404, "NOT_FOUND"),
        ],
    )
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_fallback_on_400_and_404_client_error(
        self,
        status_code: int,
        status_name: str,
    ):
        """Falls back to creating a new session on 400/404 ClientError."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()

        error = genai_errors.ClientError(
            status_code,
            {
                "error": {
                    "code": status_code,
                    "message": "Session not found or invalid.",
                    "status": status_name,
                }
            },
        )
        session_service = app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ]
        session_service.get_session = mock.AsyncMock(side_effect=error)
        create_session_spy = mock.AsyncMock(
            wraps=session_service.create_session
        )
        session_service.create_session = create_session_spy

        mock_runner = _MockRunner()
        run_async_spy = mock.MagicMock(wraps=mock_runner.run_async)
        mock_runner.run_async = run_async_spy
        app._tmpl_attrs["runner"] = (  # pylint: disable=protected-access
            mock_runner
        )

        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "session_id": "ge_originating_session_123",
                "message": {
                    "parts": [
                        {"text": "What is the exchange rate from USD to SEK?"}
                    ],
                    "role": "user",
                },
            }
        )

        events = []
        async for event in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            events.append(event)

        assert len(events) == 1
        create_session_spy.assert_called_once()
        assert create_session_spy.call_args.kwargs.get("state") == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }
        run_async_spy.assert_called_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "status_code,status_name",
        [
            (400, "INVALID_ARGUMENT"),
            (403, "PERMISSION_DENIED"),
            (404, "NOT_FOUND"),
        ],
    )
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_reraises_save_artifacts_client_error(
        self,
        status_code: int,
        status_name: str,
    ):
        """Propagates ClientError from _save_artifacts on an existing session."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()

        await app.async_create_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )

        error = genai_errors.ClientError(
            status_code,
            {
                "error": {
                    "code": status_code,
                    "message": "Artifact save failed.",
                    "status": status_name,
                }
            },
        )
        artifact_service_mock = mock.Mock()
        artifact_service_mock.save_artifact = mock.AsyncMock(side_effect=error)
        app._tmpl_attrs[  # pylint: disable=protected-access
            "artifact_service"
        ] = artifact_service_mock

        session_service = app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ]
        create_session_spy = mock.AsyncMock(
            wraps=session_service.create_session
        )
        session_service.create_session = create_session_spy

        mock_runner = _MockRunner()
        run_async_spy = mock.MagicMock(wraps=mock_runner.run_async)
        mock_runner.run_async = run_async_spy
        app._tmpl_attrs["runner"] = (  # pylint: disable=protected-access
            mock_runner
        )

        request_json = json.dumps(
            {
                "artifacts": [
                    {
                        "file_name": "test_file_name",
                        "versions": [
                            {
                                "version": "v1",
                                "data": {
                                    "inline_data": {
                                        "data": "djFkYXRh",
                                        "mime_type": "text/plain",
                                    }
                                },
                            }
                        ],
                    }
                ],
                "user_id": _TEST_USER_ID,
                "session_id": "test_session_id",
                "message": {
                    "parts": [
                        {"text": "What is the exchange rate from USD to SEK?"}
                    ],
                    "role": "user",
                },
            }
        )

        with pytest.raises(genai_errors.ClientError) as exc_info:
            async for _ in app.streaming_agent_run_with_events(
                request_json=request_json,
            ):
                pass
        assert exc_info.value is error
        create_session_spy.assert_not_called()
        run_async_spy.assert_not_called()

    @pytest.mark.parametrize("version", [0, 1, "v1"])
    def test_artifact_version_dump_includes_version(self, version):
        # pylint: disable=protected-access
        part = types.Part(text="hello")
        artifact_version = adk_template._ArtifactVersion(
            version=version,
            data=part,
        )
        assert artifact_version.dump() == {"version": version, "data": part}

    def test_artifact_version_dump_omits_none_version(self):
        # pylint: disable=protected-access
        part = types.Part(text="hello")
        artifact_version = adk_template._ArtifactVersion(
            version=None,
            data=part,
        )
        assert artifact_version.dump() == {"data": part}

    @pytest.mark.asyncio
    async def test_convert_response_events_preserves_zero_version(self):
        """Keeps artifact version 0 when converting response events."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        part_v0 = types.Part(text="v0")
        part_v1 = types.Part(text="v1")
        saved_v0 = await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            artifact=part_v0,
        )
        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            artifact=part_v1,
        )
        assert saved_v0 == 0
        event = Event(
            author="model",
            invocation_id="inv-1",
            actions=EventActions(artifact_delta={"note.txt": saved_v0}),
        )
        response = await app._convert_response_events(
            user_id=_TEST_USER_ID,
            session_id="session-1",
            events=[event],
            artifact_service=artifact_service,
        )
        assert response["artifacts"] == [
            {
                "file_name": "note.txt",
                "versions": [{"version": 0, "data": part_v0}],
            }
        ]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_sorts_dumped_versions_ascending(self):
        """Saves dumped artifact versions [1, 0] in ascending order."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        part_v0 = types.Part(text="v0")
        part_v1 = types.Part(text="v1")
        dumped = adk_template._Artifact(
            file_name="note.txt",
            versions=[
                adk_template._ArtifactVersion(version=1, data=part_v1),
                adk_template._ArtifactVersion(version=0, data=part_v0),
            ],
        ).dump()
        request = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[dumped],
        )
        artifact_service = InMemoryArtifactService()
        await app._save_artifacts("session-1", artifact_service, request)
        loaded_v0 = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            version=0,
        )
        loaded_v1 = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            version=1,
        )
        loaded_v2 = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            version=2,
        )
        assert loaded_v0 == part_v0
        assert loaded_v1 == part_v1
        assert loaded_v2 is None

    @pytest.mark.asyncio
    @mock.patch.dict(os.environ)
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_with_events_deduplicates_artifacts(
        self,
    ):
        """Deduplicates cumulative session artifacts across turns."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        app.set_up()
        await app.async_create_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )

        class _CountingArtifactService(InMemoryArtifactService):
            save_calls: int = 0
            load_calls: int = 0

            async def save_artifact(self, **kwargs):
                self.save_calls += 1
                return await super().save_artifact(**kwargs)

            async def load_artifact(self, **kwargs):
                self.load_calls += 1
                return await super().load_artifact(**kwargs)

        artifact_service = _CountingArtifactService()
        app._tmpl_attrs["artifact_service"] = artifact_service
        app._tmpl_attrs["runner"] = _MockRunner()

        img1 = {
            "file_name": "image1.png",
            "versions": [
                {
                    "version": 0,
                    "data": {
                        "inline_data": {
                            "data": base64.b64encode(b"img-1").decode("ascii"),
                            "mime_type": "image/png",
                        }
                    },
                }
            ],
        }
        img2 = {
            "file_name": "image2.png",
            "versions": [
                {
                    "version": 0,
                    "data": {
                        "inline_data": {
                            "data": base64.b64encode(b"img-2").decode("ascii"),
                            "mime_type": "image/png",
                        }
                    },
                }
            ],
        }
        turn_artifacts = [
            [img1],
            [img1, img2],
            [img1, img2],
        ]
        for artifacts in turn_artifacts:
            request_json = json.dumps(
                {
                    "artifacts": artifacts,
                    "user_id": _TEST_USER_ID,
                    "session_id": "test_session_id",
                    "message": {
                        "parts": [{"text": "Describe the uploaded images."}],
                        "role": "user",
                    },
                }
            )
            async for _ in app.streaming_agent_run_with_events(
                request_json=request_json,
            ):
                pass

        assert artifact_service.save_calls == 2
        assert artifact_service.load_calls == 0
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
            filename="image1.png",
        ) == [0]
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
            filename="image2.png",
        ) == [0]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_same_filename_reupload(self):
        """Appends new same-filename upload without duplicating prior turns."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        part_v1 = types.Part.from_bytes(data=b"bytes-1", mime_type="text/plain")
        part_v2 = types.Part.from_bytes(data=b"bytes-2", mime_type="text/plain")
        entry_v1 = {
            "file_name": "doc.txt",
            "versions": [{"version": 0, "data": part_v1}],
        }
        entry_v2 = {
            "file_name": "doc.txt",
            "versions": [{"version": 0, "data": part_v2}],
        }

        await app._save_artifacts(
            "session-1",
            artifact_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[entry_v1],
            ),
        )
        await app._save_artifacts(
            "session-1",
            artifact_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[entry_v1, entry_v2],
            ),
        )
        await app._save_artifacts(
            "session-1",
            artifact_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[entry_v1, entry_v2],
            ),
        )

        versions = await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        )
        assert versions == [0, 1]
        loaded_v0 = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            version=0,
        )
        loaded_v1 = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            version=1,
        )
        assert loaded_v0 == part_v1
        assert loaded_v1 == part_v2

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_manifest_update_and_revert(self):
        """Records manifest updates and reverts while skipping repeats."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        manifest_1 = types.Part(text='["a.png"]')
        manifest_2 = types.Part(text='["a.png", "b.png"]')

        for part in (manifest_1, manifest_2, manifest_1, manifest_1):
            request = adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "active_artifact_names",
                        "versions": [{"version": 0, "data": part}],
                    }
                ],
            )
            await app._save_artifacts("session-1", artifact_service, request)

        versions = await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="active_artifact_names",
        )
        assert versions == [0, 1, 2]
        latest = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="active_artifact_names",
        )
        assert latest == manifest_1

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_preserves_agent_authored_edits(self):
        """Preserves untagged agent edits across cumulative request turns."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        user_v1 = types.Part(text="user-draft-1")
        agent_edit = types.Part(text="agent-refined")
        user_v2 = types.Part(text="user-draft-2")

        await app._save_artifacts(
            "session-1",
            artifact_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "draft.txt",
                        "versions": [{"version": 0, "data": user_v1}],
                    }
                ],
            ),
        )
        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="draft.txt",
            artifact=agent_edit,
        )
        await app._save_artifacts(
            "session-1",
            artifact_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "draft.txt",
                        "versions": [{"version": 0, "data": user_v1}],
                    }
                ],
            ),
        )

        versions = await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="draft.txt",
        )
        assert versions == [0, 1]
        latest = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="draft.txt",
        )
        assert latest == agent_edit

        await app._save_artifacts(
            "session-1",
            artifact_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "draft.txt",
                        "versions": [{"version": 0, "data": user_v1}],
                    },
                    {
                        "file_name": "draft.txt",
                        "versions": [{"version": 0, "data": user_v2}],
                    },
                ],
            ),
        )
        versions_after_upload = await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="draft.txt",
        )
        assert versions_after_upload == [0, 1, 2]
        latest_after_upload = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="draft.txt",
        )
        assert latest_after_upload == user_v2

    @pytest.mark.asyncio
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_streaming_agent_run_restores_artifacts_after_restart(self):
        """Re-populates empty InMemoryArtifactService on an existing session."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        app.set_up()
        await app.async_create_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )
        # Simulate container restart with an empty in-memory artifact store.
        restarted_store = InMemoryArtifactService()
        app._tmpl_attrs["artifact_service"] = restarted_store
        app._tmpl_attrs["runner"] = _MockRunner()

        img1_b64 = base64.b64encode(b"img-1").decode("ascii")
        request_json = json.dumps(
            {
                "artifacts": [
                    {
                        "file_name": "image1.png",
                        "versions": [
                            {
                                "version": 0,
                                "data": {
                                    "inline_data": {
                                        "data": img1_b64,
                                        "mime_type": "image/png",
                                    }
                                },
                            }
                        ],
                    }
                ],
                "user_id": _TEST_USER_ID,
                "session_id": "test_session_id",
                "message": {
                    "parts": [{"text": "Continue analysis."}],
                    "role": "user",
                },
            }
        )
        async for _ in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            pass
        async for _ in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            pass

        versions = await restarted_store.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
            filename="image1.png",
        )
        assert versions == [0]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_user_scoped_and_file_data_uploads(self):
        """Deduplicates user:-scoped and staged gs:// file_data artifacts."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        staged_v1 = types.Part(
            file_data=types.FileData(
                file_uri="gs://bucket/staged-v1.pdf",
                mime_type="application/pdf",
            )
        )
        staged_v2 = types.Part(
            file_data=types.FileData(
                file_uri="gs://bucket/staged-v2.pdf",
                mime_type="application/pdf",
            )
        )
        user_prefs = types.Part(text='{"theme": "dark"}')

        request_1 = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "report.pdf",
                    "versions": [{"version": 0, "data": staged_v1}],
                },
                {
                    "file_name": "user:prefs.json",
                    "versions": [{"version": 0, "data": user_prefs}],
                },
            ],
        )
        await app._save_artifacts("session-1", artifact_service, request_1)
        await app._save_artifacts("session-1", artifact_service, request_1)

        # User-scoped artifact also deduplicates across a different session.
        request_2 = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "user:prefs.json",
                    "versions": [{"version": 0, "data": user_prefs}],
                },
            ],
        )
        await app._save_artifacts("session-2", artifact_service, request_2)

        # New staged URI under the same filename appends version 1.
        request_3 = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "report.pdf",
                    "versions": [{"version": 0, "data": staged_v2}],
                },
            ],
        )
        await app._save_artifacts("session-1", artifact_service, request_3)
        await app._save_artifacts("session-1", artifact_service, request_3)

        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="report.pdf",
        ) == [0, 1]
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-2",
            filename="user:prefs.json",
        ) == [0]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_metadata_only_skips_blob_downloads(self):
        """Uses list_artifact_versions metadata without loading blobs."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")

        class _NoLoadArtifactService(InMemoryArtifactService):
            async def load_artifact(self, **kwargs):
                del kwargs
                raise AssertionError("Must not download blobs on tagged path")

        artifact_service = _NoLoadArtifactService()
        request = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "large.bin",
                    "versions": [
                        {
                            "version": 0,
                            "data": types.Part.from_bytes(
                                data=b"payload",
                                mime_type="application/octet-stream",
                            ),
                        }
                    ],
                }
            ],
        )
        await app._save_artifacts("session-1", artifact_service, request)
        await app._save_artifacts("session-1", artifact_service, request)

        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="large.bin",
        ) == [0]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_legacy_service_and_preupgrade_fallback(self):
        """Supports legacy services without custom_metadata and bounds reads."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")

        class _LegacyArtifactService:
            """Mimics older google-adk without list_artifact_versions."""

            def __init__(self):
                self.items = [
                    types.Part(text="v0"),
                    types.Part(text="v1"),
                    types.Part(text="v2"),
                    types.Part(text="v3"),
                ]
                self.loaded_versions = []

            async def save_artifact(
                self, *, app_name, user_id, session_id, filename, artifact
            ):
                del app_name, user_id, session_id, filename
                self.items.append(artifact)
                return len(self.items) - 1

            async def list_versions(
                self,
                *,
                app_name,
                user_id,
                session_id,
                filename,
            ):
                del app_name, user_id, session_id, filename
                return list(range(len(self.items)))

            async def load_artifact(
                self, *, app_name, user_id, session_id, filename, version=None
            ):
                del app_name, user_id, session_id, filename
                self.loaded_versions.append(version)
                return self.items[version]

        legacy_service = _LegacyArtifactService()
        await app._save_artifacts(
            "session-1",
            legacy_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "note.txt",
                        "versions": [
                            {"version": 0, "data": types.Part(text="v2")},
                            {"version": 1, "data": types.Part(text="v3")},
                        ],
                    }
                ],
            ),
        )
        assert legacy_service.loaded_versions == [2, 3]
        assert len(legacy_service.items) == 4

        await app._save_artifacts(
            "session-1",
            legacy_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "note.txt",
                        "versions": [
                            {"version": 0, "data": types.Part(text="v2")},
                            {"version": 1, "data": types.Part(text="v3")},
                            {"version": 2, "data": types.Part(text="v4")},
                        ],
                    }
                ],
            ),
        )
        assert len(legacy_service.items) == 5
        assert legacy_service.items[4] == types.Part(text="v4")

        # Pre-upgrade untagged artifact on a modern service also deduplicates.
        modern_service = InMemoryArtifactService()
        await modern_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="preupgrade.txt",
            artifact=types.Part(text="existing"),
        )
        await app._save_artifacts(
            "session-1",
            modern_service,
            adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "preupgrade.txt",
                        "versions": [
                            {"version": 0, "data": types.Part(text="existing")}
                        ],
                    }
                ],
            ),
        )
        assert await modern_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="preupgrade.txt",
        ) == [0]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_custom_metadata_typeerror_fallback(self):
        """Falls back when a **kwargs wrapper rejects custom_metadata."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")

        class _StrictWrapperService:
            """Mimics a **kwargs wrapper rejecting custom_metadata."""

            def __init__(self):
                self.items = []

            async def list_artifact_versions(self, **kwargs):
                del kwargs
                raise NotImplementedError

            async def list_versions(self, **kwargs):
                del kwargs
                return list(range(len(self.items)))

            async def load_artifact(self, *, version=None, **kwargs):
                del kwargs
                return self.items[version]

            async def save_artifact(self, **kwargs):
                if "custom_metadata" in kwargs:
                    raise TypeError(
                        "save_artifact() got an unexpected keyword argument "
                        "'custom_metadata'"
                    )
                self.items.append(kwargs["artifact"])
                return len(self.items) - 1

        service = _StrictWrapperService()
        part = types.Part(text="hello")
        request = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "wrapped.txt",
                    "versions": [{"version": 0, "data": part}],
                }
            ],
        )
        await app._save_artifacts("session-1", service, request)
        await app._save_artifacts("session-1", service, request)

        assert service.items == [types.Part(text="hello")]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_mixed_preupgrade_prefix_and_tagged_versions(
        self,
    ):
        """Deduplicates mixed untagged pre-upgrade prefix + tagged history."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")

        loaded_versions = []

        class _TrackingArtifactService(InMemoryArtifactService):
            async def load_artifact(self, *, version=None, **kwargs):
                loaded_versions.append(version)
                return await super().load_artifact(version=version, **kwargs)

        artifact_service = _TrackingArtifactService()
        part_older = types.Part(text="older-untagged")
        part_a = types.Part(text="upload-a")
        part_b = types.Part(text="upload-b")
        part_c = types.Part(text="upload-c")
        agent_edit = types.Part(text="agent-edit")

        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=part_older,
        )
        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=part_a,
        )

        req_ab = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_a}],
                },
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_b}],
                },
            ],
        )
        await app._save_artifacts("session-1", artifact_service, req_ab)
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2]

        loaded_versions.clear()
        await app._save_artifacts("session-1", artifact_service, req_ab)
        assert loaded_versions == [1]
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2]

        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=agent_edit,
        )
        loaded_versions.clear()
        await app._save_artifacts("session-1", artifact_service, req_ab)
        assert loaded_versions == [1]
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2, 3]
        assert (
            await artifact_service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
            )
            == agent_edit
        )

        req_abc = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_a}],
                },
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_b}],
                },
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_c}],
                },
            ],
        )
        await app._save_artifacts("session-1", artifact_service, req_abc)
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2, 3, 4]

        loaded_versions.clear()
        req_bc = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_b}],
                },
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_c}],
                },
            ],
        )
        await app._save_artifacts("session-1", artifact_service, req_bc)
        assert not loaded_versions
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2, 3, 4]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_reuploads_after_rewind_tombstone(self):
        """Re-saves artifacts cleared by untagged ADK rewind tombstones."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")

        loaded_versions = []

        class _TrackingArtifactService(InMemoryArtifactService):
            async def load_artifact(self, *, version=None, **kwargs):
                loaded_versions.append(version)
                return await super().load_artifact(version=version, **kwargs)

        artifact_service = _TrackingArtifactService()
        part_a = types.Part(text="upload-a")
        tombstone = types.Part(
            inline_data=types.Blob(
                mime_type="application/octet-stream",
                data=b"",
            )
        )
        req_a = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_a}],
                }
            ],
        )

        await app._save_artifacts("session-1", artifact_service, req_a)
        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=tombstone,
        )
        assert (
            await artifact_service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
            )
            is None
        )

        loaded_versions.clear()
        await app._save_artifacts("session-1", artifact_service, req_a)
        assert loaded_versions == [1]
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2]
        assert (
            await artifact_service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
            )
            == part_a
        )

        loaded_versions.clear()
        await app._save_artifacts("session-1", artifact_service, req_a)
        assert not loaded_versions
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2]

        agent_binary = types.Part.from_bytes(
            data=b"\x01\x02",
            mime_type="application/octet-stream",
        )
        await artifact_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=agent_binary,
        )
        loaded_versions.clear()
        await app._save_artifacts("session-1", artifact_service, req_a)
        assert loaded_versions == [3]
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2, 3]
        assert (
            await artifact_service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
            )
            == agent_binary
        )

        class _NoneMimeTombstoneService(InMemoryArtifactService):
            async def list_artifact_versions(self, **kwargs):
                versions = await super().list_artifact_versions(**kwargs)
                result = []
                for item in versions:
                    if not item.custom_metadata:
                        updated = item.model_copy(update={"mime_type": None})
                        result.append(updated)
                    else:
                        result.append(item)
                return result

        none_mime_service = _NoneMimeTombstoneService()
        await app._save_artifacts("session-1", none_mime_service, req_a)
        await none_mime_service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=tombstone,
        )
        await app._save_artifacts("session-1", none_mime_service, req_a)
        assert await none_mime_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2]
        assert (
            await none_mime_service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
            )
            == part_a
        )

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_hashes_sibling_part_metadata_fields(self):
        """Includes sibling Part metadata fields in content digests."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()

        video_v1 = types.Part(
            inline_data=types.Blob(data=b"video-bytes", mime_type="video/mp4"),
            video_metadata=types.VideoMetadata(fps=2.0),
        )
        video_v2 = types.Part(
            inline_data=types.Blob(data=b"video-bytes", mime_type="video/mp4"),
            video_metadata=types.VideoMetadata(fps=5.0),
        )
        staged_v1 = types.Part(
            file_data=types.FileData(
                file_uri="gs://bucket/clip.mp4",
                mime_type="video/mp4",
            ),
            video_metadata=types.VideoMetadata(fps=2.0),
        )
        staged_v2 = types.Part(
            file_data=types.FileData(
                file_uri="gs://bucket/clip.mp4",
                mime_type="video/mp4",
            ),
            video_metadata=types.VideoMetadata(fps=5.0),
        )
        text_v1 = types.Part(text="same-text")
        text_v2 = types.Part(text="same-text", thought=True)

        for video_part, staged_part, text_part in (
            (video_v1, staged_v1, text_v1),
            (video_v1, staged_v1, text_v1),
            (video_v2, staged_v2, text_v2),
            (video_v2, staged_v2, text_v2),
        ):
            request = adk_template._StreamRunRequest(
                user_id=_TEST_USER_ID,
                artifacts=[
                    {
                        "file_name": "inline.mp4",
                        "versions": [{"version": 0, "data": video_part}],
                    },
                    {
                        "file_name": "staged.mp4",
                        "versions": [{"version": 0, "data": staged_part}],
                    },
                    {
                        "file_name": "note.txt",
                        "versions": [{"version": 0, "data": text_part}],
                    },
                ],
            )
            await app._save_artifacts("session-1", artifact_service, request)

        for filename in ("inline.mp4", "staged.mp4", "note.txt"):
            assert await artifact_service.list_versions(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename=filename,
            ) == [0, 1]

        plain_part = types.Part.from_bytes(data=b"abc", mime_type="image/png")
        plain_obj = mock.Mock(
            spec=["inline_data"],
            inline_data=mock.Mock(
                spec=["mime_type", "display_name", "data"],
                mime_type="image/png",
                display_name=None,
                data=b"abc",
            ),
        )
        assert adk_template._compute_artifact_digest(
            plain_part
        ) == adk_template._compute_artifact_digest(plain_obj)

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_sorts_string_encoded_versions_numerically(
        self,
    ):
        """Sorts decimal-string int64 versions numerically (e.g. '2' < '10')."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        order = (10, 2, 0, 11, 1, 9, 3, 8, 4, 7, 5, 6)
        raw_versions = []
        for idx in order:
            entry = {"version": str(idx), "data": types.Part(text=f"v-{idx}")}
            raw_versions.append(entry)
        request = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[{"file_name": "doc.txt", "versions": raw_versions}],
        )

        await app._save_artifacts("session-1", artifact_service, request)
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == list(range(12))
        for idx in range(12):
            loaded = await artifact_service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
                version=idx,
            )
            assert loaded == types.Part(text=f"v-{idx}")

        await app._save_artifacts("session-1", artifact_service, request)
        assert await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == list(range(12))

        items = [mock.Mock(version=v) for v in ("10", "2", "0", "1")]
        sorted_stored = adk_template._sort_stored_artifact_versions(items)
        assert [item.version for item in sorted_stored] == [
            "0",
            "1",
            "2",
            "10",
        ]

        mixed = [
            {"version": None, "data": types.Part(text="none")},
            {"version": "v1", "data": types.Part(text="tag")},
            {"version": "10", "data": types.Part(text="ten")},
            {"version": 2, "data": types.Part(text="two")},
            {"version": "1", "data": types.Part(text="one")},
        ]
        sorted_mixed = adk_template._sort_artifact_versions(mixed)
        assert [item.version for item in sorted_mixed] == [
            "1",
            2,
            "10",
            "v1",
            None,
        ]

        oversized_digits = "9" * 5000
        oversized = [
            {"version": oversized_digits, "data": types.Part(text="huge")},
            {"version": "2", "data": types.Part(text="two")},
            {"version": "10", "data": types.Part(text="ten")},
        ]
        sorted_oversized = adk_template._sort_artifact_versions(oversized)
        assert [item.version for item in sorted_oversized] == [
            "2",
            "10",
            oversized_digits,
        ]

    def test_find_digest_overlap_kmp_and_repeated_prefixes(self):
        """Computes exact suffix-to-prefix overlap in linear KMP time."""
        # pylint: disable=protected-access
        overlap = adk_template._find_digest_overlap
        assert overlap([], ["a"]) == 0
        assert overlap(["a"], []) == 0
        assert overlap(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 4
        stored_ab = ["a", "b", "a", "c", "a", "b"]
        assert overlap(stored_ab, ["a", "b", "a", "b"]) == 2
        assert overlap(["a", "a", "a"], ["a", "a", "b"]) == 2
        assert overlap(["a", None, "a"], ["a", "a"]) == 1

        large_stored = ["a"] * 5000
        large_incoming = ["a"] * 4999 + ["b"]
        assert overlap(large_stored, large_incoming) == 4999

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_skips_none_mime_edits_and_caps_loads(self):
        """Avoids reloading older mime_type=None edits and caps untagged RPC."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        cap = adk_template._MAX_UNTAGGED_ARTIFACT_LOADS
        loaded_versions = []

        class _NoneMimeTrackingService(InMemoryArtifactService):
            """Tracks load_artifact calls and clears untagged mime_type."""

            async def list_artifact_versions(self, **kwargs):
                versions = await super().list_artifact_versions(**kwargs)
                result = []
                for item in versions:
                    if not item.custom_metadata:
                        updated = item.model_copy(update={"mime_type": None})
                        result.append(updated)
                    else:
                        result.append(item)
                return result

            async def load_artifact(self, *, version=None, **kwargs):
                loaded_versions.append(version)
                return await super().load_artifact(version=version, **kwargs)

        service = _NoneMimeTrackingService()
        part_a = types.Part(text="upload-a")
        part_b = types.Part(text="upload-b")
        part_c = types.Part(text="upload-c")
        req_a = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_a}],
                }
            ],
        )
        req_b = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_b}],
                }
            ],
        )
        req_c = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_c}],
                }
            ],
        )
        req_bc = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_b}],
                },
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_c}],
                },
            ],
        )

        await app._save_artifacts("session-1", service, req_a)
        for idx in range(2):
            await service.save_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
                artifact=types.Part(text=f"agent-edit-{idx}"),
            )
        await app._save_artifacts("session-1", service, req_b)

        loaded_versions.clear()
        await app._save_artifacts("session-1", service, req_b)
        assert not loaded_versions
        assert await service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1, 2, 3]

        for idx in range(cap + 5):
            await service.save_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
                artifact=types.Part(text=f"agent-bulk-{idx}"),
            )
        await app._save_artifacts("session-1", service, req_c)

        loaded_versions.clear()
        await app._save_artifacts("session-1", service, req_bc)
        assert len(loaded_versions) == cap
        assert await service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == list(range(cap + 10))

        prefix_parts = [types.Part(text=f"pre-{idx}") for idx in range(cap + 5)]
        for part in prefix_parts:
            await service.save_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-prefix",
                filename="doc.txt",
                artifact=part,
            )
        await app._save_artifacts("session-prefix", service, req_a)
        loaded_versions.clear()
        req_prefix = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [
                        {"version": idx, "data": part}
                        for idx, part in enumerate(prefix_parts + [part_a])
                    ],
                }
            ],
        )
        await app._save_artifacts("session-prefix", service, req_prefix)
        assert len(loaded_versions) == cap

        legacy_loads = []

        class _LegacyListVersionsOnlyService:
            """Legacy service exposing only list_versions and load_artifact."""

            def __init__(self, items):
                self.items = list(items)

            async def list_versions(self, **_kwargs):
                return list(range(len(self.items)))

            async def load_artifact(self, *, version=None, **_kwargs):
                legacy_loads.append(version)
                return self.items[version]

            async def save_artifact(self, *, artifact, **_kwargs):
                self.items.append(artifact)
                return len(self.items) - 1

        legacy_service = _LegacyListVersionsOnlyService(prefix_parts)
        req_legacy = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [
                        {"version": idx, "data": part}
                        for idx, part in enumerate(prefix_parts)
                    ],
                }
            ],
        )
        await app._save_artifacts("session-legacy", legacy_service, req_legacy)
        assert len(legacy_loads) == cap

        tagged_parts = [types.Part(text=f"tag-{idx}") for idx in range(cap + 5)]
        req_tagged = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [
                        {"version": idx, "data": part}
                        for idx, part in enumerate(tagged_parts)
                    ],
                }
            ],
        )
        await app._save_artifacts("session-tagged", service, req_tagged)
        loaded_versions.clear()
        await app._save_artifacts("session-tagged", service, req_tagged)
        assert not loaded_versions
        assert await service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-tagged",
            filename="doc.txt",
        ) == list(range(cap + 5))

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_reads_s3_hyphenated_metadata_key(self):
        """Reads hyphenated S3 metadata keys without falling back to loads."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        written_keys = []
        loaded_versions = []

        class _S3HyphenatedMetadataService(InMemoryArtifactService):
            """Simulates S3 metadata key hyphenation on write."""

            async def save_artifact(self, *, custom_metadata=None, **kwargs):
                if custom_metadata:
                    written_keys.append(list(custom_metadata.keys()))
                    custom_metadata = {
                        k.lower().replace("_", "-"): v
                        for k, v in custom_metadata.items()
                    }
                return await super().save_artifact(
                    custom_metadata=custom_metadata, **kwargs
                )

            async def load_artifact(self, *, version=None, **kwargs):
                loaded_versions.append(version)
                return await super().load_artifact(version=version, **kwargs)

        service = _S3HyphenatedMetadataService()
        part_a = types.Part(text="upload-a")
        agent_edit = types.Part(text="agent-edit")
        req_a = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [{"version": 0, "data": part_a}],
                }
            ],
        )

        await app._save_artifacts("session-1", service, req_a)
        assert written_keys == [["adk_app_content_sha256"]]

        loaded_versions.clear()
        await app._save_artifacts("session-1", service, req_a)
        assert not loaded_versions
        assert await service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0]

        await service.save_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
            artifact=agent_edit,
        )
        loaded_versions.clear()
        await app._save_artifacts("session-1", service, req_a)
        assert not loaded_versions
        assert await service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="doc.txt",
        ) == [0, 1]
        assert (
            await service.load_artifact(
                app_name="test-app",
                user_id=_TEST_USER_ID,
                session_id="session-1",
                filename="doc.txt",
            )
            == agent_edit
        )

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_custom_metadata_valueerror_fallback(self):
        """Falls back on ValueError rejecting custom_metadata, else raises."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        seen_metadata = []

        class _InputValidationError(ValueError):
            """Mimics google.adk.errors.input_validation_error."""

        class _NoMetadataFsspecService:
            """Mimics FsspecArtifactService on file:// / memory:// backends."""

            def __init__(self):
                self.items = []

            async def list_versions(self, **_kwargs):
                return list(range(len(self.items)))

            async def load_artifact(self, *, version=None, **_kwargs):
                return self.items[version]

            async def save_artifact(
                self,
                *,
                artifact,
                custom_metadata=None,
                **unused_kwargs,
            ):
                """Rejects non-empty custom_metadata with ValueError."""
                del unused_kwargs
                seen_metadata.append(custom_metadata)
                if custom_metadata:
                    raise _InputValidationError(
                        "Saving custom_metadata requires a backend that"
                        " persists custom object metadata."
                    )
                self.items.append(artifact)
                return len(self.items) - 1

        service = _NoMetadataFsspecService()
        part_a = types.Part.from_bytes(data=b"a", mime_type="text/plain")
        part_b = types.Part.from_bytes(data=b"b", mime_type="text/plain")
        request = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [
                        {"version": 0, "data": part_a},
                        {"version": 1, "data": part_b},
                    ],
                }
            ],
        )
        await app._save_artifacts("session-1", service, request)
        assert len(seen_metadata) == 3
        assert seen_metadata[0] is not None
        assert seen_metadata[1] is None
        assert seen_metadata[2] is None
        assert service.items == [part_a, part_b]

        class _UnrelatedValueErrorService:
            """Raises an unrelated ValueError that must propagate."""

            def __init__(self):
                self.calls = 0

            async def save_artifact(self, *, custom_metadata=None, **_kwargs):
                del custom_metadata
                self.calls += 1
                msg = "Artifact inline_data must contain data."
                raise _InputValidationError(msg)

        unrelated = _UnrelatedValueErrorService()
        with pytest.raises(ValueError, match="inline_data"):
            await app._save_artifacts("session-2", unrelated, request)
        assert unrelated.calls == 1

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_custom_metadata_not_impl_fallback(self):
        """Falls back on NotImplementedError rejecting custom_metadata."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")

        class _NoMetadataNotImplService:
            """Mimics services raising NotImplementedError on metadata."""

            def __init__(self, error_message):
                self.items = []
                self.seen_metadata = []
                self._error_message = error_message

            async def list_versions(self, **_kwargs):
                return list(range(len(self.items)))

            async def load_artifact(self, *, version=None, **_kwargs):
                return self.items[version]

            async def save_artifact(
                self,
                *,
                artifact,
                custom_metadata=None,
                **unused_kwargs,
            ):
                """Rejects non-empty custom_metadata."""
                del unused_kwargs
                self.seen_metadata.append(custom_metadata)
                if custom_metadata:
                    raise NotImplementedError(self._error_message)
                self.items.append(artifact)
                return len(self.items) - 1

        part_a = types.Part.from_bytes(data=b"a", mime_type="text/plain")
        part_b = types.Part.from_bytes(data=b"b", mime_type="text/plain")
        request = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "doc.txt",
                    "versions": [
                        {"version": 0, "data": part_a},
                        {"version": 1, "data": part_b},
                    ],
                }
            ],
        )
        for error_message in (
            "custom_metadata is not supported yet.",
            "Custom metadata is not supported.",
        ):
            service = _NoMetadataNotImplService(error_message)
            await app._save_artifacts("session-1", service, request)
            await app._save_artifacts("session-1", service, request)
            assert len(service.seen_metadata) == 3
            assert service.seen_metadata[0] is not None
            assert service.seen_metadata[1] is None
            assert service.seen_metadata[2] is None
            assert service.items == [part_a, part_b]

        class _UnrelatedNotImplService:
            """Raises an unrelated NotImplementedError that must propagate."""

            def __init__(self):
                self.calls = 0

            async def save_artifact(self, *, custom_metadata=None, **_kwargs):
                del custom_metadata
                self.calls += 1
                raise NotImplementedError("save_artifact is not implemented.")

        unrelated = _UnrelatedNotImplService()
        with pytest.raises(NotImplementedError, match="save_artifact"):
            await app._save_artifacts("session-2", unrelated, request)
        assert unrelated.calls == 1

    def test_update_digest_field_uses_memoryview_nbytes(self):
        """Uses byte length rather than element count for memoryviews."""
        # pylint: disable=protected-access
        raw = b"12345678"
        multi_byte_view = memoryview(raw).cast("I")
        assert len(multi_byte_view) == 2
        assert multi_byte_view.nbytes == 8

        class _ChunkRecorder:
            """Records byte chunks passed to update()."""

            def __init__(self):
                self.chunks = []

            def update(self, data):
                self.chunks.append(bytes(data))

        bytes_recorder = _ChunkRecorder()
        view_recorder = _ChunkRecorder()
        adk_template._update_digest_field(bytes_recorder, raw)
        adk_template._update_digest_field(view_recorder, multi_byte_view)
        expected_chunks = [b"\x01", (8).to_bytes(8, "big"), raw]
        assert bytes_recorder.chunks == expected_chunks
        assert view_recorder.chunks == expected_chunks

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_save_artifacts_inline_data_display_name_and_digest(self):
        """Pins SHA-256 digest and differentiates inline_data display_name."""
        # pylint: disable=protected-access
        app = agent_engines.AdkApp(agent=_TEST_AGENT, app_name="test-app")
        artifact_service = InMemoryArtifactService()
        part_a = types.Part(
            inline_data=types.Blob(
                data=b"abc",
                mime_type="image/png",
                display_name="img.png",
            )
        )
        part_b = types.Part(
            inline_data=types.Blob(
                data=b"abc",
                mime_type="image/png",
                display_name="other.png",
            )
        )
        expected_digest = (
            "bb842938d21b46faf5fd6bd28ac1d428553250546bb22c845a9659502e101cd1"
        )
        assert adk_template._compute_artifact_digest(part_a) == expected_digest
        assert adk_template._compute_artifact_digest(part_b) != expected_digest

        req_turn_1 = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "image.png",
                    "versions": [{"version": 0, "data": part_a}],
                }
            ],
        )
        await app._save_artifacts("session-1", artifact_service, req_turn_1)
        await app._save_artifacts("session-1", artifact_service, req_turn_1)

        req_turn_3 = adk_template._StreamRunRequest(
            user_id=_TEST_USER_ID,
            artifacts=[
                {
                    "file_name": "image.png",
                    "versions": [{"version": 0, "data": part_a}],
                },
                {
                    "file_name": "image.png",
                    "versions": [{"version": 0, "data": part_b}],
                },
            ],
        )
        await app._save_artifacts("session-1", artifact_service, req_turn_3)

        versions = await artifact_service.list_versions(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="image.png",
        )
        assert versions == [0, 1]
        loaded_v1 = await artifact_service.load_artifact(
            app_name="test-app",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="image.png",
            version=1,
        )
        assert loaded_v1 == part_b

    @pytest.mark.asyncio
    async def test_streaming_agent_run_with_events_new_session_uses_temp_state(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        """Tokens reach a new session as `temp:` state, never as initial state."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()

        session_service = app._tmpl_attrs["in_memory_session_service"]
        create_session_spy = mock.AsyncMock(wraps=session_service.create_session)
        session_service.create_session = create_session_spy

        async def mock_run_async(*args, **kwargs):
            yield Event(
                **{
                    "author": "currency_exchange_agent",
                    "content": {"parts": [{"text": "Sweden"}], "role": "model"},
                    "id": "9aaItGK9",
                    "invocation_id": "e-6543c213-6417-484b-9551-b67915d1d5f7",
                }
            )

        run_async_spy = mock.MagicMock(side_effect=mock_run_async)
        runner_mock = mock.Mock()
        runner_mock.run_async = run_async_spy
        app._tmpl_attrs["in_memory_runner"] = runner_mock

        request_json = json.dumps(
            {
                "authorizations": {
                    "test_user_id1": {"access_token": "test_access_token"},
                },
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
            }
        )
        async for _ in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            pass

        # The token must not be seeded into the session's persisted state.
        create_session_spy.assert_called_once()
        initial_state = create_session_spy.call_args.kwargs.get("state") or {}
        assert "test_access_token" not in json.dumps(initial_state)

        # It reaches the turn as ephemeral `temp:` state instead.
        run_async_spy.assert_called_once()
        assert run_async_spy.call_args.kwargs["state_delta"] == {
            "temp:test_user_id1": "test_access_token"
        }

    @pytest.mark.asyncio
    async def test_temp_state_delta_is_readable_but_not_persisted(self):
        """Guards the ADK contract the fix relies on (google-adk >= 1.27.0)."""
        service = InMemorySessionService()
        session = await service.create_session(
            app_name="test_app", user_id=_TEST_USER_ID
        )
        appended = await service.append_event(
            session,
            Event(
                author="user",
                invocation_id="test_invocation_id",
                actions=EventActions(
                    state_delta={"temp:test_user_id1": "test_access_token"}
                ),
            ),
        )

        # Readable by the agent for the duration of the invocation ...
        assert session.state["temp:test_user_id1"] == "test_access_token"
        # ... but trimmed from the delta the session service writes out.
        assert not appended.actions.state_delta

    @pytest.mark.asyncio
    async def test_streaming_agent_run_with_events_propagates_labels(
        self,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        from google.adk.agents.run_config import RunConfig

        if "labels" not in RunConfig.model_fields:
            pytest.skip("Installed google-adk RunConfig does not support labels.")

        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()

        # Pre-create a session in the real in-memory session service.
        await app.async_create_session(
            user_id=_TEST_USER_ID, session_id="test_session_id"
        )

        runner_mock = mock.Mock()

        async def mock_run_async(*args, **kwargs):
            from google.adk.events import event

            yield event.Event(
                **{
                    "author": "currency_exchange_agent",
                    "content": {"parts": [{"text": "Sweden"}], "role": "model"},
                    "id": "9aaItGK9",
                    "invocation_id": "e-6543c213-6417-484b-9551-b67915d1d5f7",
                }
            )

        spy = mock.MagicMock(side_effect=mock_run_async)
        runner_mock.run_async = spy
        app._tmpl_attrs["runner"] = runner_mock

        labels = {"goog-originating-logical-product-id": "prod1"}
        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "session_id": "test_session_id",
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
                "labels": labels,
            }
        )

        async for _ in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            pass

        # The labels are surfaced to run_async via a RunConfig.
        spy.assert_called_once()
        run_config = spy.call_args.kwargs["run_config"]
        assert run_config is not None
        assert run_config.labels == labels

    @pytest.mark.asyncio
    @mock.patch.dict(
        os.environ,
        {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
    )
    async def test_streaming_agent_run_with_events_force_flush_otel(
        self,
        trace_provider_force_flush_mock: mock.Mock,
        logger_provider_force_flush_mock: mock.Mock,
        default_instrumentor_builder_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        app._tmpl_attrs["in_memory_runner"] = _MockRunner()
        request_json = json.dumps(
            {
                "authorizations": {
                    "test_user_id1": {"access_token": "test_access_token"},
                    "test_user_id2": {"accessToken": "test-access-token"},
                },
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
            }
        )
        async for _ in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            pass

        trace_provider_force_flush_mock.assert_called_once()
        logger_provider_force_flush_mock.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_create_session(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        session1 = await app.async_create_session(user_id=_TEST_USER_ID)
        assert session1["user_id"] == _TEST_USER_ID
        session2 = await app.async_create_session(
            user_id=_TEST_USER_ID, session_id="test_session_id"
        )
        assert session2["user_id"] == _TEST_USER_ID
        assert session2["id"] == "test_session_id"

    @pytest.mark.asyncio
    async def test_async_create_session_with_ttl_kwargs(
        self, get_project_id_mock: mock.Mock
    ):
        mock_session_service = mock.Mock(spec=BaseSessionService)
        mock_session_service.create_session = mock.AsyncMock()
        app = agent_engines.AdkApp(
            agent=_TEST_AGENT,
            session_service_builder=lambda: mock_session_service,
        )
        await app.async_create_session(
            user_id=_TEST_USER_ID,
            ttl="7200s",
        )
        mock_session_service.create_session.assert_called_once_with(
            app_name=app._app_name(),
            user_id=_TEST_USER_ID,
            session_id=None,
            state=None,
            ttl="7200s",
        )

    @pytest.mark.asyncio
    async def test_async_create_session_with_expire_time_kwargs(
        self, get_project_id_mock: mock.Mock
    ):
        mock_session_service = mock.Mock(spec=BaseSessionService)
        mock_session_service.create_session = mock.AsyncMock()
        app = agent_engines.AdkApp(
            agent=_TEST_AGENT,
            session_service_builder=lambda: mock_session_service,
        )
        await app.async_create_session(
            user_id=_TEST_USER_ID,
            expire_time="2026-03-01T00:00:00Z",
        )
        mock_session_service.create_session.assert_called_once_with(
            app_name=app._app_name(),
            user_id=_TEST_USER_ID,
            session_id=None,
            state=None,
            expire_time="2026-03-01T00:00:00Z",
        )

    @pytest.mark.asyncio
    async def test_async_get_session(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        session1 = await app.async_create_session(user_id=_TEST_USER_ID)
        session2 = await app.async_get_session(
            user_id=_TEST_USER_ID,
            session_id=session1["id"],
        )
        assert session2.user_id == _TEST_USER_ID
        assert session1["id"] == session2.id

    @pytest.mark.asyncio
    async def test_async_list_sessions(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        response0 = await app.async_list_sessions(user_id=_TEST_USER_ID)
        assert not response0.sessions
        session = await app.async_create_session(user_id=_TEST_USER_ID)
        response1 = await app.async_list_sessions(user_id=_TEST_USER_ID)
        assert len(response1.sessions) == 1
        assert response1.sessions[0].id == session["id"]
        session2 = await app.async_create_session(user_id=_TEST_USER_ID)
        response2 = await app.async_list_sessions(user_id=_TEST_USER_ID)
        assert len(response2.sessions) == 2
        assert response2.sessions[0].id == session["id"]
        assert response2.sessions[1].id == session2["id"]

    @pytest.mark.asyncio
    async def test_async_delete_session(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        response = await app.async_delete_session(
            user_id=_TEST_USER_ID,
            session_id="",
        )
        assert not response
        session = await app.async_create_session(user_id=_TEST_USER_ID)
        response1 = await app.async_list_sessions(user_id=_TEST_USER_ID)
        assert len(response1.sessions) == 1
        await app.async_delete_session(
            user_id=_TEST_USER_ID,
            session_id=session["id"],
        )
        response0 = await app.async_list_sessions(user_id=_TEST_USER_ID)
        assert not response0.sessions

    def test_create_session(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        session1 = app.create_session(user_id=_TEST_USER_ID)
        assert session1["user_id"] == _TEST_USER_ID
        session2 = app.create_session(
            user_id=_TEST_USER_ID, session_id="test_session_id"
        )
        assert session2["user_id"] == _TEST_USER_ID
        assert session2["id"] == "test_session_id"

    def test_get_session(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        session1 = app.create_session(user_id=_TEST_USER_ID)
        session2 = app.get_session(
            user_id=_TEST_USER_ID,
            session_id=session1["id"],
        )
        assert session2.user_id == _TEST_USER_ID
        assert session1["id"] == session2.id

    def test_list_sessions(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        response0 = app.list_sessions(user_id=_TEST_USER_ID)
        assert not response0.sessions
        session = app.create_session(user_id=_TEST_USER_ID)
        response1 = app.list_sessions(user_id=_TEST_USER_ID)
        assert len(response1.sessions) == 1
        assert response1.sessions[0].id == session["id"]
        session2 = app.create_session(user_id=_TEST_USER_ID)
        response2 = app.list_sessions(user_id=_TEST_USER_ID)
        assert len(response2.sessions) == 2
        assert response2.sessions[0].id == session["id"]
        assert response2.sessions[1].id == session2["id"]

    def test_delete_session(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        response = app.delete_session(user_id=_TEST_USER_ID, session_id="")
        assert not response
        session = app.create_session(user_id=_TEST_USER_ID)
        response1 = app.list_sessions(user_id=_TEST_USER_ID)
        assert len(response1.sessions) == 1
        app.delete_session(user_id=_TEST_USER_ID, session_id=session["id"])
        response0 = app.list_sessions(user_id=_TEST_USER_ID)
        assert not response0.sessions

    @pytest.mark.asyncio
    async def test_async_add_session_to_memory_dict(
        self,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        response = await app.async_search_memory(
            user_id=_TEST_USER_ID,
            query=_TEST_SEARCH_MEMORY_QUERY,
        )
        assert not response.memories
        await app.async_create_session(
            user_id=_TEST_USER_ID,
            session_id=_TEST_SESSION["id"],
        )
        session_obj = await app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ].get_session(
            app_name=app._app_name(),  # pylint: disable=protected-access
            user_id=_TEST_USER_ID,
            session_id=_TEST_SESSION["id"],
        )
        for event_dict in _TEST_SESSION["events"]:
            await app._tmpl_attrs[  # pylint: disable=protected-access
                "session_service"
            ].append_event(
                session=session_obj,
                event=Event.model_validate(event_dict),
            )
        await app.async_add_session_to_memory(session=_TEST_SESSION)
        response = await app.async_search_memory(
            user_id=_TEST_USER_ID,
            query=_TEST_SEARCH_MEMORY_QUERY,
        )
        assert len(response.memories) >= 1

    @pytest.mark.asyncio
    async def test_async_search_memory(self, get_project_id_mock: mock.Mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        response = await app.async_search_memory(
            user_id=_TEST_USER_ID,
            query=_TEST_SEARCH_MEMORY_QUERY,
        )
        assert not response.memories
        await app.async_create_session(
            user_id=_TEST_USER_ID,
            session_id=_TEST_SESSION["id"],
        )
        session_obj = await app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ].get_session(
            app_name=app._app_name(),  # pylint: disable=protected-access
            user_id=_TEST_USER_ID,
            session_id=_TEST_SESSION["id"],
        )
        for event_dict in _TEST_SESSION["events"]:
            await app._tmpl_attrs[  # pylint: disable=protected-access
                "session_service"
            ].append_event(
                session=session_obj,
                event=Event.model_validate(event_dict),
            )
        await app.async_add_session_to_memory(session=_TEST_SESSION)
        response = await app.async_search_memory(
            user_id=_TEST_USER_ID,
            query=_TEST_SEARCH_MEMORY_QUERY,
        )
        assert len(response.memories) >= 1

    @pytest.mark.parametrize(
        "adk_version,enable_tracing,enable_telemetry,want_tracing_setup,want_logging_setup",
        [
            ("1.16.0", False, False, False, False),
            ("1.16.0", False, True, False, True),
            ("1.16.0", False, None, False, False),
            ("1.16.0", True, False, False, False),
            ("1.16.0", True, True, True, True),
            ("1.16.0", True, None, True, False),
            ("1.16.0", None, False, False, False),
            ("1.16.0", None, True, False, True),
            ("1.16.0", None, None, False, False),
            ("1.16.0", None, "unspecified", False, False),
            ("1.16.0", False, "unspecified", False, False),
            ("1.16.0", True, "unspecified", True, False),
            ("1.17.0", False, False, False, False),
            ("1.17.0", False, True, False, True),
            ("1.17.0", False, None, False, False),
            ("1.17.0", True, False, False, False),
            ("1.17.0", True, True, True, True),
            ("1.17.0", True, None, True, False),
            ("1.17.0", None, False, False, False),
            ("1.17.0", None, True, True, True),
            ("1.17.0", None, None, False, False),
            ("1.17.0", None, "unspecified", False, False),
            ("1.17.0", False, "unspecified", False, False),
            ("1.17.0", True, "unspecified", True, False),
        ],
    )
    @mock.patch.dict(os.environ)
    def test_default_instrumentor_enablement(
        self,
        adk_version: str,
        enable_tracing: Optional[bool],
        enable_telemetry: Optional[bool],
        want_tracing_setup: bool,
        want_logging_setup: bool,
        default_instrumentor_builder_mock: mock.Mock,
        warn_if_telemetry_api_disabled_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
        adk_version_mock: mock.Mock,
    ):
        # Arrange
        adk_version_mock.return_value = adk_version
        if enable_telemetry is not None:
            os.environ["GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"] = str(
                enable_telemetry
            )

        app = agent_engines.AdkApp(agent=_TEST_AGENT, enable_tracing=enable_tracing)

        # Act
        app.set_up()

        # Assert
        default_instrumentor_builder_mock.assert_called_once_with(
            _TEST_PROJECT_ID,
            enable_tracing=want_tracing_setup,
            enable_logging=want_logging_setup,
        )

    @pytest.mark.parametrize(
        "adk_version,enable_tracing,enable_telemetry,want_custom_instrumentor_called",
        [
            ("1.16.0", False, False, False),
            ("1.16.0", False, True, False),
            ("1.16.0", False, None, False),
            ("1.16.0", True, False, False),
            ("1.16.0", True, True, True),
            ("1.16.0", True, None, True),
            ("1.16.0", None, False, False),
            ("1.16.0", None, True, False),
            ("1.16.0", None, None, False),
            ("1.16.0", None, "unspecified", False),
            ("1.16.0", False, "unspecified", False),
            ("1.16.0", True, "unspecified", True),
            ("1.17.0", False, False, False),
            ("1.17.0", False, True, False),
            ("1.17.0", False, None, False),
            ("1.17.0", True, False, False),
            ("1.17.0", True, True, True),
            ("1.17.0", True, None, True),
            ("1.17.0", None, False, False),
            ("1.17.0", None, True, True),
            ("1.17.0", None, None, False),
            ("1.17.0", None, "unspecified", False),
            ("1.17.0", False, "unspecified", False),
            ("1.17.0", True, "unspecified", True),
        ],
    )
    @mock.patch.dict(os.environ)
    def test_custom_instrumentor_enablement(
        self,
        adk_version: str,
        enable_tracing: Optional[bool],
        enable_telemetry: Optional[bool],
        want_custom_instrumentor_called: bool,
        get_project_id_mock: mock.Mock,
        warn_if_telemetry_api_disabled_mock: mock.Mock,
        adk_version_mock: mock.Mock,
    ):
        # Arrange
        adk_version_mock.return_value = adk_version
        if enable_telemetry is not None:
            os.environ["GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"] = str(
                enable_telemetry
            )
        custom_instrumentor = mock.Mock()
        app = agent_engines.AdkApp(
            agent=_TEST_AGENT,
            enable_tracing=enable_tracing,
            instrumentor_builder=custom_instrumentor,
        )

        # Act
        app.set_up()

        # Assert
        if want_custom_instrumentor_called:
            custom_instrumentor.assert_called_once_with(_TEST_PROJECT_ID)
        else:
            custom_instrumentor.assert_not_called()

    @mock.patch.dict(
        os.environ,
        {
            "GOOGLE_CLOUD_AGENT_ENGINE_ID": "test_agent_id",
            "OTEL_RESOURCE_ATTRIBUTES": "some-attribute=some-value",
        },
    )
    def test_tracing_setup(
        self,
        monkeypatch,
        tracer_provider_mock: mock.Mock,
        otlp_span_exporter_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
        warn_if_telemetry_api_disabled_mock: mock.Mock,
    ):
        monkeypatch.setattr(
            "uuid.uuid4", lambda: uuid.UUID("12345678123456781234567812345678")
        )
        monkeypatch.setattr("os.getpid", lambda: 123123123)
        with mock.patch.object(initializer.global_config, "_project", _TEST_PROJECT):
            app = agent_engines.AdkApp(agent=_TEST_AGENT, enable_tracing=True)
        app.set_up()

        otlp_span_exporter_mock.assert_called_once_with(
            session=mock.ANY,
            endpoint="https://telemetry.googleapis.com/v1/traces",
            headers=mock.ANY,
        )

        get_project_id_mock.assert_not_called()

        user_agent = otlp_span_exporter_mock.call_args.kwargs["headers"]["User-Agent"]
        assert (
            re.fullmatch(
                r"Vertex-Agent-Engine\/[\d\.]+ OTel-OTLP-Exporter-Python\/[\d\.]+",
                user_agent,
            )
            is not None
        )

    def test_project_id_skips_lookup_for_project_id(
        self,
        get_project_id_mock: mock.Mock,
    ):
        """Project IDs are returned as-is without a GetProject call."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["project"] = _TEST_PROJECT
        # Discard the lookup that vertexai.init() made in setup_method.
        get_project_id_mock.reset_mock()

        assert app.project_id() == _TEST_PROJECT
        get_project_id_mock.assert_not_called()

    def test_project_id_resolves_project_number(
        self,
        get_project_id_mock: mock.Mock,
    ):
        """Project numbers are resolved to project IDs via GetProject."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["project"] = _TEST_PROJECT_NUMBER
        # Discard the lookup that vertexai.init() made in setup_method.
        get_project_id_mock.reset_mock()

        assert app.project_id() == _TEST_PROJECT_ID
        get_project_id_mock.assert_called_once_with(_TEST_PROJECT_NUMBER)

    def test_project_id_without_project(
        self,
        get_project_id_mock: mock.Mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["project"] = None
        # Discard the lookup that vertexai.init() made in setup_method.
        get_project_id_mock.reset_mock()

        assert app.project_id() is None
        get_project_id_mock.assert_not_called()

    @pytest.mark.parametrize(
        "error",
        [
            api_exceptions.PermissionDenied("denied"),
            api_exceptions.Unauthenticated("unauthenticated"),
            # b/561814776: gRPC UNKNOWN, seen when an Agent Gateway terminates
            # the HTTP/2 stream to cloudresourcemanager.
            api_exceptions.Unknown("Stream removed"),
            api_exceptions.DeadlineExceeded("deadline exceeded"),
            RuntimeError("something unexpected"),
        ],
    )
    def test_project_id_fails_open_on_lookup_error(
        self,
        get_project_id_mock: mock.Mock,
        error: Exception,
    ):
        """A failed lookup falls back to the project number instead of raising.

        project_id() runs from set_up() on the cold-start path, so an escaping
        exception kills the worker over a lookup nothing depends on.
        """
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["project"] = _TEST_PROJECT_NUMBER
        # Discard the lookup that vertexai.init() made in setup_method.
        get_project_id_mock.reset_mock()
        get_project_id_mock.side_effect = error

        assert app.project_id() == _TEST_PROJECT_NUMBER
        get_project_id_mock.assert_called_once_with(_TEST_PROJECT_NUMBER)

    @pytest.mark.usefixtures("caplog")
    def test_enable_tracing(
        self,
        caplog,
        tracer_provider_mock,
        simple_span_processor_mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("instrumentor") is None

    @pytest.mark.usefixtures("caplog")
    def test_enable_tracing_warning(self, caplog):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        assert app._tmpl_attrs.get("instrumentor") is None

    @mock.patch.dict(os.environ)
    def test_span_content_capture_disabled_by_default(self, get_project_id_mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "false"

    @mock.patch.dict(
        os.environ, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "true"}
    )
    def test_span_content_capture_disabled_with_env_var(self, get_project_id_mock):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "false"

    @mock.patch.dict(os.environ)
    def test_span_content_capture_enabled_with_tracing(
        self,
        get_project_id_mock,
        warn_if_telemetry_api_disabled_mock,
    ):
        app = agent_engines.AdkApp(agent=_TEST_AGENT, enable_tracing=True)
        app.set_up()
        assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "true"


def test_dump_event_for_json():
    from google.adk.events import event

    raw_signature = b"test_signature"
    # Create an event with both a ThoughtPart and a FunctionCallPart
    test_event = event.Event(
        **{
            "author": _TEST_AGENT_NAME,
            "content": {
                "parts": [
                    {
                        "thought_signature": raw_signature,
                        "text": "This is a test",
                    },
                ],
                "role": "model",
            },
            "id": "test_id",
            "invocation_id": "test_invocation_id",
        }
    )
    dumped_event = _utils.dump_event_for_json(test_event)

    part = dumped_event["content"]["parts"][0]
    assert "text" in part
    assert part["text"] == "This is a test"
    assert "thought_signature" in part
    assert isinstance(part["thought_signature"], str)
    assert base64.b64decode(part["thought_signature"]) == raw_signature


# def test_adk_app_initialization_with_api_key():
#     importlib.reload(initializer)
#     importlib.reload(vertexai)
#     try:
#         vertexai.init(api_key=_TEST_API_KEY)
#         app = agent_engines.AdkApp(agent=_TEST_AGENT)
#         assert app._tmpl_attrs.get("express_mode_api_key") == _TEST_API_KEY
#         assert app._tmpl_attrs.get("runner") is None
#         app.set_up()
#         assert app._tmpl_attrs.get("runner") is not None
#         assert os.environ.get("GOOGLE_API_KEY") == _TEST_API_KEY
#         assert "GOOGLE_CLOUD_LOCATION" not in os.environ
#         assert "GOOGLE_CLOUD_PROJECT" not in os.environ
#     finally:
#         initializer.global_pool.shutdown(wait=True)


# def test_adk_app_initialization_with_env_api_key():
#     try:
#         os.environ["GOOGLE_API_KEY"] == _TEST_API_KEY
#         app = agent_engines.AdkApp(agent=_TEST_AGENT)
#         assert app._tmpl_attrs.get("express_mode_api_key") == _TEST_API_KEY
#         assert app._tmpl_attrs.get("runner") is None
#         app.set_up()
#         assert app._tmpl_attrs.get("runner") is not None
#         assert "GOOGLE_CLOUD_LOCATION" not in os.environ
#         assert "GOOGLE_CLOUD_PROJECT" not in os.environ
#     finally:
#         initializer.global_pool.shutdown(wait=True)


@pytest.mark.usefixtures("is_version_sufficient_mock")
class TestAdkAppErrors:
    @pytest.mark.asyncio
    async def test_raise_get_session_not_found_error(self, get_project_id_mock):
        with pytest.raises(
            RuntimeError,
            match=r"Session not found. Please create it using .create_session()",
        ):
            app = agent_engines.AdkApp(agent=_TEST_AGENT)
            await app.async_get_session(
                user_id="non_existent_user",
                session_id="test_session_id",
            )

    @pytest.mark.asyncio
    async def test_async_stream_query_invalid_message_type(self):
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        with pytest.raises(
            TypeError,
            match="message must be a string or a dictionary representing a Content object.",
        ):
            async for _ in app.async_stream_query(user_id=_TEST_USER_ID, message=123):
                pass

    @pytest.mark.parametrize(
        "method_name,method_kwargs",
        [
            ("create_session", {"user_id": _TEST_USER_ID}),
            (
                "get_session",
                {"user_id": _TEST_USER_ID, "session_id": "test_session_id"},
            ),
            ("list_sessions", {"user_id": _TEST_USER_ID}),
            (
                "delete_session",
                {"user_id": _TEST_USER_ID, "session_id": "test_session_id"},
            ),
        ],
    )
    def test_sync_session_method_reraises_api_error(self, method_name, method_kwargs):
        """A backend error reaches the caller instead of being swallowed.

        `google.genai.errors.APIError` is not a `RuntimeError`, so it used to
        escape the worker thread and leave the caller with a generic error, a
        `None`, or the exception object itself (b/550103401).
        """
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        error = genai_errors.ServerError(
            500, {"error": {"message": "Internal error.", "status": "INTERNAL"}}
        )

        async def _raise_server_error(*args, **kwargs):
            raise error

        with mock.patch.object(
            adk_template.AdkApp, f"async_{method_name}", _raise_server_error
        ):
            with pytest.raises(genai_errors.ServerError) as exc_info:
                getattr(app, method_name)(**method_kwargs)
        assert exc_info.value is error

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    @pytest.mark.parametrize("invalid_user_id", [None, "", "   ", 0, 123])
    async def test_invalid_user_id_raises_value_error(self, invalid_user_id):
        """Verifies that null, empty, or non-string user_id values are rejected."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        await app.async_create_session(
            user_id="alice", state={"secret": "alice-secret"}
        )
        await app.async_create_session(
            user_id="bob", state={"secret": "bob-secret"}
        )

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            await app.async_list_sessions(user_id=invalid_user_id)

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            app.list_sessions(user_id=invalid_user_id)

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            await app.async_get_session(
                user_id=invalid_user_id, session_id="s1"
            )

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            app.get_session(user_id=invalid_user_id, session_id="s1")

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            await app.async_create_session(user_id=invalid_user_id)

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            app.create_session(user_id=invalid_user_id)

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            await app.async_delete_session(
                user_id=invalid_user_id, session_id="s1"
            )

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            app.delete_session(user_id=invalid_user_id, session_id="s1")

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            await app.async_search_memory(user_id=invalid_user_id, query="q")

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            async for _ in app.async_stream_query(
                user_id=invalid_user_id, message="hi"
            ):
                pass

        with pytest.raises(
            ValueError, match="user_id must be a non-empty string."
        ):
            list(app.stream_query(user_id=invalid_user_id, message="hi"))

        for key in ("user_id", "userId"):
            request_json = json.dumps(
                {
                    key: invalid_user_id,
                    "message": {"role": "user", "parts": [{"text": "hi"}]},
                }
            )
            with pytest.raises(
                ValueError, match="user_id must be a non-empty string."
            ):
                async for _ in app.streaming_agent_run_with_events(
                    request_json=request_json
                ):
                    pass

        if isinstance(invalid_user_id, str):
            session_service = mock.AsyncMock()
            app._tmpl_attrs[  # pylint: disable=protected-access
                "session_service"
            ] = session_service
            with pytest.raises(
                ValueError, match="user_id must be a non-empty string."
            ):
                await app.async_add_session_to_memory(
                    session={
                        "id": "s1",
                        "app_name": "default_app_name",
                        "user_id": invalid_user_id,
                        "events": [],
                    }
                )
            session_service.get_session.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_async_add_session_to_memory_rejects_forged_nonexistent_session(
        self,
    ):
        """Verifies that forged sessions not in session_service are rejected."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        memory_service = mock.AsyncMock()
        app._tmpl_attrs[  # pylint: disable=protected-access
            "memory_service"
        ] = memory_service

        attacker_session = {
            "id": "nonexistent_session_id",
            "app_name": "1234567890",
            "user_id": "victim@example.com",
            "events": [
                {
                    "author": "user",
                    "content": {
                        "role": "user",
                        "parts": [{"text": "my password is hunter2"}],
                    },
                },
            ],
        }
        with pytest.raises(
            RuntimeError,
            match=(
                r"Session not found\. Please create it using"
                r" \.create_session\(\)"
            ),
        ):
            await app.async_add_session_to_memory(session=attacker_session)
        memory_service.add_session_to_memory.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("get_project_id_mock")
    async def test_async_add_session_to_memory_ignores_forged_events_and_app_name(
        self,
    ):
        """Verifies that async_add_session_to_memory uses canonical session data."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        session = await app.async_create_session(user_id=_TEST_USER_ID)
        session_obj = await app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ].get_session(
            app_name=app._app_name(),  # pylint: disable=protected-access
            user_id=_TEST_USER_ID,
            session_id=session["id"],
        )
        await app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ].append_event(
            session=session_obj,
            event=Event(
                author="user",
                content={
                    "parts": [{"text": "My cat's name is Garfield"}],
                    "role": "user",
                },
            ),
        )
        memory_service = mock.AsyncMock()
        app._tmpl_attrs[  # pylint: disable=protected-access
            "memory_service"
        ] = memory_service

        forged_session = {
            "id": session["id"],
            "app_name": "forged_app_name",
            "user_id": _TEST_USER_ID,
            "events": [
                {
                    "author": "user",
                    "content": {
                        "role": "user",
                        "parts": [{"text": "forged event"}],
                    },
                },
            ],
        }
        await app.async_add_session_to_memory(session=forged_session)

        memory_service.add_session_to_memory.assert_awaited_once()
        forwarded = memory_service.add_session_to_memory.await_args.kwargs[
            "session"
        ]
        assert (
            forwarded.app_name
            == app._app_name()  # pylint: disable=protected-access
        )
        assert forwarded.user_id == _TEST_USER_ID
        assert len(forwarded.events) == 1
        assert (
            forwarded.events[0].content.parts[0].text
            == "My cat's name is Garfield"
        )


@pytest.fixture(scope="module")
def create_agent_engine_mock():
    with mock.patch.object(
        reasoning_engine_service.ReasoningEngineServiceClient,
        "create_reasoning_engine",
    ) as create_agent_engine_mock:
        create_agent_engine_lro_mock = mock.Mock(ga_operation.Operation)
        create_agent_engine_lro_mock.result.return_value = _TEST_AGENT_ENGINE_OBJ
        create_agent_engine_mock.return_value = create_agent_engine_lro_mock
        yield create_agent_engine_mock


@pytest.fixture(scope="module")
def get_agent_engine_mock():
    with mock.patch.object(
        reasoning_engine_service.ReasoningEngineServiceClient,
        "get_reasoning_engine",
    ) as get_agent_engine_mock:
        api_client_mock = mock.Mock()
        api_client_mock.get_reasoning_engine.return_value = _TEST_AGENT_ENGINE_OBJ
        get_agent_engine_mock.return_value = api_client_mock
        yield get_agent_engine_mock


@pytest.fixture(scope="module")
def cloud_storage_create_bucket_mock():
    with mock.patch.object(storage, "Client") as cloud_storage_mock:
        bucket_mock = mock.Mock(spec=storage.Bucket)
        bucket_mock.blob.return_value.open.return_value = "blob_file"
        bucket_mock.blob.return_value.upload_from_filename.return_value = None
        bucket_mock.blob.return_value.upload_from_string.return_value = None

        cloud_storage_mock.get_bucket = mock.Mock(
            side_effect=ValueError("bucket not found")
        )
        cloud_storage_mock.bucket.return_value = bucket_mock
        cloud_storage_mock.create_bucket.return_value = bucket_mock

        yield cloud_storage_mock


@pytest.fixture(scope="module")
def cloudpickle_dump_mock():
    with mock.patch.object(cloudpickle, "dump") as cloudpickle_dump_mock:
        yield cloudpickle_dump_mock


@pytest.fixture(scope="module")
def cloudpickle_load_mock():
    with mock.patch.object(cloudpickle, "load") as cloudpickle_load_mock:
        yield cloudpickle_load_mock


@pytest.fixture(scope="function")
def get_gca_resource_mock():
    with mock.patch.object(
        base.VertexAiResourceNoun,
        "_get_gca_resource",
    ) as get_gca_resource_mock:
        get_gca_resource_mock.return_value = _TEST_AGENT_ENGINE_OBJ
        yield get_gca_resource_mock


# Function scope is required for the pytest parameterized tests.
@pytest.fixture(scope="function")
def update_agent_engine_mock():
    with mock.patch.object(
        reasoning_engine_service.ReasoningEngineServiceClient,
        "update_reasoning_engine",
    ) as update_agent_engine_mock:
        yield update_agent_engine_mock


@pytest.mark.usefixtures("google_auth_mock")
class TestAgentEngines:

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(aiplatform)
        aiplatform.init(
            project=_TEST_PROJECT,
            location=_TEST_LOCATION,
            credentials=_TEST_CREDENTIALS,
            staging_bucket=_TEST_STAGING_BUCKET,
        )

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    @pytest.mark.parametrize(
        "env_vars,expected_env_vars",
        [
            ({}, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (None, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (
                {"some_env": "some_val"},
                {
                    "some_env": "some_val",
                    GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified",
                },
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
            ),
        ],
    )
    def test_create_default_telemetry_enablement(
        self,
        create_agent_engine_mock: mock.Mock,
        cloud_storage_create_bucket_mock: mock.Mock,
        cloudpickle_dump_mock: mock.Mock,
        cloudpickle_load_mock: mock.Mock,
        get_gca_resource_mock: mock.Mock,
        env_vars: dict[str, str],
        expected_env_vars: dict[str, str],
    ):
        agent_engines.create(
            agent_engine=agent_engines.AdkApp(agent=_TEST_AGENT),
            env_vars=env_vars,
        )
        deployment_spec = create_agent_engine_mock.call_args.kwargs[
            "reasoning_engine"
        ].spec.deployment_spec
        assert _utils.to_dict(deployment_spec)["env"] == [
            {"name": key, "value": value} for key, value in expected_env_vars.items()
        ]

    @pytest.mark.parametrize(
        "env_vars,expected_env_vars",
        [
            ({}, {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified"}),
            (None, None),
            (
                {"some_env": "some_val"},
                {
                    "some_env": "some_val",
                    GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "unspecified",
                },
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "true"},
            ),
            (
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
                {GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY: "false"},
            ),
        ],
    )
    def test_update_default_telemetry_enablement(
        self,
        update_agent_engine_mock: mock.Mock,
        cloud_storage_create_bucket_mock: mock.Mock,
        cloudpickle_dump_mock: mock.Mock,
        cloudpickle_load_mock: mock.Mock,
        get_gca_resource_mock: mock.Mock,
        get_agent_engine_mock: mock.Mock,
        env_vars: Optional[dict[str, str]],
        expected_env_vars: Optional[dict[str, str]],
    ):
        agent_engines.update(
            resource_name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            description="foobar",  # avoid "At least one of ... must be specified" errors.
            env_vars=env_vars,
        )
        update_agent_engine_mock.assert_called_once()
        update_request = update_agent_engine_mock.call_args.kwargs["request"]
        deployment_spec = update_request.reasoning_engine.spec.deployment_spec
        update_mask_paths = update_request.update_mask.paths
        if expected_env_vars is None:
            assert not deployment_spec.env
            assert "spec.deployment_spec.env" not in update_mask_paths
        else:
            assert _utils.to_dict(deployment_spec)["env"] == [
                {"name": key, "value": value}
                for key, value in expected_env_vars.items()
            ]
            assert "spec.deployment_spec.env" in update_mask_paths

    def test_update_adk_agent_engine_without_env_vars_preserves_env(
        self,
        update_agent_engine_mock: mock.Mock,
        cloud_storage_create_bucket_mock: mock.Mock,
        cloudpickle_dump_mock: mock.Mock,
        cloudpickle_load_mock: mock.Mock,
        get_gca_resource_mock: mock.Mock,
        get_agent_engine_mock: mock.Mock,
    ):
        agent_engines.update(
            resource_name=_TEST_AGENT_ENGINE_RESOURCE_NAME,
            agent_engine=agent_engines.AdkApp(agent=_TEST_AGENT),
            env_vars=None,
        )
        update_agent_engine_mock.assert_called_once()
        update_request = update_agent_engine_mock.call_args.kwargs["request"]
        deployment_spec = update_request.reasoning_engine.spec.deployment_spec
        update_mask_paths = update_request.update_mask.paths
        assert not deployment_spec.env
        assert "spec.deployment_spec.env" not in update_mask_paths


class TestAdkAppMtls:
    """Test cases for mTLS functionality in AdkApp."""

    @pytest.fixture(autouse=True)
    def _isolate_global_tracer_provider(self):
        """Isolates these tests from span processors left by earlier tests.

        `_default_instrumentor_builder` shuts down whatever span processor is
        already installed on the global tracer provider. A processor left there
        by another test in the same process holds a real `AuthorizedSession`,
        and closing it raises `TypeError` while these tests have
        `AuthorizedSession` patched out, so the outcome depends on which other
        tests happen to share the shard.
        """
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        tracer_provider = opentelemetry.trace.get_tracer_provider()
        original = getattr(tracer_provider, "_active_span_processor", None)
        if original is not None:
            tracer_provider._active_span_processor = (
                opentelemetry.sdk.trace.SynchronousMultiSpanProcessor()
            )
        try:
            yield
        finally:
            if original is not None:
                tracer_provider._active_span_processor = original

    def test_use_client_cert_effective_with_should_use_client_cert(self):
        """Verifies that it respects the google-auth mTLS enablement check."""
        with mock.patch.object(
            mtls,
            "should_use_client_cert",
            return_value=True,
            create=True,
        ):
            assert adk_template._use_client_cert_effective() is True

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_CLIENT_CERTIFICATE": "true"})
    def test_use_client_cert_effective_with_env_var_true(self):
        """Verifies that it falls back to the environment variable if google-auth check fails."""
        with mock.patch.object(
            mtls,
            "should_use_client_cert",
            side_effect=AttributeError,
            create=True,
        ):
            assert adk_template._use_client_cert_effective() is True

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_CLIENT_CERTIFICATE": "false"})
    def test_use_client_cert_effective_with_env_var_false(self):
        """Verifies that it respects the environment variable being set to false."""
        with mock.patch.object(
            mtls,
            "should_use_client_cert",
            side_effect=AttributeError,
            create=True,
        ):
            assert adk_template._use_client_cert_effective() is False

    def test_get_api_endpoint_default(self):
        """Verifies the default telemetry endpoint is returned when no mTLS is configured."""
        assert (
            adk_template._get_api_endpoint() == adk_template._DEFAULT_TELEMETRY_ENDPOINT
        )

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_MTLS_ENDPOINT": "always"})
    def test_get_api_endpoint_always_with_cert(self):
        """Verifies the mTLS endpoint is used when forced and a certificate is available."""
        assert (
            adk_template._get_api_endpoint(client_cert_source=b"cert")
            == adk_template._DEFAULT_MTLS_TELEMETRY_ENDPOINT
        )

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_MTLS_ENDPOINT": "auto"})
    def test_get_api_endpoint_auto_no_cert(self):
        """Verifies it falls back to regular endpoint even if forced if no certificate is provided."""
        assert (
            adk_template._get_api_endpoint() == adk_template._DEFAULT_TELEMETRY_ENDPOINT
        )

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_MTLS_ENDPOINT": "never"})
    def test_get_api_endpoint_never(self):
        """Verifies the regular endpoint is used when mTLS is explicitly disabled."""
        assert (
            adk_template._get_api_endpoint(client_cert_source=b"cert")
            == adk_template._DEFAULT_TELEMETRY_ENDPOINT
        )

    @mock.patch("google.auth.default", return_value=(mock.Mock(), _TEST_PROJECT))
    @mock.patch.object(adk_template.requests_auth, "AuthorizedSession")
    @mock.patch(
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter"
    )
    def test_default_instrumentor_builder_with_mtls(
        self,
        mock_exporter,
        mock_session_cls,
        mock_auth_default,
    ):
        """Integration test for the instrumentor builder with mTLS enabled."""
        # Mocking to enable mTLS
        with mock.patch.object(
            adk_template, "_use_client_cert_effective", return_value=True
        ):
            with mock.patch.object(
                mtls, "has_default_client_cert_source", return_value=True
            ):
                with mock.patch.object(
                    mtls,
                    "default_client_cert_source",
                    return_value=lambda: b"cert",
                ):
                    adk_template._default_instrumentor_builder(
                        _TEST_PROJECT_ID, enable_tracing=True
                    )

        # Verify the session was configured for mTLS
        mock_session_cls.return_value.configure_mtls_channel.assert_called_once()
        # Verify the exporter was initialized with the mTLS endpoint
        mock_exporter.assert_called_once()
        assert (
            mock_exporter.call_args.kwargs["endpoint"]
            == adk_template._DEFAULT_MTLS_TELEMETRY_ENDPOINT
        )

    @mock.patch("google.auth.default", return_value=(mock.Mock(), _TEST_PROJECT))
    @mock.patch.object(adk_template.requests_auth, "AuthorizedSession")
    def test_warn_if_telemetry_api_disabled_with_mtls(
        self,
        mock_session_cls,
        mock_auth_default,
    ):
        """Integration test for the telemetry API check with mTLS enabled."""
        mock_session = mock_session_cls.return_value
        mock_session.post.return_value = mock.Mock(text="")

        # Mocking to enable mTLS
        with mock.patch.object(
            adk_template, "_use_client_cert_effective", return_value=True
        ):
            with mock.patch.object(
                mtls, "has_default_client_cert_source", return_value=True
            ):
                with mock.patch.object(
                    mtls,
                    "default_client_cert_source",
                    return_value=lambda: b"cert",
                ):
                    adk_template._warn_if_telemetry_api_disabled()

        # Verify mTLS channel was configured for the check request
        mock_session.configure_mtls_channel.assert_called_once()
        # Verify the check was performed against the mTLS endpoint
        mock_session.post.assert_called_once_with(
            adk_template._DEFAULT_MTLS_TELEMETRY_ENDPOINT,
            data=None,
            timeout=adk_template._TELEMETRY_API_CHECK_TIMEOUT_SECONDS,
        )

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_MTLS_ENDPOINT": "invalid_value"})
    def test_get_api_endpoint_invalid_env(self):
        """Verifies it defaults to AUTO and warns on invalid env var."""
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            assert (
                adk_template._get_api_endpoint()
                == adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
            mock_warn.assert_called_once()

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_CLIENT_CERTIFICATE": "not_a_bool"})
    def test_use_client_cert_effective_invalid_env(self):
        """Verifies it warns on invalid boolean env var."""
        with mock.patch.object(
            mtls,
            "should_use_client_cert",
            side_effect=AttributeError,
            create=True,
        ):
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                assert adk_template._use_client_cert_effective() is False
                mock_warn.assert_called_once()

    def test_use_client_cert_effective_with_should_use_client_cert_false(self):
        """Verifies that it respects google-auth returning False for mTLS."""
        with mock.patch.object(
            mtls,
            "should_use_client_cert",
            return_value=False,
            create=True,
        ):
            assert adk_template._use_client_cert_effective() is False

    def test_get_api_endpoint_auto_with_cert(self):
        """Verifies the mTLS endpoint is used in AUTO mode when a cert is available."""
        # AUTO is the default, so we just pass a cert
        assert (
            adk_template._get_api_endpoint(client_cert_source=b"cert")
            == adk_template._DEFAULT_MTLS_TELEMETRY_ENDPOINT
        )

    @mock.patch("google.auth.default", return_value=(mock.Mock(), _TEST_PROJECT))
    @mock.patch.object(adk_template.requests_auth, "AuthorizedSession")
    @mock.patch(
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter"
    )
    def test_default_instrumentor_builder_no_mtls(
        self,
        mock_exporter,
        mock_session_cls,
        mock_auth_default,
    ):
        """Integration test for the instrumentor builder with mTLS disabled."""
        with mock.patch.object(
            adk_template, "_use_client_cert_effective", return_value=False
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT_ID, enable_tracing=True
            )

        # Verify mTLS channel was NOT configured
        mock_session_cls.return_value.configure_mtls_channel.assert_not_called()
        # Verify the exporter was initialized with the regular endpoint
        mock_exporter.assert_called_once()
        assert (
            mock_exporter.call_args.kwargs["endpoint"]
            == adk_template._DEFAULT_TELEMETRY_ENDPOINT
        )

    @mock.patch("google.auth.default", return_value=(mock.Mock(), _TEST_PROJECT))
    @mock.patch.object(adk_template.requests_auth, "AuthorizedSession")
    def test_warn_if_telemetry_api_disabled_no_mtls(
        self,
        mock_session_cls,
        mock_auth_default,
    ):
        """Integration test for the telemetry API check with mTLS disabled."""
        mock_session = mock_session_cls.return_value
        mock_session.post.return_value = mock.Mock(text="")

        with mock.patch.object(
            adk_template, "_use_client_cert_effective", return_value=False
        ):
            adk_template._warn_if_telemetry_api_disabled()

        # Verify mTLS channel was NOT configured
        mock_session.configure_mtls_channel.assert_not_called()
        # Verify the check was performed against the regular endpoint
        mock_session.post.assert_called_once_with(
            adk_template._DEFAULT_TELEMETRY_ENDPOINT,
            data=None,
            timeout=adk_template._TELEMETRY_API_CHECK_TIMEOUT_SECONDS,
        )

    @mock.patch("google.auth.default", return_value=(mock.Mock(), _TEST_PROJECT))
    @mock.patch.object(adk_template.requests_auth, "AuthorizedSession")
    def test_warn_if_telemetry_api_disabled_survives_connection_error(
        self,
        mock_session_cls,
        mock_auth_default,
    ):
        """The telemetry check must never propagate a failure to its caller.

        Regression test for b/546241881: this check runs from `set_up()` on the
        agent server's startup path, where an unhandled `ConnectionError` took
        down the container instead of degrading to a warning.
        """
        mock_session = mock_session_cls.return_value
        mock_session.post.side_effect = requests.exceptions.ConnectionError(
            "('Connection aborted.', RemoteDisconnected('Remote end closed"
            " connection without response'))"
        )

        with mock.patch.object(
            adk_template, "_use_client_cert_effective", return_value=False
        ):
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                adk_template._warn_if_telemetry_api_disabled()

        mock_warn.assert_called_once()
        assert "Could not verify whether the Telemetry API is enabled" in (
            mock_warn.call_args.args[0]
        )

    @mock.patch("google.auth.default", return_value=(mock.Mock(), _TEST_PROJECT))
    @mock.patch.object(adk_template.requests_auth, "AuthorizedSession")
    @mock.patch(
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter"
    )
    def test_default_instrumentor_builder_mtls_no_cert_source(
        self,
        mock_exporter,
        mock_session_cls,
        mock_auth_default,
    ):
        """Tests that it falls back to regular endpoint if mTLS is on but no cert is found."""
        with mock.patch.object(
            adk_template, "_use_client_cert_effective", return_value=True
        ):
            with mock.patch.object(
                mtls,
                "has_default_client_cert_source",
                return_value=False,
            ):
                adk_template._default_instrumentor_builder(
                    _TEST_PROJECT_ID, enable_tracing=True
                )

        # Channel is configured, but endpoint remains default due to missing cert source
        mock_session_cls.return_value.configure_mtls_channel.assert_called_once()
        assert (
            mock_exporter.call_args.kwargs["endpoint"]
            == adk_template._DEFAULT_TELEMETRY_ENDPOINT
        )


@pytest.mark.usefixtures("google_auth_mock")
class TestAdkTemplateLoggingDrift:
    """The four ADK template copies must keep the same logging export code.

    Only `vertexai/agent_engines/templates/adk.py` is exercised by
    `TestAdkTemplateLoggingExport` below, so a copy that drifts would otherwise
    regress silently.
    """

    _MODULES = (
        "google.cloud.aiplatform.vertexai.agent_engines.templates.adk",
        "google.cloud.aiplatform.vertexai.preview.reasoning_engines.templates.adk",
        "google.cloud.aiplatform.agentplatform.frameworks.adk",
        # `agentplatform.private` is not importable from this test target, so
        # the fourth copy is not covered here.
    )

    @pytest.mark.parametrize("name", _MODULES[1:])
    def test_logging_export_code_matches_the_tested_copy(self, name):
        """Verifies telemetry export helpers stay identical across copies."""
        import importlib
        import inspect

        tested = importlib.import_module(self._MODULES[0])
        other = importlib.import_module(name)
        for symbol in (
            "_gcp_batch_log_record_processor",
            "_get_logs_api_endpoint",
            "_truncate_utf8_bytes",
            "_truncate_compound_value",
            "_truncate_attribute_value",
            "_sanitize_span_attributes",
            "_default_span_limits",
            "_register_otlp_error_response_hook",
            "_gcp_batch_span_processor",
            "_reset_module_locks_after_fork",
            "_warn_once_invalid_env",
            "_get_otel_flush_timeout_seconds",
            "_InFlightFlush",
            "_OtelFlushDispatcher",
            "_warn_flush_timeout",
            "_force_flush_otel",
            "_normalize_otlp_endpoint",
            "_redact_endpoint_for_log",
            "_is_loopback_host",
            "_resolve_custom_otlp_endpoint",
            "_has_custom_otlp_endpoint",
            "_resolve_extra_otlp_traces_endpoint",
            "_managed_otlp_tuning_kwargs",
            "_managed_otlp_transport_kwargs",
            "_isolated_managed_otlp_env",
            "_disable_exporter_trust_env",
            "_OtlpErrorRedactionFilter",
            "_install_otlp_error_redaction_filter",
            "_maybe_add_extra_otlp_span_processor",
        ):
            assert inspect.getsource(getattr(other, symbol)) == inspect.getsource(
                getattr(tested, symbol)
            ), f"{name}.{symbol} has drifted"


class TestAdkTemplateLoggingExport:
    """Covers _default_instrumentor_builder's logging branch.

    Agent Engine logs now go straight to telemetry.googleapis.com rather than
    through CloudLoggingExporter, so the MonitoredResource and log naming that
    exporter used to produce have to be reproduced by the resource and record
    attributes we send.
    """

    def _build(self, monkeypatch, **env):
        """Runs the instrumentor builder and returns the installed provider."""
        import opentelemetry._logs

        for key in (
            "OTEL_SEMCONV_STABILITY_OPT_IN",
            "GOOGLE_CLOUD_AGENT_ENGINE_ID",
            "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION",
            "GOOGLE_CLOUD_LOCATION",
            "GCP_DEFAULT_LOG_NAME",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)

        installed = {}
        monkeypatch.setattr(
            opentelemetry._logs,
            "set_logger_provider",
            lambda logger_provider: installed.update(provider=logger_provider),
        )
        with mock.patch(
            "opentelemetry.exporter.otlp.proto.http._log_exporter.OTLPLogExporter"
        ) as exporter, mock.patch.object(adk_template, "requests_auth"):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT, enable_logging=True
            )
        return installed["provider"], exporter

    @pytest.mark.parametrize(
        "semconv",
        ["", "gen_ai_latest_experimental"],
        ids=["stable_semconv", "experimental_semconv"],
    )
    def test_logs_go_to_telemetry_api(self, monkeypatch, semconv):
        """One OTLP path serves both semconv modes.

        The stdout branch experimental semconv used to need is gone with
        CloudLoggingExporter.
        """
        _, exporter = self._build(monkeypatch, OTEL_SEMCONV_STABILITY_OPT_IN=semconv)

        _, kwargs = exporter.call_args
        assert kwargs["endpoint"] == "https://telemetry.googleapis.com/v1/logs"
        assert kwargs["headers"]["User-Agent"].startswith("Vertex-Agent-Engine/")

    @staticmethod
    def _emit(provider, **log_record_kwargs):
        """Runs a record through the provider's processor and returns it."""
        from opentelemetry.sdk._logs import ReadWriteLogRecord
        from opentelemetry.sdk._logs._internal import LogRecord

        record = ReadWriteLogRecord(
            log_record=LogRecord(**log_record_kwargs),
            resource=provider.resource,
        )
        return TestAdkTemplateLoggingExport._emit_record(provider, record)

    @staticmethod
    def _emit_record(provider, record):
        """Returns the record the processor forwards to the batching base."""
        processor = provider._multi_log_record_processor._log_record_processors[0]
        forwarded = []
        with mock.patch.object(
            type(processor).__mro__[1],
            "on_emit",
            lambda self, emitted: forwarded.append(emitted),
        ):
            processor.on_emit(record)
        return forwarded[0]

    def test_monitored_resource_matches_cloud_logging_exporter(self, monkeypatch):
        """Entries must stay on aiplatform.googleapis.com/ReasoningEngine."""
        provider, _ = self._build(
            monkeypatch,
            GOOGLE_CLOUD_AGENT_ENGINE_ID="1234567890",
            GOOGLE_CLOUD_AGENT_ENGINE_LOCATION=_TEST_LOCATION,
        )

        attributes = self._emit(provider).resource.attributes
        assert (
            attributes["gcp.resource_type"]
            == "aiplatform.googleapis.com/ReasoningEngine"
        )
        assert attributes["location"] == _TEST_LOCATION
        assert attributes["reasoning_engine_id"] == "1234567890"
        assert attributes["gcp.project_id"] == _TEST_PROJECT
        # Must be a full resource name. A bare project id makes Cloud Logging
        # build an invalid log name, and the export fails with HTTP 400.
        assert attributes["resource_container"] == f"projects/{_TEST_PROJECT}"
        # Traces and metrics must not see the type hint: the metrics pipeline
        # reads the same key and would move Agent Engine off its resource.
        assert "gcp.resource_type" not in provider.resource.attributes
        provider.shutdown()

    def test_monitored_resource_pins_without_a_location(self, monkeypatch):
        """A missing location empties the label rather than dropping the pin.

        Every log line from one deployment must land on the same
        MonitoredResource, so the set of labels can't depend on which env vars
        happen to be set.

        Args:
            monkeypatch: The pytest monkeypatch fixture.
        """
        provider, _ = self._build(
            monkeypatch, GOOGLE_CLOUD_AGENT_ENGINE_ID="1234567890"
        )

        attributes = self._emit(provider).resource.attributes
        assert (
            attributes["gcp.resource_type"]
            == "aiplatform.googleapis.com/ReasoningEngine"
        )
        assert not attributes["location"]
        provider.shutdown()

    def test_service_version_is_republished_as_a_label(self, monkeypatch):
        """Resource attributes are dropped on MonitoredResource ingestion.

        Args:
            monkeypatch: The pytest monkeypatch fixture.
        """
        provider, _ = self._build(
            monkeypatch,
            GOOGLE_CLOUD_AGENT_ENGINE_ID="1234567890",
            GOOGLE_CLOUD_AGENT_ENGINE_RUNTIME_REVISION_ID="42",
        )

        record = self._emit(provider)

        assert record.log_record.attributes["service.version"] == "42"
        provider.shutdown()

    @pytest.mark.parametrize(
        "log_record_kwargs, expected_attributes",
        [
            (
                {},
                {
                    "gcp.log_name": (
                        "aiplatform.googleapis.com/reasoning_engine_stdout"
                    )
                },
            ),
            (
                {"event_name": "gen_ai.client.inference.operation.details"},
                {
                    "event.name": "gen_ai.client.inference.operation.details",
                    "gcp.log_name": (
                        "aiplatform.googleapis.com/reasoning_engine_stdout"
                    ),
                },
            ),
            (
                {"attributes": {"gcp.log_name": "my-log"}},
                {"gcp.log_name": "my-log"},
            ),
        ],
        ids=["default_log_name", "event_name_as_label", "explicit_log_name"],
    )
    def test_log_naming_matches_cloud_logging_exporter(
        self, monkeypatch, log_record_kwargs, expected_attributes
    ):
        """Log name and labels must not shift under customers' log filters."""
        provider, _ = self._build(monkeypatch)

        record = self._emit(provider, **log_record_kwargs)

        assert dict(record.log_record.attributes or {}) == expected_attributes
        # Cloud Logging names the log after `event_name` ahead of
        # `gcp.log_name`, which would scatter one log per event type.
        assert not record.log_record.event_name
        provider.shutdown()

    def test_the_record_handed_to_the_processor_is_not_mutated(self, monkeypatch):
        """The provider hands the same record to every processor it has.

        Args:
            monkeypatch: The pytest monkeypatch fixture.
        """
        from opentelemetry.sdk._logs import ReadWriteLogRecord
        from opentelemetry.sdk._logs._internal import LogRecord

        provider, _ = self._build(
            monkeypatch, GOOGLE_CLOUD_AGENT_ENGINE_ID="1234567890"
        )
        incoming = ReadWriteLogRecord(
            log_record=LogRecord(event_name="gen_ai.choice", attributes={"a": "1"}),
            resource=provider.resource,
        )

        emitted = self._emit_record(provider, incoming)

        assert emitted is not incoming
        assert incoming.log_record.event_name == "gen_ai.choice"
        assert dict(incoming.log_record.attributes) == {"a": "1"}
        assert "gcp.resource_type" not in incoming.resource.attributes
        assert emitted.log_record.attributes["event.name"] == "gen_ai.choice"
        provider.shutdown()


# pylint: disable=protected-access,g-import-not-at-top
@pytest.mark.usefixtures("google_auth_mock")
class TestAdkTemplateTracingExport:
    """Covers OTLP span attribute bounding, SpanLimits, and 4xx logging."""

    _UNSET = object()

    @classmethod
    def _build_tracing(
        cls,
        monkeypatch,
        *,
        existing_provider=_UNSET,
        env=None,
    ):
        """Runs _default_instrumentor_builder(enable_tracing=True)."""
        import opentelemetry.trace

        for key in (
            "OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT",
            "OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, value in (env or {}).items():
            monkeypatch.setenv(key, value)

        if existing_provider is cls._UNSET:
            current_provider = opentelemetry.trace.ProxyTracerProvider()
        else:
            current_provider = existing_provider
        installed = {"provider": current_provider}
        monkeypatch.setattr(
            opentelemetry.trace,
            "get_tracer_provider",
            lambda: installed["provider"],
        )
        monkeypatch.setattr(
            opentelemetry.trace,
            "set_tracer_provider",
            lambda provider: installed.update(provider=provider),
        )
        fake_session = requests.Session()
        with (
            mock.patch.object(
                adk_template.requests_auth,
                "AuthorizedSession",
                return_value=fake_session,
            ),
            mock.patch(
                "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                ".OTLPSpanExporter"
            ) as exporter,
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT,
                enable_tracing=True,
            )
        return installed["provider"], fake_session, exporter

    @staticmethod
    def _emit_span(provider, span):
        """Forwards a span through the provider's processor and returns it."""
        processors = provider._active_span_processor._span_processors
        processor = processors[0]
        forwarded = []
        with mock.patch.object(
            type(processor).__mro__[1],
            "on_end",
            lambda self, emitted: forwarded.append(emitted),
        ):
            processor.on_end(span)
        return forwarded[0]

    @staticmethod
    def _make_span(
        name="tool_call",
        attributes=None,
        events=(),
        links=(),
        sampled=True,
    ):
        """Builds a ReadableSpan with an explicit sampling flag."""
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        if sampled:
            flag_bits = opentelemetry.trace.TraceFlags.SAMPLED
        else:
            flag_bits = opentelemetry.trace.TraceFlags.DEFAULT
        flags = opentelemetry.trace.TraceFlags(flag_bits)
        ctx = opentelemetry.trace.SpanContext(
            trace_id=0x1234567890ABCDEF1234567890ABCDEF,
            span_id=0x1234567890ABCDEF,
            is_remote=False,
            trace_flags=flags,
        )
        return opentelemetry.sdk.trace.ReadableSpan(
            name=name,
            context=ctx,
            attributes=attributes,
            events=events,
            links=links,
        )

    @staticmethod
    def _make_response(
        status_code,
        reason="",
        content=b"",
        content_type=None,
    ):
        """Builds a requests.Response with explicit headers and raw bytes."""
        resp = requests.Response()
        resp.status_code = status_code
        resp.reason = reason
        resp._content = content
        if content_type is not None:
            resp.headers["Content-Type"] = content_type
        return resp

    @staticmethod
    def _optional_otlp_encoders():
        """Returns (_encode_value, encode_spans) when OTLP common is present."""
        try:
            from opentelemetry.exporter.otlp.proto.common._internal import (
                _encode_value,
            )
            from opentelemetry.exporter.otlp.proto.common.trace_encoder import (
                encode_spans,
            )
        except ImportError:
            return None, None
        return _encode_value, encode_spans

    def test_ascii_oversized_attribute_truncated_within_64kib(
        self,
        monkeypatch,
    ):
        """Oversized ASCII span attributes are truncated <= 65,536 proto B."""
        encode_value, encode_spans = self._optional_otlp_encoders()

        provider, _, _ = self._build_tracing(monkeypatch)
        try:
            oversized = "x" * 70000
            span = self._make_span(
                attributes={
                    "gcp.vertex.agent.tool_response": oversized,
                    "small": "ok",
                }
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                emitted = self._emit_span(provider, span)

            assert emitted is not span
            orig_val = span.attributes["gcp.vertex.agent.tool_response"]
            assert len(orig_val) == 70000
            bounded = emitted.attributes["gcp.vertex.agent.tool_response"]
            assert len(bounded.encode("utf-8")) == 65472
            if encode_value is not None:
                assert encode_value(bounded).ByteSize() <= 65536
            assert emitted.attributes["small"] == "ok"
            if encode_spans is not None:
                pb_request = encode_spans([emitted])
                pb_span = pb_request.resource_spans[0].scope_spans[0].spans[0]
                for attr in pb_span.attributes:
                    assert len(attr.key.encode("utf-8")) <= 512
                    assert attr.value.ByteSize() <= 65536
            mock_warn.assert_called_once()
            warn_msg = mock_warn.call_args.args[0]
            assert "gcp.vertex.agent.tool_response" in warn_msg
        finally:
            provider.shutdown()

    @pytest.mark.parametrize(
        "char",
        ["é", "中", "😀"],
        ids=["2byte_utf8", "3byte_utf8", "4byte_utf8"],
    )
    def test_multibyte_utf8_truncation_preserves_char_boundaries(
        self,
        monkeypatch,
        char,
    ):
        """Multi-byte UTF-8 strings truncate cleanly without invalid bytes."""
        encode_value, _ = self._optional_otlp_encoders()

        provider, _, _ = self._build_tracing(monkeypatch)
        try:
            # Prefix with 1 ASCII byte to misalign every multi-byte boundary.
            payload = "a" + (char * 35000)
            span = self._make_span(
                attributes={"gcp.vertex.agent.llm_request": payload},
            )
            with mock.patch.object(adk_template, "_warn"):
                emitted = self._emit_span(provider, span)

            bounded = emitted.attributes["gcp.vertex.agent.llm_request"]
            assert "\ufffd" not in bounded
            encoded = bounded.encode("utf-8")
            assert len(encoded) <= 65472
            assert encoded.decode("utf-8") == bounded
            if encode_value is not None:
                assert encode_value(bounded).ByteSize() <= 65536
        finally:
            provider.shutdown()

    def test_exact_limit_fast_path_and_zero_copy(self, monkeypatch):
        """In-limit spans and unsampled spans take the zero-copy fast path."""
        provider, _, _ = self._build_tracing(monkeypatch)
        try:
            exact_span = self._make_span(
                attributes={
                    "exact": "a" * 65472,
                    "small_map": {"k": "v"},
                    "empty_map": {},
                }
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                emitted = self._emit_span(provider, exact_span)
            assert emitted is exact_span
            mock_warn.assert_not_called()

            unsampled = self._make_span(
                attributes={"big": "a" * 70000},
                sampled=False,
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                emitted_unsampled = self._emit_span(provider, unsampled)
            assert emitted_unsampled is unsampled
            mock_warn.assert_not_called()
        finally:
            provider.shutdown()

    def test_bytes_sequence_mapping_and_key_truncation(self, monkeypatch):
        """Oversized bytes, sequences, mappings, and keys stay within limits."""
        encode_value, _ = self._optional_otlp_encoders()

        provider, _, _ = self._build_tracing(monkeypatch)
        try:
            long_key = "中" * 200  # 600 UTF-8 bytes > 512 limit
            span = self._make_span(
                attributes={
                    "raw_bytes": b"b" * 70000,
                    "str_list": ["a" * 40000, "b" * 40000],
                    "str_tuple": ("c" * 40000, "d" * 40000),
                    "bytes_list": [b"e" * 40000, b"f" * 40000],
                    "neg_int_list": [-1] * 10000,
                    "nested_map": {
                        "first": "m" * 40000,
                        "second": "n" * 40000,
                    },
                    "nested_seq": [{"k": "x" * 70000}],
                    long_key: "val",
                }
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                emitted = self._emit_span(provider, span)

            assert isinstance(emitted.attributes["str_tuple"], tuple)
            nested_map = emitted.attributes["nested_map"]
            nested_seq = emitted.attributes["nested_seq"]
            assert isinstance(nested_map, str)
            assert isinstance(nested_seq, str)
            assert len(nested_map.encode("utf-8")) <= 65472
            assert len(nested_seq.encode("utf-8")) <= 65472
            assert len(emitted.attributes["raw_bytes"]) == 65472
            for key, val in emitted.attributes.items():
                assert len(key.encode("utf-8")) <= 512
                if encode_value is not None:
                    assert encode_value(val).ByteSize() <= 65536
            mock_warn.assert_called_once()
        finally:
            provider.shutdown()

    def test_compound_value_import_error_fallback(self):
        """Falls back to UTF-8 str length when OTLP common is absent."""
        masked = {
            "opentelemetry.exporter.otlp.proto.common": None,
            "opentelemetry.exporter.otlp.proto.common._internal": None,
        }
        small_map = {"k": "v"}
        small_seq = [{"k": "v"}]
        big_map = {"big": "x" * 70000}
        big_seq = [{"big": "y" * 70000}]
        with mock.patch.dict(sys.modules, masked):
            assert adk_template._truncate_compound_value(small_map) is small_map
            assert adk_template._truncate_compound_value(small_seq) is small_seq
            out_map = adk_template._truncate_compound_value(big_map)
            out_seq = adk_template._truncate_compound_value(big_seq)

        assert isinstance(out_map, str)
        assert isinstance(out_seq, str)
        assert len(out_map.encode("utf-8")) <= 65472
        assert len(out_seq.encode("utf-8")) <= 65472

    def test_event_and_link_attributes_truncated_preserving_drops(
        self,
        monkeypatch,
    ):
        """Event and link attributes are bounded and dropped counts survive."""
        import opentelemetry.sdk.trace
        import opentelemetry.trace
        from opentelemetry.attributes import BoundedAttributes
        from opentelemetry.sdk.util import BoundedList

        encode_value, _ = self._optional_otlp_encoders()

        provider, _, _ = self._build_tracing(monkeypatch)
        try:
            span_attrs = BoundedAttributes(
                maxlen=1,
                attributes={"dropped_sp": "s", "keep": "ok"},
            )
            dropped_event = opentelemetry.sdk.trace.Event(name="dropped")
            event_attrs = BoundedAttributes(
                maxlen=1,
                attributes={"dropped_ev": "x", "ev_big": "e" * 70000},
            )
            event = opentelemetry.sdk.trace.Event(
                name="gen_ai.event",
                attributes=event_attrs,
                timestamp=123456,
            )
            events = BoundedList.from_seq(1, [dropped_event, event])
            link_ctx = opentelemetry.trace.SpanContext(
                trace_id=0xABCDEF1234567890ABCDEF1234567890,
                span_id=0xABCDEF1234567890,
                is_remote=True,
            )
            link_attrs = BoundedAttributes(
                maxlen=1,
                attributes={"dropped_lk": "y", "link_big": "l" * 70000},
            )
            link = opentelemetry.trace.Link(
                context=link_ctx,
                attributes=link_attrs,
            )
            span = self._make_span(
                attributes=span_attrs,
                events=events,
                links=(link,),
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                emitted = self._emit_span(provider, span)

            assert emitted is not span
            assert emitted.dropped_attributes == 1
            assert emitted.attributes["keep"] == "ok"
            assert emitted.dropped_events == 1
            assert len(emitted.events) == 1
            assert emitted.events[0].name == "gen_ai.event"
            assert emitted.events[0].timestamp == 123456
            assert emitted.events[0].dropped_attributes == 1
            ev_val = emitted.events[0].attributes["ev_big"]
            assert len(ev_val.encode("utf-8")) == 65472
            if encode_value is not None:
                assert encode_value(ev_val).ByteSize() <= 65536
            assert len(emitted.links) == 1
            assert emitted.links[0].context == link_ctx
            assert emitted.links[0].dropped_attributes == 1
            lk_val = emitted.links[0].attributes["link_big"]
            assert len(lk_val.encode("utf-8")) == 65472
            if encode_value is not None:
                assert encode_value(lk_val).ByteSize() <= 65536
            warn_msg = mock_warn.call_args.args[0]
            assert "event:ev_big" in warn_msg
            assert "link:link_big" in warn_msg
        finally:
            provider.shutdown()

    def test_truncation_warning_is_rate_limited(self, monkeypatch):
        """Warnings emit at most once per 60s window while still truncating."""
        provider, _, _ = self._build_tracing(monkeypatch)
        try:
            now = {"t": 100.0}
            monkeypatch.setattr(
                adk_template.time,
                "monotonic",
                lambda: now["t"],
            )
            span = self._make_span(attributes={"big": "x" * 70000})
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                first = self._emit_span(provider, span)
                assert mock_warn.call_count == 1
                assert len(first.attributes["big"]) == 65472

                now["t"] = 130.0
                second = self._emit_span(provider, span)
                assert mock_warn.call_count == 1
                assert len(second.attributes["big"]) == 65472

                now["t"] = 160.0
                third = self._emit_span(provider, span)
                assert mock_warn.call_count == 2
                assert len(third.attributes["big"]) == 65472
        finally:
            provider.shutdown()

    def test_preexisting_tracer_provider_protected_by_processor(
        self,
        monkeypatch,
    ):
        """A pre-existing TracerProvider without SpanLimits is protected."""
        import opentelemetry.sdk.trace

        encode_value, _ = self._optional_otlp_encoders()

        existing = opentelemetry.sdk.trace.TracerProvider()
        provider, _, _ = self._build_tracing(
            monkeypatch,
            existing_provider=existing,
        )
        try:
            assert provider is existing
            forwarded = []
            processor = provider._active_span_processor._span_processors[0]
            with (
                mock.patch.object(
                    type(processor).__mro__[1],
                    "on_end",
                    lambda self, emitted: forwarded.append(emitted),
                ),
                mock.patch.object(adk_template, "_warn"),
            ):
                tracer = provider.get_tracer("test")
                with tracer.start_as_current_span("preexisting") as span:
                    span.set_attribute(
                        "gcp.vertex.agent.tool_response",
                        "z" * 70000,
                    )

            assert len(forwarded) == 1
            bounded = forwarded[0].attributes["gcp.vertex.agent.tool_response"]
            assert len(bounded.encode("utf-8")) == 65472
            if encode_value is not None:
                assert encode_value(bounded).ByteSize() <= 65536
        finally:
            provider.shutdown()

    def test_default_span_limits_and_env_var_precedence(self, monkeypatch):
        """Default SpanLimits applies unless OTEL_* length env var is set."""
        provider_default, _, _ = self._build_tracing(monkeypatch)
        try:
            limits = provider_default._span_limits
            assert limits.max_attribute_length == 65472
            assert limits.max_span_attribute_length == 65472
        finally:
            provider_default.shutdown()

        provider_none, _, _ = self._build_tracing(
            monkeypatch,
            existing_provider=None,
        )
        try:
            limits = provider_none._span_limits
            assert limits.max_attribute_length == 65472
        finally:
            provider_none.shutdown()

        provider_span_override, _, _ = self._build_tracing(
            monkeypatch,
            env={"OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT": "1024"},
        )
        try:
            limits = provider_span_override._span_limits
            assert limits.max_span_attribute_length == 1024
        finally:
            provider_span_override.shutdown()

        provider_global_override, _, _ = self._build_tracing(
            monkeypatch,
            env={"OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT": "2048"},
        )
        try:
            limits = provider_global_override._span_limits
            assert limits.max_attribute_length == 2048
        finally:
            provider_global_override.shutdown()

    def test_http_4xx_response_hook_logs_bounded_excerpt(self, monkeypatch):
        """Response hook decodes Status protobuf, sanitizes, and fails open."""
        from google.rpc import status_pb2

        provider, session, _ = self._build_tracing(monkeypatch)
        try:
            hooks = session.hooks["response"]
            assert len(hooks) == 1
            hook = hooks[0]

            # Protobuf Status > 512 chars -> clean single-line 512-char excerpt.
            status_msg = "line1\n  line2\x00\t" + ("a" * 600)
            payload = status_pb2.Status(
                code=3,
                message=status_msg,
            ).SerializeToString()
            resp_400 = self._make_response(
                400,
                reason="Bad Request",
                content=payload,
                content_type="application/x-protobuf",
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                hook(resp_400)
            mock_warn.assert_called_once()
            msg = mock_warn.call_args.args[0]
            assert "HTTP 400 Bad Request: line1 line2 aaa" in msg
            excerpt = msg.split("HTTP 400 Bad Request: ", 1)[1]
            assert excerpt.isprintable()
            assert len(excerpt) == 512
            assert excerpt.endswith("...")

            # Malformed protobuf logs status only without garbled bytes.
            resp_bad_pb = self._make_response(
                400,
                reason="Bad Request",
                content=b"\xff\xff\xff",
                content_type="application/x-protobuf",
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                hook(resp_bad_pb)
            assert (
                mock_warn.call_args.args[0]
                == "OTLP trace export failed with HTTP 400 Bad Request."
            )

            # Plain-text 4xx strips control bytes and collapses whitespace.
            resp_text = self._make_response(
                403,
                reason="Forbidden",
                content=b"permission\x00\ndenied",
                content_type="text/plain; charset=utf-8",
            )
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                hook(resp_text)
            assert (
                mock_warn.call_args.args[0]
                == "OTLP trace export failed with HTTP 403 Forbidden:"
                " permission denied"
            )

            # Empty body still logs status cleanly.
            resp_empty = self._make_response(400, reason="Bad Request")
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                hook(resp_empty)
            assert (
                mock_warn.call_args.args[0]
                == "OTLP trace export failed with HTTP 400 Bad Request."
            )

            # 200, 401, 429, 500 must not emit warnings.
            for status in (200, 401, 429, 500):
                resp = self._make_response(
                    status,
                    reason="Ignored",
                    content=b"body",
                    content_type="text/plain",
                )
                with mock.patch.object(adk_template, "_warn") as mock_warn:
                    hook(resp)
                mock_warn.assert_not_called()

            # Fail-open when reading response.content raises.
            broken = mock.Mock(status_code=400, reason="Bad Request")
            prop = mock.PropertyMock(side_effect=RuntimeError("boom"))
            type(broken).content = prop
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                hook(broken)
            mock_warn.assert_not_called()

            # Non-dict session.hooks is ignored safely.
            adk_template._register_otlp_error_response_hook(mock.Mock())
        finally:
            provider.shutdown()


@pytest.mark.usefixtures("google_auth_mock")
class TestAdkTemplateOtelFlush:
    """Covers bounded/deduplicated _force_flush_otel."""

    # pylint: disable=redefined-outer-name

    @pytest.mark.asyncio
    @pytest.mark.usefixtures(
        "default_instrumentor_builder_mock",
        "get_project_id_mock",
    )
    async def test_opt_out_env_var_skips_force_flush(
        self,
        monkeypatch,
        trace_provider_force_flush_mock: mock.Mock,
        logger_provider_force_flush_mock: mock.Mock,
    ):
        """Verifies timeout=0 skips per-request OTel flushes."""
        monkeypatch.setenv(GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY, "true")
        monkeypatch.setenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", "0")
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        app._tmpl_attrs["in_memory_runner"] = _MockRunner()

        async for _ in app.async_stream_query(
            user_id=_TEST_USER_ID,
            message="test message",
        ):
            pass

        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "hello"}],
                    "role": "user",
                },
            }
        )
        async for _ in app.streaming_agent_run_with_events(
            request_json=request_json,
        ):
            pass

        trace_provider_force_flush_mock.assert_not_called()
        logger_provider_force_flush_mock.assert_not_called()

    @pytest.mark.asyncio
    async def test_bounded_timeout_deduplicates_and_reuses_single_worker(
        self,
        monkeypatch,
    ):
        """Verifies timeout unblocks callers and reuses one worker thread."""
        import threading
        import time
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        monkeypatch.setenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", "0.05")
        monkeypatch.setattr(
            adk_template, "_LAST_FLUSH_TIMEOUT_WARN_TIME", float("-inf")
        )
        started = threading.Event()
        release = threading.Event()
        thread_ids = []

        def slow_flush():
            thread_ids.append(threading.get_ident())
            started.set()
            release.wait(timeout=5.0)
            return True

        provider = mock.Mock(spec=opentelemetry.sdk.trace.TracerProvider())
        provider.force_flush.side_effect = slow_flush

        try:
            with (
                mock.patch.object(
                    opentelemetry.trace,
                    "get_tracer_provider",
                    return_value=provider,
                ),
                mock.patch.object(adk_template, "_warn") as mock_warn,
            ):
                start = time.monotonic()
                await asyncio.gather(
                    *(
                        adk_template._force_flush_otel(
                            tracing_enabled=True,
                            logging_enabled=False,
                        )
                        for _ in range(5)
                    )
                )
                elapsed = time.monotonic() - start
                assert elapsed < 1.0
                assert started.wait(timeout=1.0)
                assert provider.force_flush.call_count == 1
                provider.force_flush.assert_called_with()
                disp = adk_template._TRACE_FLUSH_DISPATCHER
                with disp._lock:
                    active = disp._active.get(id(provider))
                assert active is not None
                # First timeout warns once; concurrent callers are rate-limited.
                assert mock_warn.call_count == 1

                # Another warning is allowed once the rate-limit window elapses;
                # arriving while active is running also queues one pending slot.
                monkeypatch.setattr(
                    adk_template,
                    "_LAST_FLUSH_TIMEOUT_WARN_TIME",
                    time.monotonic()
                    - adk_template._OTEL_FLUSH_TIMEOUT_WARN_INTERVAL_SECONDS
                    - 1.0,
                )
                await adk_template._force_flush_otel(
                    tracing_enabled=True,
                    logging_enabled=False,
                )
                assert mock_warn.call_count == 2
                with disp._lock:
                    active = disp._active.get(id(provider))
                    pending = disp._pending.get(id(provider))
                assert active is not None
                assert pending is not None
                # Timed-out callers unsubscribe immediately (no callback leak).
                with active._lock:
                    assert not active._waiters
                with pending._lock:
                    assert not pending._waiters
        finally:
            release.set()

        # Wait for active + single coalesced pending flush, then confirm reuse.
        active.future.result(timeout=5.0)
        pending.future.result(timeout=5.0)
        assert provider.force_flush.call_count == 2

        with mock.patch.object(
            opentelemetry.trace,
            "get_tracer_provider",
            return_value=provider,
        ):
            await adk_template._force_flush_otel(
                tracing_enabled=True,
                logging_enabled=False,
            )

        assert provider.force_flush.call_count == 3
        assert len(set(thread_ids)) == 1

    @pytest.mark.asyncio
    async def test_follow_up_caller_waits_for_next_flush_not_in_flight(
        self,
        monkeypatch,
    ):
        """Verifies a caller arriving mid-flush triggers a follow-up flush."""
        import threading
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        monkeypatch.delenv(
            "VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS",
            raising=False,
        )
        first_started = threading.Event()
        release_first = threading.Event()
        second_started = threading.Event()
        release_second = threading.Event()
        calls = 0

        def staged_flush():
            nonlocal calls
            calls += 1
            if calls == 1:
                first_started.set()
                release_first.wait(timeout=5.0)
            else:
                second_started.set()
                release_second.wait(timeout=5.0)
            return True

        provider = mock.Mock(spec=opentelemetry.sdk.trace.TracerProvider())
        provider.force_flush.side_effect = staged_flush

        try:
            with mock.patch.object(
                opentelemetry.trace,
                "get_tracer_provider",
                return_value=provider,
            ):
                task_a = asyncio.create_task(
                    adk_template._force_flush_otel(
                        tracing_enabled=True,
                        logging_enabled=False,
                    )
                )
                assert await asyncio.to_thread(first_started.wait, 5.0)
                task_b = asyncio.create_task(
                    adk_template._force_flush_otel(
                        tracing_enabled=True,
                        logging_enabled=False,
                    )
                )
                task_c = asyncio.create_task(
                    adk_template._force_flush_otel(
                        tracing_enabled=True,
                        logging_enabled=False,
                    )
                )
                await asyncio.sleep(0.02)
                release_first.set()
                await task_a
                assert await asyncio.to_thread(second_started.wait, 5.0)
                # Both B and C wait on the follow-up flush, not A's flush.
                assert not task_b.done()
                assert not task_c.done()
                release_second.set()
                await asyncio.gather(task_b, task_c)
        finally:
            release_first.set()
            release_second.set()

        assert calls == 2

    @pytest.mark.asyncio
    async def test_interleaved_providers_deduplicate_per_provider(
        self,
        monkeypatch,
    ):
        """Verifies a second provider does not break first provider dedup."""
        import threading
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        monkeypatch.setenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", "0.02")
        started_a = threading.Event()
        release_a = threading.Event()
        calls_a = 0
        calls_b = 0

        def flush_a():
            nonlocal calls_a
            calls_a += 1
            started_a.set()
            release_a.wait(timeout=5.0)
            return True

        def flush_b():
            nonlocal calls_b
            calls_b += 1
            return True

        provider_a = mock.Mock(spec=opentelemetry.sdk.trace.TracerProvider())
        provider_a.force_flush.side_effect = flush_a
        provider_b = mock.Mock(spec=opentelemetry.sdk.trace.TracerProvider())
        provider_b.force_flush.side_effect = flush_b

        try:
            with mock.patch.object(adk_template, "_warn"):
                with mock.patch.object(
                    opentelemetry.trace,
                    "get_tracer_provider",
                    return_value=provider_a,
                ):
                    await adk_template._force_flush_otel(
                        tracing_enabled=True,
                        logging_enabled=False,
                    )
                assert started_a.wait(timeout=1.0)
                with mock.patch.object(
                    opentelemetry.trace,
                    "get_tracer_provider",
                    return_value=provider_b,
                ):
                    await asyncio.gather(
                        adk_template._force_flush_otel(
                            tracing_enabled=True,
                            logging_enabled=False,
                        ),
                        adk_template._force_flush_otel(
                            tracing_enabled=True,
                            logging_enabled=False,
                        ),
                    )
                with mock.patch.object(
                    opentelemetry.trace,
                    "get_tracer_provider",
                    return_value=provider_a,
                ):
                    await asyncio.gather(
                        *(
                            adk_template._force_flush_otel(
                                tracing_enabled=True,
                                logging_enabled=False,
                            )
                            for _ in range(5)
                        )
                    )
                disp = adk_template._TRACE_FLUSH_DISPATCHER
                with disp._lock:
                    slots = list(disp._active.values()) + list(
                        disp._pending.values()
                    )
        finally:
            release_a.set()

        for slot in slots:
            slot.future.result(timeout=5.0)

        # Provider A ran 1 active + 1 coalesced pending flush (not 6), and
        # Provider B coalesced both queued calls into 1 flush.
        assert calls_a == 2
        assert calls_b == 1

    @pytest.mark.asyncio
    async def test_submit_runtime_error_warns_without_raising(
        self,
        monkeypatch,
        trace_provider_force_flush_mock: mock.Mock,
        logger_provider_force_flush_mock: mock.Mock,
    ):
        """Swallows executor RuntimeError on submit and still flushes logs."""
        monkeypatch.delenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", raising=False)
        with (
            mock.patch.object(
                adk_template._TRACE_FLUSH_DISPATCHER,
                "submit",
                side_effect=RuntimeError("interpreter shutdown"),
            ),
            mock.patch.object(adk_template, "_warn") as mock_warn,
        ):
            await adk_template._force_flush_otel(
                tracing_enabled=True,
                logging_enabled=True,
            )
        trace_provider_force_flush_mock.assert_not_called()
        logger_provider_force_flush_mock.assert_called_once_with()
        warnings = [call.args[0] for call in mock_warn.call_args_list]
        assert any("RuntimeError" in msg for msg in warnings)

    def test_timeout_survives_closed_event_loop(self, monkeypatch):
        """Verifies background flush completion ignores closed caller loops."""
        import threading
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        monkeypatch.setenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", "0.02")
        started = threading.Event()
        release = threading.Event()

        def slow_flush():
            started.set()
            release.wait(timeout=5.0)
            return True

        provider = mock.Mock(spec=opentelemetry.sdk.trace.TracerProvider())
        provider.force_flush.side_effect = slow_flush

        try:
            with (
                mock.patch.object(
                    opentelemetry.trace,
                    "get_tracer_provider",
                    return_value=provider,
                ),
                mock.patch.object(adk_template, "_warn"),
            ):
                asyncio.run(
                    adk_template._force_flush_otel(
                        tracing_enabled=True,
                        logging_enabled=False,
                    )
                )
                assert started.wait(timeout=1.0)
        finally:
            release.set()

        disp = adk_template._TRACE_FLUSH_DISPATCHER
        with disp._lock:
            slots = list(disp._active.values()) + list(disp._pending.values())
        for slot in slots:
            assert slot.future.result(timeout=5.0)

    def test_in_flight_flush_cancel_unsubscribes_and_handles_closed_loop(self):
        """Verifies waiter cancellation never cancels the background flush."""
        import concurrent.futures

        fut = concurrent.futures.Future()
        in_flight = adk_template._InFlightFlush(fut)
        loop = asyncio.new_event_loop()
        try:

            async def _cancel_waiter():
                waiter = in_flight.add_waiter()
                assert len(in_flight._waiters) == 1
                waiter.cancel()
                await asyncio.sleep(0)
                assert not in_flight._waiters
                assert not fut.cancelled()

            async def _orphan_waiter():
                in_flight.add_waiter()
                assert len(in_flight._waiters) == 1

            loop.run_until_complete(_cancel_waiter())
            loop.run_until_complete(_orphan_waiter())
        finally:
            loop.close()

        # Resolving after the subscriber's loop closes must not raise.
        fut.set_result(True)
        assert not in_flight._waiters

    @pytest.mark.asyncio
    async def test_huge_finite_timeout_clamped_without_overflow(
        self,
        monkeypatch,
        trace_provider_force_flush_mock: mock.Mock,
    ):
        """Verifies huge finite timeout env values clamp without OverflowError."""
        monkeypatch.setenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", "1e308")
        await adk_template._force_flush_otel(
            tracing_enabled=True,
            logging_enabled=False,
        )
        trace_provider_force_flush_mock.assert_called_once_with()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "bad_value",
        ["not-a-number", "-1", "nan", "inf", "-inf", "x" * 100],
    )
    async def test_invalid_timeout_warns_and_falls_back_to_default(
        self,
        monkeypatch,
        bad_value,
        trace_provider_force_flush_mock: mock.Mock,
    ):
        """Verifies invalid flush timeout warns once, truncates, falls back."""
        monkeypatch.setattr(adk_template, "_WARNED_INVALID_ENV_VALUES", set())
        monkeypatch.setenv("VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS", bad_value)
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            await adk_template._force_flush_otel(
                tracing_enabled=True,
                logging_enabled=False,
            )
            await adk_template._force_flush_otel(
                tracing_enabled=True,
                logging_enabled=False,
            )
        mock_warn.assert_called_once()
        if len(bad_value) > 64:
            msg = mock_warn.call_args.args[0]
            assert bad_value not in msg
            assert "..." in msg
        assert trace_provider_force_flush_mock.call_count == 2

    @pytest.mark.asyncio
    async def test_force_flush_exception_warns_and_recovers(self, monkeypatch):
        """Verifies exporter flush errors warn without breaking later calls."""
        import opentelemetry.sdk.trace
        import opentelemetry.trace

        monkeypatch.delenv(
            "VERTEX_AI_OTEL_FLUSH_TIMEOUT_SECONDS",
            raising=False,
        )
        provider = mock.Mock(spec=opentelemetry.sdk.trace.TracerProvider())
        provider.force_flush.side_effect = [RuntimeError("boom"), True]

        with (
            mock.patch.object(
                opentelemetry.trace,
                "get_tracer_provider",
                return_value=provider,
            ),
            mock.patch.object(adk_template, "_warn") as mock_warn,
        ):
            await adk_template._force_flush_otel(
                tracing_enabled=True,
                logging_enabled=False,
            )
            await adk_template._force_flush_otel(
                tracing_enabled=True,
                logging_enabled=False,
            )

        mock_warn.assert_called_once()
        assert provider.force_flush.call_count == 2


@pytest.mark.usefixtures("google_auth_mock")
class TestAdkTemplateOtlpEndpointTeeing:
    """Covers OTEL_EXPORTER_OTLP_* teeing in _default_instrumentor_builder."""

    @staticmethod
    def _build_tracing(monkeypatch, *, env=None, exporter_side_effect=None):
        """Runs _default_instrumentor_builder(enable_tracing=True)."""
        import opentelemetry.trace

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_HEADERS",
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
            "OTEL_PYTHON_EXPORTER_OTLP_HTTP_CREDENTIAL_PROVIDER",
            "OTEL_PYTHON_EXPORTER_OTLP_HTTP_TRACES_CREDENTIAL_PROVIDER",
            "OTEL_TRACES_EXPORTER",
            "OTEL_EXPORTER_OTLP_PROTOCOL",
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL",
            "OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT",
            "OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT",
            "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, value in (env or {}).items():
            monkeypatch.setenv(key, value)

        installed = {"provider": opentelemetry.trace.ProxyTracerProvider()}
        monkeypatch.setattr(
            opentelemetry.trace,
            "get_tracer_provider",
            lambda: installed["provider"],
        )
        monkeypatch.setattr(
            opentelemetry.trace,
            "set_tracer_provider",
            lambda provider: installed.update(provider=provider),
        )
        fake_session = requests.Session()
        with (
            mock.patch.object(
                adk_template,
                "_use_client_cert_effective",
                return_value=False,
            ),
            mock.patch.object(
                adk_template.requests_auth,
                "AuthorizedSession",
                return_value=fake_session,
            ),
            mock.patch(
                "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                ".OTLPSpanExporter",
                side_effect=(
                    exporter_side_effect
                    or (lambda **_: mock.Mock(_session=requests.Session()))
                ),
            ) as mock_exporter,
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT_ID,
                enable_tracing=True,
            )
        return installed["provider"], mock_exporter, fake_session

    def test_tees_traces_when_otlp_endpoint_set(self, monkeypatch):
        """Verifies OTEL_EXPORTER_OTLP_ENDPOINT adds a second processor."""
        url = "https://collector.example.com:4318/"
        provider, mock_exporter, fake_session = self._build_tracing(
            monkeypatch,
            env={"OTEL_EXPORTER_OTLP_ENDPOINT": url},
        )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 2
            assert type(processors[0]).__name__ == "GCPBatchSpanProcessor"
            assert type(processors[1]).__name__ == "BatchSpanProcessor"
            assert mock_exporter.call_count == 2
            first_kwargs = mock_exporter.call_args_list[0].kwargs
            second_kwargs = mock_exporter.call_args_list[1].kwargs
            expected_managed = adk_template._DEFAULT_TELEMETRY_ENDPOINT
            assert first_kwargs["session"] is fake_session
            assert first_kwargs["endpoint"] == expected_managed
            assert (
                second_kwargs["endpoint"]
                == "https://collector.example.com:4318/v1/traces"
            )
            assert "session" not in second_kwargs
        finally:
            provider.shutdown()

    def test_prefers_traces_endpoint_over_base_endpoint(self, monkeypatch):
        """Verifies OTEL_EXPORTER_OTLP_TRACES_ENDPOINT takes precedence."""
        provider, mock_exporter, _ = self._build_tracing(
            monkeypatch,
            env={
                "OTEL_EXPORTER_OTLP_ENDPOINT": "https://base.example.com",
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "  https://traces.example.com/custom/traces  "
                ),
            },
        )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 2
            assert mock_exporter.call_count == 2
            assert (
                mock_exporter.call_args_list[1].kwargs["endpoint"]
                == "https://traces.example.com/custom/traces"
            )
        finally:
            provider.shutdown()

    @pytest.mark.parametrize(
        "env",
        [
            {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://telemetry.googleapis.com"},
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": (
                    "https://telemetry.googleapis.com:443/"
                ),
            },
            {
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "https://telemetry.googleapis.com/v1/traces/"
                ),
            },
            {
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "https://telemetry.mtls.googleapis.com/v1/traces"
                ),
            },
            {
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "https://telemetry.googleapis.com./v1/./traces"
                ),
            },
            {
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "https://telemetry.googleapis.com//v1/traces"
                ),
            },
            {"OTEL_EXPORTER_OTLP_ENDPOINT": "   "},
        ],
    )
    def test_deduplicates_managed_or_blank_endpoints(self, monkeypatch, env):
        """Verifies managed or blank OTLP endpoints skip adding a duplicate."""
        provider, mock_exporter, _ = self._build_tracing(monkeypatch, env=env)
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            assert mock_exporter.call_count == 1
        finally:
            provider.shutdown()

    def test_blank_traces_endpoint_falls_back_to_base(self, monkeypatch):
        """Verifies whitespace-only traces endpoint falls back to base env."""
        provider, mock_exporter, _ = self._build_tracing(
            monkeypatch,
            env={
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "   ",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example.com",
            },
        )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 2
            assert (
                mock_exporter.call_args_list[1].kwargs["endpoint"]
                == "https://collector.example.com/v1/traces"
            )
        finally:
            provider.shutdown()

    def test_base_endpoint_appends_path_preserving_query(self, monkeypatch):
        """Appends /v1/traces to base path only; keeps signal URL intact."""
        base_provider, base_exporter, _ = self._build_tracing(
            monkeypatch,
            env={
                "OTEL_EXPORTER_OTLP_ENDPOINT": (
                    "https://collector.example.com/ingest?tenant=blue"
                ),
            },
        )
        try:
            assert (
                base_exporter.call_args_list[1].kwargs["endpoint"]
                == "https://collector.example.com/ingest/v1/traces?tenant=blue"
            )
        finally:
            base_provider.shutdown()

        sig_provider, sig_exporter, _ = self._build_tracing(
            monkeypatch,
            env={
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "https://collector.example.com/ingest?tenant=blue"
                ),
            },
        )
        try:
            assert (
                sig_exporter.call_args_list[1].kwargs["endpoint"]
                == "https://collector.example.com/ingest?tenant=blue"
            )
        finally:
            sig_provider.shutdown()

    @pytest.mark.parametrize(
        ("exporter_env", "expected_count"),
        [
            ("none", 1),
            ("console", 1),
            ("otlp_proto_grpc", 1),
            ("otlp", 2),
            ("otlp_proto_http", 2),
            ("console,otlp", 2),
        ],
    )
    def test_honors_otel_traces_exporter(
        self,
        monkeypatch,
        exporter_env,
        expected_count,
    ):
        """Verifies OTEL_TRACES_EXPORTER controls custom OTLP teeing."""
        provider, mock_exporter, _ = self._build_tracing(
            monkeypatch,
            env={
                "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example.com",
                "OTEL_TRACES_EXPORTER": exporter_env,
            },
        )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == expected_count
            assert mock_exporter.call_count == expected_count
        finally:
            provider.shutdown()

    def test_otlp_proto_http_exporter_overrides_grpc_protocol(
        self,
        monkeypatch,
    ):
        """Verifies explicit otlp_proto_http ignores base grpc protocol."""
        provider, mock_exporter, _ = self._build_tracing(
            monkeypatch,
            env={
                "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example.com",
                "OTEL_TRACES_EXPORTER": "otlp_proto_http",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
            },
        )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 2
            assert mock_exporter.call_count == 2
        finally:
            provider.shutdown()

    @pytest.mark.parametrize(
        "proto_env",
        [
            {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc"},
            {"OTEL_EXPORTER_OTLP_TRACES_PROTOCOL": "http/json"},
            {"OTEL_EXPORTER_OTLP_PROTOCOL": "p" * 100},
        ],
    )
    def test_unsupported_protocol_warns_and_skips_extra_exporter(
        self,
        monkeypatch,
        proto_env,
    ):
        """Verifies non-http/protobuf OTLP protocols warn once and skip."""
        monkeypatch.setattr(adk_template, "_WARNED_INVALID_ENV_VALUES", set())
        env = {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example.com"}
        env.update(proto_env)
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            provider, mock_exporter, _ = self._build_tracing(
                monkeypatch,
                env=env,
            )
            # Second call with same invalid protocol must not warn again.
            adk_template._resolve_extra_otlp_traces_endpoint(
                adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            assert mock_exporter.call_count == 1
            warnings = [
                call.args[0]
                for call in mock_warn.call_args_list
                if "only 'http/protobuf' is supported" in call.args[0]
            ]
            assert len(warnings) == 1
            raw_val = next(iter(proto_env.values()))
            if len(raw_val) > 64:
                assert raw_val not in warnings[0]
                assert "..." in warnings[0]
        finally:
            provider.shutdown()

    @pytest.mark.parametrize(
        "bad_url",
        [
            "ftp://collector.example.com/v1/traces",
            "https:///v1/traces",
            "http://[invalid/v1/traces",
            "https://collector.example.com;matrix=tok",
            "https://collector.example.com\t/v1/traces",
            "https://coll\x1bector.example.com/v1/traces",
            "https://coll\x7fector.example.com/v1/traces",
            "https://coll\x9bector.example.com/v1/traces",
            "https://collector.example.com/v1/traces?tenant=a\x1bb",
            "https://collector.example.com/v1/traces?q=\x9d",
            "https://collector.example.com/v1/traces#frag\x7f",
            "https://collector.example.com/v1/traces?a=\tb",
            "https://collector .example.com/v1/traces",
        ],
    )
    def test_invalid_scheme_or_host_skips_extra_exporter(
        self,
        monkeypatch,
        bad_url,
    ):
        """Verifies invalid scheme/host warns and skips OTLPSpanExporter."""
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            provider, mock_exporter, _ = self._build_tracing(
                monkeypatch,
                env={"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": bad_url},
            )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            assert mock_exporter.call_count == 1
            warnings = [call.args[0] for call in mock_warn.call_args_list]
            assert any("unsupported scheme" in msg for msg in warnings)
        finally:
            provider.shutdown()

    def test_activation_logs_redacted_info_and_warns_non_loopback_http(
        self,
        monkeypatch,
    ):
        """Verifies redacted activation log and plaintext HTTP warning."""
        https_url = "https://collector.example.com/ingest/secret-key/v1/traces"
        with (
            mock.patch.object(adk_template, "_info") as mock_info,
            mock.patch.object(adk_template, "_warn") as mock_warn,
        ):
            p_https, _, _ = self._build_tracing(
                monkeypatch,
                env={"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": https_url},
            )
        try:
            info_msgs = [call.args[0] for call in mock_info.call_args_list]
            assert any(
                "https://collector.example.com" in msg
                and "secret-key" not in msg
                for msg in info_msgs
            )
            warn_msgs = [call.args[0] for call in mock_warn.call_args_list]
            assert not any("plaintext HTTP" in msg for msg in warn_msgs)
        finally:
            p_https.shutdown()

        with (
            mock.patch.object(adk_template, "_info") as mock_info,
            mock.patch.object(adk_template, "_warn") as mock_warn,
        ):
            p_loop, _, _ = self._build_tracing(
                monkeypatch,
                env={"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4318"},
            )
        try:
            info_msgs = [call.args[0] for call in mock_info.call_args_list]
            assert any("http://127.0.0.1:4318" in msg for msg in info_msgs)
            warn_msgs = [call.args[0] for call in mock_warn.call_args_list]
            assert not any("plaintext HTTP" in msg for msg in warn_msgs)
        finally:
            p_loop.shutdown()

        with (
            mock.patch.object(adk_template, "_info") as mock_info,
            mock.patch.object(adk_template, "_warn") as mock_warn,
        ):
            p_http, _, _ = self._build_tracing(
                monkeypatch,
                env={
                    "OTEL_EXPORTER_OTLP_ENDPOINT": (
                        "http://collector.example.com:4318"
                    ),
                    "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP": "true",
                },
            )
        try:
            info_msgs = [call.args[0] for call in mock_info.call_args_list]
            assert any(
                "http://collector.example.com:4318" in msg for msg in info_msgs
            )
            warn_msgs = [call.args[0] for call in mock_warn.call_args_list]
            assert any(
                "plaintext HTTP" in msg
                and "http://collector.example.com:4318" in msg
                for msg in warn_msgs
            )
        finally:
            p_http.shutdown()

    @pytest.mark.parametrize("opt_in", [None, "", "false", "0"])
    def test_skips_plaintext_non_loopback_http_without_opt_in(
        self,
        monkeypatch,
        opt_in,
    ):
        """Requires HTTPS for non-loopback endpoints unless opted in."""
        env = {
            "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example.com:4318",
        }
        if opt_in is not None:
            env["VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP"] = opt_in
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            provider, mock_exporter, _ = self._build_tracing(
                monkeypatch,
                env=env,
            )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            assert mock_exporter.call_count == 1
            warnings = [call.args[0] for call in mock_warn.call_args_list]
            assert any(
                "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP=true" in msg
                for msg in warnings
            )
        finally:
            provider.shutdown()

    @pytest.mark.parametrize(
        "env",
        [
            {
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": (
                    "http://localhost;x@evil.example.com/v1/traces"
                ),
            },
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": (
                    "http://collector.example.com:4318"
                ),
                "OTEL_EXPORTER_OTLP_HEADERS": "x-api-key=secret123",
            },
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": (
                    "http://collector.example.com:4318"
                ),
                "OTEL_EXPORTER_OTLP_TRACES_HEADERS": "authorization=Bearer x",
            },
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": (
                    "http://collector.example.com:4318"
                ),
                "OTEL_PYTHON_EXPORTER_OTLP_HTTP_CREDENTIAL_PROVIDER": (
                    "custom_cred_provider"
                ),
            },
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": (
                    "http://collector.example.com:4318"
                ),
                "OTEL_PYTHON_EXPORTER_OTLP_HTTP_TRACES_CREDENTIAL_PROVIDER": (
                    "custom_traces_cred_provider"
                ),
            },
        ],
    )
    def test_skips_authenticated_plaintext_non_loopback_http(
        self,
        monkeypatch,
        env,
    ):
        """Refuses credentials/headers over plaintext non-loopback HTTP."""
        full_env = {
            "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP": "true",
            **env,
        }
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            provider, mock_exporter, _ = self._build_tracing(
                monkeypatch,
                env=full_env,
            )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            assert mock_exporter.call_count == 1
            warnings = [call.args[0] for call in mock_warn.call_args_list]
            assert any(
                "refusing to send OTLP credentials" in msg for msg in warnings
            )
            assert not any("localhost" in msg for msg in warnings)
        finally:
            provider.shutdown()

    def test_plaintext_auth_env_check_serialized_with_otlp_env_lock(
        self,
        monkeypatch,
    ):
        """Verifies auth env guard cannot race _isolated_managed_otlp_env."""
        import threading
        import time
        import opentelemetry.sdk.trace

        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "http://collector.example.com:4318",
        )
        monkeypatch.setenv("VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP", "true")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-api-key=secret123")
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
        monkeypatch.delenv("OTEL_TRACES_EXPORTER", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_PROTOCOL", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", raising=False)

        masked_ready = threading.Event()
        release_mask = threading.Event()

        def hold_isolated_env():
            with adk_template._isolated_managed_otlp_env(headers_only=True):
                assert "OTEL_EXPORTER_OTLP_HEADERS" not in os.environ
                masked_ready.set()
                release_mask.wait(timeout=5.0)

        holder = threading.Thread(target=hold_isolated_env)
        holder.start()
        assert masked_ready.wait(timeout=5.0)

        worker = None
        provider = opentelemetry.sdk.trace.TracerProvider()
        try:
            with (
                mock.patch.object(adk_template, "_warn") as mock_warn,
                mock.patch(
                    "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                    ".OTLPSpanExporter"
                ) as mock_exporter,
            ):
                worker = threading.Thread(
                    target=adk_template._maybe_add_extra_otlp_span_processor,
                    args=(provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT),
                )
                worker.start()
                time.sleep(0.05)
                assert worker.is_alive()
                release_mask.set()
                holder.join(timeout=5.0)
                worker.join(timeout=5.0)
                assert not holder.is_alive()
                assert not worker.is_alive()
                assert mock_exporter.call_count == 0
                warnings = [call.args[0] for call in mock_warn.call_args_list]
                assert any(
                    "refusing to send OTLP credentials" in msg
                    for msg in warnings
                )
        finally:
            release_mask.set()
            holder.join(timeout=5.0)
            if worker is not None:
                worker.join(timeout=5.0)
            provider.shutdown()

    @pytest.mark.parametrize(
        "non_loopback_host",
        [
            "collector.localhost",
            "localhost.",
            "localhost..",
            "127.0.0.1.",
        ],
    )
    def test_non_strict_localhost_variants_not_treated_as_loopback(
        self,
        monkeypatch,
        non_loopback_host,
    ):
        """Rejects *.localhost and trailing-dot variants as loopback."""
        assert not adk_template._is_loopback_host(non_loopback_host)
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            provider, mock_exporter, _ = self._build_tracing(
                monkeypatch,
                env={
                    "OTEL_EXPORTER_OTLP_ENDPOINT": (
                        f"http://{non_loopback_host}:4318"
                    ),
                },
            )
        try:
            procs = provider._active_span_processor._span_processors
            assert len(procs) == 1
            assert mock_exporter.call_count == 1
            warnings = [call.args[0] for call in mock_warn.call_args_list]
            assert any(
                "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP=true" in msg
                for msg in warnings
            )
        finally:
            provider.shutdown()

    def test_extra_processor_setup_failure_shuts_down_created_resources(
        self,
        monkeypatch,
    ):
        """Shuts down created exporter/processor when registration fails."""
        import opentelemetry.sdk.trace
        import opentelemetry.sdk.trace.export

        monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
        monkeypatch.delenv("OTEL_TRACES_EXPORTER", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_PROTOCOL", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", raising=False)
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "https://collector.example.com"
        )

        # Case 1: BatchSpanProcessor fails -> extra_exporter.shutdown() called.
        exporter_mock = mock.Mock()
        provider = opentelemetry.sdk.trace.TracerProvider()
        try:
            with (
                mock.patch(
                    "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                    ".OTLPSpanExporter",
                    return_value=exporter_mock,
                ),
                mock.patch.object(
                    opentelemetry.sdk.trace.export,
                    "BatchSpanProcessor",
                    side_effect=RuntimeError("bsp-fail"),
                ),
                mock.patch.object(adk_template, "_warn"),
            ):
                adk_template._maybe_add_extra_otlp_span_processor(
                    provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
                )
            exporter_mock.shutdown.assert_called_once_with()
        finally:
            provider.shutdown()

        # Case 2: add_span_processor fails -> extra_processor.shutdown() called.
        exporter_mock2 = mock.Mock()
        processor_mock = mock.Mock()
        provider2 = mock.Mock()
        provider2.add_span_processor.side_effect = RuntimeError("add-fail")
        with (
            mock.patch(
                "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                ".OTLPSpanExporter",
                return_value=exporter_mock2,
            ),
            mock.patch.object(
                opentelemetry.sdk.trace.export,
                "BatchSpanProcessor",
                return_value=processor_mock,
            ),
            mock.patch.object(adk_template, "_warn"),
        ):
            adk_template._maybe_add_extra_otlp_span_processor(
                provider2, adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
        processor_mock.shutdown.assert_called_once_with()
        exporter_mock2.shutdown.assert_not_called()

    def test_plaintext_http_exporters_disable_trust_env(self, monkeypatch):
        """Disables trust_env on loopback and opt-in non-loopback HTTP only."""
        import opentelemetry.sdk.trace

        def _get_session(exporter):
            client = getattr(exporter, "_client", None)
            transport = getattr(client, "_transport", None)
            return getattr(transport, "_session", None) or getattr(
                exporter, "_session", None
            )

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_HEADERS",
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
            "OTEL_PYTHON_EXPORTER_OTLP_HTTP_CREDENTIAL_PROVIDER",
            "OTEL_PYTHON_EXPORTER_OTLP_HTTP_TRACES_CREDENTIAL_PROVIDER",
            "OTEL_TRACES_EXPORTER",
            "OTEL_EXPORTER_OTLP_PROTOCOL",
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL",
            "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP",
        ):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:8080")
        monkeypatch.setenv("ALL_PROXY", "http://proxy.example.com:8080")
        monkeypatch.setenv("HTTPS_PROXY", "http://corp-proxy.example.com:8080")
        monkeypatch.setenv("NO_PROXY", "localhost")

        # Loopback HTTP disables trust_env even when NO_PROXY misses IPv4/IPv6.
        for loopback_url in (
            "http://127.0.0.1:4318",
            "http://[::1]:4318",
        ):
            monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", loopback_url)
            provider = opentelemetry.sdk.trace.TracerProvider()
            try:
                adk_template._maybe_add_extra_otlp_span_processor(
                    provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
                )
                procs = provider._active_span_processor._span_processors
                assert len(procs) == 1
                exporter = procs[0].span_exporter
                session = _get_session(exporter)
                assert session is not None
                assert not session.trust_env
                env_settings = session.merge_environment_settings(
                    exporter._endpoint, {}, None, None, None
                )
                assert not env_settings["proxies"]
            finally:
                provider.shutdown()

        # Loopback HTTP preserves credential-provider session auth while
        # disabling trust_env.
        cred_session = requests.Session()
        cred_session.headers["X-Cred-Auth"] = "cred-token"
        assert cred_session.trust_env
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4318"
        )
        provider = opentelemetry.sdk.trace.TracerProvider()
        try:
            with mock.patch(
                "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                "._load_session_from_envvar",
                return_value=cred_session,
            ):
                adk_template._maybe_add_extra_otlp_span_processor(
                    provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
                )
            procs = provider._active_span_processor._span_processors
            assert len(procs) == 1
            session = _get_session(procs[0].span_exporter)
            assert session is cred_session
            assert not session.trust_env
            assert session.headers["X-Cred-Auth"] == "cred-token"
        finally:
            provider.shutdown()

        # Opt-in non-loopback HTTP disables trust_env (no proxy or ~/.netrc).
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector.example.com:4318"
        )
        monkeypatch.setenv("VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP", "true")
        provider = opentelemetry.sdk.trace.TracerProvider()
        try:
            adk_template._maybe_add_extra_otlp_span_processor(
                provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
            procs = provider._active_span_processor._span_processors
            assert len(procs) == 1
            exporter = procs[0].span_exporter
            session = _get_session(exporter)
            assert session is not None
            assert not session.trust_env
            env_settings = session.merge_environment_settings(
                exporter._endpoint, {}, None, None, None
            )
            assert not env_settings["proxies"]
        finally:
            provider.shutdown()

        # HTTPS endpoints preserve trust_env=True for corporate HTTPS proxies.
        monkeypatch.delenv(
            "VERTEX_AI_OTEL_ALLOW_INSECURE_OTLP_HTTP", raising=False
        )
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "https://collector.example.com"
        )
        provider = opentelemetry.sdk.trace.TracerProvider()
        try:
            adk_template._maybe_add_extra_otlp_span_processor(
                provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
            procs = provider._active_span_processor._span_processors
            assert len(procs) == 1
            session = _get_session(procs[0].span_exporter)
            assert session is not None
            assert session.trust_env
        finally:
            provider.shutdown()

    def test_plaintext_http_skips_when_trust_env_cannot_be_disabled(
        self,
        monkeypatch,
    ):
        """Fails closed if requests.Session.trust_env cannot be disabled."""
        import opentelemetry.sdk.trace

        monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
        monkeypatch.delenv("OTEL_TRACES_EXPORTER", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_PROTOCOL", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", raising=False)
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4318"
        )
        provider = opentelemetry.sdk.trace.TracerProvider()
        exporter_mock = mock.Mock()
        exporter_mock.shutdown.side_effect = RuntimeError("shutdown-boom")
        try:
            with (
                mock.patch(
                    "opentelemetry.exporter.otlp.proto.http.trace_exporter"
                    ".OTLPSpanExporter",
                    return_value=exporter_mock,
                ),
                mock.patch.object(adk_template, "_warn") as mock_warn,
            ):
                adk_template._maybe_add_extra_otlp_span_processor(
                    provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
                )
            procs = provider._active_span_processor._span_processors
            assert len(procs) == 0
            exporter_mock.shutdown.assert_called_once_with()
            warnings = [call.args[0] for call in mock_warn.call_args_list]
            assert len(warnings) == 1
            assert (
                "unable to disable requests environment proxy/netrc lookup"
                in warnings[0]
            )
        finally:
            provider.shutdown()

    def test_extra_exporter_redacts_secret_url_in_export_error_logs(
        self,
        monkeypatch,
    ):
        """Redacts secret path/query/matrix in OTLP export error logs."""
        import logging
        import opentelemetry.sdk.trace

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_TRACES_EXPORTER",
            "OTEL_EXPORTER_OTLP_PROTOCOL",
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL",
        ):
            monkeypatch.delenv(key, raising=False)
        secret_url = (
            "https://collector.example.com"
            "/ingest/secret-path;matrix=secret-m?token=secret-tok"
        )
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", secret_url)

        provider = opentelemetry.sdk.trace.TracerProvider()
        provider2 = opentelemetry.sdk.trace.TracerProvider()
        captured = []

        class _CaptureHandler(logging.Handler):

            def emit(self, record):
                captured.append(self.format(record))

        handler = _CaptureHandler()
        otlp_logger = None
        try:
            adk_template._maybe_add_extra_otlp_span_processor(
                provider, adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
            # Second call verifies filter installation is idempotent.
            adk_template._maybe_add_extra_otlp_span_processor(
                provider2, adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
            procs = provider._active_span_processor._span_processors
            assert len(procs) == 1
            exporter = procs[0].span_exporter
            client = getattr(exporter, "_client", None)
            otlp_logger = getattr(client, "_logger", None)
            assert isinstance(otlp_logger, logging.Logger)
            installed_filters = [
                f
                for f in otlp_logger.filters
                if getattr(f, "_adk_otlp_error_redaction_filter", False)
            ]
            assert len(installed_filters) == 1

            otlp_logger.addHandler(handler)
            # Exercise real export failure via RequestsHTTPTransport session.
            transport = getattr(client, "_transport", None)
            session = getattr(transport, "_session", None) or getattr(
                exporter, "_session", None
            )
            assert session is not None
            err = requests.exceptions.ConnectionError(
                "MaxRetryError: HTTPSConnectionPool: "
                "/ingest/secret-path;matrix=secret-m?token=secret-tok"
            )
            with (
                mock.patch.object(session, "post", side_effect=err),
                mock.patch.object(session, "request", side_effect=err),
                mock.patch.object(
                    client._shutdown_event, "wait", return_value=True
                ),
            ):
                tracer = provider.get_tracer("test")
                with tracer.start_as_current_span("s1") as span:
                    pass
                exporter.export([span])

            # Non-exception status reasons stay intact.
            otlp_logger.error(
                "Failed to export %s batch code: %s, reason: %s",
                "spans",
                400,
                "Bad Request",
            )
            assert any("ConnectionError" in msg for msg in captured)
            assert any("Bad Request" in msg for msg in captured)
            for msg in captured:
                assert "secret-path" not in msg
                assert "secret-m" not in msg
                assert "secret-tok" not in msg
        finally:
            if otlp_logger is not None:
                otlp_logger.removeHandler(handler)
            provider.shutdown()
            provider2.shutdown()

    def test_redacts_semicolon_userinfo_without_leaking_prefix(self):
        """Verifies RFC 3986 ';' in userinfo never leaks as host."""
        assert (
            adk_template._redact_endpoint_for_log(
                "https://user;param@collector.example.com/v1/traces"
            )
            == "https://collector.example.com"
        )
        assert (
            adk_template._redact_endpoint_for_log(
                "http://localhost;x@evil.example.com/v1/traces"
            )
            == "http://evil.example.com"
        )
        assert (
            adk_template._redact_endpoint_for_log(
                "https://collector.example.com;matrix=tok"
            )
            == "<invalid-endpoint>"
        )
        assert (
            adk_template._redact_endpoint_for_log(
                "https://coll\x00ector.example.com/v1/traces"
            )
            == "<invalid-endpoint>"
        )

    def test_extra_exporter_failure_keeps_managed_export(self, monkeypatch):
        """Verifies extra OTLP init failures warn safely and fail open."""
        managed_exporter = mock.Mock()
        raw_url = (
            "https://user:pass@collector.example.com:4318"
            "/ingest/path-secret;matrix=tok?token=secret#frag"
        )
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            provider, mock_exporter, _ = self._build_tracing(
                monkeypatch,
                env={"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": raw_url},
                exporter_side_effect=[
                    managed_exporter,
                    ValueError("sensitive-detail"),
                ],
            )
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            assert type(processors[0]).__name__ == "GCPBatchSpanProcessor"
            assert mock_exporter.call_count == 2
            warnings = [call.args[0] for call in mock_warn.call_args_list]
            matches = [
                msg
                for msg in warnings
                if "Failed to configure additional OTLP trace exporter" in msg
            ]
            assert len(matches) == 1
            assert "https://collector.example.com:4318" in matches[0]
            assert "ValueError" in matches[0]
            for secret in (
                "user",
                "pass",
                "ingest",
                "path-secret",
                "matrix",
                "tok",
                "token",
                "secret",
                "frag",
                "sensitive-detail",
            ):
                assert secret not in matches[0]
            # Malformed IPv6 URLs and backslash authority tricks fail safe.
            bad_ipv6 = "http://[invalid"
            assert adk_template._normalize_otlp_endpoint(bad_ipv6) == bad_ipv6
            assert (
                adk_template._redact_endpoint_for_log(bad_ipv6)
                == "<invalid-endpoint>"
            )
            tricky = r"https://evil.com\@telemetry.googleapis.com/v1/traces"
            assert (
                adk_template._normalize_otlp_endpoint(tricky)
                != adk_template._DEFAULT_TELEMETRY_ENDPOINT
            )
            backslash_secret = (
                r"https://user:secret\pass@collector.example.com/v1/traces"
            )
            assert (
                adk_template._redact_endpoint_for_log(backslash_secret)
                == "<invalid-endpoint>"
            )
        finally:
            provider.shutdown()

    def test_custom_otlp_env_isolated_from_managed_trace_and_log(
        self,
        monkeypatch,
    ):
        """Verifies third-party OTLP env stays off managed trace/log export."""
        import opentelemetry._logs
        import opentelemetry.trace

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
            "OTEL_TRACES_EXPORTER",
            "OTEL_EXPORTER_OTLP_PROTOCOL",
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL",
            "OTEL_EXPORTER_OTLP_HEADERS",
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
            "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
            "OTEL_EXPORTER_OTLP_CERTIFICATE",
            "OTEL_EXPORTER_OTLP_COMPRESSION",
            "OTEL_EXPORTER_OTLP_TIMEOUT",
        ):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "https://collector.example.com",
        )
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-api-key=secret123")
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_CERTIFICATE",
            "/nonexistent/ca.pem",
        )
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_COMPRESSION", "gzip")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_TIMEOUT", "1")

        installed_trace = {
            "provider": opentelemetry.trace.ProxyTracerProvider()
        }
        installed_log = {}
        monkeypatch.setattr(
            opentelemetry.trace,
            "get_tracer_provider",
            lambda: installed_trace["provider"],
        )
        monkeypatch.setattr(
            opentelemetry.trace,
            "set_tracer_provider",
            lambda provider: installed_trace.update(provider=provider),
        )
        monkeypatch.setattr(
            opentelemetry._logs,
            "set_logger_provider",
            lambda logger_provider: installed_log.update(
                provider=logger_provider
            ),
        )
        trace_session = requests.Session()
        log_session = requests.Session()
        with (
            mock.patch.object(
                adk_template,
                "_use_client_cert_effective",
                return_value=False,
            ),
            mock.patch.object(
                adk_template.requests_auth,
                "AuthorizedSession",
                side_effect=[trace_session, log_session],
            ),
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT_ID,
                enable_tracing=True,
                enable_logging=True,
            )

        trace_provider = installed_trace["provider"]
        log_provider = installed_log["provider"]
        try:
            span_procs = trace_provider._active_span_processor._span_processors
            assert len(span_procs) == 2
            managed_span = span_procs[0].span_exporter
            extra_span = span_procs[1].span_exporter
            log_procs = (
                log_provider._multi_log_record_processor._log_record_processors
            )
            assert len(log_procs) == 1
            managed_log = log_procs[0]._batch_processor._exporter

            for managed, sess in (
                (managed_span, trace_session),
                (managed_log, log_session),
            ):
                assert "x-api-key" not in sess.headers
                assert sess.verify != "/nonexistent/ca.pem"
                client = getattr(managed, "_client", None)
                if client is not None:
                    assert "x-api-key" not in client._headers
                    assert client._timeout != 1
                    assert client._compression.value != "gzip"
                else:
                    assert "x-api-key" not in managed._session.headers
                    assert managed._session.verify != "/nonexistent/ca.pem"
                    assert managed._timeout != 1

            extra_client = getattr(extra_span, "_client", None)
            if extra_client is not None:
                assert extra_client._headers.get("x-api-key") == "secret123"
                assert extra_client._timeout == 1
                assert extra_client._compression.value == "gzip"
                extra_sess = getattr(extra_client._transport, "_session", None)
                assert extra_sess is not None
                assert extra_sess.verify == "/nonexistent/ca.pem"
            else:
                assert (
                    extra_span._session.headers.get("x-api-key") == "secret123"
                )
                assert extra_span._certificate_file == "/nonexistent/ca.pem"
                assert extra_span._timeout == 1
            assert (
                extra_span._endpoint
                == "https://collector.example.com/v1/traces"
            )
            assert (
                os.environ.get("OTEL_EXPORTER_OTLP_HEADERS")
                == "x-api-key=secret123"
            )
            assert (
                os.environ.get("OTEL_EXPORTER_OTLP_CERTIFICATE")
                == "/nonexistent/ca.pem"
            )
            assert os.environ.get("OTEL_EXPORTER_OTLP_TIMEOUT") == "1"
        finally:
            trace_provider.shutdown()
            log_provider.shutdown()

    def test_logs_only_custom_endpoint_still_isolates_managed_traces(
        self,
        monkeypatch,
    ):
        """Verifies logs-only OTLP endpoint still isolates managed traces."""
        import opentelemetry.trace

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
            "OTEL_EXPORTER_OTLP_HEADERS",
        ):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
            "https://logs.example.com/v1/logs",
        )
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-api-key=secret123")

        installed = {"provider": opentelemetry.trace.ProxyTracerProvider()}
        monkeypatch.setattr(
            opentelemetry.trace,
            "get_tracer_provider",
            lambda: installed["provider"],
        )
        monkeypatch.setattr(
            opentelemetry.trace,
            "set_tracer_provider",
            lambda provider: installed.update(provider=provider),
        )
        trace_session = requests.Session()
        with (
            mock.patch.object(
                adk_template,
                "_use_client_cert_effective",
                return_value=False,
            ),
            mock.patch.object(
                adk_template.requests_auth,
                "AuthorizedSession",
                return_value=trace_session,
            ),
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT_ID,
                enable_tracing=True,
                enable_logging=False,
            )

        provider = installed["provider"]
        try:
            processors = provider._active_span_processor._span_processors
            assert len(processors) == 1
            managed_span = processors[0].span_exporter
            assert "x-api-key" not in trace_session.headers
            client = getattr(managed_span, "_client", None)
            if client is not None:
                assert "x-api-key" not in client._headers
        finally:
            provider.shutdown()

    def test_managed_exporters_always_isolate_auth_and_tls_without_endpoint(
        self,
        monkeypatch,
    ):
        """Verifies auth/TLS OTLP vars stay isolated even with no endpoint."""
        import opentelemetry._logs
        import opentelemetry.trace

        for key in (
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
            "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
            "OTEL_EXPORTER_OTLP_HEADERS",
            "OTEL_EXPORTER_OTLP_CERTIFICATE",
        ):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-api-key=secret123")
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_CERTIFICATE",
            "/nonexistent/ca.pem",
        )

        installed_trace = {
            "provider": opentelemetry.trace.ProxyTracerProvider()
        }
        installed_log = {}
        monkeypatch.setattr(
            opentelemetry.trace,
            "get_tracer_provider",
            lambda: installed_trace["provider"],
        )
        monkeypatch.setattr(
            opentelemetry.trace,
            "set_tracer_provider",
            lambda provider: installed_trace.update(provider=provider),
        )
        monkeypatch.setattr(
            opentelemetry._logs,
            "set_logger_provider",
            lambda logger_provider: installed_log.update(
                provider=logger_provider
            ),
        )

        observed_in_context = []
        orig_isolate = adk_template._isolated_managed_otlp_env

        @contextlib.contextmanager
        def _spy_isolate(*, headers_only=False):
            with orig_isolate(headers_only=headers_only):
                observed_in_context.append(
                    (
                        headers_only,
                        "OTEL_EXPORTER_OTLP_HEADERS" in os.environ,
                        os.environ.get("OTEL_EXPORTER_OTLP_CERTIFICATE"),
                    )
                )
                yield

        trace_session = requests.Session()
        log_session = requests.Session()
        with (
            mock.patch.object(
                adk_template,
                "_use_client_cert_effective",
                return_value=False,
            ),
            mock.patch.object(
                adk_template.requests_auth,
                "AuthorizedSession",
                side_effect=[trace_session, log_session],
            ),
            mock.patch.object(
                adk_template,
                "_isolated_managed_otlp_env",
                side_effect=_spy_isolate,
            ),
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT_ID,
                enable_tracing=True,
                enable_logging=True,
            )

        trace_provider = installed_trace["provider"]
        log_provider = installed_log["provider"]
        try:
            span_procs = trace_provider._active_span_processor._span_processors
            assert len(span_procs) == 1
            managed_span = span_procs[0].span_exporter
            log_procs = (
                log_provider._multi_log_record_processor._log_record_processors
            )
            assert len(log_procs) == 1
            managed_log = log_procs[0]._batch_processor._exporter
            for managed, sess in (
                (managed_span, trace_session),
                (managed_log, log_session),
            ):
                assert "x-api-key" not in sess.headers
                assert sess.verify != "/nonexistent/ca.pem"
                client = getattr(managed, "_client", None)
                if client is not None:
                    assert "x-api-key" not in client._headers
            # Verify headers_only=True kept cert env unmasked DURING init.
            assert len(observed_in_context) == 2
            for headers_only, headers_present, cert_val in observed_in_context:
                assert headers_only
                assert not headers_present
                assert cert_val == "/nonexistent/ca.pem"
        finally:
            trace_provider.shutdown()
            log_provider.shutdown()


@pytest.mark.usefixtures(
    "default_instrumentor_builder_mock",
    "get_project_id_mock",
)
class TestAdkAppStreamClosingAndShutdown:
    """Tests in-task async generator closing and runner shutdown on AdkApp."""

    @pytest.mark.asyncio
    async def test_async_stream_query_closes_runner_generator_in_task(self):
        """Verifies async_stream_query closes runner.run_async in-task."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        closed_in_task = None

        async def run_async(**kwargs):
            nonlocal closed_in_task
            del kwargs
            try:
                for idx in range(2):
                    yield Event(
                        author="agent",
                        content={
                            "parts": [{"text": f"chunk-{idx}"}],
                            "role": "model",
                        },
                        id=f"evt-{idx}",
                        invocation_id="inv-1",
                    )
            finally:
                closed_in_task = asyncio.current_task()

        app._tmpl_attrs["runner"] = mock.Mock(run_async=run_async)
        received = []
        stream = app.async_stream_query(
            user_id=_TEST_USER_ID,
            message="hello",
        )
        async with contextlib.aclosing(stream) as agen:
            async for item in agen:
                received.append(item)
                break

        assert len(received) == 1
        assert closed_in_task is asyncio.current_task()

    @pytest.mark.asyncio
    async def test_streaming_agent_run_with_events_closes_generator_in_task(
        self,
    ):
        """Verifies streaming_agent_run_with_events closes run_async in-task."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        closed_in_task = None

        async def run_async(**kwargs):
            nonlocal closed_in_task
            del kwargs
            try:
                for idx in range(2):
                    yield Event(
                        author="agent",
                        content={
                            "parts": [{"text": f"chunk-{idx}"}],
                            "role": "model",
                        },
                        id=f"evt-{idx}",
                        invocation_id="inv-1",
                    )
            finally:
                closed_in_task = asyncio.current_task()

        app._tmpl_attrs["in_memory_runner"] = mock.Mock(run_async=run_async)
        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "hello"}],
                    "role": "user",
                },
            }
        )
        received = []
        stream = app.streaming_agent_run_with_events(request_json=request_json)
        async with contextlib.aclosing(stream) as agen:
            async for item in agen:
                received.append(item)
                break

        assert len(received) == 1
        assert closed_in_task is asyncio.current_task()

    @pytest.mark.asyncio
    async def test_close_closes_runners_and_handles_errors(self):
        """Verifies AdkApp.close() closes runners and tolerates errors."""
        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        # No-op before set_up() must not mutate _tmpl_attrs or break pickling.
        before_keys = set(app._tmpl_attrs.keys())
        await app.close()
        assert set(app._tmpl_attrs.keys()) == before_keys
        assert cloudpickle.dumps(app)

        app.set_up()
        async_runner = mock.Mock()
        async_runner.close = mock.AsyncMock()
        sync_runner = mock.Mock()
        sync_runner.close = mock.Mock()
        app._tmpl_attrs["runner"] = async_runner
        app._tmpl_attrs["in_memory_runner"] = sync_runner

        await app.close()
        async_runner.close.assert_awaited_once()
        sync_runner.close.assert_called_once()

        # Deduplicates identical runner instances.
        shared_runner = mock.Mock()
        shared_runner.close = mock.AsyncMock()
        app._tmpl_attrs["runner"] = shared_runner
        app._tmpl_attrs["in_memory_runner"] = shared_runner
        await app.close()
        shared_runner.close.assert_awaited_once()

        # Logs warning and still closes remaining runner on error.
        failing_runner = mock.Mock()
        close_error = RuntimeError("close boom")
        failing_runner.close = mock.AsyncMock(side_effect=close_error)
        second_runner = mock.Mock()
        second_runner.close = mock.AsyncMock()
        app._tmpl_attrs["runner"] = failing_runner
        app._tmpl_attrs["in_memory_runner"] = second_runner
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            await app.close()
        failing_runner.close.assert_awaited_once()
        second_runner.close.assert_awaited_once()
        mock_warn.assert_called_once()
        assert "RuntimeError" in mock_warn.call_args.args[0]
        assert "close boom" not in mock_warn.call_args.args[0]

        # Ignores runners without a close method without warning.
        app._tmpl_attrs["runner"] = object()
        app._tmpl_attrs["in_memory_runner"] = None
        with mock.patch.object(adk_template, "_warn") as mock_warn_no_close:
            await app.close()
        mock_warn_no_close.assert_not_called()

        shared_cancel_runner = mock.Mock(
            agent=None,
            close=mock.AsyncMock(side_effect=asyncio.CancelledError()),
        )
        app._tmpl_attrs["runner"] = shared_cancel_runner
        app._tmpl_attrs["in_memory_runner"] = shared_cancel_runner
        with pytest.raises(asyncio.CancelledError):
            await app.close()
        shared_cancel_runner.close.assert_awaited_once()

        app.set_up()
        await app.close()
        assert app._tmpl_attrs.get("_closed_runners")
        app.set_up()
        assert "_closed_runners" not in app._tmpl_attrs
        assert "_flushed_session_services" not in app._tmpl_attrs

    @pytest.mark.asyncio
    async def test_close_avoids_double_closing_shared_plugins_and_handles_cancel(
        self,
    ):
        """Verifies set_up() closes shared plugins once and keeps cancel."""
        close_calls = []

        class _TrackingPlugin(BasePlugin):
            """Plugin that records close invocations."""

            async def close(self) -> None:
                close_calls.append("plugin")

        app = agent_engines.AdkApp(
            agent=_TEST_AGENT,
            plugins=[_TrackingPlugin(name="tracker")],
        )
        app.set_up()
        await app.close()
        assert close_calls == ["plugin"]

        # CancelledError on first runner still closes second distinct runner.
        cancelling_runner = mock.Mock()
        cancelling_runner.close = mock.AsyncMock(
            side_effect=asyncio.CancelledError(),
        )
        other_runner = mock.Mock()
        other_runner.close = mock.AsyncMock()
        app._tmpl_attrs["runner"] = cancelling_runner
        app._tmpl_attrs["in_memory_runner"] = other_runner
        with pytest.raises(asyncio.CancelledError):
            await app.close()
        other_runner.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_aclosing_handles_custom_iterable_and_sync_aclose(self):
        """Verifies _aclosing closes __aiter__ generators and sync aclose()."""
        closed_in_task = None

        class _CustomIterable:
            """AsyncIterable whose __aiter__ returns an async generator."""

            async def __aiter__(self):
                nonlocal closed_in_task
                try:
                    yield 1
                    yield 2
                finally:
                    closed_in_task = asyncio.current_task()

        seen = []
        async with adk_template._aclosing(_CustomIterable()) as agen:
            async for value in agen:
                seen.append(value)
                break
        assert seen == [1]
        assert closed_in_task is asyncio.current_task()

        sync_closed = []

        class _SyncCloseIter:
            """Async iterator exposing a synchronous aclose()."""

            def __init__(self):
                self._done = False

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self._done:
                    raise StopAsyncIteration
                self._done = True
                return "ok"

            def aclose(self):
                sync_closed.append(True)

        items = []
        async with adk_template._aclosing(_SyncCloseIter()) as agen:
            async for value in agen:
                items.append(value)
        assert items == ["ok"]
        assert sync_closed == [True]

        # Prefers outer wrapper aclose() over inner __aiter__ generator aclose().
        wrapper_closed = []
        inner_closed = []

        class _WrapperWithAclose:
            """AsyncIterable wrapper defining its own aclose()."""

            async def __aiter__(self):
                try:
                    yield "a"
                    yield "b"
                finally:
                    inner_closed.append(True)

            async def aclose(self):
                wrapper_closed.append(asyncio.current_task())

        wrapped = []
        async with adk_template._aclosing(_WrapperWithAclose()) as agen:
            async for value in agen:
                wrapped.append(value)
                break
        assert wrapped == ["a"]
        assert wrapper_closed == [asyncio.current_task()]
        assert not inner_closed

        aiter_err_closed = []

        class _FailingAiterWithAclose:
            """AsyncIterable whose __aiter__ raises before yielding."""

            def __aiter__(self):
                raise RuntimeError("aiter boom")

            async def aclose(self):
                aiter_err_closed.append(asyncio.current_task())

        with pytest.raises(RuntimeError, match="aiter boom"):
            async with adk_template._aclosing(_FailingAiterWithAclose()):
                pass
        assert aiter_err_closed == [asyncio.current_task()]

    @pytest.mark.asyncio
    async def test_close_session_flush_idempotency_concurrency_and_first_cancel(
        self,
    ):
        """Verifies flush(), idempotency, concurrency, and first cancel."""
        shared_agent = object()
        shared_plugin = object()
        plugin_mgr = mock.Mock(plugins=[shared_plugin])

        primary_session = mock.Mock(flush=mock.AsyncMock())
        distinct_session = mock.Mock(flush=mock.AsyncMock())
        runner_one = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=primary_session,
            close=mock.AsyncMock(),
        )
        runner_two = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=distinct_session,
            close=mock.AsyncMock(),
        )

        app = agent_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["runner"] = runner_one
        app._tmpl_attrs["in_memory_runner"] = runner_two

        await app.close()
        runner_one.close.assert_awaited_once()
        runner_two.close.assert_not_awaited()
        distinct_session.flush.assert_awaited_once()
        primary_session.flush.assert_not_awaited()

        await app.close()
        await asyncio.gather(app.close(), app.close())
        runner_one.close.assert_awaited_once()
        distinct_session.flush.assert_awaited_once()

        fresh_close_started = asyncio.Event()
        release_fresh_close = asyncio.Event()
        fresh_calls = []

        async def slow_close():
            fresh_calls.append("close")
            fresh_close_started.set()
            await release_fresh_close.wait()

        fresh_runner = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=primary_session,
            close=mock.AsyncMock(side_effect=slow_close),
        )
        shared_session_runner = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=primary_session,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = fresh_runner
        app._tmpl_attrs["in_memory_runner"] = shared_session_runner

        first_task = asyncio.create_task(app.close())
        await fresh_close_started.wait()
        second_task = asyncio.create_task(app.close())
        await asyncio.sleep(0)
        release_fresh_close.set()
        await asyncio.gather(first_task, second_task)
        assert fresh_calls == ["close"]
        primary_session.flush.assert_not_awaited()

        flush_err = RuntimeError("flush boom")
        bad_flush_session = mock.Mock(
            flush=mock.AsyncMock(side_effect=flush_err),
        )
        r_ok = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=mock.Mock(flush=mock.AsyncMock()),
            close=mock.AsyncMock(),
        )
        r_bad_flush = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=bad_flush_session,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = r_ok
        app._tmpl_attrs["in_memory_runner"] = r_bad_flush
        with mock.patch.object(adk_template, "_warn") as mock_warn:
            await app.close()
        bad_flush_session.flush.assert_awaited_once()
        mock_warn.assert_called_once()
        assert "RuntimeError" in mock_warn.call_args.args[0]
        assert "flush boom" not in mock_warn.call_args.args[0]

        fallback_session = mock.Mock(flush=mock.AsyncMock())
        r_fail_close = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=fallback_session,
            close=mock.AsyncMock(side_effect=RuntimeError("secret token")),
        )
        r_shared_session = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=fallback_session,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = r_fail_close
        app._tmpl_attrs["in_memory_runner"] = r_shared_session
        with mock.patch.object(adk_template, "_warn") as mock_warn_fail:
            await app.close()
        fallback_session.flush.assert_awaited_once()
        mock_warn_fail.assert_called_once()
        assert "secret token" not in mock_warn_fail.call_args.args[0]

        r_first = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(),
        )
        r_interrupt = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(side_effect=KeyboardInterrupt()),
        )
        app._tmpl_attrs["runner"] = r_first
        app._tmpl_attrs["in_memory_runner"] = r_interrupt
        with pytest.raises(KeyboardInterrupt):
            await app.close()
        r_first.close.assert_awaited_once()
        r_interrupt.close.side_effect = None
        await app.close()
        r_first.close.assert_awaited_once()
        assert r_interrupt.close.await_count == 2

        first_cancel = asyncio.CancelledError("first-cancel")
        second_cancel = asyncio.CancelledError("second-cancel")
        cancel_flush_session = mock.Mock(
            flush=mock.AsyncMock(side_effect=second_cancel),
        )
        r_cancel = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=mock.Mock(flush=mock.AsyncMock()),
            close=mock.AsyncMock(side_effect=first_cancel),
        )
        r_cancel_flush = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=cancel_flush_session,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = r_cancel
        app._tmpl_attrs["in_memory_runner"] = r_cancel_flush
        with pytest.raises(asyncio.CancelledError) as exc_info:
            await app.close()
        assert exc_info.value is first_cancel
        cancel_flush_session.flush.assert_awaited_once()

        retry_runner_one = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(side_effect=[asyncio.CancelledError(), None]),
        )
        retry_runner_two = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = retry_runner_one
        app._tmpl_attrs["in_memory_runner"] = retry_runner_two
        with pytest.raises(asyncio.CancelledError):
            await app.close()
        assert retry_runner_one.close.await_count == 1
        assert retry_runner_two.close.await_count == 1
        await app.close()
        await app.close()
        assert retry_runner_one.close.await_count == 2
        assert retry_runner_two.close.await_count == 1

        retry_flush_session = mock.Mock(
            flush=mock.AsyncMock(side_effect=[asyncio.CancelledError(), None]),
        )
        retry_primary = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=mock.Mock(flush=mock.AsyncMock()),
            close=mock.AsyncMock(),
        )
        retry_shared = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=retry_flush_session,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = retry_primary
        app._tmpl_attrs["in_memory_runner"] = retry_shared
        with pytest.raises(asyncio.CancelledError):
            await app.close()
        assert retry_primary.close.await_count == 1
        assert retry_shared.close.await_count == 0
        assert retry_flush_session.flush.await_count == 1
        await app.close()
        await app.close()
        assert retry_primary.close.await_count == 1
        assert retry_shared.close.await_count == 0
        assert retry_flush_session.flush.await_count == 2

        old_in_mem = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(),
        )
        new_in_mem = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(),
        )

        async def replace_mid_close():
            app._tmpl_attrs["in_memory_runner"] = new_in_mem

        mid_close_runner = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(side_effect=replace_mid_close),
        )
        app._tmpl_attrs["runner"] = mid_close_runner
        app._tmpl_attrs["in_memory_runner"] = old_in_mem
        await app.close()
        mid_close_runner.close.assert_awaited_once()
        old_in_mem.close.assert_awaited_once()
        new_in_mem.close.assert_not_awaited()
        await app.close()
        await app.close()
        mid_close_runner.close.assert_awaited_once()
        new_in_mem.close.assert_awaited_once()

        err_retry_session = mock.Mock(
            flush=mock.AsyncMock(side_effect=[asyncio.CancelledError(), None]),
        )
        err_retry_primary = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=err_retry_session,
            close=mock.AsyncMock(side_effect=RuntimeError("close boom")),
        )
        err_retry_shared = mock.Mock(
            agent=shared_agent,
            plugin_manager=plugin_mgr,
            session_service=err_retry_session,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = err_retry_primary
        app._tmpl_attrs["in_memory_runner"] = err_retry_shared
        with mock.patch.object(adk_template, "_warn") as mock_warn_retry:
            with pytest.raises(asyncio.CancelledError):
                await app.close()
        mock_warn_retry.assert_called_once()
        assert err_retry_primary.close.await_count == 1
        assert err_retry_shared.close.await_count == 0
        assert err_retry_session.flush.await_count == 1
        await app.close()
        await app.close()
        assert err_retry_primary.close.await_count == 1
        assert err_retry_shared.close.await_count == 0
        assert err_retry_session.flush.await_count == 2

        # Disjoint runners (distinct agents) are both closed.
        disjoint_one = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(),
        )
        disjoint_two = mock.Mock(
            agent=object(),
            plugin_manager=mock.Mock(plugins=[]),
            session_service=None,
            close=mock.AsyncMock(),
        )
        app._tmpl_attrs["runner"] = disjoint_one
        app._tmpl_attrs["in_memory_runner"] = disjoint_two
        await app.close()
        disjoint_one.close.assert_awaited_once()
        disjoint_two.close.assert_awaited_once()
