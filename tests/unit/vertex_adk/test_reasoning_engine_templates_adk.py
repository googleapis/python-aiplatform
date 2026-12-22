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
import importlib
import json
import os
import re
import threading
from unittest import mock
from typing import Optional

from google import auth
from google.adk.artifacts.in_memory_artifact_service import (
    InMemoryArtifactService,
)
from google.adk.events.event import Event
from google.adk.events.event_actions import EventActions
from google.adk.plugins.base_plugin import BasePlugin
from google.api_core import exceptions as api_exceptions
import vertexai
from google.cloud.aiplatform import initializer
from vertexai.agent_engines import _utils
from vertexai.preview import reasoning_engines
from vertexai.preview.reasoning_engines.templates import adk as adk_template
from google.genai import errors as genai_errors
from google.genai import types
import pytest
import uuid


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
_TEST_MODEL = "gemini-2.0-flash"
_TEST_USER_ID = "test_user_id"
_TEST_AGENT_NAME = "test_agent"
_TEST_AGENT = Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
_TEST_SESSION = {
    "id": "ca18c25a-644b-4e13-9b24-78c150ec3eb9",
    "app_name": "default-app-name",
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
def tracer_provider_mock():
    with mock.patch("opentelemetry.sdk.trace.TracerProvider") as tracer_provider_mock:
        yield tracer_provider_mock


@pytest.fixture
def simple_span_processor_mock():
    with mock.patch(
        "opentelemetry.sdk.trace.export.SimpleSpanProcessor"
    ) as simple_span_processor_mock:
        yield simple_span_processor_mock


@pytest.fixture
def otlp_span_exporter_mock():
    with mock.patch(
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter"
    ) as otlp_span_exporter_mock:
        yield otlp_span_exporter_mock


@pytest.fixture
def trace_provider_mock():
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
        "google.cloud.aiplatform.vertexai.preview.reasoning_engines.templates.adk._default_instrumentor_builder"
    ) as default_instrumentor_builder_mock:
        yield default_instrumentor_builder_mock


@pytest.fixture
def adk_version_mock():
    with mock.patch(
        "google.cloud.aiplatform.vertexai.preview.reasoning_engines.templates.adk.get_adk_version"
    ) as adk_version_mock:
        yield adk_version_mock


@pytest.fixture(autouse=True)
def get_project_id_mock():
    with mock.patch(
        "google.cloud.aiplatform.aiplatform.utils.resource_manager_utils.get_project_id"
    ) as get_project_id_mock:
        get_project_id_mock.return_value = _TEST_PROJECT_ID
        with mock.patch.object(initializer.global_config, "_project", _TEST_PROJECT):
            with mock.patch(
                "google.cloud.aiplatform.vertexai.preview.reasoning_engines.templates.adk.AdkApp._warn_if_telemetry_api_disabled",
                return_value=None,
            ):
                yield get_project_id_mock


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

    async def run_live(self, *args, **kwargs):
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
            "google.cloud.aiplatform.vertexai.preview.reasoning_engines.templates.adk.get_adk_version",
            return_value="0.5.0",
        ):
            with pytest.raises(
                ValueError,
                match=(
                    "Unsupported google-adk version: 0.5.0, please use"
                    " google-adk>=1.0.0 for AdkApp deployment."
                ),
            ):
                reasoning_engines.AdkApp(
                    agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
                )

    def setup_method(self):
        importlib.reload(initializer)
        importlib.reload(vertexai)
        vertexai.init(project=_TEST_PROJECT, location=_TEST_LOCATION)

    def teardown_method(self):
        initializer.global_pool.shutdown(wait=True)

    def test_initialization(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
        assert app._tmpl_attrs.get("project") == _TEST_PROJECT_ID
        assert app._tmpl_attrs.get("location") == _TEST_LOCATION
        assert app._tmpl_attrs.get("runner") is None

    def test_set_up(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
        assert app._tmpl_attrs.get("runner") is None
        assert app._tmpl_attrs.get("session_service") is None
        assert app._tmpl_attrs.get("artifact_service") is None
        assert app._tmpl_attrs.get("memory_service") is None
        assert app._tmpl_attrs.get("credential_service") is None
        app.set_up()
        assert app._tmpl_attrs.get("runner") is not None
        assert app._tmpl_attrs.get("session_service") is not None
        assert app._tmpl_attrs.get("artifact_service") is not None
        assert app._tmpl_attrs.get("memory_service") is not None
        assert app._tmpl_attrs.get("credential_service") is not None

    def test_clone(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
        app.set_up()
        assert app._tmpl_attrs.get("runner") is not None
        app_clone = app.clone()
        assert app._tmpl_attrs.get("runner") is not None
        assert app_clone._tmpl_attrs.get("runner") is None
        app_clone.set_up()
        assert app_clone._tmpl_attrs.get("runner") is not None

    def test_clone_preserves_subclass(self):
        class CustomAdkApp(reasoning_engines.AdkApp):
            pass

        app = CustomAdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
        assert isinstance(app.clone(), CustomAdkApp)

    def test_clone_preserves_plugins_and_credential_service_builder(self):
        def credential_service_builder():
            return None

        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            plugins=["test_plugin"],
            credential_service_builder=credential_service_builder,
        )
        app_clone = app.clone()
        assert app_clone._tmpl_attrs.get("plugins") == ["test_plugin"]
        assert (
            app_clone._tmpl_attrs.get("credential_service_builder")
            is credential_service_builder
        )

    def test_register_operations(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
        for operations in app.register_operations().values():
            for operation in operations:
                assert operation in dir(app)

    def test_stream_query(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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

    def test_stream_query_with_content(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
    async def test_async_stream_query(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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

    def test_set_up_runner_auto_create_session_enabled(self):
        """The main runner opts into auto-creating missing sessions (b/537477760)."""
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()
        assert app._tmpl_attrs.get("runner").auto_create_session is True

    @pytest.mark.asyncio
    async def test_runner_auto_creates_missing_session(self):
        from google.adk.runners import Runner
        from google.adk.sessions.in_memory_session_service import (
            InMemorySessionService,
        )

        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()
        assert app._tmpl_attrs.get("runner").auto_create_session is True

        app_name = app._tmpl_attrs.get("app_name")
        session_service = InMemorySessionService()
        runner = Runner(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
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
    async def test_async_stream_query_with_empty_session_events(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        events = []
        async for event in app.async_stream_query(
            user_id=_TEST_USER_ID,
            session_events=[],
            message="test message",
        ):
            events.append(event)
        assert app._tmpl_attrs.get("session_service") is not None
        sessions = app.list_sessions(user_id=_TEST_USER_ID)
        assert len(sessions.sessions) == 1

    @pytest.mark.asyncio
    async def test_async_stream_query_with_session_events(
        self,
    ):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        events = []
        async for event in app.async_stream_query(
            user_id=_TEST_USER_ID,
            session_events=_TEST_SESSION_EVENTS,
            message="on the day after that?",
        ):
            events.append(event)
        assert app._tmpl_attrs.get("session_service") is not None
        sessions = app.list_sessions(user_id=_TEST_USER_ID)
        assert len(sessions.sessions) == 1

    @pytest.mark.asyncio
    @mock.patch.dict(
        os.environ,
        {"GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true"},
    )
    async def test_async_stream_query_force_flush_otel(
        self,
        trace_provider_force_flush_mock: mock.Mock,
        logger_provider_force_flush_mock: mock.Mock,
    ):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL), enable_tracing=True
        )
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
    async def test_async_stream_query_with_content(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
    async def test_async_stream_query_with_multimodal_content(self):
        """Tests async_stream_query with a multimodal Content dictionary."""
        # pylint: disable=protected-access
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
        assert runner_kwargs["new_message"] == types.Content(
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

    def test_streaming_agent_run_with_events(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()
        app._tmpl_attrs["in_memory_runner"] = _MockRunner()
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
        events = list(app.streaming_agent_run_with_events(request_json=request_json))
        assert len(events) == 1

    def test_streaming_agent_run_with_events_reraises_api_error(self):
        """A mid-stream backend failure reaches the caller.

        `google.genai.errors.APIError` is not a `RuntimeError`, so the stream
        used to just stop, which is indistinguishable from a short but
        successful response (b/550103401).
        """
        error = genai_errors.ServerError(
            500, {"error": {"message": "Internal error.", "status": "INTERNAL"}}
        )

        class _FailingRunner(_MockRunner):
            def run(self, *args, **kwargs):
                yield from super().run(*args, **kwargs)
                raise error

        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()
        app._tmpl_attrs[  # pylint: disable=protected-access
            "in_memory_runner"
        ] = _FailingRunner()
        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
            }
        )

        with pytest.raises(genai_errors.ServerError) as exc_info:
            list(app.streaming_agent_run_with_events(request_json=request_json))
        assert exc_info.value is error

    def test_streaming_agent_run_with_events_closed_early_after_error(self):
        """Abandoning a failing stream does not deadlock.

        The worker thread queues exactly one terminal item. Queueing both the
        exception and a `None` sentinel would park it forever on the
        `maxsize=1` queue once the consumer stopped reading, taking the
        generator's `thread.join()` down with it (b/550103401).
        """
        error = genai_errors.ServerError(
            500, {"error": {"message": "Internal error.", "status": "INTERNAL"}}
        )

        class _FailingRunner(_MockRunner):
            def run(self, *args, **kwargs):
                yield from super().run(*args, **kwargs)
                raise error

        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()
        app._tmpl_attrs[  # pylint: disable=protected-access
            "in_memory_runner"
        ] = _FailingRunner()
        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
            }
        )

        def _take_one_event_then_close():
            stream = app.streaming_agent_run_with_events(request_json=request_json)
            for _ in stream:
                break
            stream.close()

        # Consume on a worker so a regression fails this test rather than
        # hanging the whole suite.
        consumer = threading.Thread(target=_take_one_event_then_close, daemon=True)
        consumer.start()
        consumer.join(timeout=60)
        assert not consumer.is_alive(), "streaming generator deadlocked on close"

    def test_streaming_agent_run_with_events_propagates_labels(self):
        from google.adk.agents.run_config import RunConfig

        if "labels" not in RunConfig.model_fields:
            pytest.skip("Installed google-adk RunConfig does not support labels.")

        captured = {}

        class _LabelCapturingRunner(_MockRunner):
            def run(self, *args, **kwargs):
                captured["run_config"] = kwargs.get("run_config")
                yield from super().run(*args, **kwargs)

        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()
        app._tmpl_attrs["in_memory_runner"] = _LabelCapturingRunner()

        labels = {"goog-originating-logical-product-id": "prod1"}
        request_json = json.dumps(
            {
                "user_id": _TEST_USER_ID,
                "message": {
                    "parts": [{"text": "What is the exchange rate from USD to SEK?"}],
                    "role": "user",
                },
                "labels": labels,
            }
        )
        events = list(app.streaming_agent_run_with_events(request_json=request_json))

        assert len(events) == 1
        assert captured["run_config"] is not None
        assert captured["run_config"].labels == labels

    def test_streaming_agent_run_with_events_fallback_session_preserves_upstream_session_id(
        self,
    ):
        """Seeds agent_engine:upstream_session_id in session.state on fallback."""
        plugin = _SessionStateCapturingPlugin()
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            plugins=[plugin],
        )
        app.set_up()

        real_runner = app._tmpl_attrs[  # pylint: disable=protected-access
            "runner"
        ]
        run_spy = mock.MagicMock(wraps=real_runner.run)
        real_runner.run = run_spy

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
        events = list(
            app.streaming_agent_run_with_events(request_json=request_json)
        )

        assert len(events) == 1
        run_spy.assert_called_once()
        created_session_id = run_spy.call_args.kwargs["session_id"]
        assert created_session_id != "ge_originating_session_123"
        assert run_spy.call_args.kwargs["state_delta"] is None
        assert plugin.user_message_session_states == [
            {"agent_engine:upstream_session_id": "ge_originating_session_123"}
        ]
        session = app.get_session(
            user_id=_TEST_USER_ID,
            session_id=created_session_id,
        )
        assert session.state == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }

    def test_streaming_agent_run_with_events_fallback_session_with_authorizations(
        self,
    ):
        """Persists upstream_session_id in session.state while keeping tokens temp."""
        plugin = _SessionStateCapturingPlugin()
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            plugins=[plugin],
        )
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
        run_spy = mock.MagicMock(wraps=real_runner.run)
        real_runner.run = run_spy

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
        events = list(
            app.streaming_agent_run_with_events(request_json=request_json)
        )

        assert len(events) == 1
        create_session_spy.assert_called_once()
        assert create_session_spy.call_args.kwargs.get("state") == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }
        run_spy.assert_called_once()
        created_session_id = run_spy.call_args.kwargs["session_id"]
        assert created_session_id != "ge_originating_session_123"
        assert run_spy.call_args.kwargs["state_delta"] == {
            "temp:test_user_id1": "test_access_token"
        }
        assert plugin.user_message_session_states == [
            {"agent_engine:upstream_session_id": "ge_originating_session_123"}
        ]
        session = app.get_session(
            user_id=_TEST_USER_ID,
            session_id=created_session_id,
        )
        assert session.state == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }
        assert "test_access_token" not in json.dumps(session.state)

    def test_streaming_agent_run_with_events_existing_session_omits_upstream_session_id(
        self,
    ):
        """Does not add agent_engine:upstream_session_id when get_session succeeds."""
        plugin = _SessionStateCapturingPlugin()
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            plugins=[plugin],
        )
        app.set_up()

        app.create_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )

        real_runner = app._tmpl_attrs[  # pylint: disable=protected-access
            "runner"
        ]
        run_spy = mock.MagicMock(wraps=real_runner.run)
        real_runner.run = run_spy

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
        events = list(
            app.streaming_agent_run_with_events(request_json=request_json)
        )

        assert len(events) == 1
        run_spy.assert_called_once()
        assert run_spy.call_args.kwargs["session_id"] == "test_session_id"
        assert run_spy.call_args.kwargs["state_delta"] is None
        assert plugin.user_message_session_states == [{}]
        session = app.get_session(
            user_id=_TEST_USER_ID,
            session_id="test_session_id",
        )
        assert "agent_engine:upstream_session_id" not in session.state
        assert not session.state

    @pytest.mark.parametrize(
        "status_code,status_name",
        [
            (401, "UNAUTHENTICATED"),
            (403, "PERMISSION_DENIED"),
            (429, "RESOURCE_EXHAUSTED"),
        ],
    )
    def test_streaming_agent_run_with_events_reraises_non_fallback_client_error(
        self,
        status_code: int,
        status_name: str,
    ):
        """Re-raises 401/403/429 ClientError from get_session without fallback."""
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
        run_spy = mock.MagicMock(wraps=mock_runner.run)
        mock_runner.run = run_spy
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
            list(
                app.streaming_agent_run_with_events(request_json=request_json)
            )
        assert exc_info.value is error
        create_session_spy.assert_not_called()
        run_spy.assert_not_called()

    @pytest.mark.parametrize(
        "status_code,status_name",
        [
            (400, "INVALID_ARGUMENT"),
            (404, "NOT_FOUND"),
        ],
    )
    def test_streaming_agent_run_with_events_fallback_on_400_and_404_client_error(
        self,
        status_code: int,
        status_name: str,
    ):
        """Falls back to creating a new session on 400/404 ClientError."""
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
        run_spy = mock.MagicMock(wraps=mock_runner.run)
        mock_runner.run = run_spy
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

        events = list(
            app.streaming_agent_run_with_events(request_json=request_json)
        )

        assert len(events) == 1
        create_session_spy.assert_called_once()
        assert create_session_spy.call_args.kwargs.get("state") == {
            "agent_engine:upstream_session_id": "ge_originating_session_123"
        }
        run_spy.assert_called_once()

    @pytest.mark.parametrize(
        "status_code,status_name",
        [
            (400, "INVALID_ARGUMENT"),
            (403, "PERMISSION_DENIED"),
            (404, "NOT_FOUND"),
        ],
    )
    def test_streaming_agent_run_with_events_reraises_save_artifacts_client_error(
        self,
        status_code: int,
        status_name: str,
    ):
        """Propagates ClientError from _save_artifacts on an existing session."""
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        app.set_up()

        app.create_session(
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
        run_spy = mock.MagicMock(wraps=mock_runner.run)
        mock_runner.run = run_spy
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
            list(
                app.streaming_agent_run_with_events(request_json=request_json)
            )
        assert exc_info.value is error
        create_session_spy.assert_not_called()
        run_spy.assert_not_called()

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
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
        artifact_service = InMemoryArtifactService()
        part_v0 = types.Part(text="v0")
        part_v1 = types.Part(text="v1")
        saved_v0 = await artifact_service.save_artifact(
            app_name="default-app-name",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            artifact=part_v0,
        )
        await artifact_service.save_artifact(
            app_name="default-app-name",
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
    async def test_save_artifacts_sorts_dumped_versions_ascending(self):
        """Saves dumped artifact versions [1, 0] in ascending order."""
        # pylint: disable=protected-access
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
        )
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
            app_name="default-app-name",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            version=0,
        )
        loaded_v1 = await artifact_service.load_artifact(
            app_name="default-app-name",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            version=1,
        )
        loaded_v2 = await artifact_service.load_artifact(
            app_name="default-app-name",
            user_id=_TEST_USER_ID,
            session_id="session-1",
            filename="note.txt",
            version=2,
        )
        assert loaded_v0 == part_v0
        assert loaded_v1 == part_v1
        assert loaded_v2 is None

    @pytest.mark.asyncio
    @mock.patch.dict(
        os.environ,
        {"GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true"},
    )
    async def test_streaming_agent_run_with_events_force_flush_otel(
        self,
        trace_provider_force_flush_mock: mock.Mock,
        logger_provider_force_flush_mock: mock.Mock,
    ):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            enable_tracing=True,
        )
        app.set_up()
        app._tmpl_attrs["in_memory_runner"] = _MockRunner()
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
        list(app.streaming_agent_run_with_events(request_json=request_json))

        trace_provider_force_flush_mock.assert_called_once()
        logger_provider_force_flush_mock.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_bidi_stream_query(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        request_queue = asyncio.Queue()
        request_dict = {
            "user_id": _TEST_USER_ID,
            "live_request": {
                "input": "What is the exchange rate from USD to SEK?",
            },
        }

        await request_queue.put(request_dict)
        await request_queue.put(None)  # Sentinel to end the stream.
        events = []
        async for event in app.bidi_stream_query(request_queue):
            events.append(event)
        assert len(events) == 1

    @pytest.mark.asyncio
    async def test_async_bidi_stream_query_with_state(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        assert app._tmpl_attrs.get("runner") is None
        app.set_up()
        app._tmpl_attrs["runner"] = _MockRunner()
        request_queue = asyncio.Queue()
        request_dict = {
            "user_id": _TEST_USER_ID,
            "state": {"test_key": "test_val"},
            "live_request": {
                "input": "What is the exchange rate from USD to SEK?",
            },
        }

        await request_queue.put(request_dict)
        await request_queue.put(None)  # Sentinel to end the stream.

        with mock.patch.object(
            app, "async_create_session", wraps=app.async_create_session
        ) as mock_create_session:
            async for _ in app.bidi_stream_query(request_queue):
                pass
            mock_create_session.assert_called_once_with(
                user_id=_TEST_USER_ID, state={"test_key": "test_val"}
            )

    def test_create_session(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        session1 = app.create_session(user_id=_TEST_USER_ID)
        assert session1["user_id"] == _TEST_USER_ID
        session2 = app.create_session(
            user_id=_TEST_USER_ID, session_id="test_session_id"
        )
        assert session2["user_id"] == _TEST_USER_ID
        assert session2["id"] == "test_session_id"

    def test_get_session(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        session1 = app.create_session(user_id=_TEST_USER_ID)
        session2 = app.get_session(
            user_id=_TEST_USER_ID,
            session_id=session1["id"],
        )
        assert session2.user_id == _TEST_USER_ID
        assert session1["id"] == session2.id

    def test_list_sessions(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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

    def test_delete_session(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        response = app.delete_session(user_id=_TEST_USER_ID, session_id="")
        assert not response
        session = app.create_session(user_id=_TEST_USER_ID)
        response1 = app.list_sessions(user_id=_TEST_USER_ID)
        assert len(response1.sessions) == 1
        app.delete_session(user_id=_TEST_USER_ID, session_id=session["id"])
        response0 = app.list_sessions(user_id=_TEST_USER_ID)
        assert not response0.sessions

    @pytest.mark.asyncio
    async def test_async_add_session_to_memory(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        assert app._tmpl_attrs.get("memory_service") is None
        session = app.create_session(user_id=_TEST_USER_ID)
        app._tmpl_attrs[  # pylint: disable=protected-access
            "runner"
        ] = _MockRunner()

        session_obj = await app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ].get_session(
            app_name=app._tmpl_attrs.get(  # pylint: disable=protected-access
                "app_name"
            ),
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
        list(
            app.stream_query(
                user_id=_TEST_USER_ID,
                session_id=session["id"],
                message="My cat's name is Garfield",
            )
        )
        await app.async_add_session_to_memory(
            session=app.get_session(
                user_id=_TEST_USER_ID,
                session_id=session["id"],
            )
        )
        response = await app.async_search_memory(
            user_id=_TEST_USER_ID,
            query=_TEST_SEARCH_MEMORY_QUERY,
        )
        assert len(response.memories) >= 1

    @pytest.mark.asyncio
    async def test_async_add_session_to_memory_dict(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
            app_name=app._tmpl_attrs.get("app_name"),  # pylint: disable=protected-access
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
    async def test_async_search_memory(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
            app_name=app._tmpl_attrs.get("app_name"),  # pylint: disable=protected-access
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
            ("1.17.0", False, False, False, False),
            ("1.17.0", False, True, False, True),
            ("1.17.0", False, None, False, False),
            ("1.17.0", True, False, False, False),
            ("1.17.0", True, True, True, True),
            ("1.17.0", True, None, True, False),
            ("1.17.0", None, False, False, False),
            ("1.17.0", None, True, True, True),
            ("1.17.0", None, None, False, False),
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
        adk_version_mock: mock.Mock,
    ):
        # Arrange
        adk_version_mock.return_value = adk_version
        if enable_telemetry is not None:
            os.environ["GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"] = str(
                enable_telemetry
            )

        app = reasoning_engines.AdkApp(agent=_TEST_AGENT, enable_tracing=enable_tracing)

        # Act
        app.set_up()

        # Assert
        default_instrumentor_builder_mock.assert_called_once_with(
            _TEST_PROJECT_ID,
            enable_tracing=want_tracing_setup,
            enable_logging=want_logging_setup,
        )

    @mock.patch.dict(
        os.environ,
        {
            "GOOGLE_CLOUD_AGENT_ENGINE_ID": "test_agent_id",
            "OTEL_RESOURCE_ATTRIBUTES": "some-attribute=some-value",
        },
    )
    def test_tracing_setup(
        self,
        monkeypatch: pytest.MonkeyPatch,
        trace_provider_mock: mock.Mock,
        otlp_span_exporter_mock: mock.Mock,
        get_project_id_mock: mock.Mock,
    ):
        monkeypatch.setattr(
            "uuid.uuid4", lambda: uuid.UUID("12345678123456781234567812345678")
        )
        monkeypatch.setattr("os.getpid", lambda: 123123123)
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT, enable_tracing=True)
        app._warn_if_telemetry_api_disabled = lambda: None
        with mock.patch(
            "google.cloud.aiplatform.vertexai.agent_engines._utils.is_noop_or_proxy_tracer_provider",
            return_value=True,
        ):
            app.set_up()

        import opentelemetry.sdk.version
        expected_attributes = {
            "cloud.account.id": _TEST_PROJECT_ID,
            "cloud.platform": "gcp.agent_engine",
            "cloud.provider": "gcp",
            "cloud.region": "us-central1",
            "cloud.resource_id": "//aiplatform.googleapis.com/projects/test-project-id/locations/us-central1/reasoningEngines/test_agent_id",
            "gcp.project_id": _TEST_PROJECT_ID,
            "service.instance.id": "12345678123456781234567812345678-123123123",
            "service.name": "test_agent_id",
            "some-attribute": "some-value",
            "telemetry.sdk.language": "python",
            "telemetry.sdk.name": "opentelemetry",
            "telemetry.sdk.version": opentelemetry.sdk.version.__version__,
        }

        otlp_span_exporter_mock.assert_called_once_with(
            session=mock.ANY,
            endpoint="https://telemetry.googleapis.com/v1/traces",
            headers=mock.ANY,
        )

        get_project_id_mock.assert_called_once_with(
            project_number=_TEST_PROJECT_ID, credentials=mock.ANY
        )

        user_agent = otlp_span_exporter_mock.call_args.kwargs["headers"]["User-Agent"]
        assert (
            re.fullmatch(
                r"Vertex-Agent-Engine\/[\d\.]+ OTel-OTLP-Exporter-Python\/[\d\.]+",
                user_agent,
            )
            is not None
        )
        assert (
            trace_provider_mock.call_args.kwargs["resource"].attributes
            == expected_attributes
        )

    def test_project_id_skips_lookup_for_project_id(
        self,
        get_project_id_mock: mock.Mock,
    ):
        """Project IDs are returned as-is without a GetProject call."""
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT)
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
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["project"] = _TEST_PROJECT_NUMBER
        # Discard the lookup that vertexai.init() made in setup_method.
        get_project_id_mock.reset_mock()

        assert app.project_id() == _TEST_PROJECT_ID
        get_project_id_mock.assert_called_once_with(_TEST_PROJECT_NUMBER)

    def test_project_id_without_project(
        self,
        get_project_id_mock: mock.Mock,
    ):
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT)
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
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT)
        app._tmpl_attrs["project"] = _TEST_PROJECT_NUMBER
        # Discard the lookup that vertexai.init() made in setup_method.
        get_project_id_mock.reset_mock()
        get_project_id_mock.side_effect = error

        assert app.project_id() == _TEST_PROJECT_NUMBER
        get_project_id_mock.assert_called_once_with(_TEST_PROJECT_NUMBER)

    @mock.patch.dict(os.environ)
    def test_span_content_capture_disabled_by_default(self):
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "false"

    @mock.patch.dict(
        os.environ, {"OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "true"}
    )
    def test_span_content_capture_disabled_with_env_var(self):
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT)
        app.set_up()
        assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "false"

    @mock.patch.dict(os.environ)
    def test_span_content_capture_enabled_with_tracing(self):
        app = reasoning_engines.AdkApp(agent=_TEST_AGENT, enable_tracing=True)
        app.set_up()
        assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "true"

    @pytest.mark.usefixtures("caplog")
    def test_enable_tracing(
        self,
        caplog,
        tracer_provider_mock,
        simple_span_processor_mock,
    ):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            enable_tracing=True,
        )
        assert app._tmpl_attrs.get("instrumentor") is None

    @pytest.mark.usefixtures("caplog")
    def test_enable_tracing_warning(self, caplog):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            enable_tracing=True,
        )
        assert app._tmpl_attrs.get("instrumentor") is None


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


class TestAdkAppErrors:
    def test_raise_get_session_not_found_error(self):
        with pytest.raises(
            RuntimeError,
            match=r"Session not found. Please create it using .create_session()",
        ):
            app = reasoning_engines.AdkApp(
                agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL),
            )
            app.get_session(
                user_id="non_existent_user",
                session_id="test_session_id",
            )

    def test_stream_query_invalid_message_type(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        with pytest.raises(
            TypeError,
            match="message must be a string or a dictionary representing a Content object.",
        ):
            list(app.stream_query(user_id=_TEST_USER_ID, message=123))

    @pytest.mark.asyncio
    async def test_async_stream_query_invalid_message_type(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
                list(
                    app.streaming_agent_run_with_events(
                        request_json=request_json
                    )
                )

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
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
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
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        session = await app.async_create_session(user_id=_TEST_USER_ID)
        session_obj = await app._tmpl_attrs[  # pylint: disable=protected-access
            "session_service"
        ].get_session(
            app_name=app._tmpl_attrs.get("app_name"),  # pylint: disable=protected-access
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
            == app._tmpl_attrs.get("app_name")  # pylint: disable=protected-access
        )
        assert forwarded.user_id == _TEST_USER_ID
        assert len(forwarded.events) == 1
        assert (
            forwarded.events[0].content.parts[0].text
            == "My cat's name is Garfield"
        )

    @pytest.mark.asyncio
    async def test_bidi_stream_query_invalid_request_queue(self):
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        request_queue = []
        with pytest.raises(
            TypeError,
            match="request_queue must be an asyncio.Queue instance.",
        ):
            async for _ in app.bidi_stream_query(request_queue):
                pass

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "request_dict",
        [
            {
                "live_request": {
                    "input": "What is the exchange rate from USD to SEK?",
                },
            },
            {"user_id": None},
            {"user_id": ""},
            {"user_id": "   "},
            {"user_id": 123},
        ],
    )
    async def test_bidi_stream_query_invalid_first_request(self, request_dict):
        """Verifies that bidi_stream_query rejects missing or invalid user_id."""
        app = reasoning_engines.AdkApp(
            agent=Agent(name=_TEST_AGENT_NAME, model=_TEST_MODEL)
        )
        request_queue = asyncio.Queue()
        await request_queue.put(request_dict)
        with pytest.raises(
            ValueError,
            match="The first request must have a user_id.",
        ):
            async for _ in app.bidi_stream_query(request_queue):
                pass


class TestAdkAppMtls:
    """Test cases for mTLS functionality in preview AdkApp."""

    def test_use_client_cert_effective_with_should_use_client_cert(self):
        """Verifies that it respects the google-auth mTLS enablement check."""
        with mock.patch.object(
            adk_template.mtls,
            "should_use_client_cert",
            return_value=True,
            create=True,
        ):
            assert adk_template._use_client_cert_effective() is True

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_CLIENT_CERTIFICATE": "true"})
    def test_use_client_cert_effective_with_env_var_true(self):
        """Verifies that it falls back to the environment variable if google-auth check fails."""
        with mock.patch.object(
            adk_template.mtls,
            "should_use_client_cert",
            side_effect=AttributeError,
            create=True,
        ):
            assert adk_template._use_client_cert_effective() is True

    @mock.patch.dict(os.environ, {"GOOGLE_API_USE_CLIENT_CERTIFICATE": "false"})
    def test_use_client_cert_effective_with_env_var_false(self):
        """Verifies that it respects the environment variable being set to false."""
        with mock.patch.object(
            adk_template.mtls,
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


# pylint: disable=protected-access,g-import-not-at-top
@pytest.mark.usefixtures("google_auth_mock")
class TestAdkTemplateTracingExport:
    """Covers preview ADK tracing attribute bounding, SpanLimits, and 4xx."""

    @staticmethod
    def _build_tracing(monkeypatch, *, existing_provider=None, env=None):
        """Runs _default_instrumentor_builder(enable_tracing=True)."""
        import opentelemetry.trace
        import requests

        for key in (
            "OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT",
            "OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, value in (env or {}).items():
            monkeypatch.setenv(key, value)

        current = (
            existing_provider
            if existing_provider is not None
            else opentelemetry.trace.ProxyTracerProvider()
        )
        installed = {"provider": current}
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
            ),
        ):
            adk_template._default_instrumentor_builder(
                _TEST_PROJECT,
                enable_tracing=True,
            )
        return installed["provider"], fake_session

    def test_truncates_oversized_utf8_and_sets_span_limits(self, monkeypatch):
        """Preview template bounds attributes and honors OTEL env vars."""
        import opentelemetry.sdk.trace
        import requests
        from google.rpc import status_pb2

        try:
            from opentelemetry.exporter.otlp.proto.common._internal import (
                _encode_value,
            )
        except ImportError:
            _encode_value = None

        provider, session = self._build_tracing(monkeypatch)
        try:
            assert provider._span_limits.max_attribute_length == 65472
            forwarded = []
            processor = provider._active_span_processor._span_processors[0]
            with (
                mock.patch.object(
                    type(processor).__mro__[1],
                    "on_end",
                    lambda self, emitted: forwarded.append(emitted),
                ),
                mock.patch.object(adk_template, "_warn") as mock_warn,
            ):
                tracer = provider.get_tracer("test")
                with tracer.start_as_current_span("preview_span") as span:
                    span.set_attribute(
                        "gcp.vertex.agent.tool_response",
                        "😀" * 30000,
                    )

            bounded = forwarded[0].attributes["gcp.vertex.agent.tool_response"]
            assert "\ufffd" not in bounded
            assert len(bounded.encode("utf-8")) <= 65472
            if _encode_value is not None:
                assert _encode_value(bounded).ByteSize() <= 65536
            mock_warn.assert_called_once()

            resp_400 = requests.Response()
            resp_400.status_code = 400
            resp_400.reason = "Bad Request"
            resp_400.headers["Content-Type"] = "application/x-protobuf"
            resp_400._content = status_pb2.Status(
                code=3,
                message="invalid\nattribute",
            ).SerializeToString()
            with mock.patch.object(adk_template, "_warn") as mock_warn:
                session.hooks["response"][0](resp_400)
            warn_msg = mock_warn.call_args.args[0]
            assert "HTTP 400 Bad Request: invalid attribute" in warn_msg
        finally:
            provider.shutdown()

        override_provider, _ = self._build_tracing(
            monkeypatch,
            env={"OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT": "4096"},
        )
        try:
            limits = override_provider._span_limits
            assert limits.max_span_attribute_length == 4096
        finally:
            override_provider.shutdown()

        monkeypatch.delenv(
            "OTEL_SPAN_ATTRIBUTE_VALUE_LENGTH_LIMIT",
            raising=False,
        )
        existing = opentelemetry.sdk.trace.TracerProvider()
        reused, _ = self._build_tracing(
            monkeypatch,
            existing_provider=existing,
        )
        try:
            assert reused is existing
            forwarded = []
            processor = reused._active_span_processor._span_processors[0]
            with (
                mock.patch.object(
                    type(processor).__mro__[1],
                    "on_end",
                    lambda self, emitted: forwarded.append(emitted),
                ),
                mock.patch.object(adk_template, "_warn"),
            ):
                with reused.get_tracer("test").start_as_current_span("s") as s:
                    s.set_attribute("big", "a" * 70000)
            assert len(forwarded[0].attributes["big"]) == 65472
        finally:
            reused.shutdown()
