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

import ipaddress
import logging
import re
from typing import Optional, Tuple
import urllib.parse

import google.auth
import google.auth.transport.requests
from google.cloud.aiplatform import initializer
from google.cloud.aiplatform.utils import resource_manager_utils
from immutabledict import immutabledict
import ray

SUPPORTED_RAY_VERSIONS = immutabledict(
    {"2.9": "2.9.3", "2.33": "2.33.0", "2.42": "2.42.0", "2.47": "2.47.1"}
)
SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS = immutabledict(
    {
        "3.10": ("2.9", "2.33", "2.42"),
        "3.11": ("2.42", "2.47"),
    }
)
_V2_4_WARNING_MESSAGE = (
    "After google-cloud-aiplatform>1.53.0, using Ray version = 2.4 will result in "
    "an error. Please use Ray version = 2.33.0, 2.42.0 or 2.47.1 (default) instead."
)
_V2_9_WARNING_MESSAGE = (
    "In March 2025, using Ray version = 2.9 will result in an error. "
    "Please use Ray version = 2.33.0, 2.42.0 or 2.47.1 (default) instead."
)


# Artifact Repository available regions.
_AVAILABLE_REGIONS = ["us", "europe", "asia"]
# If region is not available, assume using the default region.
_DEFAULT_REGION = "us"

_PERSISTENT_RESOURCE_NAME_PATTERN = "projects/{}/locations/{}/persistentResources/{}"
_VALID_RESOURCE_NAME_REGEX = "[a-z][a-zA-Z0-9._-]{0,127}"
_DASHBOARD_URI_SUFFIX = "aiplatform-training.googleusercontent.com"
_TRUSTED_DASHBOARD_DOMAIN_SUFFIXES = (
    ".aiplatform-training.googleusercontent.com",
)
_TRUSTED_CLIENT_ENDPOINT_DOMAIN_SUFFIXES = (
    ".ray.vertexai.goog",
    ".staging-ray.vertexai.goog",
    ".autopush-ray.vertexai.goog",
)
_DNS_LABEL_REGEX = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


def valid_resource_name(resource_name):
    """Check if address is a valid resource name."""
    resource_name_split = resource_name.split("/")
    if not (
        len(resource_name_split) == 6
        and resource_name_split[0] == "projects"
        and resource_name_split[2] == "locations"
        and resource_name_split[4] == "persistentResources"
    ):
        raise ValueError(
            "[Ray on Vertex AI]: Address must be in the following "
            "format: vertex_ray://projects/<project_num>/locations/<region>/persistentResources/<pr_id> "
            "or vertex_ray://<pr_id>."
        )


def maybe_reconstruct_resource_name(address) -> str:
    """Reconstruct full persistent resource name if only id was given."""
    if re.match("^{}$".format(_VALID_RESOURCE_NAME_REGEX), address):
        # Assume only cluster name (persistent resource id) was given.
        logging.info(
            "[Ray on Vertex AI]: Cluster name was given as address, reconstructing full resource name"
        )
        return _PERSISTENT_RESOURCE_NAME_PATTERN.format(
            resource_manager_utils.get_project_number(
                initializer.global_config.project
            ),
            initializer.global_config.location,
            address,
        )

    return address


def get_local_ray_version():
    ray_version = ray.__version__.split(".")
    if len(ray_version) == 3:
        ray_version = ray_version[:2]
    return ".".join(ray_version)


def get_image_uri(ray_version, python_version, enable_cuda):
    """Image uri for a given ray version and python version."""
    if ray_version not in SUPPORTED_RAY_VERSIONS:
        raise ValueError(
            "[Ray on Vertex AI]: The supported Ray versions are %s (%s) and %s (%s)."
            % (
                list(SUPPORTED_RAY_VERSIONS.keys())[0],
                list(SUPPORTED_RAY_VERSIONS.values())[0],
                list(SUPPORTED_RAY_VERSIONS.keys())[1],
                list(SUPPORTED_RAY_VERSIONS.values())[1],
            )
        )
    if python_version is None:
        for pv, ray_versions in SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS.items():
            if ray_version in ray_versions:
                python_version = pv
                break
    if python_version not in SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS:
        raise ValueError(
            "[Ray on Vertex AI]: The supported Python versions are 3.10 or 3.11."
        )

    if ray_version not in SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS[python_version]:
        raise ValueError(
            "[Ray on Vertex AI]: The supported Ray version(s) for Python version %s: %s."
            % (
                python_version,
                SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS[python_version],
            )
        )

    location = initializer.global_config.location
    region = location.split("-")[0]
    if region not in _AVAILABLE_REGIONS:
        region = _DEFAULT_REGION
    ray_version = ray_version.replace(".", "-")
    python_version = python_version.replace(".", "")
    if enable_cuda:
        return f"{region}-docker.pkg.dev/vertex-ai/training/ray-gpu.{ray_version}.py{python_version}:latest"
    else:
        return f"{region}-docker.pkg.dev/vertex-ai/training/ray-cpu.{ray_version}.py{python_version}:latest"


def get_versions_from_image_uri(image_uri):
    """Get ray version and python version from image uri."""
    logging.info(f"[Ray on Vertex AI]: Getting versions from image uri: {image_uri}")
    image_label = image_uri.split("/")[-1].split(":")[0]
    py_version = image_label[-3] + "." + image_label[-2:]
    ray_version = image_label.split(".")[1].replace("-", ".")
    if (
        py_version in SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS
        and ray_version in SUPPORTED_RAY_VERSIONS_FROM_PYTHON_VERSIONS[py_version]
    ):
        return py_version, ray_version
    else:
        # May not parse custom image and get the versions correctly
        return None, None


def _is_valid_trusted_host(
    address: Optional[str],
    trusted_suffixes: Tuple[str, ...],
    *,
    allow_port: bool = False,
) -> bool:
    """Check if address is a bare host (or host:port) under trusted suffixes."""
    if not isinstance(address, str) or not address or not address.isascii():
        return False
    if "://" in address:
        return False
    if any(
        ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in ("/", "?", "#", "@", "\\")
        for ch in address
    ):
        return False

    try:
        parsed = urllib.parse.urlsplit(f"https://{address}")
        port = parsed.port
    except ValueError:
        return False

    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return False

    if port is not None:
        if not allow_port or not (1 <= port <= 65535):
            return False
        host_part, sep, port_part = parsed.netloc.rpartition(":")
        if (
            sep != ":"
            or not port_part.isdigit()
            or str(int(port_part)) != port_part
        ):
            return False
    else:
        if ":" in parsed.netloc:
            return False
        host_part = parsed.netloc

    hostname = parsed.hostname
    if not hostname or hostname != host_part.lower():
        return False
    if len(hostname) > 253 or hostname.startswith(".") or hostname.endswith("."):
        return False

    if not all(_DNS_LABEL_REGEX.match(label) for label in hostname.split(".")):
        return False

    return any(
        hostname.endswith(suffix) and len(hostname) > len(suffix)
        for suffix in trusted_suffixes
    )


def valid_dashboard_address(address: Optional[str]) -> bool:
    """Check if address is a valid trusted dashboard hostname."""
    return _is_valid_trusted_host(
        address, _TRUSTED_DASHBOARD_DOMAIN_SUFFIXES, allow_port=False
    )


def valid_interactive_shell_uri(address: Optional[str]) -> bool:
    """Check if address is a valid trusted interactive shell hostname."""
    return _is_valid_trusted_host(
        address, _TRUSTED_DASHBOARD_DOMAIN_SUFFIXES, allow_port=False
    )


def looks_like_dashboard_address(address: Optional[str]) -> bool:
    """Check if address appears to be an attempted dashboard URI."""
    return (
        isinstance(address, str)
        and _DASHBOARD_URI_SUFFIX in address.lower()
        and not address.startswith("projects/")
    )


def valid_client_endpoint(address: Optional[str]) -> bool:
    """Check if address is a valid trusted Ray client public endpoint."""
    return _is_valid_trusted_host(
        address, _TRUSTED_CLIENT_ENDPOINT_DOMAIN_SUFFIXES, allow_port=True
    )


def valid_private_client_endpoint(address: Optional[str]) -> bool:
    """Check if address is a valid IPv4:port private ingress endpoint."""
    if not isinstance(address, str) or not address or not address.isascii():
        return False
    host_part, sep, port_part = address.rpartition(":")
    if (
        sep != ":"
        or not host_part
        or not port_part.isdigit()
        or str(int(port_part)) != port_part
    ):
        return False
    port = int(port_part)
    if not (1 <= port <= 65535):
        return False
    try:
        ip = ipaddress.IPv4Address(host_part)
    except ValueError:
        return False
    return str(ip) == host_part


def get_bearer_token():
    """Get bearer token through Application Default Credentials."""
    creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )

    # creds.valid is False, and creds.token is None
    # Need to refresh credentials to populate those
    auth_req = google.auth.transport.requests.Request()
    creds.refresh(auth_req)
    return creds.token
