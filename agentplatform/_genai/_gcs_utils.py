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

from importlib.metadata import version as get_version
import io
import json
import logging
from typing import Any, TYPE_CHECKING, Union
import uuid

from google.cloud import storage  # type: ignore[attr-defined]
from google.genai._api_client import BaseApiClient
from packaging.version import Version

if TYPE_CHECKING:
    import pandas as pd


logger = logging.getLogger(__name__)


GCS_PREFIX = "gs://"


# Detect google-cloud-storage version once at module load
try:
    _GCS_VERSION = Version(get_version("google-cloud-storage"))
except Exception:
    # Fallback if version detection fails (should not happen in normal use)
    _GCS_VERSION = Version("3.0.0")

_USE_FROM_URI = _GCS_VERSION >= Version("3.0.0")


def blob_from_uri(uri: str, client: storage.Client) -> storage.Blob:
    """Create a Blob from a GCS URI, compatible with v2 and v3.

    This function provides compatibility across google-cloud-storage versions:
    - v3.x: Uses Blob.from_uri()
    - v2.x: Uses Blob.from_string() (deprecated in v3)

    Args:
        uri: GCS URI (e.g., 'gs://bucket/path/to/blob')
        client: Storage client instance

    Returns:
        storage.Blob: Blob instance
    """
    if _USE_FROM_URI:
        return storage.Blob.from_uri(uri, client=client)
    else:
        return storage.Blob.from_string(uri, client=client)


class GcsUtils:
    """Handles File I/O operations with Google Cloud Storage (GCS)"""

    def __init__(self, api_client: BaseApiClient):
        self.api_client = api_client
        self.storage_client = storage.Client(
            project=self.api_client.project,
            credentials=self.api_client._credentials,
        )

    def parse_gcs_path(self, gcs_path: str) -> tuple[str, str]:
        """Helper to parse gs://bucket/path into (bucket_name, blob_path)."""
        if not gcs_path.startswith(GCS_PREFIX):
            raise ValueError(
                f"Invalid GCS path: '{gcs_path}'. It must start with '{GCS_PREFIX}'."
            )
        path_without_prefix = gcs_path[len(GCS_PREFIX) :]
        if "/" not in path_without_prefix:
            return path_without_prefix, ""
        bucket_name, blob_path = path_without_prefix.split("/", 1)
        return bucket_name, blob_path

    def upload_file_to_gcs(self, upload_gcs_path: str, filename: str) -> None:
        """Uploads the provided file to a Google Cloud Storage location."""

        blob_from_uri(
            uri=upload_gcs_path, client=self.storage_client
        ).upload_from_filename(filename)

    def upload_dataframe(
        self,
        df: "pd.DataFrame",
        gcs_destination_blob_path: str,
        file_type: str = "jsonl",
    ) -> None:
        """Uploads a Pandas DataFrame to a Google Cloud Storage location.

        Args:
          df: The Pandas DataFrame to upload.
          gcs_destination_blob_path: The full GCS path for the destination blob
            (e.g., 'gs://bucket/data/my_dataframe.jsonl').
          file_type: The format to save the DataFrame ('jsonl' or 'csv'). Defaults
            to 'jsonl'.
        """
        bucket_name, blob_name = self.parse_gcs_path(gcs_destination_blob_path)
        if not blob_name:
            raise ValueError(
                f"Invalid GCS path for blob: '{gcs_destination_blob_path}'. "
                "It must include the object name (e.g., gs://bucket/file.csv)."
            )
        bucket = self.storage_client.bucket(bucket_name)
        blob = bucket.blob(blob_name)

        buffer = io.StringIO()
        if file_type == "csv":
            df.to_csv(buffer, index=False)
            content_type = "text/csv"
        elif file_type == "jsonl":
            df.to_json(buffer, orient="records", lines=True)
            content_type = "application/jsonl"
        else:
            raise ValueError(
                f"Unsupported file type: '{file_type}'. "
                "Please provide 'jsonl' or 'csv'."
            )
        blob.upload_from_string(buffer.getvalue(), content_type=content_type)

        logger.info(
            f"DataFrame successfully uploaded to: gs://{bucket.name}/{blob.name}"
        )

    def upload_json(self, data: dict[str, Any], gcs_destination_blob_path: str) -> None:
        """Uploads a dictionary as a JSON file to Google Cloud Storage."""
        bucket_name, blob_name = self.parse_gcs_path(gcs_destination_blob_path)
        if not blob_name:
            raise ValueError(
                f"Invalid GCS path for blob: '{gcs_destination_blob_path}'. "
                "It must include the object name (e.g., gs://bucket/file.json)."
            )
        bucket = self.storage_client.bucket(bucket_name)
        blob = bucket.blob(blob_name)

        json_data = json.dumps(data, indent=2)
        blob.upload_from_string(json_data, content_type="application/json")

        logger.info(
            f"JSON data successfully uploaded to: gs://{bucket_name}/{blob_name}"
        )

    def upload_json_to_prefix(
        self,
        data: dict[str, Any],
        gcs_dest_prefix: str,
        filename_prefix: str = "data",
    ) -> str:
        """Uploads a dictionary to a GCS prefix with a UUID JSON filename.

        Args:
          data: The dictionary to upload.
          gcs_dest_prefix: The GCS prefix (e.g., 'gs://bucket/path/prefix/').
          filename_prefix: Prefix for the generated filename. Defaults to 'data'.

        Returns:
          The full GCS path where the file was uploaded.

        Raises:
          ValueError: If the gcs_dest_prefix is not a valid GCS path.
        """
        if not gcs_dest_prefix.startswith(GCS_PREFIX):
            raise ValueError(
                f"Invalid GCS destination prefix: '{gcs_dest_prefix}'. Must start"
                f" with '{GCS_PREFIX}'."
            )

        gcs_path_without_scheme = gcs_dest_prefix[len(GCS_PREFIX) :]
        bucket_name, *path_parts = gcs_path_without_scheme.split("/")

        user_prefix_path = "/".join(path_parts)
        if user_prefix_path and not user_prefix_path.endswith("/"):
            user_prefix_path += "/"

        filename = f"{filename_prefix}_{uuid.uuid4()}.json"

        blob_name = f"{user_prefix_path}{filename}"

        full_gcs_path = f"{GCS_PREFIX}{bucket_name}/{blob_name}"

        self.upload_json(data, full_gcs_path)
        return full_gcs_path

    def read_file_contents(self, gcs_filepath: str) -> Union[str, Any]:
        """Reads the contents of a file from Google Cloud Storage."""

        bucket_name, blob_path = self.parse_gcs_path(gcs_filepath)
        if not blob_path:
            raise ValueError(
                f"Invalid GCS file path: '{gcs_filepath}'. Path must point to a file,"
                " not just a bucket."
            )
        bucket = self.storage_client.bucket(bucket_name)
        blob = bucket.blob(blob_path)
        content = blob.download_as_bytes().decode("utf-8")
        logger.info(f"Successfully read content from '{gcs_filepath}'")
        return content

    def read_gcs_file_to_dataframe(
        self, gcs_filepath: str, file_type: str
    ) -> "pd.DataFrame":
        """Reads a file from Google Cloud Storage into a Pandas DataFrame."""
        try:
            import pandas as pd  # pylint: disable=g-import-not-at-top
        except ImportError as e:
            raise ImportError(
                "Reading a Cloud Storage file into a DataFrame requires 'pandas'. "
                "Please install it using pip install "
                "google-cloud-aiplatform[evaluation]"
            ) from e
        file_contents = self.read_file_contents(gcs_filepath)
        if file_type == "csv":
            return pd.read_csv(
                io.StringIO(file_contents), encoding="utf-8", dtype=str
            )
        elif file_type == "jsonl":
            return pd.read_json(
                io.StringIO(file_contents), lines=True, dtype=False
            )
        else:
            raise ValueError(
                f"Unsupported file type: '{file_type}'. Please provide 'jsonl' or"
                " 'csv'."
            )

    def _verify_bucket_ownership(
        self,
        bucket_name: str,
        expected_project: str,
    ) -> bool:
        """Verifies that a GCS bucket belongs to the expected project.

        This check mitigates bucket squatting attacks.

        Args:
            bucket_name: The GCS bucket to verify.
            expected_project: The project ID or number that should own the bucket.

        Returns:
            True if the bucket belongs to the expected project, False otherwise.
        """
        try:
            bucket = self.storage_client.bucket(bucket_name=bucket_name)
            bucket.reload(client=self.storage_client)
            bucket_project_number = str(bucket.project_number)

            if expected_project.isdigit():
                expected_project_number = expected_project
            else:
                from google.cloud import resourcemanager_v3

                projects_client = resourcemanager_v3.ProjectsClient(
                    credentials=self.storage_client._credentials
                )
                project = projects_client.get_project(
                    name=f"projects/{expected_project}"
                )

                expected_project_number = project.name.split("/")[-1]

            return bucket_project_number == expected_project_number
        except Exception:
            return False
