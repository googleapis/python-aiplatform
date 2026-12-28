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
from __future__ import annotations

from typing import MutableMapping, MutableSequence

import proto  # type: ignore

from google.cloud.aiplatform_v1.types import operation
import google.protobuf.field_mask_pb2 as field_mask_pb2  # type: ignore
import google.protobuf.timestamp_pb2 as timestamp_pb2  # type: ignore
import google.rpc.status_pb2 as status_pb2  # type: ignore


__protobuf__ = proto.module(
    package="google.cloud.aiplatform.v1",
    manifest={
        "SemanticGovernancePolicy",
        "CreateSemanticGovernancePolicyRequest",
        "GetSemanticGovernancePolicyRequest",
        "ListSemanticGovernancePoliciesRequest",
        "ListSemanticGovernancePoliciesResponse",
        "UpdateSemanticGovernancePolicyRequest",
        "DeleteSemanticGovernancePolicyRequest",
        "SemanticGovernancePolicyFinding",
        "SemanticGovernancePolicyAnalysis",
        "AgentResponseCustomization",
        "CreateSemanticGovernancePolicyOperationMetadata",
        "UpdateSemanticGovernancePolicyOperationMetadata",
        "DeleteSemanticGovernancePolicyOperationMetadata",
    },
)


class SemanticGovernancePolicy(proto.Message):
    r"""Represents a governance policy applied to a specific Agent
    and optionally a specific Tool within that Agent.

    Attributes:
        name (str):
            Identifier. Resource name of the
            SemanticGovernancePolicy.
        create_time (google.protobuf.timestamp_pb2.Timestamp):
            Output only. Timestamp when this
            SemanticGovernancePolicy was created.
        update_time (google.protobuf.timestamp_pb2.Timestamp):
            Output only. Timestamp when this
            SemanticGovernancePolicy was last updated.
        etag (str):
            Optional. Used to perform consistent
            read-modify-write transactions. If provided, the
            request will only succeed if the etag matches
            the current value. Otherwise, an ABORTED error
            will be returned.
        display_name (str):
            Optional. The user-defined name of the
            SemanticGovernancePolicy.
        description (str):
            Optional. The description of the
            SemanticGovernancePolicy.
        natural_language_constraint (str):
            Required. The natural language constraint of
            the SemanticGovernancePolicy.
        agent (str):
            Required. The name of the agent in Agent Registry that is
            affected by this policy. Format:
            ``projects/{project}/locations/{location}/agents/{agent}``
        mcp_tools (MutableSequence[google.cloud.aiplatform_v1.types.SemanticGovernancePolicy.McpTool]):
            Optional. The McpTools that are affected by
            this policy.
        agent_identity (str):
            Output only. Represents the principal of the agent, used by
            the Policy Decision Point (PDP) for governance checks. For
            more information, see
            https://docs.cloud.google.com/agent-builder/agent-engine/agent-identity

            Format: ``principal://TRUST_DOMAIN/NAMESPACE/AGENT_NAME``

            Example:
            ``principal://agents.global.org-ORGANIZATION_ID.system.id.goog/resources/aiplatform/projects/PROJECT_NUMBER/locations/LOCATION/reasoningEngines/AGENT_ENGINE_ID``
        agent_response_customization (google.cloud.aiplatform_v1.types.AgentResponseCustomization):
            Optional. Settings for customizing the
            agent's response to end users when this policy
            is evaluated, such as messages displayed when
            the policy denies a request.
        dry_run (bool):
            Optional. If true, this policy is evaluated and its result
            is reported, but the policy is not enforced: a violation
            does not block the agent's action. Use this to validate a
            policy against real traffic before turning enforcement on.
            Defaults to ``false``, meaning the policy is enforced.

            This setting applies only to this policy. If the
            SemanticGovernancePolicyEngine for the project is itself in
            dry run, every policy behaves as dry run regardless of this
            field.
    """

    class McpTool(proto.Message):
        r"""Represents a governance policy applied to MCP tools used by
        an Agent.

        Attributes:
            mcp_server (str):
                Required. The resource name of the McpServer in Agent
                Registry that is affected by this policy. Format:
                ``projects/{project}/locations/{location}/mcpServers/{mcp_server}``
            tools (MutableSequence[str]):
                Required. The resource names of the tools
                used by the Agent that is affected by this
                policy. Currently, exactly one tool must be
                specified.
        """

        mcp_server: str = proto.Field(
            proto.STRING,
            number=1,
        )
        tools: MutableSequence[str] = proto.RepeatedField(
            proto.STRING,
            number=2,
        )

    name: str = proto.Field(
        proto.STRING,
        number=1,
    )
    create_time: timestamp_pb2.Timestamp = proto.Field(
        proto.MESSAGE,
        number=2,
        message=timestamp_pb2.Timestamp,
    )
    update_time: timestamp_pb2.Timestamp = proto.Field(
        proto.MESSAGE,
        number=3,
        message=timestamp_pb2.Timestamp,
    )
    etag: str = proto.Field(
        proto.STRING,
        number=4,
    )
    display_name: str = proto.Field(
        proto.STRING,
        number=5,
    )
    description: str = proto.Field(
        proto.STRING,
        number=6,
    )
    natural_language_constraint: str = proto.Field(
        proto.STRING,
        number=7,
    )
    agent: str = proto.Field(
        proto.STRING,
        number=8,
    )
    mcp_tools: MutableSequence[McpTool] = proto.RepeatedField(
        proto.MESSAGE,
        number=9,
        message=McpTool,
    )
    agent_identity: str = proto.Field(
        proto.STRING,
        number=10,
    )
    agent_response_customization: "AgentResponseCustomization" = proto.Field(
        proto.MESSAGE,
        number=12,
        message="AgentResponseCustomization",
    )
    dry_run: bool = proto.Field(
        proto.BOOL,
        number=13,
    )


class CreateSemanticGovernancePolicyRequest(proto.Message):
    r"""Request message for
    SemanticGovernancePolicyService.CreateSemanticGovernancePolicy.

    Attributes:
        parent (str):
            Required. The resource name of the Location into which to
            create the SemanticGovernancePolicy. Format:
            ``projects/{project}/locations/{location}``
        semantic_governance_policy (google.cloud.aiplatform_v1.types.SemanticGovernancePolicy):
            Required. The SemanticGovernancePolicy to
            create.
        semantic_governance_policy_id (str):
            Required. The ID to use for the SemanticGovernancePolicy,
            which will become the final component of the
            SemanticGovernancePolicy's resource name.

            This value may be up to 63 characters, and valid characters
            are ``[a-z0-9-]``. The first character cannot be a number or
            hyphen. The last character must be a letter or a number.
        ignore_conflicts (bool):
            Optional. If true, the policy is saved without running the
            conflict check, even if it conflicts with other policies on
            its agent. ``policy_analysis.state`` is then SKIPPED,
            because the check didn't run. If false, the check runs when
            it's enabled for the project, and a conflict fails the
            operation. The check compares only policies that set
            ``natural_language_constraint``. Set it after an operation
            failed with SEMANTIC_GOVERNANCE_POLICY_CONFLICTS_FOUND.
    """

    parent: str = proto.Field(
        proto.STRING,
        number=1,
    )
    semantic_governance_policy: "SemanticGovernancePolicy" = proto.Field(
        proto.MESSAGE,
        number=2,
        message="SemanticGovernancePolicy",
    )
    semantic_governance_policy_id: str = proto.Field(
        proto.STRING,
        number=3,
    )
    ignore_conflicts: bool = proto.Field(
        proto.BOOL,
        number=5,
    )


class GetSemanticGovernancePolicyRequest(proto.Message):
    r"""Request message for
    SemanticGovernancePolicyService.GetSemanticGovernancePolicy.

    Attributes:
        name (str):
            Required. The name of the SemanticGovernancePolicy resource.
            Format:
            ``projects/{project}/locations/{location}/semanticGovernancePolicies/{semantic_governance_policy}``
    """

    name: str = proto.Field(
        proto.STRING,
        number=1,
    )


class ListSemanticGovernancePoliciesRequest(proto.Message):
    r"""Request message for
    SemanticGovernancePolicyService.ListSemanticGovernancePolicies.

    Attributes:
        parent (str):
            Required. The resource name of the Location from which to
            list the SemanticGovernancePolicies. Format:
            ``projects/{project}/locations/{location}``
        page_size (int):
            Optional. The list page size. If zero, a
            default page size of 10 is used.
        page_token (str):
            Optional. The standard list page token.
    """

    parent: str = proto.Field(
        proto.STRING,
        number=1,
    )
    page_size: int = proto.Field(
        proto.INT32,
        number=2,
    )
    page_token: str = proto.Field(
        proto.STRING,
        number=3,
    )


class ListSemanticGovernancePoliciesResponse(proto.Message):
    r"""Response message for
    SemanticGovernancePolicyService.ListSemanticGovernancePolicies.

    Attributes:
        semantic_governance_policies (MutableSequence[google.cloud.aiplatform_v1.types.SemanticGovernancePolicy]):
            The list of SemanticGovernancePolicies.
        next_page_token (str):
            A token to retrieve the next page of results. Pass to
            [ListSemanticGovernancePoliciesRequest.page_token][google.cloud.aiplatform.v1.ListSemanticGovernancePoliciesRequest.page_token]
            to obtain that page.
    """

    @property
    def raw_page(self):
        return self

    semantic_governance_policies: MutableSequence["SemanticGovernancePolicy"] = (
        proto.RepeatedField(
            proto.MESSAGE,
            number=1,
            message="SemanticGovernancePolicy",
        )
    )
    next_page_token: str = proto.Field(
        proto.STRING,
        number=2,
    )


class UpdateSemanticGovernancePolicyRequest(proto.Message):
    r"""Request message for
    SemanticGovernancePolicyService.UpdateSemanticGovernancePolicy.

    Attributes:
        semantic_governance_policy (google.cloud.aiplatform_v1.types.SemanticGovernancePolicy):
            Required. The SemanticGovernancePolicy to update.

            The SemanticGovernancePolicy's ``name`` field is used to
            identify the SemanticGovernancePolicy to update. Format:
            ``projects/{project}/locations/{location}/semanticGovernancePolicies/{semantic_governance_policy}``
        update_mask (google.protobuf.field_mask_pb2.FieldMask):
            Optional. ``update_mask`` is used to specify the fields to
            be overwritten in the SemanticGovernancePolicy resource by
            the update. The fields specified in the ``update_mask`` are
            relative to the resource, not the full request. A field will
            be overwritten if it is in the mask. If the mask is not
            present, then all fields that are populated in the request
            message will be overwritten. Set the ``update_mask`` to
            ``*`` to override all fields.
        ignore_conflicts (bool):
            Optional. If true, the policy is updated without running the
            conflict check, even if the result conflicts with other
            policies on its agent. ``policy_analysis.state`` is then
            SKIPPED, because the check didn't run. If false, the check
            runs when it's enabled for the project and the update
            changes ``natural_language_constraint``, ``mcp_tools`` or
            ``agent``, and a conflict fails the operation. The check
            compares only policies that set
            ``natural_language_constraint``. Set it after an operation
            failed with SEMANTIC_GOVERNANCE_POLICY_CONFLICTS_FOUND.
    """

    semantic_governance_policy: "SemanticGovernancePolicy" = proto.Field(
        proto.MESSAGE,
        number=1,
        message="SemanticGovernancePolicy",
    )
    update_mask: field_mask_pb2.FieldMask = proto.Field(
        proto.MESSAGE,
        number=2,
        message=field_mask_pb2.FieldMask,
    )
    ignore_conflicts: bool = proto.Field(
        proto.BOOL,
        number=4,
    )


class DeleteSemanticGovernancePolicyRequest(proto.Message):
    r"""Request message for
    SemanticGovernancePolicyService.DeleteSemanticGovernancePolicy.

    Attributes:
        name (str):
            Required. The name of the SemanticGovernancePolicy resource
            to be deleted. Format:
            ``projects/{project}/locations/{location}/semanticGovernancePolicies/{semantic_governance_policy}``
        etag (str):
            Optional. The etag of the
            SemanticGovernancePolicy. If an etag is provided
            and does not match the current etag of the
            SemanticGovernancePolicy, deletion will be
            blocked and an ABORTED error will be returned.
    """

    name: str = proto.Field(
        proto.STRING,
        number=1,
    )
    etag: str = proto.Field(
        proto.STRING,
        number=2,
    )


class SemanticGovernancePolicyFinding(proto.Message):
    r"""A problem between the analyzed policy and one or more other
    policies on the same agent.

    Attributes:
        type_ (google.cloud.aiplatform_v1.types.SemanticGovernancePolicyFinding.FindingType):
            Output only. The kind of finding.
        involved_policies (MutableSequence[google.cloud.aiplatform_v1.types.SemanticGovernancePolicyFinding.InvolvedPolicy]):
            Output only. The policies involved, including
            the analyzed policy.
        reason (str):
            Output only. A short summary of what is
            blocked or can never succeed, and by which
            policy. Generated by a model from policy text.
            It may be inaccurate or influenced by
            instructions written in a policy.
        explanation (str):
            Output only. What each policy says and what
            happens as a result. Generated by a model from
            policy text. It may be inaccurate or influenced
            by instructions written in a policy.
        example_request (str):
            Output only. A tool call that shows the
            problem. May be empty. Generated by a model from
            policy text. It may be inaccurate or influenced
            by instructions written in a policy.
        affected_tools (MutableSequence[str]):
            Output only. The agent's tools the finding affects, each as
            the MCP server's ID and the tool name, for example
            ``refund-service/process_refund`` (not resource names). May
            be empty.
    """

    class FindingType(proto.Enum):
        r"""The kind of finding. New values may be added, so clients
        should handle values they don't recognize.

        Values:
            FINDING_TYPE_UNSPECIFIED (0):
                Not set.
            CONFLICT (1):
                The policies together leave no valid way to
                do something. In a
                SemanticGovernancePolicyAnalysis, a finding of
                this type blocks the save.
            OVERRIDDEN (2):
                A permission in one policy won't take effect
                because a stricter policy blocks it.
            REDUNDANT (3):
                One policy repeats or is already covered by
                another, so it can be removed.
        """

        FINDING_TYPE_UNSPECIFIED = 0
        CONFLICT = 1
        OVERRIDDEN = 2
        REDUNDANT = 3

    class InvolvedPolicy(proto.Message):
        r"""A policy involved in the finding.

        Attributes:
            semantic_governance_policy (str):
                Output only. The policy's resource name. Format:
                ``projects/{project}/locations/{location}/semanticGovernancePolicies/{semantic_governance_policy}``
            excerpt (str):
                Output only. The exact words from the policy's
                ``natural_language_constraint`` that cause the finding.
                Empty if they couldn't be found in the policy's text.
            dry_run (bool):
                Output only. Whether the policy is in dry
                run, so it isn't enforced yet. Dry-run policies
                are checked the same as enforced ones. A finding
                that involves a dry-run policy describes what
                happens once that policy is enforced.
        """

        semantic_governance_policy: str = proto.Field(
            proto.STRING,
            number=1,
        )
        excerpt: str = proto.Field(
            proto.STRING,
            number=2,
        )
        dry_run: bool = proto.Field(
            proto.BOOL,
            number=3,
        )

    type_: FindingType = proto.Field(
        proto.ENUM,
        number=1,
        enum=FindingType,
    )
    involved_policies: MutableSequence[InvolvedPolicy] = proto.RepeatedField(
        proto.MESSAGE,
        number=2,
        message=InvolvedPolicy,
    )
    reason: str = proto.Field(
        proto.STRING,
        number=3,
    )
    explanation: str = proto.Field(
        proto.STRING,
        number=4,
    )
    example_request: str = proto.Field(
        proto.STRING,
        number=5,
    )
    affected_tools: MutableSequence[str] = proto.RepeatedField(
        proto.STRING,
        number=7,
    )


class SemanticGovernancePolicyAnalysis(proto.Message):
    r"""The result of checking a policy against the other policies on
    its agent.

    Attributes:
        state (google.cloud.aiplatform_v1.types.SemanticGovernancePolicyAnalysis.State):
            Output only. The state of the check.
        error (google.rpc.status_pb2.Status):
            Output only. Why the check couldn't finish. Set when
            ``state`` is FAILED.
        findings (MutableSequence[google.cloud.aiplatform_v1.types.SemanticGovernancePolicyFinding]):
            Output only. What the check found. If any finding has type
            CONFLICT, the operation failed with
            SEMANTIC_GOVERNANCE_POLICY_CONFLICTS_FOUND and the resource
            wasn't saved. Other findings don't block saving.

            Policies in dry run are checked the same as enforced ones,
            so a conflict with a dry-run policy also blocks the save.

            Findings include text from the other policies on the agent,
            so permission to create or update a policy lets a caller see
            parts of those policies, even without permission to get
            them. The check uses a model, so checking the same policies
            again can return different findings.
    """

    class State(proto.Enum):
        r"""The state of the check.

        Values:
            STATE_UNSPECIFIED (0):
                Not set.
            CHECKED (1):
                The check ran. See ``findings``.
            FAILED (2):
                The check couldn't finish, and the resource was saved
                without it. See ``error``.
            SKIPPED (3):
                The check didn't run, because the request asked to skip it
                (for example, with ``ignore_conflicts``) or the change
                didn't affect what the check compares. The resource was
                saved without it.
        """

        STATE_UNSPECIFIED = 0
        CHECKED = 1
        FAILED = 2
        SKIPPED = 3

    state: State = proto.Field(
        proto.ENUM,
        number=1,
        enum=State,
    )
    error: status_pb2.Status = proto.Field(
        proto.MESSAGE,
        number=2,
        message=status_pb2.Status,
    )
    findings: MutableSequence["SemanticGovernancePolicyFinding"] = proto.RepeatedField(
        proto.MESSAGE,
        number=3,
        message="SemanticGovernancePolicyFinding",
    )


class AgentResponseCustomization(proto.Message):
    r"""Customizes the agent's response to the end user when a
    ``SemanticGovernancePolicy`` is evaluated (for example, with a
    custom message shown on denial).

    Attributes:
        denial_message (str):
            Optional. Custom message shown to the end
            user when the policy check results in a denial.
            Use this to explain the rationale to the user.
            Max 1000 characters.
    """

    denial_message: str = proto.Field(
        proto.STRING,
        number=1,
    )


class CreateSemanticGovernancePolicyOperationMetadata(proto.Message):
    r"""Runtime operation metadata for
    [SemanticGovernancePolicyService.CreateSemanticGovernancePolicy][google.cloud.aiplatform.v1.SemanticGovernancePolicyService.CreateSemanticGovernancePolicy].

    Attributes:
        generic_metadata (google.cloud.aiplatform_v1.types.GenericOperationMetadata):
            The common part of the operation metadata.
        policy_analysis (google.cloud.aiplatform_v1.types.SemanticGovernancePolicyAnalysis):
            Output only. The result of the conflict check run before
            saving the policy. Not set if the check isn't enabled for
            the project. ``state`` is SKIPPED when the request set
            ``ignore_conflicts`` or the policy isn't one the check
            compares.
    """

    generic_metadata: operation.GenericOperationMetadata = proto.Field(
        proto.MESSAGE,
        number=1,
        message=operation.GenericOperationMetadata,
    )
    policy_analysis: "SemanticGovernancePolicyAnalysis" = proto.Field(
        proto.MESSAGE,
        number=2,
        message="SemanticGovernancePolicyAnalysis",
    )


class UpdateSemanticGovernancePolicyOperationMetadata(proto.Message):
    r"""Runtime operation metadata for
    [SemanticGovernancePolicyService.UpdateSemanticGovernancePolicy][google.cloud.aiplatform.v1.SemanticGovernancePolicyService.UpdateSemanticGovernancePolicy].

    Attributes:
        generic_metadata (google.cloud.aiplatform_v1.types.GenericOperationMetadata):
            The common part of the operation metadata.
        policy_analysis (google.cloud.aiplatform_v1.types.SemanticGovernancePolicyAnalysis):
            Output only. The result of the conflict check run before
            saving the policy. Not set if the check isn't enabled for
            the project. ``state`` is SKIPPED when the request set
            ``ignore_conflicts``, the policy isn't one the check
            compares, or the update didn't change
            ``natural_language_constraint``, ``mcp_tools`` or ``agent``.
            For example, switching the policy between dry run and
            enforced doesn't run the check.
    """

    generic_metadata: operation.GenericOperationMetadata = proto.Field(
        proto.MESSAGE,
        number=1,
        message=operation.GenericOperationMetadata,
    )
    policy_analysis: "SemanticGovernancePolicyAnalysis" = proto.Field(
        proto.MESSAGE,
        number=2,
        message="SemanticGovernancePolicyAnalysis",
    )


class DeleteSemanticGovernancePolicyOperationMetadata(proto.Message):
    r"""Runtime operation metadata for
    [SemanticGovernancePolicyService.DeleteSemanticGovernancePolicy][google.cloud.aiplatform.v1.SemanticGovernancePolicyService.DeleteSemanticGovernancePolicy].

    Attributes:
        generic_metadata (google.cloud.aiplatform_v1.types.GenericOperationMetadata):
            The common part of the operation metadata.
    """

    generic_metadata: operation.GenericOperationMetadata = proto.Field(
        proto.MESSAGE,
        number=1,
        message=operation.GenericOperationMetadata,
    )


__all__ = tuple(sorted(__protobuf__.manifest))
