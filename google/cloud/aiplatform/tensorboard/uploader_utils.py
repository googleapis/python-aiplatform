# -*- coding: utf-8 -*-

# Copyright 2021 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""Shared utils for tensorboard log uploader."""
import abc
import contextlib
import json
import logging
import re
import time
from typing import Any, Callable, Dict, Generator, List, Optional, Set, Tuple

from absl import app
from google.api_core import exceptions
from google.api_core import retry
from google.cloud import storage
from google.cloud.aiplatform.compat.services import (
    tensorboard_service_client,
)
from google.cloud.aiplatform.compat.types import execution as gca_execution
from google.cloud.aiplatform.compat.types import tensorboard_run
from google.cloud.aiplatform.compat.types import tensorboard_service
from google.cloud.aiplatform.compat.types import tensorboard_time_series
from google.cloud.aiplatform.metadata import experiment_run_resource
from google.cloud.aiplatform.tensorboard import tensorboard_resource
from google.cloud.aiplatform.tensorboard import uploader_constants
import grpc

from google.protobuf import field_mask_pb2
from tensorboard.util import tb_logging

TensorboardServiceClient = tensorboard_service_client.TensorboardServiceClient
DEFAULT_RUN_NAME = "default"
DEFAULT_PROFILE_RUN_NAME = "profile"
REPLACE_PATTERN = "[^a-zA-Z0-9\n-]"

# Request only `name` and `display_name` when listing time series so the
# backend skips expensive per-series metadata reads on large runs.
_LIST_TIME_SERIES_READ_MASK = field_mask_pb2.FieldMask(paths=["name", "display_name"])

TRANSIENT_EXCEPTIONS = (
    exceptions.ResourceExhausted,
    exceptions.TooManyRequests,
    exceptions.ServiceUnavailable,
    exceptions.InternalServerError,
    exceptions.DeadlineExceeded,
)

logger = tb_logging.get_logger()
logger.setLevel(logging.WARNING)


def is_transient_error(exc: Exception) -> bool:
    """Returns True if `exc` is a transient Google API error worth retrying."""
    return isinstance(exc, TRANSIENT_EXCEPTIONS)


def _log_retry_error(exc: Exception) -> None:
    """Logs a warning when a transient API error triggers a retry."""
    logger.warning(
        "Transient API error (%s: %s); retrying with exponential backoff.",
        type(exc).__name__,
        exc,
    )


def create_transient_retry(
    initial: float = uploader_constants.DEFAULT_RETRY_INITIAL_DELAY_SECS,
    maximum: float = uploader_constants.DEFAULT_RETRY_MAXIMUM_DELAY_SECS,
    multiplier: float = uploader_constants.DEFAULT_RETRY_MULTIPLIER,
    timeout: Optional[float] = uploader_constants.DEFAULT_RETRY_TIMEOUT_SECS,
    include_retry_error: bool = False,
    should_retry: Optional[Callable[[], bool]] = None,
) -> retry.Retry:
    """Creates a `google.api_core.retry.Retry` for transient API errors.

    Uses truncated exponential backoff with full jitter
    (`google.api_core.retry.exponential_sleep_generator`).

    Args:
        initial (float): Initial delay in seconds before the first retry.
        maximum (float): Maximum delay in seconds between retries.
        multiplier (float): Backoff multiplier applied after each attempt.
        timeout (Optional[float]): Total retry deadline in seconds, or None
            to retry without a deadline.
        include_retry_error (bool): If True, also retry `exceptions.RetryError`
            raised by inner retry wrappers.
        should_retry (Optional[Callable[[], bool]]): Optional predicate checked
            before retrying; when it returns False, retries stop immediately.

    Returns:
        retry.Retry: Configured retry policy.
    """
    if include_retry_error:
        base_predicate = retry.if_exception_type(
            exceptions.RetryError, *TRANSIENT_EXCEPTIONS
        )
    else:
        base_predicate = is_transient_error

    if should_retry is not None:

        def predicate(exc: Exception) -> bool:
            return should_retry() and base_predicate(exc)

    else:
        predicate = base_predicate

    return retry.Retry(
        predicate=predicate,
        initial=initial,
        maximum=maximum,
        multiplier=multiplier,
        timeout=timeout,
        on_error=_log_retry_error,
    )


def call_with_retry(
    func: Callable[..., Any],
    *args,
    retry_policy: Optional[retry.Retry] = None,
    **kwargs,
) -> Any:
    """Calls `func(*args, **kwargs)` retrying transient API errors with backoff."""
    if retry_policy is None:
        retry_policy = create_transient_retry()

    def _target():
        return func(*args, **kwargs)

    return retry_policy(_target)()


def _list_time_series(
    api: TensorboardServiceClient,
    request: tensorboard_service.ListTensorboardTimeSeriesRequest,
) -> List[tensorboard_time_series.TensorboardTimeSeries]:
    """Lists all matching TensorboardTimeSeries, consuming all pages."""
    return list(api.list_tensorboard_time_series(request=request))


def reformat_run_name(run_name: str) -> str:
    """Reformats the run name to be compatible with One Platform."""
    return re.sub(REPLACE_PATTERN, "-", run_name)


class RateLimiter:
    """Helper class for rate-limiting using a fixed minimum interval."""

    def __init__(self, interval_secs):
        """Constructs a RateLimiter that permits a tick() every
        `interval_secs`."""
        self._time = time  # Use property for ease of testing.
        self._interval_secs = interval_secs
        self._last_called_secs = 0

    def tick(self):
        """Blocks until it has been at least `interval_secs` since last
        tick()."""
        wait_secs = self._last_called_secs + self._interval_secs - self._time.time()
        if wait_secs > 0:
            self._time.sleep(wait_secs)
        self._last_called_secs = self._time.time()


class ExistingResourceNotFoundError(RuntimeError):
    """Resource could not be created or retrieved."""


class RequestSender(object):
    """A base class for additional request sender objects.

    Currently just used for typing.
    """

    @abc.abstractmethod
    def send_requests(run_name: str):
        """Sends any request for the run."""
        pass


class OnePlatformResourceManager(object):
    """Helper class managing One Platform resources."""

    CREATE_RUN_BATCH_SIZE = 1000
    CREATE_TIME_SERIES_BATCH_SIZE = 1000
    LIST_TIME_SERIES_PAGE_SIZE = 1000

    def __init__(
        self,
        experiment_resource_name: str,
        api: TensorboardServiceClient,
        retry_policy: Optional[retry.Retry] = None,
    ):
        """Constructor for OnePlatformResourceManager.

        Args:
            experiment_resource_name (str):
                Required. The resource id for the run with the following format
                projects/{project}/locations/{location}/tensorboards/{tensorboard}/experiments/{experiment}
            api (TensorboardServiceClient):
                Required. TensorboardServiceStub for calling various tensorboard services.
            retry_policy (Optional[retry.Retry]):
                Optional. Retry policy for transient API errors.
        """
        self._experiment_resource_name = experiment_resource_name
        self._api = api
        self._retry_policy = retry_policy
        self._run_name_to_run_resource_name: Dict[str, str] = {}
        self._run_tag_name_to_time_series_name: Dict[(str, str), str] = {}
        self._runs_with_populated_time_series: Set[str] = set()

    def batch_create_runs(
        self, run_names: List[str]
    ) -> List[tensorboard_resource.TensorboardRun]:
        """Batch creates TensorboardRuns.

        Args:
            run_names: a list of run_names for creating the TensorboardRuns.
        Returns:
            the created TensorboardRuns
        """
        created_runs = []
        for run_name in run_names:
            tb_run = self._create_or_get_run_resource(run_name)
            created_runs.append(tb_run)
            if run_name not in self._run_name_to_run_resource_name:
                self._run_name_to_run_resource_name[run_name] = tb_run.resource_name

        return created_runs

    def batch_create_time_series(
        self,
        run_tag_name_to_time_series: Dict[
            Tuple[str, str], tensorboard_time_series.TensorboardTimeSeries
        ],
    ) -> List[tensorboard_time_series.TensorboardTimeSeries]:
        """Batch creates TensorboardTimeSeries.

        Args:
            run_tag_name_to_time_series: a dictionary of
            (run_name, tag_name) to TensorboardTimeSeries proto, containing
            the TensorboardTimeSeries to create.
        Returns:
            the created TensorboardTimeSeries
        """
        batch_size = OnePlatformResourceManager.CREATE_TIME_SERIES_BATCH_SIZE
        run_tag_name_to_time_series_entries = list(run_tag_name_to_time_series.items())
        run_resource_name_to_run_name = {
            v: k for k, v in self._run_name_to_run_resource_name.items()
        }
        created_time_series = []
        for i in range(0, len(run_tag_name_to_time_series_entries), batch_size):
            batch_entries = run_tag_name_to_time_series_entries[i : i + batch_size]
            requests = [
                tensorboard_service.CreateTensorboardTimeSeriesRequest(
                    parent=self._run_name_to_run_resource_name[run_name],
                    tensorboard_time_series=time_series,
                )
                for ((run_name, tag_name), time_series) in batch_entries
            ]

            try:
                time_series = call_with_retry(
                    self._api.batch_create_tensorboard_time_series,
                    parent=self._experiment_resource_name,
                    requests=requests,
                    retry_policy=self._retry_policy,
                ).tensorboard_time_series
                self._run_tag_name_to_time_series_name.update(
                    {
                        (
                            run_resource_name_to_run_name[
                                ts.name[: ts.name.index("/timeSeries")]
                            ],
                            ts.display_name,
                        ): ts.name
                        for ts in time_series
                    }
                )
            except (exceptions.InvalidArgument, exceptions.AlreadyExists) as e:
                if (
                    isinstance(e, exceptions.AlreadyExists)
                    or "already exist" in e.message
                ):
                    time_series = []
                    for (run_name, tag_name), ts_proto in batch_entries:
                        run_resource_name = self._run_name_to_run_resource_name[
                            run_name
                        ]
                        if run_name not in self._runs_with_populated_time_series:
                            self._populate_time_series_for_run(
                                run_name, run_resource_name
                            )
                        cached_name = self._run_tag_name_to_time_series_name.get(
                            (run_name, tag_name)
                        )
                        if cached_name:
                            existing_ts = tensorboard_time_series.TensorboardTimeSeries(
                                ts_proto
                            )
                            existing_ts.name = cached_name
                            time_series.append(existing_ts)
                        else:
                            created_ts = self._create_or_get_time_series(
                                run_resource_name,
                                tag_name,
                                lambda proto=ts_proto: (
                                    tensorboard_time_series.TensorboardTimeSeries(proto)
                                ),
                            )
                            self._run_tag_name_to_time_series_name[
                                (run_name, tag_name)
                            ] = created_ts.name
                            time_series.append(created_ts)
                else:
                    raise

            created_time_series.extend(time_series)

        return created_time_series

    def get_run_resource_name(self, run_name: str) -> str:
        """
        Get the resource name of the run if it exists, otherwise creates the run
        on One Platform before returning its resource name.

        Args:
            run_name (str):
                Required. The name of the run.

        Returns:
            run_resource (str):
                Resource name of the run.
        """
        if run_name not in self._run_name_to_run_resource_name:
            tb_run = self._create_or_get_run_resource(run_name)
            self._run_name_to_run_resource_name[run_name] = tb_run.resource_name
        return self._run_name_to_run_resource_name[run_name]

    def _create_or_get_run_resource(
        self, run_name: str
    ) -> tensorboard_run.TensorboardRun:
        """Creates new experiment run and tensorboard run resources.

        The experiment run will be associated with the tensorboard run resource.
        This will link all tensorboard run data to the associated experiment.

        Args:
            run_name (str):
                Required. The display name of this run.

        Returns:
            tb_run (tensorboard_run.TensorboardRun):
                The TensorboardRun given the run_name.

        Raises:
            ValueError:
                run_name argument is invalid.
        """
        m = re.match(
            "projects/(.*)/locations/(.*)/tensorboards/(.*)/experiments/(.*)",
            self._experiment_resource_name,
        )
        project = m[1]
        location = m[2]
        tensorboard = m[3]
        experiment = m[4]
        experiment_run = call_with_retry(
            experiment_run_resource.ExperimentRun.get,
            project=project,
            location=location,
            run_name=run_name,
            retry_policy=self._retry_policy,
        )
        if not experiment_run:
            try:
                experiment_run = call_with_retry(
                    experiment_run_resource.ExperimentRun.create,
                    project=project,
                    location=location,
                    run_name=run_name,
                    experiment=experiment,
                    tensorboard=tensorboard,
                    state=gca_execution.Execution.State.RUNNING,
                    retry_policy=self._retry_policy,
                )
            except (exceptions.AlreadyExists, RuntimeError) as e:
                if (
                    isinstance(e, exceptions.AlreadyExists)
                    or "already exists" in str(e).lower()
                ):
                    experiment_run = call_with_retry(
                        experiment_run_resource.ExperimentRun.get,
                        project=project,
                        location=location,
                        run_name=run_name,
                        retry_policy=self._retry_policy,
                    )
                    if not experiment_run:
                        raise
                else:
                    raise
        tb_run_artifact = experiment_run._backing_tensorboard_run
        tb_run = tb_run_artifact.resource

        return tb_run

    def _populate_time_series_for_run(
        self, run_name: str, run_resource_name: str
    ) -> None:
        """Pre-populates cached time series names for `run_name` via a single List."""
        request = tensorboard_service.ListTensorboardTimeSeriesRequest(
            parent=run_resource_name,
            page_size=self.LIST_TIME_SERIES_PAGE_SIZE,
            read_mask=_LIST_TIME_SERIES_READ_MASK,
        )
        list_of_time_series = call_with_retry(
            _list_time_series,
            self._api,
            request,
            retry_policy=self._retry_policy,
        )
        for ts in list_of_time_series:
            if ts.display_name and ts.name:
                self._run_tag_name_to_time_series_name[(run_name, ts.display_name)] = (
                    ts.name
                )
        self._runs_with_populated_time_series.add(run_name)

    def get_time_series_resource_name(
        self,
        run_name: str,
        tag_name: str,
        time_series_resource_creator: Callable[
            [], tensorboard_time_series.TensorboardTimeSeries
        ],
    ) -> str:
        """
        Get the resource name of the time series corresponding to the tag, if it
        exists, otherwise creates the time series on One Platform before
        returning its resource name.

        Args:
            run_name (str):
                Required. The name of the run.
            tag_name (str):
                Required. The name of the tag.
            time_series_resource_creator (tensorboard_time_series.TensorboardTimeSeries):
                Required. A constructor used for creating the time series on One Platform.

        Returns:
            time_series_name (str):
                Resource name of the time series
        """
        if (run_name, tag_name) not in self._run_tag_name_to_time_series_name:
            run_resource_name = self.get_run_resource_name(run_name)
            if run_name not in self._runs_with_populated_time_series:
                self._populate_time_series_for_run(run_name, run_resource_name)
            if (run_name, tag_name) not in self._run_tag_name_to_time_series_name:
                time_series = self._create_or_get_time_series(
                    run_resource_name,
                    tag_name,
                    time_series_resource_creator,
                )
                self._run_tag_name_to_time_series_name[(run_name, tag_name)] = (
                    time_series.name
                )
        return self._run_tag_name_to_time_series_name[(run_name, tag_name)]

    def _create_or_get_time_series(
        self,
        run_resource_name: str,
        tag_name: str,
        time_series_resource_creator: Callable[
            [], tensorboard_time_series.TensorboardTimeSeries
        ],
    ) -> tensorboard_time_series.TensorboardTimeSeries:
        """
        Get a time series resource with given tag_name, and create a new one on
        OnePlatform if not present.

        Args:
            tag_name (str):
                Required. The tag name of the time series in the Tensorboard log dir.
            time_series_resource_creator (Callable[[], tensorboard_time_series.TensorboardTimeSeries):
                Required. A callable that produces a TimeSeries for creation.

        Returns:
            time_series (tensorboard_time_series.TensorboardTimeSeries):
                A created or existing tensorboard_time_series.TensorboardTimeSeries.

        Raises:
            exceptions.InvalidArgument:
                Invalid run_resource_name, tag_name, or time_series_resource_creator.
            ExistingResourceNotFoundError:
                Could not find the resource given the tag name.
            ValueError:
                More than one time series with the resource name was found.
        """
        time_series = time_series_resource_creator()
        time_series.display_name = tag_name
        try:
            time_series = call_with_retry(
                self._api.create_tensorboard_time_series,
                parent=run_resource_name,
                tensorboard_time_series=time_series,
                retry_policy=self._retry_policy,
            )
        except (exceptions.InvalidArgument, exceptions.AlreadyExists) as e:
            # If the time series display name already exists then retrieve it
            if isinstance(e, exceptions.AlreadyExists) or "already exist" in e.message:
                list_of_time_series = call_with_retry(
                    _list_time_series,
                    self._api,
                    tensorboard_service.ListTensorboardTimeSeriesRequest(
                        parent=run_resource_name,
                        filter="display_name = {}".format(json.dumps(str(tag_name))),
                        read_mask=_LIST_TIME_SERIES_READ_MASK,
                    ),
                    retry_policy=self._retry_policy,
                )
                num = 0
                time_series = None

                for ts in list_of_time_series:
                    num += 1
                    if num > 1:
                        break
                    time_series = ts

                if not time_series:
                    raise ExistingResourceNotFoundError(
                        "Could not find time series resource with display name: {}".format(
                            tag_name
                        )
                    )

                if num != 1:
                    raise ValueError(
                        "More than one time series resource found with display_name: {}".format(
                            tag_name
                        )
                    )
            else:
                raise
        return time_series


class TimeSeriesResourceManager(object):
    """Helper class managing Time Series resources."""

    LIST_TIME_SERIES_PAGE_SIZE = 1000

    def __init__(
        self,
        run_resource_id: str,
        api: TensorboardServiceClient,
        retry_policy: Optional[retry.Retry] = None,
    ):
        """Constructor for TimeSeriesResourceManager.

        Args:
            run_resource_id (str):
                Required. The resource id for the run with the following format.
                    projects/{project}/locations/{location}/tensorboards/{tensorboard}/experiments/{experiment}/runs/{run}
            api (TensorboardServiceClient):
                Required. A TensorboardServiceStub.
            retry_policy (Optional[retry.Retry]):
                Optional. Retry policy for transient API errors.
        """
        self._run_resource_id = run_resource_id
        self._api = api
        self._retry_policy = retry_policy
        self._tag_to_time_series_proto: Dict[
            str, tensorboard_time_series.TensorboardTimeSeries
        ] = {}
        self._populated: bool = False

    def _populate_time_series(self) -> None:
        """Pre-populates cached time series protos via a single List."""
        request = tensorboard_service.ListTensorboardTimeSeriesRequest(
            parent=self._run_resource_id,
            page_size=self.LIST_TIME_SERIES_PAGE_SIZE,
            read_mask=_LIST_TIME_SERIES_READ_MASK,
        )
        list_of_time_series = call_with_retry(
            _list_time_series,
            self._api,
            request,
            retry_policy=self._retry_policy,
        )
        for ts in list_of_time_series:
            if ts.display_name:
                self._tag_to_time_series_proto[ts.display_name] = ts
        self._populated = True

    def get_or_create(
        self,
        tag_name: str,
        time_series_resource_creator: Callable[
            [], tensorboard_time_series.TensorboardTimeSeries
        ],
    ) -> tensorboard_time_series.TensorboardTimeSeries:
        """
        Get a time series resource with given tag_name, and create a new one on
        OnePlatform if not present.

        Note: Cached protos populated via `ListTensorboardTimeSeries` use a
        `read_mask` of `("name", "display_name")` and may be sparse compared
        to newly created protos. Callers should only rely on `name` and
        `display_name` being populated.

        Args:
            tag_name (str):
                Required. The tag name of the time series in the Tensorboard log dir.
            time_series_resource_creator (Callable[[], tensorboard_time_series.TensorboardTimeSeries]):
                Required. A callable that produces a TimeSeries for creation.

        Returns:
            time_series (tensorboard_time_series.TensorboardTimeSeries):
                A new or existing tensorboard_time_series.TensorboardTimeSeries.

        Raises:
            exceptions.InvalidArgument:
                The tag_name or time_series_resource_creator is an invalid argument
                to create_tensorboard_time_series api call.
            ExistingResourceNotFoundError:
                Could not find the resource given the tag name.
            ValueError:
                More than one time series with the resource name was found.
        """
        if tag_name in self._tag_to_time_series_proto:
            return self._tag_to_time_series_proto[tag_name]

        if not self._populated:
            self._populate_time_series()
            if tag_name in self._tag_to_time_series_proto:
                return self._tag_to_time_series_proto[tag_name]

        time_series = time_series_resource_creator()
        time_series.display_name = tag_name
        try:
            time_series = call_with_retry(
                self._api.create_tensorboard_time_series,
                parent=self._run_resource_id,
                tensorboard_time_series=time_series,
                retry_policy=self._retry_policy,
            )
        except (exceptions.InvalidArgument, exceptions.AlreadyExists) as e:
            # If the time series display name already exists then retrieve it
            if isinstance(e, exceptions.AlreadyExists) or "already exist" in e.message:
                list_of_time_series = call_with_retry(
                    _list_time_series,
                    self._api,
                    tensorboard_service.ListTensorboardTimeSeriesRequest(
                        parent=self._run_resource_id,
                        filter="display_name = {}".format(json.dumps(str(tag_name))),
                        read_mask=_LIST_TIME_SERIES_READ_MASK,
                    ),
                    retry_policy=self._retry_policy,
                )
                num = 0
                time_series = None

                for ts in list_of_time_series:
                    num += 1
                    if num > 1:
                        break
                    time_series = ts

                if not time_series:
                    raise ExistingResourceNotFoundError(
                        "Could not find time series resource with display name: {}".format(
                            tag_name
                        )
                    )

                if num != 1:
                    raise ValueError(
                        "More than one time series resource found with display_name: {}".format(
                            tag_name
                        )
                    )
            else:
                raise

        self._tag_to_time_series_proto[tag_name] = time_series
        return time_series


def get_source_bucket(logdir: str) -> Optional[storage.Bucket]:
    """Returns a storage bucket object given a log directory.

    Args:
        logdir (str):
            Required. Path of the log directory.

    Returns:
        bucket (Optional[storage.Bucket]):
            A bucket if the path is a gs bucket, None otherwise.
    """
    m = re.match(r"gs:\/\/(.*?)(?=\/|$)", logdir)
    if not m:
        return None
    bucket = storage.Client().bucket(m[1])
    return bucket


@contextlib.contextmanager
def request_logger(
    request: tensorboard_service.WriteTensorboardRunDataRequest,
) -> Generator[None, None, None]:
    """Context manager to log request size and duration.

    Args:
        request (tensorboard_service.WriteTensorboardRunDataRequest):
            Required. A request object that provides the size of the request.

    Yields:
        An empty response when the request logger has started.
    """
    upload_start_time = time.time()
    request_bytes = request._pb.ByteSize()  # pylint: disable=protected-access
    logger.info("Trying request of %d bytes", request_bytes)
    yield
    upload_duration_secs = time.time() - upload_start_time
    logger.info(
        "Upload of (%d bytes) took %.3f seconds",
        request_bytes,
        upload_duration_secs,
    )


def get_blob_storage_bucket_and_folder(
    api_client: TensorboardServiceClient,
    tensorboard_resource_name: str,
    project_id: str,
    retry_policy: Optional[retry.Retry] = None,
) -> Optional[Tuple[storage.Bucket, str]]:
    """Get the blob storage bucket and blob storage folder for a given TensorBoard.

    Args:
        api_client (TensorboardServiceClient): Required. TensorBoard service client
        tensorboard_resource_name (str): Required. Full TensorBoard name.
        project_id (str): Required. Project ID.
        retry_policy (Optional[retry.Retry]): Optional retry policy for
            transient errors.

    Returns:
        Blob storage bucket and blob storage folder.

    Raise:
        NotFound exception if the TensorBoard does not exist.
    """
    try:
        tensorboard = call_with_retry(
            api_client.get_tensorboard,
            name=tensorboard_resource_name,
            retry_policy=retry_policy,
        )
    except exceptions.NotFound as not_found_error:
        raise app.UsageError(
            "Tensorboard resource %s not found" % tensorboard_resource_name,
            exitcode=0,
        ) from not_found_error
    except grpc.RpcError as rpc_error:
        if rpc_error.code() == grpc.StatusCode.NOT_FOUND:
            raise app.UsageError(
                "Tensorboard resource %s not found" % tensorboard_resource_name,
                exitcode=0,
            ) from rpc_error
        raise

    if tensorboard.blob_storage_path_prefix:
        path_prefix = tensorboard.blob_storage_path_prefix + "/"
        first_slash_index = path_prefix.find("/")
        bucket_name = path_prefix[:first_slash_index]
        blob_storage_bucket = storage.Client(project=project_id).bucket(bucket_name)
        blob_storage_folder = path_prefix[first_slash_index + 1 :]
        return blob_storage_bucket, blob_storage_folder

    raise app.UsageError(
        "Tensorboard resource {} is obsolete. Please create a new one.".format(
            tensorboard_resource_name
        ),
        exitcode=0,
    )
