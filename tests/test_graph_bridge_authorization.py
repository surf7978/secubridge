import pytest

from backend.workflow.graph_bridge import _require_review
from backend.workflow.store import WorkflowError


class Membership:
    def __init__(self, members=()):
        self.members = set(members)

    def _is_team_member(self, actor):
        return actor in self.members


def test_owner_only_owner_can_review_without_iam_membership():
    _require_review(Membership(), {"owner_id": "owner", "policy": "OWNER_ONLY"}, "owner")


def test_owner_only_denies_non_owner_before_checking_iam_membership():
    with pytest.raises(WorkflowError) as error:
        _require_review(Membership({"reviewer"}),
                        {"owner_id": "owner", "policy": "OWNER_ONLY"}, "reviewer")

    assert error.value.status == 403
    assert error.value.code == "PROJECT_ACCESS_DENIED"


def test_team_review_requires_direct_iam_membership_for_owner_and_reviewer():
    project = {"owner_id": "owner", "policy": "TEAM_REVIEW"}

    with pytest.raises(WorkflowError) as error:
        _require_review(Membership(), project, "owner")
    assert error.value.code == "GCP_TEAM_MEMBERSHIP_REQUIRED"

    _require_review(Membership({"reviewer"}), project, "reviewer")


def test_unknown_review_policy_fails_closed():
    with pytest.raises(WorkflowError) as error:
        _require_review(Membership({"owner"}), {"owner_id": "owner", "policy": "UNKNOWN"}, "owner")

    assert error.value.code == "PROJECT_ACCESS_DENIED"
