import time
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
import pytest

from backend.services.google_identity import GoogleIdentityInvalid, GoogleIdentityVerifier


CLIENT = "example.apps.googleusercontent.com"
NONCE = "n" * 32


@pytest.fixture(scope="module")
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


def token(private, **changes):
    now = int(time.time())
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT, "sub": "123456789",
              "iat": now, "exp": now + 120, "nonce": NONCE,
              "email": "person@example.com", "email_verified": True}
    claims.update(changes)
    return jwt.encode(claims, private, algorithm="RS256")


def verifier(public):
    class Keys:
        def get_signing_key_from_jwt(self, value):
            return SimpleNamespace(key=public)
    return GoogleIdentityVerifier(CLIENT, key_client=Keys())


def test_verified_identity_uses_stable_subject_and_email(keys):
    result = verifier(keys[1]).verify(token(keys[0]), NONCE)
    assert (result.subject, result.email) == ("123456789", "person@example.com")


@pytest.mark.parametrize("changes", [
    {"aud": "other.apps.googleusercontent.com"},
    {"iss": "https://not-google.example"},
    {"email_verified": False},
    {"email_verified": "true"},
    {"nonce": "wrong"},
    {"exp": 1},
    {"iat": 1},
    {"sub": ""},
    {"email": "not-an-email"},
])
def test_reject_untrusted_or_stale_claims(keys, changes):
    with pytest.raises(GoogleIdentityInvalid):
        verifier(keys[1]).verify(token(keys[0], **changes), NONCE)


def test_rejects_forged_signature_and_unbound_nonce(keys):
    wrong = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(GoogleIdentityInvalid):
        verifier(keys[1]).verify(token(wrong), NONCE)
    with pytest.raises(GoogleIdentityInvalid):
        verifier(keys[1]).verify(token(keys[0]), "other")
