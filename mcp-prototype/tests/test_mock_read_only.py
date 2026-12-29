"""Offline checks that each mock rejects writes and keeps its data intact."""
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
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


class MockReadOnlyTests(unittest.TestCase):
    def test_all_mocks_reject_state_changing_methods(self):
        examples = [
            ('claims', {'claims': {'1': {'claim': {'id': 1}}}}, '/claims/1'),
            ('documents', {'documents': {'1': [{'id': 7, 'claim_id': 1, 'file_name': 'test.txt'}]}}, '/claims/1/documents'),
            ('policies', {'policies': {'9': [{'id': 8, 'mem_id': 9}]}}, '/claims/1/members/9'),
        ]
        for service, data, path in examples:
            with self.subTest(service=service), tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp) / 'data'
                data_dir.mkdir()
                data_file = data_dir / '1.json'
                if service == 'claims':
                    record = data['claims']['1']
                elif service == 'documents':
                    record = data['documents']['1']
                else:
                    record = {'9': data['policies']['9']}
                data_file.write_text(json.dumps(record), encoding='utf-8')
                original_file = data_file.read_bytes()
                os.environ.update(MOCK_SERVICE=service, MOCK_DATA_DIR=str(data_dir))
                spec = importlib.util.spec_from_file_location('mock_readonly_test', ROOT / 'mock_service.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                server = module.ThreadingHTTPServer(('127.0.0.1', 0), module.Handler)
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    base = f'http://127.0.0.1:{server.server_port}'
                    with contextlib.redirect_stdout(io.StringIO()):
                        for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                            req = Request(base + path, data=b'{}', method=method)
                            with self.subTest(service=service, method=method), self.assertRaises(HTTPError) as exc:
                                urlopen(req, timeout=3)
                            self.assertIn(exc.exception.code, (405, 501))
                    self.assertEqual(data_file.read_bytes(), original_file)
                finally:
                    server.shutdown()
                    server.server_close()
                    worker.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
