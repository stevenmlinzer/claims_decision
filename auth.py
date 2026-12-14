"""Cognito authentication for the loopback-only development application."""
import logging
import os
import time
from urllib.parse import urlencode, urlparse

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, RedirectResponse

logger = logging.getLogger(__name__)
router = APIRouter()
oauth = OAuth()
MAX_SESSION_SECONDS = 1800
PUBLIC_PATHS = frozenset({'/auth/login', '/auth/callback'})


def configure_auth(app):
    secret = os.getenv('AUTH_SESSION_SECRET', '')
    client_id = os.getenv('COGNITO_CLIENT_ID', '')
    client_secret = os.getenv('COGNITO_CLIENT_SECRET', '')
    issuer = os.getenv('COGNITO_ISSUER', '').rstrip('/')
    domain = os.getenv('COGNITO_DOMAIN', '').rstrip('/')
    callback = os.getenv('COGNITO_CALLBACK_URL', 'http://127.0.0.1:8000/auth/callback')
    if not all((secret, client_id, client_secret, issuer, domain)) or len(secret) < 32:
        raise RuntimeError('Cognito configuration and a session secret of at least 32 characters are required')
    # This configuration only supports the pre-registered local SSH-tunnel addresses.
    if callback not in ('http://127.0.0.1:8000/auth/callback', 'http://localhost:8000/auth/callback'):
        raise RuntimeError('Only localhost callbacks are supported by this development configuration')
    for url in (issuer, domain):
        u = urlparse(url)
        if u.scheme != 'https' or not u.netloc or u.username or u.password or u.query or u.fragment:
            raise RuntimeError('Cognito issuer and domain must be HTTPS URLs')
    callback_origin = callback.rsplit('/auth/callback', 1)[0]
    app.state.cognito = {'client_id': client_id, 'domain': domain, 'callback': callback,
                         'origin': callback_origin}
    oauth.register(name='cognito', client_id=client_id, client_secret=client_secret,
                   server_metadata_url=issuer + '/.well-known/openid-configuration',
                   client_kwargs={'scope': 'openid email', 'code_challenge_method': 'S256'})
    app.add_middleware(RequireSignIn)
    # Added last, so sessions are available to the authentication middleware.
    app.add_middleware(SessionMiddleware, secret_key=secret, same_site='lax',
                       https_only=False, max_age=MAX_SESSION_SECONDS, session_cookie='claimdesk_session')
    app.include_router(router)


class RequireSignIn(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.url.path in PUBLIC_PATHS and request.method == 'GET':
            response = await call_next(request)
        else:
            user = request.session.get('user')
            if not isinstance(user, dict) or not user.get('sub') or not isinstance(user.get('expires_at'), int) or user['expires_at'] <= time.time():
                request.session.clear()
                if request.method not in ('GET', 'HEAD'):
                    return JSONResponse({'detail': 'Sign in required.'}, status_code=401)
                return RedirectResponse('/auth/login', status_code=303)
            if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('origin') != request.app.state.cognito['origin']:
                return JSONResponse({'detail': 'Request origin not allowed.'}, status_code=403)
            response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response


@router.get('/auth/login')
async def login(request: Request):
    try:
        return await oauth.cognito.authorize_redirect(request, request.app.state.cognito['callback'])
    except Exception:
        logger.warning('Unable to begin Cognito sign-in', exc_info=True)
        return JSONResponse({'detail': 'Sign-in is temporarily unavailable.'}, status_code=503)


@router.get('/auth/callback')
async def callback(request: Request):
    try:
        # Authlib validates the OAuth state and ID-token signature, issuer,
        # audience, expiration and OIDC nonce before returning userinfo.
        token = await oauth.cognito.authorize_access_token(request)
        user = token.get('userinfo')
        if not user or not user.get('sub') or user.get('email_verified') is not True:
            raise ValueError('Verified Cognito user required')
        expires = min(int(user['exp']), int(time.time()) + MAX_SESSION_SECONDS)
        if expires <= time.time():
            raise ValueError('Expired authentication')
        request.session.clear()
        groups = user.get('cognito:groups')
        if not isinstance(groups, list) or not all(isinstance(group, str) for group in groups):
            groups = []
        request.session['user'] = {'sub': user['sub'], 'expires_at': expires,
                                   'groups': groups, 'email': user.get('email')}
        return RedirectResponse('/claims', status_code=303)
    except Exception:
        request.session.clear()
        logger.warning('Cognito sign-in failed; authorization callback rejected')
        return JSONResponse({'detail': 'Sign-in failed. Please try again.'}, status_code=401)


@router.post('/auth/logout')
async def logout(request: Request):
    request.session.clear()
    config = request.app.state.cognito
    params = urlencode({'client_id': config['client_id'], 'logout_uri': config['origin'] + '/'})
    return RedirectResponse(config['domain'] + '/logout?' + params, status_code=303)
