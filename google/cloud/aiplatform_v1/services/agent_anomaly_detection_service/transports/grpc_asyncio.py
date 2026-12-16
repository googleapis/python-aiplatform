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
import inspect
import json
import pickle
import logging as std_logging
import warnings
from typing import Awaitable, Callable, Dict, Optional, Sequence, Tuple, Union

from google.api_core import gapic_v1
from google.api_core import grpc_helpers_async
from google.api_core import exceptions as core_exceptions
from google.api_core import retry_async as retries
from google.api_core import operations_v1
from google.auth import credentials as ga_credentials  # type: ignore
from google.auth.transport.grpc import SslCredentials  # type: ignore
from google.protobuf.json_format import MessageToJson
import google.protobuf.message

import grpc  # type: ignore
import proto  # type: ignore
from grpc.experimental import aio  # type: ignore

from google.cloud.aiplatform_v1.types import agent_anomaly_detection_service
from google.cloud.location import locations_pb2  # type: ignore
from google.iam.v1 import iam_policy_pb2  # type: ignore
from google.iam.v1 import policy_pb2  # type: ignore
from google.longrunning import operations_pb2  # type: ignore
import google.protobuf.empty_pb2 as empty_pb2  # type: ignore
from .base import AgentAnomalyDetectionServiceTransport, DEFAULT_CLIENT_INFO
from .grpc import AgentAnomalyDetectionServiceGrpcTransport

try:
    from google.api_core import client_logging  # type: ignore

    CLIENT_LOGGING_SUPPORTED = True  # pragma: NO COVER
except ImportError:  # pragma: NO COVER
    CLIENT_LOGGING_SUPPORTED = False

_LOGGER = std_logging.getLogger(__name__)


class _LoggingClientAIOInterceptor(
    grpc.aio.UnaryUnaryClientInterceptor
):  # pragma: NO COVER
    async def intercept_unary_unary(self, continuation, client_call_details, request):
        logging_enabled = CLIENT_LOGGING_SUPPORTED and _LOGGER.isEnabledFor(
            std_logging.DEBUG
        )
        if logging_enabled:  # pragma: NO COVER
            request_metadata = client_call_details.metadata
            if isinstance(request, proto.Message):
                request_payload = type(request).to_json(request)
            elif isinstance(request, google.protobuf.message.Message):
                request_payload = MessageToJson(request)
            else:
                request_payload = f"{type(request).__name__}: {pickle.dumps(request)!r}"

            request_metadata = {
                key: value.decode("utf-8") if isinstance(value, bytes) else value
                for key, value in request_metadata
            }
            grpc_request = {
                "payload": request_payload,
                "requestMethod": "grpc",
                "metadata": dict(request_metadata),
            }
            _LOGGER.debug(
                f"Sending request for {client_call_details.method}",
                extra={
                    "serviceName": "google.cloud.aiplatform.v1.AgentAnomalyDetectionService",
                    "rpcName": str(client_call_details.method),
                    "request": grpc_request,
                    "metadata": grpc_request["metadata"],
                },
            )
        response = await continuation(client_call_details, request)
        if logging_enabled:  # pragma: NO COVER
            response_metadata = await response.trailing_metadata()
            # Convert gRPC metadata `<class 'grpc.aio._metadata.Metadata'>` to list of tuples
            metadata = (
                dict([(k, str(v)) for k, v in response_metadata])
                if response_metadata
                else None
            )
            result = await response
            if isinstance(result, proto.Message):
                response_payload = type(result).to_json(result)
            elif isinstance(result, google.protobuf.message.Message):
                response_payload = MessageToJson(result)
            else:
                response_payload = f"{type(result).__name__}: {pickle.dumps(result)!r}"
            grpc_response = {
                "payload": response_payload,
                "metadata": metadata,
                "status": "OK",
            }
            _LOGGER.debug(
                f"Received response to rpc {client_call_details.method}.",
                extra={
                    "serviceName": "google.cloud.aiplatform.v1.AgentAnomalyDetectionService",
                    "rpcName": str(client_call_details.method),
                    "response": grpc_response,
                    "metadata": grpc_response["metadata"],
                },
            )
        return response


class AgentAnomalyDetectionServiceGrpcAsyncIOTransport(
    AgentAnomalyDetectionServiceTransport
):
    """gRPC AsyncIO backend transport for AgentAnomalyDetectionService.

    A service for managing Agent Anomaly Detection for monitored
    agents.

    This class defines the same methods as the primary client, so the
    primary client can load the underlying transport implementation
    and call it.

    It sends protocol buffers over the wire using gRPC (which is built on
    top of HTTP/2); the ``grpcio`` package must be installed.
    """

    _grpc_channel: aio.Channel
    _stubs: Dict[str, Callable] = {}

    @classmethod
    def create_channel(
        cls,
        host: str = "aiplatform.googleapis.com",
        credentials: Optional[ga_credentials.Credentials] = None,
        credentials_file: Optional[str] = None,
        scopes: Optional[Sequence[str]] = None,
        quota_project_id: Optional[str] = None,
        **kwargs,
    ) -> aio.Channel:
        """Create and return a gRPC AsyncIO channel object.
        Args:
            host (Optional[str]): The host for the channel to use.
            credentials (Optional[~.Credentials]): The
                authorization credentials to attach to requests. These
                credentials identify this application to the service. If
                none are specified, the client will attempt to ascertain
                the credentials from the environment.
            credentials_file (Optional[str]): Deprecated. A file with credentials that can
                be loaded with :func:`google.auth.load_credentials_from_file`. This argument will be
                removed in the next major version of this library.
            scopes (Optional[Sequence[str]]): A optional list of scopes needed for this
                service. These are only used when credentials are not specified and
                are passed to :func:`google.auth.default`.
            quota_project_id (Optional[str]): An optional project to use for billing
                and quota.
            kwargs (Optional[dict]): Keyword arguments, which are passed to the
                channel creation.
        Returns:
            aio.Channel: A gRPC AsyncIO channel object.
        """

        return grpc_helpers_async.create_channel(
            host,
            credentials=credentials,
            credentials_file=credentials_file,
            quota_project_id=quota_project_id,
            default_scopes=cls.AUTH_SCOPES,
            scopes=scopes,
            default_host=cls.DEFAULT_HOST,
            **kwargs,
        )

    def __init__(
        self,
        *,
        host: str = "aiplatform.googleapis.com",
        credentials: Optional[ga_credentials.Credentials] = None,
        credentials_file: Optional[str] = None,
        scopes: Optional[Sequence[str]] = None,
        channel: Optional[Union[aio.Channel, Callable[..., aio.Channel]]] = None,
        api_mtls_endpoint: Optional[str] = None,
        client_cert_source: Optional[Callable[[], Tuple[bytes, bytes]]] = None,
        ssl_channel_credentials: Optional[grpc.ChannelCredentials] = None,
        client_cert_source_for_mtls: Optional[Callable[[], Tuple[bytes, bytes]]] = None,
        quota_project_id: Optional[str] = None,
        client_info: gapic_v1.client_info.ClientInfo = DEFAULT_CLIENT_INFO,
        always_use_jwt_access: Optional[bool] = False,
        api_audience: Optional[str] = None,
    ) -> None:
        """Instantiate the transport.

        Args:
            host (Optional[str]):
                 The hostname to connect to (default: 'aiplatform.googleapis.com').
            credentials (Optional[google.auth.credentials.Credentials]): The
                authorization credentials to attach to requests. These
                credentials identify the application to the service; if none
                are specified, the client will attempt to ascertain the
                credentials from the environment.
                This argument is ignored if a ``channel`` instance is provided.
            credentials_file (Optional[str]): Deprecated. A file with credentials that can
                be loaded with :func:`google.auth.load_credentials_from_file`.
                This argument is ignored if a ``channel`` instance is provided.
                This argument will be removed in the next major version of this library.
            scopes (Optional[Sequence[str]]): A optional list of scopes needed for this
                service. These are only used when credentials are not specified and
                are passed to :func:`google.auth.default`.
            channel (Optional[Union[aio.Channel, Callable[..., aio.Channel]]]):
                A ``Channel`` instance through which to make calls, or a Callable
                that constructs and returns one. If set to None, ``self.create_channel``
                is used to create the channel. If a Callable is given, it will be called
                with the same arguments as used in ``self.create_channel``.
            api_mtls_endpoint (Optional[str]): Deprecated. The mutual TLS endpoint.
                If provided, it overrides the ``host`` argument and tries to create
                a mutual TLS channel with client SSL credentials from
                ``client_cert_source`` or application default SSL credentials.
            client_cert_source (Optional[Callable[[], Tuple[bytes, bytes]]]):
                Deprecated. A callback to provide client SSL certificate bytes and
                private key bytes, both in PEM format. It is ignored if
                ``api_mtls_endpoint`` is None.
            ssl_channel_credentials (grpc.ChannelCredentials): SSL credentials
                for the grpc channel. It is ignored if a ``channel`` instance is provided.
            client_cert_source_for_mtls (Optional[Callable[[], Tuple[bytes, bytes]]]):
                A callback to provide client certificate bytes and private key bytes,
                both in PEM format. It is used to configure a mutual TLS channel. It is
                ignored if a ``channel`` instance or ``ssl_channel_credentials`` is provided.
            quota_project_id (Optional[str]): An optional project to use for billing
                and quota.
            client_info (google.api_core.gapic_v1.client_info.ClientInfo):
                The client info used to send a user-agent string along with
                API requests. If ``None``, then default info will be used.
                Generally, you only need to set this if you're developing
                your own client library.
            always_use_jwt_access (Optional[bool]): Whether self signed JWT should
                be used for service account credentials.
            api_audience (Optional[str]): The intended audience for the API calls
                to the service that will be set when using certain 3rd party
                authentication flows. Audience is typically a resource identifier.
                If not set, the host value will be used as a default.

        Raises:
            google.auth.exceptions.MutualTlsChannelError: If mutual TLS transport
              creation failed for any reason.
          google.api_core.exceptions.DuplicateCredentialArgs: If both ``credentials``
              and ``credentials_file`` are passed.
        """
        self._grpc_channel = None
        self._ssl_channel_credentials = ssl_channel_credentials
        self._stubs: Dict[str, Callable] = {}
        self._operations_client: Optional[operations_v1.OperationsAsyncClient] = None

        if api_mtls_endpoint:
            warnings.warn("api_mtls_endpoint is deprecated", DeprecationWarning)
        if client_cert_source:
            warnings.warn("client_cert_source is deprecated", DeprecationWarning)

        if isinstance(channel, aio.Channel):
            # Ignore credentials if a channel was passed.
            credentials = None
            self._ignore_credentials = True
            # If a channel was explicitly provided, set it.
            self._grpc_channel = channel
            self._ssl_channel_credentials = None
        else:
            if api_mtls_endpoint:
                host = api_mtls_endpoint

                # Create SSL credentials with client_cert_source or application
                # default SSL credentials.
                if client_cert_source:
                    cert, key = client_cert_source()
                    self._ssl_channel_credentials = grpc.ssl_channel_credentials(
                        certificate_chain=cert, private_key=key
                    )
                else:
                    self._ssl_channel_credentials = SslCredentials().ssl_credentials

            else:
                if client_cert_source_for_mtls and not ssl_channel_credentials:
                    cert, key = client_cert_source_for_mtls()
                    self._ssl_channel_credentials = grpc.ssl_channel_credentials(
                        certificate_chain=cert, private_key=key
                    )

        # The base transport sets the host, credentials and scopes
        super().__init__(
            host=host,
            credentials=credentials,
            credentials_file=credentials_file,
            scopes=scopes,
            quota_project_id=quota_project_id,
            client_info=client_info,
            always_use_jwt_access=always_use_jwt_access,
            api_audience=api_audience,
        )

        if not self._grpc_channel:
            # initialize with the provided callable or the default channel
            channel_init = channel or type(self).create_channel
            self._grpc_channel = channel_init(
                self._host,
                # use the credentials which are saved
                credentials=self._credentials,
                # Set ``credentials_file`` to ``None`` here as
                # the credentials that we saved earlier should be used.
                credentials_file=None,
                scopes=self._scopes,
                ssl_credentials=self._ssl_channel_credentials,
                quota_project_id=quota_project_id,
                options=[
                    ("grpc.max_send_message_length", -1),
                    ("grpc.max_receive_message_length", -1),
                ],
            )

        self._interceptor = _LoggingClientAIOInterceptor()
        self._grpc_channel._unary_unary_interceptors.append(self._interceptor)
        self._logged_channel = self._grpc_channel
        self._wrap_with_kind = (
            "kind" in inspect.signature(gapic_v1.method_async.wrap_method).parameters
        )
        # Wrap messages. This must be done after self._logged_channel exists
        self._prep_wrapped_messages(client_info)

    @property
    def grpc_channel(self) -> aio.Channel:
        """Create the channel designed to connect to this service.

        This property caches on the instance; repeated calls return
        the same channel.
        """
        # Return the channel from cache.
        return self._grpc_channel

    @property
    def operations_client(self) -> operations_v1.OperationsAsyncClient:
        """Create the client designed to process long-running operations.

        This property caches on the instance; repeated calls return the same
        client.
        """
        # Quick check: Only create a new client if we do not already have one.
        if self._operations_client is None:
            self._operations_client = operations_v1.OperationsAsyncClient(
                self._logged_channel
            )

        # Return the client from cache.
        return self._operations_client

    @property
    def get_agent_anomaly_detection_scope(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.GetAgentAnomalyDetectionScopeRequest],
        Awaitable[agent_anomaly_detection_service.AgentAnomalyDetectionScope],
    ]:
        r"""Return a callable for the get agent anomaly detection
        scope method over gRPC.

        Gets the details of a specific
        AgentAnomalyDetectionScope.

        Returns:
            Callable[[~.GetAgentAnomalyDetectionScopeRequest],
                    Awaitable[~.AgentAnomalyDetectionScope]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_agent_anomaly_detection_scope" not in self._stubs:
            self._stubs["get_agent_anomaly_detection_scope"] = (
                self._logged_channel.unary_unary(
                    "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/GetAgentAnomalyDetectionScope",
                    request_serializer=agent_anomaly_detection_service.GetAgentAnomalyDetectionScopeRequest.serialize,
                    response_deserializer=agent_anomaly_detection_service.AgentAnomalyDetectionScope.deserialize,
                )
            )
        return self._stubs["get_agent_anomaly_detection_scope"]

    @property
    def get_monitored_agent(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.GetMonitoredAgentRequest],
        Awaitable[agent_anomaly_detection_service.MonitoredAgent],
    ]:
        r"""Return a callable for the get monitored agent method over gRPC.

        Gets the details of a specific MonitoredAgent.

        Returns:
            Callable[[~.GetMonitoredAgentRequest],
                    Awaitable[~.MonitoredAgent]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_monitored_agent" not in self._stubs:
            self._stubs["get_monitored_agent"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/GetMonitoredAgent",
                request_serializer=agent_anomaly_detection_service.GetMonitoredAgentRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.MonitoredAgent.deserialize,
            )
        return self._stubs["get_monitored_agent"]

    @property
    def list_monitored_agents(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ListMonitoredAgentsRequest],
        Awaitable[agent_anomaly_detection_service.ListMonitoredAgentsResponse],
    ]:
        r"""Return a callable for the list monitored agents method over gRPC.

        Lists MonitoredAgents in a specific Location.

        Returns:
            Callable[[~.ListMonitoredAgentsRequest],
                    Awaitable[~.ListMonitoredAgentsResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_monitored_agents" not in self._stubs:
            self._stubs["list_monitored_agents"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ListMonitoredAgents",
                request_serializer=agent_anomaly_detection_service.ListMonitoredAgentsRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.ListMonitoredAgentsResponse.deserialize,
            )
        return self._stubs["list_monitored_agents"]

    @property
    def enable_monitored_agent(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.EnableMonitoredAgentRequest],
        Awaitable[operations_pb2.Operation],
    ]:
        r"""Return a callable for the enable monitored agent method over gRPC.

        Enables a specific MonitoredAgent.

        Returns:
            Callable[[~.EnableMonitoredAgentRequest],
                    Awaitable[~.Operation]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "enable_monitored_agent" not in self._stubs:
            self._stubs["enable_monitored_agent"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/EnableMonitoredAgent",
                request_serializer=agent_anomaly_detection_service.EnableMonitoredAgentRequest.serialize,
                response_deserializer=operations_pb2.Operation.FromString,
            )
        return self._stubs["enable_monitored_agent"]

    @property
    def disable_monitored_agent(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.DisableMonitoredAgentRequest],
        Awaitable[operations_pb2.Operation],
    ]:
        r"""Return a callable for the disable monitored agent method over gRPC.

        Disables a specific MonitoredAgent.

        Returns:
            Callable[[~.DisableMonitoredAgentRequest],
                    Awaitable[~.Operation]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "disable_monitored_agent" not in self._stubs:
            self._stubs["disable_monitored_agent"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/DisableMonitoredAgent",
                request_serializer=agent_anomaly_detection_service.DisableMonitoredAgentRequest.serialize,
                response_deserializer=operations_pb2.Operation.FromString,
            )
        return self._stubs["disable_monitored_agent"]

    @property
    def delete_agent_anomaly_detection_scope(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.DeleteAgentAnomalyDetectionScopeRequest],
        Awaitable[operations_pb2.Operation],
    ]:
        r"""Return a callable for the delete agent anomaly detection
        scope method over gRPC.

        Deletes a specific AgentAnomalyDetectionScope.

        Returns:
            Callable[[~.DeleteAgentAnomalyDetectionScopeRequest],
                    Awaitable[~.Operation]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "delete_agent_anomaly_detection_scope" not in self._stubs:
            self._stubs["delete_agent_anomaly_detection_scope"] = (
                self._logged_channel.unary_unary(
                    "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/DeleteAgentAnomalyDetectionScope",
                    request_serializer=agent_anomaly_detection_service.DeleteAgentAnomalyDetectionScopeRequest.serialize,
                    response_deserializer=operations_pb2.Operation.FromString,
                )
            )
        return self._stubs["delete_agent_anomaly_detection_scope"]

    @property
    def create_agent_anomaly_detection_scope(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.CreateAgentAnomalyDetectionScopeRequest],
        Awaitable[operations_pb2.Operation],
    ]:
        r"""Return a callable for the create agent anomaly detection
        scope method over gRPC.

        Creates a new AgentAnomalyDetectionScope.

        Returns:
            Callable[[~.CreateAgentAnomalyDetectionScopeRequest],
                    Awaitable[~.Operation]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "create_agent_anomaly_detection_scope" not in self._stubs:
            self._stubs["create_agent_anomaly_detection_scope"] = (
                self._logged_channel.unary_unary(
                    "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/CreateAgentAnomalyDetectionScope",
                    request_serializer=agent_anomaly_detection_service.CreateAgentAnomalyDetectionScopeRequest.serialize,
                    response_deserializer=operations_pb2.Operation.FromString,
                )
            )
        return self._stubs["create_agent_anomaly_detection_scope"]

    @property
    def list_agent_anomaly_detection_scopes(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ListAgentAnomalyDetectionScopesRequest],
        Awaitable[
            agent_anomaly_detection_service.ListAgentAnomalyDetectionScopesResponse
        ],
    ]:
        r"""Return a callable for the list agent anomaly detection
        scopes method over gRPC.

        Lists AgentAnomalyDetectionScopes in a Location.

        Returns:
            Callable[[~.ListAgentAnomalyDetectionScopesRequest],
                    Awaitable[~.ListAgentAnomalyDetectionScopesResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_agent_anomaly_detection_scopes" not in self._stubs:
            self._stubs["list_agent_anomaly_detection_scopes"] = (
                self._logged_channel.unary_unary(
                    "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ListAgentAnomalyDetectionScopes",
                    request_serializer=agent_anomaly_detection_service.ListAgentAnomalyDetectionScopesRequest.serialize,
                    response_deserializer=agent_anomaly_detection_service.ListAgentAnomalyDetectionScopesResponse.deserialize,
                )
            )
        return self._stubs["list_agent_anomaly_detection_scopes"]

    @property
    def create_detector(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.CreateDetectorRequest],
        Awaitable[agent_anomaly_detection_service.Detector],
    ]:
        r"""Return a callable for the create detector method over gRPC.

        Creates a new customer-defined Detector. The detector
        is always created DISABLED; EnableDetector starts it
        scanning.

        Returns:
            Callable[[~.CreateDetectorRequest],
                    Awaitable[~.Detector]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "create_detector" not in self._stubs:
            self._stubs["create_detector"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/CreateDetector",
                request_serializer=agent_anomaly_detection_service.CreateDetectorRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.Detector.deserialize,
            )
        return self._stubs["create_detector"]

    @property
    def list_detectors(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ListDetectorsRequest],
        Awaitable[agent_anomaly_detection_service.ListDetectorsResponse],
    ]:
        r"""Return a callable for the list detectors method over gRPC.

        Lists the detectors in a Location.

        Returns:
            Callable[[~.ListDetectorsRequest],
                    Awaitable[~.ListDetectorsResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_detectors" not in self._stubs:
            self._stubs["list_detectors"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ListDetectors",
                request_serializer=agent_anomaly_detection_service.ListDetectorsRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.ListDetectorsResponse.deserialize,
            )
        return self._stubs["list_detectors"]

    @property
    def get_detector(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.GetDetectorRequest],
        Awaitable[agent_anomaly_detection_service.Detector],
    ]:
        r"""Return a callable for the get detector method over gRPC.

        Gets the details of a specific detector, including
        its current configuration.

        Returns:
            Callable[[~.GetDetectorRequest],
                    Awaitable[~.Detector]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_detector" not in self._stubs:
            self._stubs["get_detector"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/GetDetector",
                request_serializer=agent_anomaly_detection_service.GetDetectorRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.Detector.deserialize,
            )
        return self._stubs["get_detector"]

    @property
    def list_detector_revisions(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ListDetectorRevisionsRequest],
        Awaitable[agent_anomaly_detection_service.ListDetectorRevisionsResponse],
    ]:
        r"""Return a callable for the list detector revisions method over gRPC.

        Lists the revisions of a detector, newest first. Each entry is
        the detector as configured at one revision, with ``revision_id``
        and ``revision_create_time`` set. ``state`` and
        ``selected_revision_id`` are unset: neither is a property of a
        revision, and GetDetector returns both.

        Returns:
            Callable[[~.ListDetectorRevisionsRequest],
                    Awaitable[~.ListDetectorRevisionsResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_detector_revisions" not in self._stubs:
            self._stubs["list_detector_revisions"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ListDetectorRevisions",
                request_serializer=agent_anomaly_detection_service.ListDetectorRevisionsRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.ListDetectorRevisionsResponse.deserialize,
            )
        return self._stubs["list_detector_revisions"]

    @property
    def update_detector(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.UpdateDetectorRequest],
        Awaitable[agent_anomaly_detection_service.Detector],
    ]:
        r"""Return a callable for the update detector method over gRPC.

        Updates an existing detector. A mask covering
        ``custom_detector_config`` replaces the whole config; ``state``
        cannot be changed here, use EnableDetector or DisableDetector.

        Returns:
            Callable[[~.UpdateDetectorRequest],
                    Awaitable[~.Detector]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "update_detector" not in self._stubs:
            self._stubs["update_detector"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/UpdateDetector",
                request_serializer=agent_anomaly_detection_service.UpdateDetectorRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.Detector.deserialize,
            )
        return self._stubs["update_detector"]

    @property
    def enable_detector(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.EnableDetectorRequest],
        Awaitable[agent_anomaly_detection_service.Detector],
    ]:
        r"""Return a callable for the enable detector method over gRPC.

        Enables a specific detector so that it starts scanning, or
        updates an already-ACTIVE detector to the requested
        configuration (see ``EnableDetectorRequest`` for how
        ``revision_id`` is resolved). Enabling a detector that is
        already ACTIVE in the requested state succeeds and changes
        nothing.

        Returns:
            Callable[[~.EnableDetectorRequest],
                    Awaitable[~.Detector]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "enable_detector" not in self._stubs:
            self._stubs["enable_detector"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/EnableDetector",
                request_serializer=agent_anomaly_detection_service.EnableDetectorRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.Detector.deserialize,
            )
        return self._stubs["enable_detector"]

    @property
    def disable_detector(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.DisableDetectorRequest],
        Awaitable[agent_anomaly_detection_service.Detector],
    ]:
        r"""Return a callable for the disable detector method over gRPC.

        Disables a specific detector, so that it stops
        scanning. Disabling an already-DISABLED detector
        succeeds and changes nothing. The detector's config and
        history survive; only DeleteDetector removes a detector.

        Returns:
            Callable[[~.DisableDetectorRequest],
                    Awaitable[~.Detector]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "disable_detector" not in self._stubs:
            self._stubs["disable_detector"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/DisableDetector",
                request_serializer=agent_anomaly_detection_service.DisableDetectorRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.Detector.deserialize,
            )
        return self._stubs["disable_detector"]

    @property
    def delete_detector(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.DeleteDetectorRequest],
        Awaitable[empty_pb2.Empty],
    ]:
        r"""Return a callable for the delete detector method over gRPC.

        Deletes a specific detector. Hard and irreversible:
        the detector is gone from every read path at once.

        Returns:
            Callable[[~.DeleteDetectorRequest],
                    Awaitable[~.Empty]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "delete_detector" not in self._stubs:
            self._stubs["delete_detector"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/DeleteDetector",
                request_serializer=agent_anomaly_detection_service.DeleteDetectorRequest.serialize,
                response_deserializer=empty_pb2.Empty.FromString,
            )
        return self._stubs["delete_detector"]

    @property
    def list_analyzed_sessions(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ListAnalyzedSessionsRequest],
        Awaitable[agent_anomaly_detection_service.ListAnalyzedSessionsResponse],
    ]:
        r"""Return a callable for the list analyzed sessions method over gRPC.

        Lists AnalyzedSessions in a MonitoredAgent.

        Returns:
            Callable[[~.ListAnalyzedSessionsRequest],
                    Awaitable[~.ListAnalyzedSessionsResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_analyzed_sessions" not in self._stubs:
            self._stubs["list_analyzed_sessions"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ListAnalyzedSessions",
                request_serializer=agent_anomaly_detection_service.ListAnalyzedSessionsRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.ListAnalyzedSessionsResponse.deserialize,
            )
        return self._stubs["list_analyzed_sessions"]

    @property
    def get_analyzed_session(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.GetAnalyzedSessionRequest],
        Awaitable[agent_anomaly_detection_service.AnalyzedSession],
    ]:
        r"""Return a callable for the get analyzed session method over gRPC.

        Gets the details of a specific AnalyzedSession.

        Returns:
            Callable[[~.GetAnalyzedSessionRequest],
                    Awaitable[~.AnalyzedSession]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_analyzed_session" not in self._stubs:
            self._stubs["get_analyzed_session"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/GetAnalyzedSession",
                request_serializer=agent_anomaly_detection_service.GetAnalyzedSessionRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.AnalyzedSession.deserialize,
            )
        return self._stubs["get_analyzed_session"]

    @property
    def list_analyzed_invocations(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ListAnalyzedInvocationsRequest],
        Awaitable[agent_anomaly_detection_service.ListAnalyzedInvocationsResponse],
    ]:
        r"""Return a callable for the list analyzed invocations method over gRPC.

        Lists AnalyzedInvocations in a MonitoredAgent's
        AnalyzedSession.

        Returns:
            Callable[[~.ListAnalyzedInvocationsRequest],
                    Awaitable[~.ListAnalyzedInvocationsResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_analyzed_invocations" not in self._stubs:
            self._stubs["list_analyzed_invocations"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ListAnalyzedInvocations",
                request_serializer=agent_anomaly_detection_service.ListAnalyzedInvocationsRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.ListAnalyzedInvocationsResponse.deserialize,
            )
        return self._stubs["list_analyzed_invocations"]

    @property
    def get_analyzed_invocation(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.GetAnalyzedInvocationRequest],
        Awaitable[agent_anomaly_detection_service.AnalyzedInvocation],
    ]:
        r"""Return a callable for the get analyzed invocation method over gRPC.

        Gets the details of a specific AnalyzedInvocation.

        Returns:
            Callable[[~.GetAnalyzedInvocationRequest],
                    Awaitable[~.AnalyzedInvocation]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_analyzed_invocation" not in self._stubs:
            self._stubs["get_analyzed_invocation"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/GetAnalyzedInvocation",
                request_serializer=agent_anomaly_detection_service.GetAnalyzedInvocationRequest.serialize,
                response_deserializer=agent_anomaly_detection_service.AnalyzedInvocation.deserialize,
            )
        return self._stubs["get_analyzed_invocation"]

    @property
    def aggregate_analyzed_sessions(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.AggregateAnalyzedSessionsRequest],
        Awaitable[agent_anomaly_detection_service.AggregateAnalyzedSessionsResponse],
    ]:
        r"""Return a callable for the aggregate analyzed sessions method over gRPC.

        Aggregates AnalyzedSessions across MonitoredAgents.

        To aggregate across all MonitoredAgents in a location, use the
        following format for the parent field:
        ``projects/{project}/locations/{location}/monitoredAgents/-``

        Returns:
            Callable[[~.AggregateAnalyzedSessionsRequest],
                    Awaitable[~.AggregateAnalyzedSessionsResponse]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "aggregate_analyzed_sessions" not in self._stubs:
            self._stubs["aggregate_analyzed_sessions"] = (
                self._logged_channel.unary_unary(
                    "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/AggregateAnalyzedSessions",
                    request_serializer=agent_anomaly_detection_service.AggregateAnalyzedSessionsRequest.serialize,
                    response_deserializer=agent_anomaly_detection_service.AggregateAnalyzedSessionsResponse.deserialize,
                )
            )
        return self._stubs["aggregate_analyzed_sessions"]

    @property
    def clear_training_data(
        self,
    ) -> Callable[
        [agent_anomaly_detection_service.ClearTrainingDataRequest],
        Awaitable[operations_pb2.Operation],
    ]:
        r"""Return a callable for the clear training data method over gRPC.

        Clears (purges) the trained model artifacts derived from a
        MonitoredAgent's data. The purged model is rebuilt by the next
        scheduled training run.

        To clear every MonitoredAgent in a location's scope, use the
        ``-`` wildcard agent segment for the name field:
        ``projects/{project}/locations/{location}/monitoredAgents/-``

        This is the on-demand data-deletion path for customers who have
        deleted the underlying logs / observability data a model was
        trained on. It deletes only the derived model artifacts (it does
        NOT delete the scope or stop monitoring). To stop monitoring an
        agent entirely, disable it via DisableMonitoredAgent.

        Returns:
            Callable[[~.ClearTrainingDataRequest],
                    Awaitable[~.Operation]]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "clear_training_data" not in self._stubs:
            self._stubs["clear_training_data"] = self._logged_channel.unary_unary(
                "/google.cloud.aiplatform.v1.AgentAnomalyDetectionService/ClearTrainingData",
                request_serializer=agent_anomaly_detection_service.ClearTrainingDataRequest.serialize,
                response_deserializer=operations_pb2.Operation.FromString,
            )
        return self._stubs["clear_training_data"]

    def _prep_wrapped_messages(self, client_info):
        """Precompute the wrapped methods, overriding the base class method to use async wrappers."""
        self._wrapped_methods = {
            self.get_agent_anomaly_detection_scope: self._wrap_method(
                self.get_agent_anomaly_detection_scope,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_monitored_agent: self._wrap_method(
                self.get_monitored_agent,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_monitored_agents: self._wrap_method(
                self.list_monitored_agents,
                default_timeout=None,
                client_info=client_info,
            ),
            self.enable_monitored_agent: self._wrap_method(
                self.enable_monitored_agent,
                default_timeout=None,
                client_info=client_info,
            ),
            self.disable_monitored_agent: self._wrap_method(
                self.disable_monitored_agent,
                default_timeout=None,
                client_info=client_info,
            ),
            self.delete_agent_anomaly_detection_scope: self._wrap_method(
                self.delete_agent_anomaly_detection_scope,
                default_timeout=None,
                client_info=client_info,
            ),
            self.create_agent_anomaly_detection_scope: self._wrap_method(
                self.create_agent_anomaly_detection_scope,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_agent_anomaly_detection_scopes: self._wrap_method(
                self.list_agent_anomaly_detection_scopes,
                default_timeout=None,
                client_info=client_info,
            ),
            self.create_detector: self._wrap_method(
                self.create_detector,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_detectors: self._wrap_method(
                self.list_detectors,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_detector: self._wrap_method(
                self.get_detector,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_detector_revisions: self._wrap_method(
                self.list_detector_revisions,
                default_timeout=None,
                client_info=client_info,
            ),
            self.update_detector: self._wrap_method(
                self.update_detector,
                default_timeout=None,
                client_info=client_info,
            ),
            self.enable_detector: self._wrap_method(
                self.enable_detector,
                default_timeout=None,
                client_info=client_info,
            ),
            self.disable_detector: self._wrap_method(
                self.disable_detector,
                default_timeout=None,
                client_info=client_info,
            ),
            self.delete_detector: self._wrap_method(
                self.delete_detector,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_analyzed_sessions: self._wrap_method(
                self.list_analyzed_sessions,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_analyzed_session: self._wrap_method(
                self.get_analyzed_session,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_analyzed_invocations: self._wrap_method(
                self.list_analyzed_invocations,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_analyzed_invocation: self._wrap_method(
                self.get_analyzed_invocation,
                default_timeout=None,
                client_info=client_info,
            ),
            self.aggregate_analyzed_sessions: self._wrap_method(
                self.aggregate_analyzed_sessions,
                default_timeout=None,
                client_info=client_info,
            ),
            self.clear_training_data: self._wrap_method(
                self.clear_training_data,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_location: self._wrap_method(
                self.get_location,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_locations: self._wrap_method(
                self.list_locations,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_iam_policy: self._wrap_method(
                self.get_iam_policy,
                default_timeout=None,
                client_info=client_info,
            ),
            self.set_iam_policy: self._wrap_method(
                self.set_iam_policy,
                default_timeout=None,
                client_info=client_info,
            ),
            self.test_iam_permissions: self._wrap_method(
                self.test_iam_permissions,
                default_timeout=None,
                client_info=client_info,
            ),
            self.cancel_operation: self._wrap_method(
                self.cancel_operation,
                default_timeout=None,
                client_info=client_info,
            ),
            self.delete_operation: self._wrap_method(
                self.delete_operation,
                default_timeout=None,
                client_info=client_info,
            ),
            self.get_operation: self._wrap_method(
                self.get_operation,
                default_timeout=None,
                client_info=client_info,
            ),
            self.list_operations: self._wrap_method(
                self.list_operations,
                default_timeout=None,
                client_info=client_info,
            ),
            self.wait_operation: self._wrap_method(
                self.wait_operation,
                default_timeout=None,
                client_info=client_info,
            ),
        }

    def _wrap_method(self, func, *args, **kwargs):
        if self._wrap_with_kind:  # pragma: NO COVER
            kwargs["kind"] = self.kind
        return gapic_v1.method_async.wrap_method(func, *args, **kwargs)

    def close(self):
        return self._logged_channel.close()

    @property
    def kind(self) -> str:
        return "grpc_asyncio"

    @property
    def delete_operation(
        self,
    ) -> Callable[[operations_pb2.DeleteOperationRequest], None]:
        r"""Return a callable for the delete_operation method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "delete_operation" not in self._stubs:
            self._stubs["delete_operation"] = self._logged_channel.unary_unary(
                "/google.longrunning.Operations/DeleteOperation",
                request_serializer=operations_pb2.DeleteOperationRequest.SerializeToString,
                response_deserializer=None,
            )
        return self._stubs["delete_operation"]

    @property
    def cancel_operation(
        self,
    ) -> Callable[[operations_pb2.CancelOperationRequest], None]:
        r"""Return a callable for the cancel_operation method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "cancel_operation" not in self._stubs:
            self._stubs["cancel_operation"] = self._logged_channel.unary_unary(
                "/google.longrunning.Operations/CancelOperation",
                request_serializer=operations_pb2.CancelOperationRequest.SerializeToString,
                response_deserializer=None,
            )
        return self._stubs["cancel_operation"]

    @property
    def wait_operation(
        self,
    ) -> Callable[[operations_pb2.WaitOperationRequest], None]:
        r"""Return a callable for the wait_operation method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "wait_operation" not in self._stubs:
            self._stubs["wait_operation"] = self._logged_channel.unary_unary(
                "/google.longrunning.Operations/WaitOperation",
                request_serializer=operations_pb2.WaitOperationRequest.SerializeToString,
                response_deserializer=None,
            )
        return self._stubs["wait_operation"]

    @property
    def get_operation(
        self,
    ) -> Callable[[operations_pb2.GetOperationRequest], operations_pb2.Operation]:
        r"""Return a callable for the get_operation method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_operation" not in self._stubs:
            self._stubs["get_operation"] = self._logged_channel.unary_unary(
                "/google.longrunning.Operations/GetOperation",
                request_serializer=operations_pb2.GetOperationRequest.SerializeToString,
                response_deserializer=operations_pb2.Operation.FromString,
            )
        return self._stubs["get_operation"]

    @property
    def list_operations(
        self,
    ) -> Callable[
        [operations_pb2.ListOperationsRequest], operations_pb2.ListOperationsResponse
    ]:
        r"""Return a callable for the list_operations method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_operations" not in self._stubs:
            self._stubs["list_operations"] = self._logged_channel.unary_unary(
                "/google.longrunning.Operations/ListOperations",
                request_serializer=operations_pb2.ListOperationsRequest.SerializeToString,
                response_deserializer=operations_pb2.ListOperationsResponse.FromString,
            )
        return self._stubs["list_operations"]

    @property
    def list_locations(
        self,
    ) -> Callable[
        [locations_pb2.ListLocationsRequest], locations_pb2.ListLocationsResponse
    ]:
        r"""Return a callable for the list locations method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "list_locations" not in self._stubs:
            self._stubs["list_locations"] = self._logged_channel.unary_unary(
                "/google.cloud.location.Locations/ListLocations",
                request_serializer=locations_pb2.ListLocationsRequest.SerializeToString,
                response_deserializer=locations_pb2.ListLocationsResponse.FromString,
            )
        return self._stubs["list_locations"]

    @property
    def get_location(
        self,
    ) -> Callable[[locations_pb2.GetLocationRequest], locations_pb2.Location]:
        r"""Return a callable for the list locations method over gRPC."""
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_location" not in self._stubs:
            self._stubs["get_location"] = self._logged_channel.unary_unary(
                "/google.cloud.location.Locations/GetLocation",
                request_serializer=locations_pb2.GetLocationRequest.SerializeToString,
                response_deserializer=locations_pb2.Location.FromString,
            )
        return self._stubs["get_location"]

    @property
    def set_iam_policy(
        self,
    ) -> Callable[[iam_policy_pb2.SetIamPolicyRequest], policy_pb2.Policy]:
        r"""Return a callable for the set iam policy method over gRPC.
        Sets the IAM access control policy on the specified
        function. Replaces any existing policy.
        Returns:
            Callable[[~.SetIamPolicyRequest],
                    ~.Policy]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "set_iam_policy" not in self._stubs:
            self._stubs["set_iam_policy"] = self._logged_channel.unary_unary(
                "/google.iam.v1.IAMPolicy/SetIamPolicy",
                request_serializer=iam_policy_pb2.SetIamPolicyRequest.SerializeToString,
                response_deserializer=policy_pb2.Policy.FromString,
            )
        return self._stubs["set_iam_policy"]

    @property
    def get_iam_policy(
        self,
    ) -> Callable[[iam_policy_pb2.GetIamPolicyRequest], policy_pb2.Policy]:
        r"""Return a callable for the get iam policy method over gRPC.
        Gets the IAM access control policy for a function.
        Returns an empty policy if the function exists and does
        not have a policy set.
        Returns:
            Callable[[~.GetIamPolicyRequest],
                    ~.Policy]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "get_iam_policy" not in self._stubs:
            self._stubs["get_iam_policy"] = self._logged_channel.unary_unary(
                "/google.iam.v1.IAMPolicy/GetIamPolicy",
                request_serializer=iam_policy_pb2.GetIamPolicyRequest.SerializeToString,
                response_deserializer=policy_pb2.Policy.FromString,
            )
        return self._stubs["get_iam_policy"]

    @property
    def test_iam_permissions(
        self,
    ) -> Callable[
        [iam_policy_pb2.TestIamPermissionsRequest],
        iam_policy_pb2.TestIamPermissionsResponse,
    ]:
        r"""Return a callable for the test iam permissions method over gRPC.
        Tests the specified permissions against the IAM access control
        policy for a function. If the function does not exist, this will
        return an empty set of permissions, not a NOT_FOUND error.
        Returns:
            Callable[[~.TestIamPermissionsRequest],
                    ~.TestIamPermissionsResponse]:
                A function that, when called, will call the underlying RPC
                on the server.
        """
        # Generate a "stub function" on-the-fly which will actually make
        # the request.
        # gRPC handles serialization and deserialization, so we just need
        # to pass in the functions for each.
        if "test_iam_permissions" not in self._stubs:
            self._stubs["test_iam_permissions"] = self._logged_channel.unary_unary(
                "/google.iam.v1.IAMPolicy/TestIamPermissions",
                request_serializer=iam_policy_pb2.TestIamPermissionsRequest.SerializeToString,
                response_deserializer=iam_policy_pb2.TestIamPermissionsResponse.FromString,
            )
        return self._stubs["test_iam_permissions"]


__all__ = ("AgentAnomalyDetectionServiceGrpcAsyncIOTransport",)
