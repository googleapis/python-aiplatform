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
from collections import OrderedDict
from typing import Dict, Type, Tuple

from .base import SemanticGovernancePolicyServiceTransport
from .grpc import SemanticGovernancePolicyServiceGrpcTransport
from .grpc_asyncio import SemanticGovernancePolicyServiceGrpcAsyncIOTransport
from .rest import SemanticGovernancePolicyServiceRestTransport
from .rest import SemanticGovernancePolicyServiceRestInterceptor

ASYNC_REST_CLASSES: Tuple[str, ...]
try:
    from .rest_asyncio import AsyncSemanticGovernancePolicyServiceRestTransport
    from .rest_asyncio import (
        AsyncSemanticGovernancePolicyServiceRestInterceptor,
    )  # pragma: NO COVER

    ASYNC_REST_CLASSES = (
        "AsyncSemanticGovernancePolicyServiceRestTransport",
        "AsyncSemanticGovernancePolicyServiceRestInterceptor",
    )  # pragma: NO COVER
    HAS_REST_ASYNC = True  # pragma: NO COVER
except ImportError:  # pragma: NO COVER
    ASYNC_REST_CLASSES = ()
    HAS_REST_ASYNC = False


# Compile a registry of transports.
_transport_registry = (
    OrderedDict()
)  # type: Dict[str, Type[SemanticGovernancePolicyServiceTransport]]
_transport_registry["grpc"] = SemanticGovernancePolicyServiceGrpcTransport
_transport_registry["grpc_asyncio"] = (
    SemanticGovernancePolicyServiceGrpcAsyncIOTransport
)
_transport_registry["rest"] = SemanticGovernancePolicyServiceRestTransport
if HAS_REST_ASYNC:  # pragma: NO COVER
    _transport_registry["rest_asyncio"] = (
        AsyncSemanticGovernancePolicyServiceRestTransport
    )

__all__ = (
    "SemanticGovernancePolicyServiceTransport",
    "SemanticGovernancePolicyServiceGrpcTransport",
    "SemanticGovernancePolicyServiceGrpcAsyncIOTransport",
    "SemanticGovernancePolicyServiceRestTransport",
    "SemanticGovernancePolicyServiceRestInterceptor",
) + ASYNC_REST_CLASSES
