"""Verify reviewer authorization comes from a signed Cognito ID token."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_REVIEW_TEST') != 'true':
    raise RuntimeError('Only the isolated test environment may be used')
import time
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock
from authlib.jose import JsonWebKey, jwt
from fastapi.testclient import TestClient
import auth, main

issuer = 'https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TEST'
cognito=auth.oauth.cognito
cognito.load_server_metadata=AsyncMock(return_value={'authorization_endpoint':'https://example.test/oauth2/authorize',
    'token_endpoint':'https://example.test/oauth2/token','issuer':issuer,'jwks_uri':issuer+'/.well-known/jwks.json',
    'id_token_signing_alg_values_supported':['RS256']})
private=JsonWebKey.generate_key('RSA',2048,is_private=True,options={'kid':'test-key'})
cognito.fetch_jwk_set=AsyncMock(return_value={'keys':[private.as_dict(is_private=False)]})
client=TestClient(main.app,follow_redirects=False)
def login(groups):
    p=parse_qs(urlparse(client.get('/auth/login').headers['location']).query)
    now=int(time.time())
    claims={'iss':issuer,'aud':'test-client','sub':'person','iat':now,'exp':now+300,'nonce':p['nonce'][0],
            'email_verified':True,'email':'person@example.invalid','cognito:groups':groups}
    raw=jwt.encode({'alg':'RS256','kid':'test-key'},claims,private).decode()
    cognito.fetch_access_token=AsyncMock(return_value={'id_token':raw,'access_token':'unused','token_type':'Bearer'})
    assert client.get('/auth/callback',params={'state':p['state'][0],'code':'code'}).status_code==303

def submit():
    return client.post('/claims/999999/evidence/999999/police-review',headers={'Origin':'http://127.0.0.1:8000'},
        json={'action':'approve','expected_fingerprint':'0'*64})
login([])
assert submit().status_code==403
assert client.get('/review-insights').status_code==403
login(['police-investigation-reviewers'])
assert submit().status_code==404
assert client.get('/review-insights').status_code==403
login(['claim-evaluators'])
assert submit().status_code==403
assert client.get('/review-insights').status_code==200
login(['claim-evaluators','police-investigation-reviewers'])
assert submit().status_code==404
assert client.get('/review-insights').status_code==200
login('claim-evaluators')
assert submit().status_code==403
assert client.get('/review-insights').status_code==403
print('Passed: evaluator and reviewer access require valid signed ID-token group lists.')
