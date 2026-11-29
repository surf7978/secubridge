"""Server-only Google account linking after a session-bound OAuth exchange."""
import os
import re

import jwt
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from backend.api_errors import API_ERROR_RESPONSES
from backend.services.google_identity import GoogleIdentityInvalid, GoogleIdentityVerifier
from backend.services.gcp_iam_membership import MembershipUnavailable, ProjectIamMembership
from .store import WorkflowError

router = APIRouter(
    prefix='/api/workflow',
    tags=['workflow-identity'],
    responses=API_ERROR_RESPONSES,
)
ISSUER = 'secubridge-sites-workflow'
AUDIENCE = 'secubridge-google-link'


class GoogleLinkRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id_token: str = Field(min_length=1, max_length=16384)


def verify_link_request(request):
    secret = os.getenv('WORKFLOW_BRIDGE_SECRET', '')
    account_secret = os.getenv('AUTH_SECRET', '')
    if len(secret.encode()) < 32 or (account_secret and secret == account_secret):
        raise WorkflowError(503, 'AUTH_BRIDGE_NOT_CONFIGURED')
    scheme, separator, token = request.headers.get('authorization', '').partition(' ')
    if not separator or scheme.lower() != 'bearer' or not token or ' ' in token:
        raise WorkflowError(401, 'AUTHENTICATION_REQUIRED')
    try:
        claims = jwt.decode(token, secret, algorithms=['HS256'], issuer=ISSUER, audience=AUDIENCE,
                            options={'require': ['iss', 'aud', 'sub', 'iat', 'exp', 'nonce'], 'strict_aud': True})
        subject, nonce, issued, expiry = claims['sub'], claims['nonce'], claims['iat'], claims['exp']
        if (not isinstance(subject, str) or not 1 <= len(subject) <= 128
                or not isinstance(nonce, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce)
                or type(issued) is not int or type(expiry) is not int or not 0 < expiry-issued <= 60):
            raise ValueError('invalid identity')
        return subject, nonce
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError, OverflowError):
        raise WorkflowError(401, 'AUTHENTICATION_REQUIRED') from None


class GoogleLinkService:
    def __init__(self, store, verifier, membership):
        self.store, self.verifier, self.membership = store, verifier, membership

    def link(self, site_subject, id_token, nonce):
        try:
            google = self.verifier.verify(id_token, nonce)
        except GoogleIdentityInvalid:
            raise WorkflowError(401, 'GOOGLE_IDENTITY_INVALID') from None
        try:
            if not self.membership.is_direct_member(google.email):
                raise WorkflowError(403, 'GCP_TEAM_MEMBERSHIP_REQUIRED')
        except MembershipUnavailable:
            raise WorkflowError(503, 'GCP_MEMBERSHIP_UNAVAILABLE') from None
        self.store.link_google(site_subject, google.subject, google.email)
        return {'linked': True}


def service(request):
    existing = getattr(request.app.state, 'google_link_service', None)
    if existing is not None:
        return existing
    client_id = os.getenv('GOOGLE_OAUTH_CLIENT_ID', '').strip()
    project_id = os.getenv('GCP_TEAM_PROJECT_ID', '').strip()
    if not client_id or not project_id or os.getenv('WORKFLOW_STORE') != 'postgres':
        raise WorkflowError(503, 'GOOGLE_LINK_NOT_CONFIGURED')
    from .postgres_store import PostgresStore
    try:
        return GoogleLinkService(PostgresStore(os.getenv('DATABASE_URL', '').strip()),
                                 GoogleIdentityVerifier(client_id), ProjectIamMembership(project_id))
    except ValueError:
        raise WorkflowError(503, 'GOOGLE_LINK_NOT_CONFIGURED') from None


@router.post('/google-link')
def link_google(body: GoogleLinkRequest, request: Request):
    actor, nonce = verify_link_request(request)
    return service(request).link(actor, body.id_token, nonce)
