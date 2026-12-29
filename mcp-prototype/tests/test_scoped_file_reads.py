"""A mock opens only the authorized claim's file, and none when authorization fails."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


class ScopedFileTests(unittest.TestCase):
    def test_file_access_is_limited_to_authorized_claim(self):
        examples = [
            ('claims', {'claim': {'id':1}, 'matching_members':[], 'evidence':[], 'damage':[]}, '/claims/1'),
            ('documents', [{'id':11, 'claim_id':1, 'file_name':'one.txt'}], '/claims/1/documents'),
            ('policies', {'10':[{'id':101,'mem_id':10}]}, '/claims/1/members/10'),
        ]
        for service, record, path in examples:
            with self.subTest(service=service), tempfile.TemporaryDirectory() as tmp:
                data = Path(tmp)
                (data/'1.json').write_text(json.dumps(record))
                (data/'2.json').write_text(json.dumps({'secret':'other claim'}))
                os.environ.update(MOCK_SERVICE=service, MOCK_DATA_DIR=str(data))
                spec = importlib.util.spec_from_file_location('mock_file_test', ROOT/'mock_service.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                seen = []
                original = module.claim_file
                def tracked(claim_id):
                    seen.append(claim_id)
                    return original(claim_id)
                module.claim_file = tracked
                module.authorize_read = lambda *args: False
                server = module.ThreadingHTTPServer(('127.0.0.1', 0), module.Handler)
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    url = f'http://127.0.0.1:{server.server_port}{path}'
                    with contextlib.redirect_stdout(io.StringIO()):
                        with self.assertRaises(HTTPError) as exc:
                            urlopen(url, timeout=3)
                        self.assertEqual(exc.exception.code, 403)
                        self.assertEqual(seen, [])
                        module.authorize_read = lambda *args: True
                        with urlopen(url, timeout=3) as response:
                            self.assertEqual(response.status, 200)
                            response.read()
                        self.assertEqual(seen, [1])
                finally:
                    server.shutdown()
                    server.server_close()
                    worker.join(timeout=3)

if __name__ == '__main__':
    unittest.main()
