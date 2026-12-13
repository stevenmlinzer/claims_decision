import time
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock
from authlib.jose import JsonWebKey, jwt
from fastapi.testclient import TestClient
import auth, main

client = TestClient(main.app, follow_redirects=False)
cognito = auth.oauth.cognito
issuer = 'https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TEST'
metadata = {'authorization_endpoint':'https://example.auth.us-east-1.amazoncognito.com/oauth2/authorize',
            'token_endpoint':'https://example.auth.us-east-1.amazoncognito.com/oauth2/token',
            'issuer':issuer, 'jwks_uri':issuer+'/.well-known/jwks.json', 'id_token_signing_alg_values_supported':['RS256']}
cognito.load_server_metadata = AsyncMock(return_value=metadata)
private = JsonWebKey.generate_key('RSA', 2048, is_private=True, options={'kid':'test-key'})
public = private.as_dict(is_private=False)
cognito.fetch_jwk_set = AsyncMock(return_value={'keys':[public]})

def begin():
    response=client.get('/auth/login')
    assert response.status_code in (302, 303, 307)
    p=parse_qs(urlparse(response.headers['location']).query)
    assert p['code_challenge_method']==['S256']
    return p['state'][0], p['nonce'][0]

def token(nonce, **changes):
    now=int(time.time())
    claims={'iss':issuer, 'aud':'test-client', 'sub':'reviewer-123', 'iat':now, 'exp':now+300,
            'nonce':nonce, 'email_verified':True, 'email':'test@example.invalid'}
    claims.update(changes)
    raw=jwt.encode({'alg':'RS256','kid':'test-key'}, claims, private).decode()
    return {'id_token':raw, 'access_token':'unused', 'token_type':'Bearer'}

state,nonce=begin()
cognito.fetch_access_token=AsyncMock(return_value=token(nonce))
assert client.get('/auth/callback', params={'state':'bad-state','code':'code'}).status_code == 401
assert client.get('/docs').status_code == 303

state,nonce=begin()
cognito.fetch_access_token=AsyncMock(return_value=token('wrong-nonce'))
assert client.get('/auth/callback', params={'state':state,'code':'code'}).status_code == 401
assert client.get('/docs').status_code == 303

state,nonce=begin()
cognito.fetch_access_token=AsyncMock(return_value=token(nonce,aud='wrong-client'))
assert client.get('/auth/callback', params={'state':state,'code':'code'}).status_code == 401

state,nonce=begin()
cognito.fetch_access_token=AsyncMock(return_value=token(nonce))
assert client.get('/auth/callback', params={'state':state,'code':'code'}).status_code == 303
assert client.get('/docs').status_code == 200
assert client.post('/claims/1/first-decision', headers={'Origin':'http://evil.example'}).status_code == 403
assert client.post('/claims/1/first-decision', headers={'Origin':'http://127.0.0.1:8000'}).status_code == 503
assert client.post('/auth/logout', headers={'Origin':'http://127.0.0.1:8000'}).status_code == 303
assert client.get('/docs').status_code == 303
print('Signed OIDC token, nonce, state, audience, route guard, origin and sign-out tests passed.')
