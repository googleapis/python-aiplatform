# -*- coding: utf-8 -*-
# Copyright 2019-2024 The TensorFlow Authors. All Rights Reserved.
# Copyright 2024 Google LLC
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
"""Tests for tensorboard.uploader.util."""


from unittest import mock

from absl import app
from absl.testing import absltest
from google.api_core import exceptions
from google.cloud import storage
from google.cloud.aiplatform.compat.types import (
    tensorboard as tensorboard_type,
)
from google.cloud.aiplatform.compat.types import tensorboard_service
from google.cloud.aiplatform.compat.types import (
    tensorboard_time_series as tensorboard_time_series_type,
)
from google.cloud.aiplatform.metadata import experiment_run_resource
import grpc
import pytest

from google.protobuf import field_mask_pb2

try:
    from google.cloud.aiplatform.tensorboard import uploader_utils
except ImportError:
    pytest.skip("Tensorboard not available", allow_module_level=True)


class FakeTime:
    """Fake replacement for the `time` module."""

    def __init__(self, current=0.0):
        self._time = float(current)

    def time(self):
        return self._time

    def sleep(self, secs):
        self._time += secs


class RateLimiterTest(absltest.TestCase):
    def test_rate_limiting(self):
        rate_limiter = uploader_utils.RateLimiter(10)
        fake_time = FakeTime(current=1000)
        with mock.patch.object(rate_limiter, "_time", fake_time):
            self.assertEqual(1000, fake_time.time())
            # No sleeping for initial tick.
            rate_limiter.tick()
            self.assertEqual(1000, fake_time.time())
            # Second tick requires a full sleep.
            rate_limiter.tick()
            self.assertEqual(1010, fake_time.time())
            # Third tick requires a sleep just to make up the remaining second.
            fake_time.sleep(9)
            self.assertEqual(1019, fake_time.time())
            rate_limiter.tick()
            self.assertEqual(1020, fake_time.time())
            # Fourth tick requires no sleep since we have no remaining seconds.
            fake_time.sleep(11)
            self.assertEqual(1031, fake_time.time())
            rate_limiter.tick()
            self.assertEqual(1031, fake_time.time())


_TEST_EXPERIMENT_RESOURCE_NAME = (
    "projects/test-project/locations/us-central1/"
    "tensorboards/tb-1/experiments/exp-1"
)
_TEST_RUN_RESOURCE_NAME = f"{_TEST_EXPERIMENT_RESOURCE_NAME}/runs/run-1"


def _make_ts(run_resource_name, ts_id, display_name):
    return tensorboard_time_series_type.TensorboardTimeSeries(
        name=f"{run_resource_name}/timeSeries/{ts_id}",
        display_name=display_name,
    )


class TransientRetryTest(absltest.TestCase):
    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_retries_transient_exceptions_and_succeeds(self, mock_sleep):
        target = mock.Mock(
            side_effect=[
                exceptions.ResourceExhausted("quota exceeded"),
                exceptions.TooManyRequests("429"),
                exceptions.ServiceUnavailable("503"),
                exceptions.InternalServerError("500"),
                exceptions.DeadlineExceeded("504"),
                "ok",
            ]
        )
        result = uploader_utils.call_with_retry(target)
        self.assertEqual(result, "ok")
        self.assertEqual(target.call_count, 6)
        self.assertEqual(mock_sleep.call_count, 5)

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_does_not_retry_non_transient_exception(self, mock_sleep):
        target = mock.Mock(side_effect=exceptions.InvalidArgument("bad request"))
        with self.assertRaises(exceptions.InvalidArgument):
            uploader_utils.call_with_retry(target)
        target.assert_called_once()
        mock_sleep.assert_not_called()

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_raises_retry_error_when_timeout_exceeded(self, mock_sleep):
        target = mock.Mock(side_effect=exceptions.ResourceExhausted("quota"))
        short_retry = uploader_utils.create_transient_retry(
            initial=1.0, maximum=1.0, timeout=0.0
        )
        with self.assertRaises(exceptions.RetryError):
            uploader_utils.call_with_retry(target, retry_policy=short_retry)
        target.assert_called_once()
        mock_sleep.assert_not_called()

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_include_retry_error_retries_inner_retry_error(self, mock_sleep):
        target = mock.Mock(
            side_effect=[
                exceptions.RetryError(
                    "inner timeout", exceptions.ServiceUnavailable("503")
                ),
                "ok",
            ]
        )
        policy = uploader_utils.create_transient_retry(
            timeout=None, include_retry_error=True
        )
        result = uploader_utils.call_with_retry(target, retry_policy=policy)
        self.assertEqual(result, "ok")
        self.assertEqual(target.call_count, 2)
        mock_sleep.assert_called_once()


class OnePlatformResourceManagerTest(absltest.TestCase):
    def setUp(self):
        super().setUp()
        self.mock_api = mock.Mock()
        self.mock_api.list_tensorboard_time_series.return_value = []
        self.manager = uploader_utils.OnePlatformResourceManager(
            _TEST_EXPERIMENT_RESOURCE_NAME, self.mock_api
        )
        self.manager._run_name_to_run_resource_name["run-1"] = _TEST_RUN_RESOURCE_NAME

    def _creator(self, tag):
        return lambda: tensorboard_time_series_type.TensorboardTimeSeries(
            display_name=tag
        )

    def test_prepopulates_existing_time_series_with_single_list(self):
        existing_loss = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "loss")
        existing_acc = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-2", "accuracy")
        self.mock_api.list_tensorboard_time_series.return_value = [
            existing_loss,
            existing_acc,
        ]

        loss_name = self.manager.get_time_series_resource_name(
            "run-1", "loss", self._creator("loss")
        )
        acc_name = self.manager.get_time_series_resource_name(
            "run-1", "accuracy", self._creator("accuracy")
        )

        self.assertEqual(loss_name, existing_loss.name)
        self.assertEqual(acc_name, existing_acc.name)
        expected_page_size = (
            uploader_utils.OnePlatformResourceManager.LIST_TIME_SERIES_PAGE_SIZE
        )
        expected_read_mask = field_mask_pb2.FieldMask(
            paths=["name", "display_name"]
        )
        self.mock_api.list_tensorboard_time_series.assert_called_once_with(
            request=tensorboard_service.ListTensorboardTimeSeriesRequest(
                parent=_TEST_RUN_RESOURCE_NAME,
                page_size=expected_page_size,
                read_mask=expected_read_mask,
            )
        )
        self.mock_api.create_tensorboard_time_series.assert_not_called()

    def test_prepopulates_then_creates_only_missing_tags(self):
        existing_loss = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "loss")
        new_lr = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-2", "lr")
        self.mock_api.list_tensorboard_time_series.return_value = [existing_loss]
        self.mock_api.create_tensorboard_time_series.return_value = new_lr

        self.assertEqual(
            self.manager.get_time_series_resource_name(
                "run-1", "loss", self._creator("loss")
            ),
            existing_loss.name,
        )
        self.assertEqual(
            self.manager.get_time_series_resource_name(
                "run-1", "lr", self._creator("lr")
            ),
            new_lr.name,
        )
        # Repeat lookup hits cache with no extra RPCs.
        self.assertEqual(
            self.manager.get_time_series_resource_name(
                "run-1", "lr", self._creator("lr")
            ),
            new_lr.name,
        )

        self.mock_api.list_tensorboard_time_series.assert_called_once()
        self.mock_api.create_tensorboard_time_series.assert_called_once()

    def test_concurrent_writer_already_exists_falls_back_to_filtered_list(self):
        race_ts = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-race", "race_tag")
        self.mock_api.list_tensorboard_time_series.side_effect = [
            [],  # Initial pre-population list sees nothing.
            [race_ts],  # Filtered fallback list after 400 finds concurrent tag.
        ]
        self.mock_api.create_tensorboard_time_series.side_effect = (
            exceptions.InvalidArgument("display_name already exist")
        )

        name = self.manager.get_time_series_resource_name(
            "run-1", "race_tag", self._creator("race_tag")
        )
        self.assertEqual(name, race_ts.name)
        self.assertEqual(self.mock_api.list_tensorboard_time_series.call_count, 2)
        expected_read_mask = field_mask_pb2.FieldMask(
            paths=["name", "display_name"]
        )
        fallback_call = self.mock_api.list_tensorboard_time_series.call_args_list[1]
        self.assertEqual(
            fallback_call,
            mock.call(
                request=tensorboard_service.ListTensorboardTimeSeriesRequest(
                    parent=_TEST_RUN_RESOURCE_NAME,
                    filter='display_name = "race_tag"',
                    read_mask=expected_read_mask,
                )
            ),
        )
        self.mock_api.create_tensorboard_time_series.assert_called_once()

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_retries_transient_error_on_populate_and_pagination(self, mock_sleep):
        existing_loss = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "loss")

        def failing_pager():
            yield existing_loss
            raise exceptions.ServiceUnavailable("page 2 unavailable")

        self.mock_api.list_tensorboard_time_series.side_effect = [
            exceptions.ResourceExhausted("429 on list"),
            failing_pager(),
            [existing_loss],
        ]

        name = self.manager.get_time_series_resource_name(
            "run-1", "loss", self._creator("loss")
        )
        self.assertEqual(name, existing_loss.name)
        self.assertEqual(self.mock_api.list_tensorboard_time_series.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_retries_transient_error_on_create_time_series(self, mock_sleep):
        created_ts = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "new_tag")
        self.mock_api.create_tensorboard_time_series.side_effect = [
            exceptions.ResourceExhausted("429"),
            exceptions.InternalServerError("500"),
            created_ts,
        ]

        name = self.manager.get_time_series_resource_name(
            "run-1", "new_tag", self._creator("new_tag")
        )
        self.assertEqual(name, created_ts.name)
        self.assertEqual(self.mock_api.create_tensorboard_time_series.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_create_time_series_deadline_exceeded_then_already_exists(
        self, mock_sleep
    ):
        existing_ts = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "new_tag")
        self.mock_api.list_tensorboard_time_series.side_effect = [
            [],
            [existing_ts],
        ]
        self.mock_api.create_tensorboard_time_series.side_effect = [
            exceptions.DeadlineExceeded("504 after server created"),
            exceptions.InvalidArgument("Time series already exists"),
        ]

        name = self.manager.get_time_series_resource_name(
            "run-1", "new_tag", self._creator("new_tag")
        )
        self.assertEqual(name, existing_ts.name)
        self.assertEqual(self.mock_api.create_tensorboard_time_series.call_count, 2)
        self.assertEqual(mock_sleep.call_count, 1)

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    @mock.patch.object(experiment_run_resource, "ExperimentRun")
    def test_create_or_get_run_resource_retries_transient_errors(
        self, mock_exp_run_cls, mock_sleep
    ):
        mock_tb_run = mock.Mock()
        mock_tb_run.resource_name = _TEST_RUN_RESOURCE_NAME
        mock_exp_run = mock.Mock()
        mock_exp_run._backing_tensorboard_run.resource = mock_tb_run

        mock_exp_run_cls.get.side_effect = [
            exceptions.ResourceExhausted("429 on get"),
            None,
        ]
        mock_exp_run_cls.create.side_effect = [
            exceptions.ServiceUnavailable("503 on create"),
            mock_exp_run,
        ]

        manager = uploader_utils.OnePlatformResourceManager(
            _TEST_EXPERIMENT_RESOURCE_NAME, self.mock_api
        )
        run_resource_name = manager.get_run_resource_name("run-1")

        self.assertEqual(run_resource_name, _TEST_RUN_RESOURCE_NAME)
        self.assertEqual(mock_exp_run_cls.get.call_count, 2)
        self.assertEqual(mock_exp_run_cls.create.call_count, 2)
        self.assertEqual(mock_sleep.call_count, 2)

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    @mock.patch.object(experiment_run_resource, "ExperimentRun")
    def test_create_or_get_run_resource_handles_concurrent_create(
        self, mock_exp_run_cls, mock_sleep
    ):
        del mock_sleep
        mock_tb_run = mock.Mock()
        mock_tb_run.resource_name = _TEST_RUN_RESOURCE_NAME
        mock_exp_run = mock.Mock()
        mock_exp_run._backing_tensorboard_run.resource = mock_tb_run

        mock_exp_run_cls.get.side_effect = [None, mock_exp_run]
        mock_exp_run_cls.create.side_effect = RuntimeError(
            "Experiment Run with name run-1 in exp-1 already exists."
        )

        manager = uploader_utils.OnePlatformResourceManager(
            _TEST_EXPERIMENT_RESOURCE_NAME, self.mock_api
        )
        run_resource_name = manager.get_run_resource_name("run-1")

        self.assertEqual(run_resource_name, _TEST_RUN_RESOURCE_NAME)
        self.assertEqual(mock_exp_run_cls.get.call_count, 2)
        mock_exp_run_cls.create.assert_called_once()

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_batch_create_time_series_deadline_exceeded_then_already_exists(
        self, mock_sleep
    ):
        existing_loss = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "loss")
        created_acc = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-2", "accuracy")
        self.mock_api.batch_create_tensorboard_time_series.side_effect = [
            exceptions.DeadlineExceeded("504 after partial create"),
            exceptions.AlreadyExists("already exists"),
        ]
        self.mock_api.list_tensorboard_time_series.return_value = [existing_loss]
        self.mock_api.create_tensorboard_time_series.return_value = created_acc

        result = self.manager.batch_create_time_series(
            {
                ("run-1", "loss"): tensorboard_time_series_type.TensorboardTimeSeries(
                    display_name="loss"
                ),
                (
                    "run-1",
                    "accuracy",
                ): tensorboard_time_series_type.TensorboardTimeSeries(
                    display_name="accuracy"
                ),
            }
        )

        self.assertEqual(
            [ts.name for ts in result], [existing_loss.name, created_acc.name]
        )
        self.assertEqual(
            self.mock_api.batch_create_tensorboard_time_series.call_count, 2
        )
        self.mock_api.list_tensorboard_time_series.assert_called_once()
        self.mock_api.create_tensorboard_time_series.assert_called_once()
        mock_sleep.assert_called_once()

    def test_batch_create_time_series_splits_exact_batch_size(self):
        tags = ["loss", "acc", "lr"]
        batch_sizes_seen = []

        def fake_batch_create(parent, requests):
            del parent
            batch_sizes_seen.append(len(requests))
            created = [
                _make_ts(
                    req.parent,
                    f"ts-{req.tensorboard_time_series.display_name}",
                    req.tensorboard_time_series.display_name,
                )
                for req in requests
            ]
            return tensorboard_service.BatchCreateTensorboardTimeSeriesResponse(
                tensorboard_time_series=created
            )

        self.mock_api.batch_create_tensorboard_time_series.side_effect = (
            fake_batch_create
        )
        entries = {
            ("run-1", tag): tensorboard_time_series_type.TensorboardTimeSeries(
                display_name=tag
            )
            for tag in tags
        }
        with mock.patch.object(
            uploader_utils.OnePlatformResourceManager,
            "CREATE_TIME_SERIES_BATCH_SIZE",
            2,
        ):
            result = self.manager.batch_create_time_series(entries)

        self.assertEqual(batch_sizes_seen, [2, 1])
        self.assertEqual([ts.display_name for ts in result], tags)

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_uses_injected_retry_policy_for_inner_retry_errors(self, mock_sleep):
        policy = uploader_utils.create_transient_retry(
            timeout=None, include_retry_error=True
        )
        manager = uploader_utils.OnePlatformResourceManager(
            _TEST_EXPERIMENT_RESOURCE_NAME, self.mock_api, retry_policy=policy
        )
        manager._run_name_to_run_resource_name["run-1"] = _TEST_RUN_RESOURCE_NAME
        existing = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "loss")
        self.mock_api.list_tensorboard_time_series.side_effect = [
            exceptions.RetryError(
                "inner timeout", exceptions.ResourceExhausted("429")
            ),
            [existing],
        ]

        name = manager.get_time_series_resource_name(
            "run-1", "loss", self._creator("loss")
        )
        self.assertEqual(name, existing.name)
        self.assertEqual(self.mock_api.list_tensorboard_time_series.call_count, 2)
        mock_sleep.assert_called_once()


class TimeSeriesResourceManagerTest(absltest.TestCase):
    def test_prepopulates_existing_time_series_with_single_list(self):
        mock_api = mock.Mock()
        existing = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "prof_tag")
        mock_api.list_tensorboard_time_series.return_value = [existing]

        manager = uploader_utils.TimeSeriesResourceManager(
            _TEST_RUN_RESOURCE_NAME, mock_api
        )
        result = manager.get_or_create(
            "prof_tag",
            lambda: tensorboard_time_series_type.TensorboardTimeSeries(
                display_name="prof_tag"
            ),
        )

        self.assertEqual(result, existing)
        expected_page_size = (
            uploader_utils.TimeSeriesResourceManager.LIST_TIME_SERIES_PAGE_SIZE
        )
        expected_read_mask = field_mask_pb2.FieldMask(
            paths=["name", "display_name"]
        )
        mock_api.list_tensorboard_time_series.assert_called_once_with(
            request=tensorboard_service.ListTensorboardTimeSeriesRequest(
                parent=_TEST_RUN_RESOURCE_NAME,
                page_size=expected_page_size,
                read_mask=expected_read_mask,
            )
        )
        mock_api.create_tensorboard_time_series.assert_not_called()

    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    def test_retries_transient_error_on_create_and_lists_only_once(self, mock_sleep):
        mock_api = mock.Mock()
        mock_api.list_tensorboard_time_series.return_value = []
        created_1 = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-1", "prof_tag_1")
        created_2 = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-2", "prof_tag_2")
        mock_api.create_tensorboard_time_series.side_effect = [
            exceptions.ResourceExhausted("429"),
            created_1,
            created_2,
        ]

        policy = uploader_utils.create_transient_retry(
            timeout=None, include_retry_error=True
        )
        manager = uploader_utils.TimeSeriesResourceManager(
            _TEST_RUN_RESOURCE_NAME, mock_api, retry_policy=policy
        )
        result_1 = manager.get_or_create(
            "prof_tag_1",
            lambda: tensorboard_time_series_type.TensorboardTimeSeries(
                display_name="prof_tag_1"
            ),
        )
        result_2 = manager.get_or_create(
            "prof_tag_2",
            lambda: tensorboard_time_series_type.TensorboardTimeSeries(
                display_name="prof_tag_2"
            ),
        )

        self.assertEqual(result_1, created_1)
        self.assertEqual(result_2, created_2)
        mock_api.list_tensorboard_time_series.assert_called_once()
        self.assertEqual(mock_api.create_tensorboard_time_series.call_count, 3)
        mock_sleep.assert_called_once()

    def test_concurrent_writer_already_exists_falls_back_to_filtered_list(self):
        mock_api = mock.Mock()
        race_ts = _make_ts(_TEST_RUN_RESOURCE_NAME, "ts-race", "race_prof_tag")
        mock_api.list_tensorboard_time_series.side_effect = [
            [],
            [race_ts],
        ]
        mock_api.create_tensorboard_time_series.side_effect = (
            exceptions.InvalidArgument("display_name already exist")
        )

        manager = uploader_utils.TimeSeriesResourceManager(
            _TEST_RUN_RESOURCE_NAME, mock_api
        )
        result = manager.get_or_create(
            "race_prof_tag",
            lambda: tensorboard_time_series_type.TensorboardTimeSeries(
                display_name="race_prof_tag"
            ),
        )

        self.assertEqual(result, race_ts)
        self.assertEqual(mock_api.list_tensorboard_time_series.call_count, 2)
        expected_read_mask = field_mask_pb2.FieldMask(
            paths=["name", "display_name"]
        )
        fallback_call = mock_api.list_tensorboard_time_series.call_args_list[1]
        self.assertEqual(
            fallback_call,
            mock.call(
                request=tensorboard_service.ListTensorboardTimeSeriesRequest(
                    parent=_TEST_RUN_RESOURCE_NAME,
                    filter='display_name = "race_prof_tag"',
                    read_mask=expected_read_mask,
                )
            ),
        )


class GetBlobStorageBucketAndFolderTest(absltest.TestCase):
    @mock.patch("google.api_core.retry.retry_unary.time.sleep")
    @mock.patch.object(storage, "Client")
    def test_retries_transient_error_on_get_tensorboard(
        self, mock_storage_client, mock_sleep
    ):
        mock_api = mock.Mock()
        tb = tensorboard_type.Tensorboard(
            blob_storage_path_prefix="my-bucket/my-folder"
        )
        mock_api.get_tensorboard.side_effect = [
            exceptions.ServiceUnavailable("503"),
            exceptions.ResourceExhausted("429"),
            tb,
        ]
        mock_bucket = mock.Mock()
        mock_storage_client.return_value.bucket.return_value = mock_bucket

        bucket, folder = uploader_utils.get_blob_storage_bucket_and_folder(
            mock_api,
            "projects/p/locations/us-central1/tensorboards/1",
            "p",
        )

        self.assertEqual(bucket, mock_bucket)
        self.assertEqual(folder, "my-folder/")
        self.assertEqual(mock_api.get_tensorboard.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_not_found_google_api_error_raises_usage_error(self):
        mock_api = mock.Mock()
        mock_api.get_tensorboard.side_effect = exceptions.NotFound("missing")
        with self.assertRaises(app.UsageError) as cm:
            uploader_utils.get_blob_storage_bucket_and_folder(
                mock_api,
                "projects/p/locations/us-central1/tensorboards/1",
                "p",
            )
        self.assertEqual(cm.exception.exitcode, 0)

    def test_not_found_grpc_error_raises_usage_error(self):
        mock_api = mock.Mock()
        rpc_error = grpc.RpcError("not found")
        rpc_error.code = lambda: grpc.StatusCode.NOT_FOUND
        mock_api.get_tensorboard.side_effect = rpc_error
        with self.assertRaises(app.UsageError) as cm:
            uploader_utils.get_blob_storage_bucket_and_folder(
                mock_api,
                "projects/p/locations/us-central1/tensorboards/1",
                "p",
            )
        self.assertEqual(cm.exception.exitcode, 0)


if __name__ == "__main__":
    absltest.main()
