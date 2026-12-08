# -*- coding: utf-8 -*-

# Copyright 2023 Google LLC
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


import datetime
import glob
import uuid

# Version detection and compatibility layer for google-cloud-storage v2/v3
from importlib.metadata import version as get_version
import logging
import os
import pathlib
import tempfile
from typing import Optional, Set, Tuple, TYPE_CHECKING
import warnings

from google.auth import credentials as auth_credentials
from google.cloud import storage
from packaging.version import Version

from google.cloud.aiplatform import initializer
from google.cloud.aiplatform.utils import resource_manager_utils

if TYPE_CHECKING:
    import pandas

_logger = logging.getLogger(__name__)


# Detect google-cloud-storage version once at module load
try:
    _GCS_VERSION = Version(get_version("google-cloud-storage"))
except Exception:
    # Fallback if version detection fails (should not happen in normal use)
    _GCS_VERSION = Version("3.0.0")

_USE_FROM_URI = _GCS_VERSION >= Version("3.0.0")

# Warn users on v2 about upcoming deprecation
if _GCS_VERSION < Version("3.0.0"):
    warnings.warn(
        "Support for google-cloud-storage < 3.0.0 will be removed in a future"
        " version of google-cloud-aiplatform. Please upgrade to"
        " google-cloud-storage >= 3.0.0.",
        FutureWarning,
        stacklevel=2,
    )

_DEFAULT_STAGING_BUCKET_SALT = str(uuid.uuid4())
_SDK_GENERATED_PIPELINE_BUCKETS: Set[str] = set()


class BucketOwnershipError(ValueError):
    """Raised when a GCS bucket does not belong to the expected project."""


def _get_bucket_project_numbers(
    bucket: storage.Bucket,
    expected_project: str,
    client: storage.Client,
) -> Tuple[Optional[str], Optional[str]]:
    """Gets the project number of a GCS bucket and of the expected project.

    Args:
        bucket: The GCS bucket to check.
        expected_project: The project ID that should own the bucket.
        client: Storage client instance.

    Returns:
        A tuple of the bucket's project number and the expected project's
        number. Each value is None if it could not be retrieved.
    """
    bucket_project_number = None
    expected_project_number = None
    try:
        bucket.reload(client=client)
        if bucket.project_number is not None:
            bucket_project_number = str(bucket.project_number)
    except Exception:
        pass
    try:
        expected_project_number = str(
            resource_manager_utils.get_project_number(
                expected_project, credentials=getattr(client, "_credentials", None)
            )
        )
    except Exception:
        pass
    return bucket_project_number, expected_project_number


def _verify_bucket_ownership(
    bucket: storage.Bucket,
    expected_project: str,
    client: storage.Client,
) -> bool:
    """Verifies that a GCS bucket belongs to the expected project.

    This check mitigates bucket squatting attacks where an attacker creates a
    bucket with a predictable name in their own project before the victim does.

    Args:
        bucket: The GCS bucket to verify.
        expected_project: The project ID that should own the bucket.
        client: Storage client instance.

    Returns:
        True if the bucket belongs to the expected project, False otherwise.
    """
    bucket_project_number, expected_project_number = _get_bucket_project_numbers(
        bucket, expected_project, client
    )
    return (
        bucket_project_number is not None
        and bucket_project_number == expected_project_number
    )


def _check_pipeline_bucket_ownership(
    bucket: storage.Bucket,
    expected_project: str,
    client: storage.Client,
    is_sdk_generated: bool = False,
) -> None:
    """Warns, or raises, if a bucket is not owned by the project.

    Args:
        bucket: The existing GCS bucket for pipeline artifacts.
        expected_project: The project ID that should own the bucket.
        client: Storage client instance.
        is_sdk_generated: Whether the SDK generated the bucket name. A
            generated name can be predictable, so a mismatch always raises.

    Raises:
        BucketOwnershipError: If the bucket is not owned by `expected_project`,
            or its owner cannot be verified, and either `is_sdk_generated` is
            True or `aiplatform.init(enforce_bucket_ownership=True)` is set.
    """
    bucket_project_number, expected_project_number = _get_bucket_project_numbers(
        bucket, expected_project, client
    )
    if bucket_project_number is not None and (
        bucket_project_number == expected_project_number
    ):
        return

    if bucket_project_number is None or expected_project_number is None:
        message = (
            f'Could not verify that GCS bucket "{bucket.name}" is owned by '
            f'project "{expected_project}".'
        )
    else:
        message = (
            f'GCS bucket "{bucket.name}" is owned by project number '
            f'"{bucket_project_number}", not by project "{expected_project}" '
            f'(project number "{expected_project_number}").'
        )
    message += (
        " Pipeline artifacts will be written to this bucket. If you do not "
        "own this bucket, other users may be able to read or modify the "
        "artifacts. Use a bucket owned by your project, for example by "
        "passing pipeline_root or by setting "
        "aiplatform.init(staging_bucket='gs://your-bucket')."
    )

    if is_sdk_generated or initializer.global_config.enforce_bucket_ownership:
        raise BucketOwnershipError(message)
    warnings.warn(
        f"{message} To raise an error instead, set "
        "aiplatform.init(enforce_bucket_ownership=True).",
        UserWarning,
        stacklevel=2,
    )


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


def bucket_from_uri(uri: str, client: storage.Client) -> storage.Bucket:
    """Create a Bucket from a GCS URI, compatible with v2 and v3.

    This function provides compatibility across google-cloud-storage versions:
    - v3.x: Uses Bucket.from_uri()
    - v2.x: Uses Bucket.from_string() (deprecated in v3)

    Args:
        uri: GCS bucket URI (e.g., 'gs://bucket-name')
        client: Storage client instance

    Returns:
        storage.Bucket: Bucket instance
    """
    if _USE_FROM_URI:
        return storage.Bucket.from_uri(uri, client=client)
    else:
        return storage.Bucket.from_string(uri, client=client)


def upload_to_gcs(
    source_path: str,
    destination_uri: str,
    project: Optional[str] = None,
    credentials: Optional[auth_credentials.Credentials] = None,
):
    """Uploads local files to GCS.

    After upload the `destination_uri` will contain the same data as the `source_path`.

    Args:
        source_path: Required. Path of the local data to copy to GCS.
        destination_uri: Required. GCS URI where the data should be uploaded.
        project: Optional. Google Cloud Project that contains the staging bucket.
        credentials: The custom credentials to use when making API calls.
            If not provided, default credentials will be used.

    Raises:
        RuntimeError: When source_path does not exist.
        GoogleCloudError: When the upload process fails.
    """
    source_path_obj = pathlib.Path(source_path)
    if not source_path_obj.exists():
        raise RuntimeError(f"Source path does not exist: {source_path}")

    project = project or initializer.global_config.project
    credentials = credentials or initializer.global_config.credentials

    storage_client = storage.Client(project=project, credentials=credentials)
    if source_path_obj.is_dir():
        source_file_paths = glob.glob(
            pathname=str(source_path_obj / "**"), recursive=True
        )
        for source_file_path in source_file_paths:
            source_file_path_obj = pathlib.Path(source_file_path)
            if source_file_path_obj.is_dir():
                continue
            source_file_relative_path_obj = source_file_path_obj.relative_to(
                source_path_obj
            )
            source_file_relative_posix_path = source_file_relative_path_obj.as_posix()
            destination_file_uri = (
                destination_uri.rstrip("/") + "/" + source_file_relative_posix_path
            )
            _logger.debug(
                'Uploading "%s" to "%s"', source_file_path, destination_file_uri
            )
            destination_blob = blob_from_uri(
                destination_file_uri, client=storage_client
            )
            destination_blob.upload_from_filename(filename=source_file_path)
    else:
        source_file_path = source_path
        destination_file_uri = destination_uri
        _logger.debug('Uploading "%s" to "%s"', source_file_path, destination_file_uri)
        destination_blob = blob_from_uri(destination_file_uri, client=storage_client)
        destination_blob.upload_from_filename(filename=source_file_path)


def stage_local_data_in_gcs(
    data_path: str,
    staging_gcs_dir: Optional[str] = None,
    project: Optional[str] = None,
    location: Optional[str] = None,
    credentials: Optional[auth_credentials.Credentials] = None,
) -> str:
    """Stages a local data in GCS.

    The file copied to GCS is the name of the local file prepended with an
    "aiplatform-{timestamp}-" string.

    Args:
        data_path: Required. Path of the local data to copy to GCS.
        staging_gcs_dir:
            Optional. Google Cloud Storage bucket to be used for data staging.
        project: Optional. Google Cloud Project that contains the staging bucket.
        location: Optional. Google Cloud location to use for the staging bucket.
        credentials: The custom credentials to use when making API calls.
            If not provided, default credentials will be used.

    Returns:
        Google Cloud Storage URI of the staged data.

    Raises:
        RuntimeError: When source_path does not exist.
        GoogleCloudError: When the upload process fails.
    """
    data_path_obj = pathlib.Path(data_path)

    if not data_path_obj.exists():
        raise RuntimeError(f"Local data does not exist: data_path='{data_path}'")

    staging_gcs_dir = staging_gcs_dir or initializer.global_config.staging_bucket
    if not staging_gcs_dir:
        project = project or initializer.global_config.project
        location = location or initializer.global_config.location
        credentials = credentials or initializer.global_config.credentials
        # Creating the bucket if it does not exist.
        # Currently we only do this when staging_gcs_dir is not specified.
        # The buckets that we create are regional.
        # This prevents errors when some service required regional bucket.
        # E.g. "FailedPrecondition: 400 The Cloud Storage bucket of `gs://...`
        # is in location `us`. It must be in the same regional location as the
        # service location `us-central1`."
        # We are making the bucket name region-specific since the bucket is
        # regional.
        staging_bucket_name = (
            project + "-vertex-staging-" + location + "-" + _DEFAULT_STAGING_BUCKET_SALT
        )[:63].rstrip("-")
        client = storage.Client(project=project, credentials=credentials)
        staging_bucket = storage.Bucket(client=client, name=staging_bucket_name)
        if not staging_bucket.exists():
            _logger.info(f'Creating staging GCS bucket "{staging_bucket_name}"')
            staging_bucket = client.create_bucket(
                bucket_or_name=staging_bucket,
                project=project,
                location=location,
            )
        else:
            # Verify bucket ownership to prevent bucket squatting attacks.
            # See b/469987320 for details.
            if not _verify_bucket_ownership(staging_bucket, project, client):
                raise ValueError(
                    f'Staging bucket "{staging_bucket_name}" exists but does '
                    f'not belong to project "{project}". This may indicate a '
                    f"bucket squatting attack. Please provide an explicit "
                    f"staging_bucket parameter or configure one via "
                    f"aiplatform.init(staging_bucket='gs://your-bucket')."
                )
        staging_gcs_dir = "gs://" + staging_bucket_name

    timestamp = datetime.datetime.now().isoformat(sep="-", timespec="milliseconds")
    staging_gcs_subdir = (
        staging_gcs_dir.rstrip("/") + "/vertex_ai_auto_staging/" + timestamp
    )

    staged_data_uri = staging_gcs_subdir
    if data_path_obj.is_file():
        staged_data_uri = staging_gcs_subdir + "/" + data_path_obj.name

    _logger.info(f'Uploading "{data_path}" to "{staged_data_uri}"')
    upload_to_gcs(
        source_path=data_path,
        destination_uri=staged_data_uri,
        project=project,
        credentials=credentials,
    )

    return staged_data_uri


def generate_gcs_directory_for_pipeline_artifacts(
    project: Optional[str] = None,
    location: Optional[str] = None,
):
    """Gets or creates the GCS directory for pipelines artifacts.

    Args:
        project: Optional. Google Cloud Project that contains the staging bucket.
        location: Optional. Google Cloud location to use for the staging bucket.

    Returns:
        Google Cloud Storage URI of the staged data.
    """
    project = project or initializer.global_config.project
    location = location or initializer.global_config.location

    pipelines_bucket_name = (
        project + "-vertex-pipelines-" + location + "-" + _DEFAULT_STAGING_BUCKET_SALT
    )[:63].rstrip("-")
    _SDK_GENERATED_PIPELINE_BUCKETS.add(pipelines_bucket_name)
    output_artifacts_gcs_dir = "gs://" + pipelines_bucket_name + "/output_artifacts/"
    return output_artifacts_gcs_dir


def create_gcs_bucket_for_pipeline_artifacts_if_it_does_not_exist(
    output_artifacts_gcs_dir: Optional[str] = None,
    service_account: Optional[str] = None,
    project: Optional[str] = None,
    location: Optional[str] = None,
    credentials: Optional[auth_credentials.Credentials] = None,
):
    """Gets or creates the GCS directory for pipelines artifacts.

    Args:
        output_artifacts_gcs_dir: Optional. The GCS location for the pipeline outputs.
            It will be generated if not specified.
        service_account: Optional. Google Cloud service account that will be used
            to run the pipelines. If this function creates a new bucket it will give
            permission to the specified service account to access the bucket.
            If not provided, the Google Cloud Compute Engine service account will be used.
        project: Optional. Google Cloud Project that contains the staging bucket.
        location: Optional. Google Cloud location to use for the staging bucket.
        credentials: The custom credentials to use when making API calls.
            If not provided, default credentials will be used.

    Returns:
        Google Cloud Storage URI of the staged data.
    """
    project = project or initializer.global_config.project
    location = location or initializer.global_config.location
    service_account = service_account or initializer.global_config.service_account
    credentials = credentials or initializer.global_config.credentials

    default_output_artifacts_gcs_dir = generate_gcs_directory_for_pipeline_artifacts(
        project=project,
        location=location,
    )
    output_artifacts_gcs_dir = (
        output_artifacts_gcs_dir or default_output_artifacts_gcs_dir
    )

    # Creating the bucket if needed
    storage_client = storage.Client(
        project=project,
        credentials=credentials,
    )

    pipelines_bucket = bucket_from_uri(
        uri=output_artifacts_gcs_dir,
        client=storage_client,
    )

    # PipelineJob generates its default pipeline_root before calling this
    # function, so compare bucket names instead of checking for None.
    default_bucket_prefix = (
        f"{project}-vertex-pipelines-{location}"[:63].rstrip("-")
        if project and location
        else ""
    )
    is_sdk_generated = (
        pipelines_bucket.name in _SDK_GENERATED_PIPELINE_BUCKETS
        or pipelines_bucket.name
        == bucket_from_uri(
            uri=default_output_artifacts_gcs_dir,
            client=storage_client,
        ).name
        or (
            bool(default_bucket_prefix)
            and pipelines_bucket.name.startswith(default_bucket_prefix)
        )
    )

    try:
        bucket_exists = pipelines_bucket.exists()
    except Exception:
        bucket_exists = True

    if not bucket_exists:
        _logger.info(f'Creating GCS bucket for pipelines: "{pipelines_bucket.name}"')
        try:
            pipelines_bucket = storage_client.create_bucket(
                bucket_or_name=pipelines_bucket,
                project=project,
                location=location,
            )
        except Exception:
            _check_pipeline_bucket_ownership(
                pipelines_bucket,
                project,
                storage_client,
                is_sdk_generated=is_sdk_generated,
            )
            raise
        # Giving the service account read and write access to the new bucket
        # Workaround for error: "Failed to create pipeline job. Error: Service account `NNNNNNNN-compute@developer.gserviceaccount.com`
        # does not have `[storage.objects.get, storage.objects.create]` IAM permission(s) to the bucket `xxxxxxxx-vertex-pipelines-us-central1`.
        # Please either copy the files to the Google Cloud Storage bucket owned by your project, or grant the required IAM permission(s) to the service account."
        if not service_account:
            # Getting the project number to use in service account
            project_number = resource_manager_utils.get_project_number(project)
            service_account = f"{project_number}-compute@developer.gserviceaccount.com"
        bucket_iam_policy = pipelines_bucket.get_iam_policy()
        bucket_iam_policy.setdefault("roles/storage.objectCreator", set()).add(
            f"serviceAccount:{service_account}"
        )
        bucket_iam_policy.setdefault("roles/storage.objectViewer", set()).add(
            f"serviceAccount:{service_account}"
        )
        pipelines_bucket.set_iam_policy(bucket_iam_policy)
    else:
        _check_pipeline_bucket_ownership(
            pipelines_bucket,
            project,
            storage_client,
            is_sdk_generated=is_sdk_generated,
        )
    return output_artifacts_gcs_dir


def download_file_from_gcs(
    source_file_uri: str,
    destination_file_path: str,
    project: Optional[str] = None,
    credentials: Optional[auth_credentials.Credentials] = None,
):
    """Downloads a GCS file to local path.

    Args:
        source_file_uri (str):
            Required. GCS URI of the file to download.
        destination_file_path (str):
            Required. local path where the data should be downloaded.
        project (str):
            Optional. Google Cloud Project that contains the staging bucket.
        credentials (auth_credentials.Credentials):
            Optional. The custom credentials to use when making API calls.
            If not provided, default credentials will be used.

    Raises:
        RuntimeError: When destination_path does not exist.
        GoogleCloudError: When the download process fails.
    """
    project = project or initializer.global_config.project
    credentials = credentials or initializer.global_config.credentials

    storage_client = storage.Client(project=project, credentials=credentials)
    source_blob = blob_from_uri(source_file_uri, client=storage_client)

    _logger.debug('Downloading "%s" to "%s"', source_file_uri, destination_file_path)

    source_blob.download_to_filename(filename=destination_file_path)


def _is_path_subdirectory(destination_path: str, blob_path: str) -> bool:
    """Checks that the path provided by the blob would produce a subdirectory of the destination path.

    Args:
        destination_path (str):
            Required. The destination directory's path to use as a foundation.
        blob_path (str):
            Required. The file sub path provided by the blob.

    Returns:
        bool: True if the blob path is a subdirectory of the destination path, False otherwise.
    """
    blob_path_obj = pathlib.Path(blob_path)
    destination_path_obj = pathlib.Path(destination_path)
    if any((part == ".." or ":" in part) for part in blob_path_obj.parts):
        _logger.warning(
            "The specified prefix '%s' contains '..' or ':', "
            "which is not supported. Skipping blob '%s'.",
            destination_path,
            blob_path,
        )
        return False
    resolved_path = (destination_path_obj / blob_path_obj).resolve()
    resolved_destination_path = destination_path_obj.resolve()
    if os.path.commonpath([str(resolved_destination_path), str(resolved_path)]) != str(
        resolved_destination_path
    ):
        _logger.warning(
            "The specified prefix '%s' is not a subdirectory "
            "of the destination path '%s'.",
            blob_path,
            destination_path,
        )
        return False
    return True


def download_from_gcs(
    source_uri: str,
    destination_path: str,
    project: Optional[str] = None,
    credentials: Optional[auth_credentials.Credentials] = None,
):
    """Downloads GCS files to local path.

    Args:
        source_uri (str):
            Required. GCS URI(or prefix) of the file(s) to download.
        destination_path (str):
            Required. local path where the data should be downloaded.
            If provided a file path, then `source_uri` must refer to a file.
            If provided a directory path, then `source_uri` must refer to a prefix.
        project (str):
            Optional. Google Cloud Project that contains the staging bucket.
        credentials (auth_credentials.Credentials):
            Optional. The custom credentials to use when making API calls.
            If not provided, default credentials will be used.

    Raises:
        GoogleCloudError: When the download process fails.
    """
    project = project or initializer.global_config.project
    credentials = credentials or initializer.global_config.credentials

    storage_client = storage.Client(project=project, credentials=credentials)

    validate_gcs_path(source_uri)
    bucket_name, prefix = source_uri.replace("gs://", "").split("/", maxsplit=1)

    blobs = storage_client.list_blobs(bucket_or_name=bucket_name, prefix=prefix)
    for blob in blobs:
        # In SDK 2.0 remote training, we'll create some empty files.
        # These files ends with '/', and we'll skip them.
        if not blob.name.endswith("/"):
            rel_path = os.path.relpath(blob.name, prefix)
            if _is_path_subdirectory(destination_path, rel_path):
                filename = (
                    destination_path
                    if rel_path == "."
                    else os.path.join(destination_path, rel_path)
                )
                os.makedirs(os.path.dirname(filename), exist_ok=True)
                blob.download_to_filename(filename=filename)


def _upload_pandas_df_to_gcs(
    df: "pandas.DataFrame", upload_gcs_path: str, file_format: str = "jsonl"
) -> None:
    """Uploads the provided Pandas DataFrame to a GCS bucket.

    Args:
        df (pandas.DataFrame): Required. The Pandas DataFrame to upload.
        upload_gcs_path (str): Required. The GCS path to upload the data file.
        file_format (str): Required. The format to export the DataFrame to.
          Currently only JSONL is supported.

    Raises:
        ValueError: When a file format other than JSONL is provided.
    """

    with tempfile.TemporaryDirectory() as temp_dir:
        local_dataset_path = os.path.join(temp_dir, "dataset.jsonl")

        if file_format == "jsonl":
            df.to_json(path_or_buf=local_dataset_path, orient="records", lines=True)
        else:
            raise ValueError(f"Unsupported file format: {file_format}")

        storage_client = storage.Client(
            project=initializer.global_config.project,
            credentials=initializer.global_config.credentials,
        )
        blob_from_uri(uri=upload_gcs_path, client=storage_client).upload_from_filename(
            filename=local_dataset_path
        )


def validate_gcs_path(gcs_path: str) -> None:
    """Validates a GCS path.

    Args:
        gcs_path (str):
            Required. A GCS path to validate.
    Raises:
        ValueError if gcs_path is invalid.
    """
    if not gcs_path.startswith("gs://"):
        raise ValueError(
            f"Invalid GCS path {gcs_path}. Please provide a valid GCS path starting with 'gs://'"
        )
