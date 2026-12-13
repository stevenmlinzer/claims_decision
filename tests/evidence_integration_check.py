import os
if os.getenv("PGHOST") != "claim-evidence-test-db" or os.getenv("ALLOW_ISOLATED_EVIDENCE_TEST") != "true":
    raise RuntimeError("This test must only run against the isolated claim-evidence-test-db container.")

import time
from unittest.mock import AsyncMock
import psycopg
from fastapi.testclient import TestClient
import auth, main

with psycopg.connect() as conn:
    claim=conn.execute("SELECT claim_id FROM test_fixtures.golden_claims WHERE scenario='police_contradicts_claimant'").fetchone()[0]
    e=conn.execute('SELECT id FROM claims.claim_evidence WHERE claim_id=%s ORDER BY id LIMIT 1',(claim,)).fetchone()[0]
    doc=conn.execute('SELECT id FROM claims.claim_document WHERE claim_id=%s ORDER BY id LIMIT 1',(claim,)).fetchone()[0]
    other=conn.execute('SELECT id FROM claims.claim_evidence WHERE claim_id<>%s ORDER BY id LIMIT 1',(claim,)).fetchone()[0]
    otherdoc=conn.execute('SELECT id FROM claims.claim_document WHERE claim_id<>%s ORDER BY id LIMIT 1',(claim,)).fetchone()[0]
    injected=conn.execute("INSERT INTO claims.claim_evidence (claim_id,evidence_type,evidence_description) VALUES (%s,'test','<script>alert(1)</script>') RETURNING id",(claim,)).fetchone()[0]
    html_doc=conn.execute("INSERT INTO claims.claim_document (claim_id,document_type,file_name,content_type,file_content) VALUES (%s,'test','x.html','text/html',%s) RETURNING id",(claim,b'<script>alert(1)</script>')).fetchone()[0]
    pdf=conn.execute("INSERT INTO claims.claim_document (claim_id,document_type,file_name,content_type,file_content) VALUES (%s,'test','x.pdf','application/pdf',%s) RETURNING id",(claim,b'%PDF-1.4')).fetchone()[0]
    binary=conn.execute("INSERT INTO claims.claim_document (claim_id,document_type,file_name,content_type,file_content) VALUES (%s,'test','x.svg','image/svg+xml',%s) RETURNING id",(claim,b'<svg/>')).fetchone()[0]
    conn.commit()
client=TestClient(main.app,follow_redirects=False)
assert client.get(f'/claims/{claim}/evidence/{e}').status_code==303
assert client.get(f'/claims/{claim}/documents/{doc}').status_code==303
auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'test','email_verified':True,'exp':int(time.time())+120}})
assert client.get('/auth/callback?state=test&code=test').status_code==303
page=client.get(f'/claims?claim_id={claim}')
assert page.status_code==200 and f'/claims/{claim}/documents/{doc}' in page.text and f'/claims/{claim}/evidence/{e}' in page.text
r=client.get(f'/claims/{claim}/evidence/{e}')
assert r.status_code==200 and 'Related documents' in r.text
assert client.get(f'/claims/{claim}/evidence/{other}').status_code==404
assert client.get(f'/claims/{claim}/documents/{otherdoc}').status_code==404
r=client.get(f'/claims/{claim}/evidence/{injected}')
assert '&lt;script&gt;' in r.text and '<script>alert(1)</script>' not in r.text
r=client.get(f'/claims/{claim}/documents/{html_doc}')
assert r.status_code==200 and r.headers['content-type'].startswith('text/plain') and r.headers['x-content-type-options']=='nosniff' and 'sandbox' in r.headers['content-security-policy']
r=client.get(f'/claims/{claim}/documents/{pdf}')
assert r.status_code==200 and r.headers['content-type']=='application/pdf' and r.headers['content-disposition'].startswith('inline')
r=client.get(f'/claims/{claim}/documents/{binary}')
assert r.status_code==200 and r.headers['content-type']=='application/octet-stream' and r.headers['content-disposition'].startswith('attachment')
print('Evidence and document links, authenticated access, cross-claim isolation, escaping and safe file handling passed.')
