"""Verification only; OAuth state, nonce storage and account linking are separate."""
from dataclasses import dataclass
import hmac
import re
import time

import jwt
from jwt import PyJWKClient


class GoogleIdentityInvalid(ValueError):
    pass


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str


class GoogleIdentityVerifier:
    _JWKS = "https://www.googleapis.com/oauth2/v3/certs"

    def __init__(self, client_id, *, key_client=None, max_age=300):
        if not isinstance(client_id, str) or not client_id.endswith(".apps.googleusercontent.com"):
            raise ValueError("INVALID_GOOGLE_CLIENT_ID")
        self.client_id = client_id
        self.key_client = key_client or PyJWKClient(self._JWKS, timeout=5)
        self.max_age = max_age

    def verify(self, id_token, expected_nonce):
        """Verify signature, issuer, audience, expiry, nonce and verified email.

        The caller must generate, bind to the Sites session and consume the
        one-time nonce before linking accounts. This method does not do so.
        """
        if (not isinstance(id_token, str) or not 1 <= len(id_token) <= 16384
                or not isinstance(expected_nonce, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", expected_nonce)):
            raise GoogleIdentityInvalid("GOOGLE_IDENTITY_INVALID")
        try:
            key = self.key_client.get_signing_key_from_jwt(id_token).key
            claims = jwt.decode(
                id_token, key, algorithms=["RS256"], audience=self.client_id,
                issuer=["https://accounts.google.com", "accounts.google.com"],
                options={"require": ["iss", "aud", "sub", "iat", "exp", "nonce", "email", "email_verified"],
                         "strict_aud": True},
            )
            subject, email, nonce, issued = claims["sub"], claims["email"], claims["nonce"], claims["iat"]
            if (not isinstance(subject, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", subject)
                    or not isinstance(email, str) or len(email) > 254
                    or not re.fullmatch(r"[^\s@]+@[^\s@]+", email)
                    or claims["email_verified"] is not True
                    or not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce)
                    or type(issued) is not int or time.time() - issued > self.max_age):
                raise ValueError("invalid identity")
            return GoogleIdentity(subject=subject, email=email)
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, OSError):
            raise GoogleIdentityInvalid("GOOGLE_IDENTITY_INVALID") from None
