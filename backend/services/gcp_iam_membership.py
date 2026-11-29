"""Read direct human membership from GCP IAM; this does not authenticate a user.

Only call with an email from a separately verified Google identity. Project-level
unconditional user bindings are supported; groups and inherited or conditional
grants are deliberately not interpreted as membership by this adapter.
"""
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class MembershipUnavailable(RuntimeError):
    """Membership cannot be determined; callers must deny the operation."""


class ProjectIamMembership:
    _METADATA = ("http://metadata.google.internal/computeMetadata/v1/instance/"
                 "service-accounts/default/token")
    _MAX_RESPONSE = 1_048_576

    def __init__(self, project_id, *, opener=urlopen, timeout=5):
        if not isinstance(project_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project_id):
            raise ValueError("INVALID_GCP_PROJECT_ID")
        self._project_id, self._open, self._timeout = project_id, opener, timeout

    def _json(self, request):
        try:
            with self._open(request, timeout=self._timeout) as response:
                raw = response.read(self._MAX_RESPONSE + 1)
            if len(raw) > self._MAX_RESPONSE:
                raise ValueError("response too large")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("object required")
            return data
        except (HTTPError, URLError, OSError, TimeoutError, ValueError, UnicodeError):
            raise MembershipUnavailable("GCP_IAM_UNAVAILABLE") from None

    def is_direct_member(self, verified_google_email):
        """Check a Google-verified account against fresh project IAM policy.

        The email is not proof of identity; caller must verify the ID token and
        link its stable subject to the Sites account before invoking this method.
        """
        if (not isinstance(verified_google_email, str)
                or len(verified_google_email) > 254
                or not re.fullmatch(r"[^\s@]+@[^\s@]+", verified_google_email)):
            raise ValueError("VERIFIED_GOOGLE_EMAIL_REQUIRED")
        metadata = self._json(Request(self._METADATA, headers={"Metadata-Flavor": "Google"}))
        token = metadata.get("access_token")
        if not isinstance(token, str) or not token or any(c.isspace() for c in token):
            raise MembershipUnavailable("GCP_IAM_UNAVAILABLE")
        request = Request(
            f"https://cloudresourcemanager.googleapis.com/v1/projects/{self._project_id}:getIamPolicy",
            data=b'{"options":{"requestedPolicyVersion":3}}', method="POST",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        policy = self._json(request)
        bindings = policy.get("bindings", [])
        if not isinstance(bindings, list):
            raise MembershipUnavailable("GCP_IAM_UNAVAILABLE")
        expected = "user:" + verified_google_email.lower()
        found = False
        for binding in bindings:
            if not isinstance(binding, dict) or not isinstance(binding.get("members"), list):
                raise MembershipUnavailable("GCP_IAM_UNAVAILABLE")
            role = binding.get("role")
            if not isinstance(role, str) or not all(isinstance(m, str) for m in binding["members"]):
                raise MembershipUnavailable("GCP_IAM_UNAVAILABLE")
            # Do not grant access from conditions we have not evaluated, nor
            # legacy version-1 representations of conditional role bindings.
            if binding.get("condition") is not None or "_withcond_" in role:
                continue
            found |= any(member.lower() == expected for member in binding["members"])
        return found
