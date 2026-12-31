# -*- coding: utf-8 -*-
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

from collections.abc import AsyncIterator
import os
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, TYPE_CHECKING


if TYPE_CHECKING:
    try:
        from a2a.server.request_handlers import RequestHandler
        from a2a.server.tasks import TaskStore
        from a2a.types import AgentCard, AgentSkill
        from a2a.server.agent_execution import AgentExecutor
        from a2a.server.context import ServerCallContext

        RequestHandler = RequestHandler
        TaskStore = TaskStore
        AgentCard = AgentCard
        AgentSkill = AgentSkill
        AgentExecutor = AgentExecutor
        ServerCallContext = ServerCallContext
    except (ImportError, AttributeError):
        RequestHandler = Any
        TaskStore = Any
        AgentCard = Any
        AgentSkill = Any
        AgentExecutor = Any
        ServerCallContext = Any

    try:
        from fastapi import Request

        Request = Request
    except (ImportError, AttributeError):
        Request = Any


_MREP_JURISDICTIONS = frozenset({"us", "eu"})
_LOCATION_RE = re.compile(r"^(?=.{3,52}$)[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")
_PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


def _strip_non_empty(value: Optional[str]) -> Optional[str]:
    """Returns a stripped non-empty string, or None."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _regional_location(value: Optional[str]) -> Optional[str]:
    """Returns a validated regional or mREP location, or None."""
    stripped = _strip_non_empty(value)
    if not stripped:
        return None
    lowered = stripped.lower()
    if lowered in _MREP_JURISDICTIONS:
        return lowered
    if _LOCATION_RE.fullmatch(lowered):
        return lowered
    return None


def _resolve_location(
    ae_env: Optional[str],
    loc_env: Optional[str],
    init_loc: Optional[str] = None,
) -> Optional[str]:
    """Resolves regional/mREP location, failing closed on invalid env vars."""
    raw_ae_loc = _strip_non_empty(ae_env)
    if raw_ae_loc is not None:
        return _regional_location(raw_ae_loc)
    raw_loc = _strip_non_empty(loc_env)
    if raw_loc is not None:
        if raw_loc.lower() == "global":
            return _regional_location(init_loc)
        return _regional_location(raw_loc)
    return _regional_location(init_loc)


def _valid_project(value: Optional[str]) -> Optional[str]:
    """Returns a stripped, URL-safe project identifier, or None."""
    stripped = _strip_non_empty(value)
    if not stripped or not _PROJECT_RE.fullmatch(stripped):
        return None
    return stripped


def _valid_resource_id(value: Optional[str]) -> Optional[str]:
    """Returns a stripped, URL-safe resource ID, or None."""
    stripped = _strip_non_empty(value)
    if not stripped or not _RESOURCE_ID_RE.fullmatch(stripped):
        return None
    return stripped


def _build_a2a_url(
    project: Optional[str],
    location: Optional[str],
    resource_id: Optional[str],
    version: str = "v1beta1",
) -> Optional[str]:
    """Builds the default Vertex AI A2A URL if all coordinates are valid."""
    if not project or not location or not resource_id:
        return None
    if location in _MREP_JURISDICTIONS:
        host = f"aiplatform.{location}.rep.googleapis.com"
    else:
        host = f"{location}-aiplatform.googleapis.com"
    return (
        f"https://{host}/{version}/"
        f"projects/{project}/locations/{location}/"
        f"reasoningEngines/{resource_id}/a2a"
    )


def create_agent_card(
    agent_name: Optional[str] = None,
    description: Optional[str] = None,
    skills: Optional[List["AgentSkill"]] = None,
    agent_card: Optional[Dict[str, Any]] = None,
    default_input_modes: Optional[List[str]] = None,
    default_output_modes: Optional[List[str]] = None,
    streaming: bool = False,
    security_schemes: Optional[Dict[str, Any]] = None,
    security: Optional[List[Any]] = None,
    **kwargs: Any,
) -> "AgentCard":
    """Creates an AgentCard object.

    The function can be called in two ways:
    1. By providing the individual parameters: agent_name, description, and
    skills.
    2. By providing a single dictionary containing all the data.

    If a dictionary is provided, the other parameters are ignored.

    Args:
        agent_name (Optional[str]): The name of the agent.
        description (Optional[str]): A description of the agent.
        skills (Optional[List[AgentSkill]]): A list of AgentSkills.
        agent_card (Optional[Dict[str, Any]]): Agent Card as a dictionary.
        default_input_modes (Optional[List[str]]): A list of input modes, default
          to ["text/plain"].
        default_output_modes (Optional[List[str]]): A list of output modes,
          default to ["application/json"].
        streaming (bool): Whether to enable streaming for the agent. Defaults to
          False.
        security_schemes (Optional[Dict[str, Any]]): A dictionary of security
          schemes available to authorize requests.
        security (Optional[List[Any]]): A list of security requirements that
          apply to agent interactions.
        **kwargs (Any): Additional keyword arguments forwarded to AgentCard.

    Returns:
        AgentCard: A fully constructed AgentCard object.

    Raises:
        ValueError: If neither a dictionary nor the required parameters are
        provided.
    """
    # pylint: disable=g-import-not-at-top
    from a2a.types import AgentCard, AgentCapabilities, TransportProtocol

    # Check if a dictionary was provided.
    if agent_card:
        return AgentCard(**agent_card)

    # If no dictionary, use the individual parameters.
    elif agent_name and description and skills:
        card_kwargs: dict[str, Any] = {
            "name": agent_name,
            "description": description,
            "url": "http://localhost:9999/",
            "version": "1.0.0",
            "default_input_modes": default_input_modes or ["text/plain"],
            "default_output_modes": default_output_modes or ["application/json"],
            "capabilities": AgentCapabilities(streaming=streaming),
            "skills": skills,
            "preferred_transport": TransportProtocol.http_json,  # Http Only.
            "supports_authenticated_extended_card": True,
        }
        if security_schemes is not None:
            card_kwargs["security_schemes"] = security_schemes
        if security is not None:
            card_kwargs["security"] = security
        card_kwargs.update(kwargs)
        return AgentCard(**card_kwargs)

    # Raise an error if insufficient data is provided.
    else:
        raise ValueError(
            "Please provide either an agent_card or all of the required "
            "parameters (agent_name, description, and skills)."
        )


def default_a2a_agent() -> "A2aAgent":
    """Creates a default A2aAgent instance."""
    # pylint: disable=g-import-not-at-top
    from a2a.server.agent_execution import AgentExecutor, RequestContext
    from a2a.types import AgentSkill
    from a2a.server.events import EventQueue
    from a2a.utils import new_agent_text_message

    skill = AgentSkill(
        id="hello_world",
        name="Returns hello world",
        description="just returns hello world",
        tags=["hello world"],
        examples=["hi", "hello world"],
    )
    agent_card = create_agent_card(
        agent_name="Hello World Agent",
        description="Just a hello world agent",
        skills=[skill],
    )

    class HelloWorldAgentExecutor(AgentExecutor):
        """Hello World Agent Executor."""

        def get_agent_response(self) -> str:
            return "Hello World"

        async def execute(
            self,
            context: RequestContext,
            event_queue: EventQueue,
        ) -> None:
            result = self.get_agent_response()
            await event_queue.enqueue_event(new_agent_text_message(result))

        async def cancel(
            self, context: RequestContext, event_queue: EventQueue
        ) -> None:
            raise Exception("cancel not supported")

    return A2aAgent(
        agent_card=agent_card,
        agent_executor_builder=HelloWorldAgentExecutor,
    )


class A2aAgent:
    """A class to initialize and set up an Agent-to-Agent application."""

    agent_framework = "a2a"

    # TODO: Add instrumentation for the A2A agent.
    def __init__(
        self,
        *,
        agent_card: "AgentCard",
        task_store_builder: Callable[..., "TaskStore"] = None,
        task_store_kwargs: Optional[Mapping[str, Any]] = None,
        agent_executor_kwargs: Optional[Mapping[str, Any]] = None,
        agent_executor_builder: Optional[Callable[..., "AgentExecutor"]] = None,
        request_handler_kwargs: Optional[Mapping[str, Any]] = None,
        request_handler_builder: Optional[Callable[..., "RequestHandler"]] = None,
        extended_agent_card: "AgentCard" = None,
    ):
        """Initializes the A2A agent."""
        # pylint: disable=g-import-not-at-top
        from google.cloud.aiplatform import initializer
        from a2a.types import TransportProtocol

        if (
            agent_card.preferred_transport
            and agent_card.preferred_transport != TransportProtocol.http_json
        ):
            raise ValueError(
                "Only HTTP+JSON is supported for preferred transport on agent card "
            )

        self._tmpl_attrs: dict[str, Any] = {
            "project": initializer.global_config.project,
            "location": initializer.global_config.location,
            "agent_card": agent_card,
            "agent_executor": None,
            "agent_executor_kwargs": agent_executor_kwargs or {},
            "agent_executor_builder": agent_executor_builder,
            "task_store": None,
            "task_store_kwargs": task_store_kwargs or {},
            "task_store_builder": task_store_builder,
            "request_handler": None,
            "request_handler_kwargs": request_handler_kwargs or {},
            "request_handler_builder": request_handler_builder,
            "extended_agent_card": extended_agent_card,
        }
        self.agent_card = agent_card
        self.a2a_rest_adapter = None
        self.request_handler = None
        self.rest_handler = None
        self.task_store = None
        self.agent_executor = None

    def clone(self) -> "A2aAgent":
        """Clones the A2A agent."""
        import copy

        return A2aAgent(
            agent_card=copy.deepcopy(self.agent_card),
            task_store_builder=self._tmpl_attrs.get("task_store_builder"),
            task_store_kwargs=self._tmpl_attrs.get("task_store_kwargs"),
            agent_executor_kwargs=self._tmpl_attrs.get("agent_executor_kwargs"),
            agent_executor_builder=self._tmpl_attrs.get("agent_executor_builder"),
            request_handler_kwargs=self._tmpl_attrs.get("request_handler_kwargs"),
            request_handler_builder=self._tmpl_attrs.get("request_handler_builder"),
            extended_agent_card=self._tmpl_attrs.get("extended_agent_card"),
        )

    def set_up(self):
        """Sets up the A2A application."""
        # pylint: disable=g-import-not-at-top
        from a2a.server.apps.rest.rest_adapter import RESTAdapter
        from a2a.server.request_handlers.rest_handler import RESTHandler
        from a2a.server.request_handlers import DefaultRequestHandler
        from a2a.server.tasks import InMemoryTaskStore

        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "1"
        env_project = _strip_non_empty(os.getenv("GOOGLE_CLOUD_PROJECT"))
        if env_project is not None:
            project = _valid_project(env_project)
        else:
            project = _valid_project(self._tmpl_attrs.get("project"))
            if project:
                os.environ["GOOGLE_CLOUD_PROJECT"] = project
        location = _resolve_location(
            os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION"),
            os.getenv("GOOGLE_CLOUD_LOCATION"),
            self._tmpl_attrs.get("location"),
        )
        if location:
            if not _strip_non_empty(
                os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION")
            ):
                os.environ["GOOGLE_CLOUD_AGENT_ENGINE_LOCATION"] = location
            if not _strip_non_empty(os.environ.get("GOOGLE_CLOUD_LOCATION")):
                os.environ["GOOGLE_CLOUD_LOCATION"] = location
        env_engine_id = os.getenv("GOOGLE_CLOUD_AGENT_ENGINE_ID")
        raw_engine_id = _strip_non_empty(env_engine_id)
        if raw_engine_id is None:
            agent_engine_id = "test-agent-engine"
        else:
            agent_engine_id = _valid_resource_id(raw_engine_id)

        new_url = _build_a2a_url(project, location, agent_engine_id)
        if new_url:
            self.agent_card.url = new_url
        self._tmpl_attrs["agent_card"] = self.agent_card

        # Create the agent executor if a builder is provided.
        agent_executor_builder = self._tmpl_attrs.get("agent_executor_builder")
        if agent_executor_builder:
            self._tmpl_attrs["agent_executor"] = agent_executor_builder(
                **self._tmpl_attrs.get("agent_executor_kwargs")
            )
            self.agent_executor = self._tmpl_attrs.get("agent_executor")

        # Create the task store if a builder is provided.
        task_store_builder = self._tmpl_attrs.get("task_store_builder")
        if task_store_builder:
            self.task_store = task_store_builder(
                **self._tmpl_attrs.get("task_store_kwargs")
            )
        else:
            # Use the default task store if not provided. This could potentially
            # lead to unexpected behavior if the agent is running on
            # multiple instances.
            self.task_store = InMemoryTaskStore()

        self._tmpl_attrs["task_store"] = self.task_store

        # Create the request handler if a builder is provided.
        request_handler_builder = self._tmpl_attrs.get("request_handler_builder")
        if request_handler_builder:
            self.request_handler = request_handler_builder(
                **self._tmpl_attrs.get("request_handler_kwargs")
            )
        else:
            # Use the default request handler if not provided.
            self.request_handler = DefaultRequestHandler(
                agent_executor=self._tmpl_attrs.get("agent_executor"),
                task_store=self.task_store,
            )

        self._tmpl_attrs["request_handler"] = self.request_handler

        # a2a_rest_adapter is used to register the A2A API routes in the
        # Reasoning Engine API router.
        self.a2a_rest_adapter = RESTAdapter(
            agent_card=self.agent_card,
            http_handler=self._tmpl_attrs.get("request_handler"),
            extended_agent_card=self._tmpl_attrs.get("extended_agent_card"),
        )

        # rest_handler is used to handle the A2A API requests.
        self.rest_handler = RESTHandler(
            agent_card=self.agent_card,
            request_handler=self._tmpl_attrs.get("request_handler"),
        )

    async def on_message_send(
        self,
        request: "Request",
        context: "ServerCallContext",
    ) -> dict[str, Any]:
        return await self.rest_handler.on_message_send(request, context)

    async def on_cancel_task(
        self,
        request: "Request",
        context: "ServerCallContext",
    ) -> dict[str, Any]:
        return await self.rest_handler.on_cancel_task(request, context)

    async def on_get_task(
        self,
        request: "Request",
        context: "ServerCallContext",
    ) -> dict[str, Any]:
        return await self.rest_handler.on_get_task(request, context)

    async def handle_authenticated_agent_card(
        self,
        request: "Request",
        context: "ServerCallContext",
    ) -> dict[str, Any]:
        return await self.a2a_rest_adapter.handle_authenticated_agent_card(
            request, context
        )

    def register_operations(self) -> Dict[str, List[str]]:
        """Registers the operations of the A2A Agent."""
        routes = {
            "a2a_extension": [
                "on_message_send",
                "on_get_task",
                "on_cancel_task",
            ]
        }
        if self.agent_card.capabilities and self.agent_card.capabilities.streaming:
            routes["a2a_extension"].append("on_message_send_stream")
            routes["a2a_extension"].append("on_resubscribe_to_task")
        if self.agent_card.supports_authenticated_extended_card:
            routes["a2a_extension"].append("handle_authenticated_agent_card")
        return routes

    async def on_message_send_stream(
        self,
        request: "Request",
        context: "ServerCallContext",
    ) -> AsyncIterator[str]:
        """Handles A2A streaming requests via SSE."""
        async for chunk in self.rest_handler.on_message_send_stream(request, context):
            yield chunk

    async def on_resubscribe_to_task(
        self,
        request: "Request",
        context: "ServerCallContext",
    ) -> AsyncIterator[str]:
        """Handles A2A task resubscription requests via SSE."""
        async for chunk in self.rest_handler.on_resubscribe_to_task(request, context):
            yield chunk
