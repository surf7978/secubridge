"""Verify short-lived server-to-server identity for the workflow API."""
import os
import re

import jwt
from starlette.concurrency import run_in_threadpool

from .store import WorkflowError

ISSUER = "secubridge-sites-workflow"
AUDIENCE = "secubridge-workflow"
MAX_TOKEN_SECONDS = 60


async def workflow_bridge_identity(request):
    """Return only a verified subject; browser-supplied identity is never trusted."""
    secret = os.getenv("WORKFLOW_BRIDGE_SECRET", "")
    account_secret = os.getenv("AUTH_SECRET", "")
    if len(secret.encode("utf-8")) < 32 or (account_secret and secret == account_secret):
        raise WorkflowError(503, "AUTH_BRIDGE_NOT_CONFIGURED")

    authorization = request.headers.get("authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token or " " in token:
        raise WorkflowError(401, "AUTHENTICATION_REQUIRED")
    try:
        claims = jwt.decode(
            token, secret, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["iss", "aud", "sub", "iat", "exp", "jti"], "strict_aud": True},
        )
        subject, issued, expiry, token_id = claims["sub"], claims["iat"], claims["exp"], claims["jti"]
        if (not isinstance(subject, str) or not 1 <= len(subject) <= 128
                or type(issued) is not int or type(expiry) is not int
                or not 0 < expiry - issued <= MAX_TOKEN_SECONDS
                or not isinstance(token_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,100}", token_id)):
            raise ValueError("invalid identity or lifetime")
        store = getattr(request.app.state, "workflow_token_replay_store", None)
        if store is None:
            service = getattr(request.app.state, "workflow_engine", None)
            if service is None:
                from .api import engine
                service = engine(request)
            store = service.store
        consume = getattr(store, "consume_workflow_token", None)
        if not callable(consume):
            raise WorkflowError(503, "AUTH_BRIDGE_NOT_CONFIGURED")
        consumed = await run_in_threadpool(consume, token_id, expiry)
        if not consumed:
            raise WorkflowError(401, "AUTHENTICATION_REQUIRED")
        return subject
    except WorkflowError:
        raise
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError, OverflowError):
        raise WorkflowError(401, "AUTHENTICATION_REQUIRED") from None
