import io
import json
from urllib.error import URLError

import pytest

from backend.services.gcp_iam_membership import MembershipUnavailable, ProjectIamMembership


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(json.dumps(data).encode())


def checker(policy):
    seen = []

    def open_request(request, *, timeout):
        seen.append(request)
        if request.full_url.startswith("http://metadata.google.internal/"):
            assert request.get_header("Metadata-flavor") == "Google"
            return Response({"access_token": "test-token"})
        assert request.full_url == "https://cloudresourcemanager.googleapis.com/v1/projects/proj3-d:getIamPolicy"
        assert request.get_header("Authorization") == "Bearer test-token"
        assert json.loads(request.data) == {"options": {"requestedPolicyVersion": 3}}
        return Response(policy)

    return ProjectIamMembership("proj3-d", opener=open_request), seen


def test_direct_user_membership_and_fresh_policy_each_time():
    policy = {"bindings": [{"role": "roles/owner", "members": ["user:member@example.com"]}]}
    service, seen = checker(policy)
    assert service.is_direct_member("Member@example.com") is True
    policy["bindings"][0]["members"].clear()
    assert service.is_direct_member("member@example.com") is False
    assert len(seen) == 4


@pytest.mark.parametrize("binding", [
    {"role": "roles/owner", "members": ["user:member@example.com"], "condition": {"expression": "false"}},
    {"role": "roles/owner_withcond_abcd", "members": ["user:member@example.com"]},
    {"role": "roles/owner", "members": ["group:member@example.com"]},
    {"role": "roles/owner", "members": ["serviceAccount:member@example.com"]},
    {"role": "roles/owner", "members": ["allAuthenticatedUsers"]},
])
def test_non_direct_or_conditional_grants_do_not_authorize(binding):
    service, _ = checker({"bindings": [binding]})
    assert service.is_direct_member("member@example.com") is False


def test_invalid_policy_and_unavailable_metadata_fail_closed():
    service, _ = checker({"bindings": [{"role": "roles/owner", "members": "user:a@example.com"}]})
    with pytest.raises(MembershipUnavailable):
        service.is_direct_member("a@example.com")
    def unavailable(*args, **kwargs):
        raise URLError("metadata unavailable")
    with pytest.raises(MembershipUnavailable):
        ProjectIamMembership("proj3-d", opener=unavailable).is_direct_member("a@example.com")


def test_invalid_input_is_not_used_in_requests():
    service, seen = checker({"bindings": []})
    with pytest.raises(ValueError):
        service.is_direct_member("user\n@example.com")
    assert not seen
    with pytest.raises(ValueError):
        ProjectIamMembership("proj3-d/../../bad")
