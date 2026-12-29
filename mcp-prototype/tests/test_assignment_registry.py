import unittest
from unittest.mock import patch
from assignment_registry import Registry


class AssignmentTests(unittest.TestCase):
    @patch('assignment_registry.time.time', return_value=1000)
    def test_scope_grants_are_single_use_and_service_specific(self, clock):
        registry = Registry()
        assignment = registry.create(1, 'reviewer', 1100)
        with self.assertRaises(PermissionError):
            registry.grant(assignment.token, 'claims', 2)
        negative_grant = registry.grant(assignment.token, 'policies', 1, -10)
        self.assertTrue(registry.consume(negative_grant, 'policies', 1, -10))
        grant = registry.grant(assignment.token, 'policies', 1, 8)
        self.assertFalse(registry.consume(grant, 'policies', 1, 9))
        self.assertFalse(registry.consume(grant, 'policies', 1, 8))
        grant = registry.grant(assignment.token, 'documents', 1)
        self.assertTrue(registry.consume(grant, 'documents', 1))
        self.assertFalse(registry.consume(grant, 'documents', 1))

    @patch('assignment_registry.time.time', return_value=1000)
    def test_revocation_and_expiry_deny_pending_grants(self, clock):
        registry = Registry()
        a = registry.create(1, 'reviewer-a', 1004)
        b = registry.create(2, 'reviewer-b', 1100)
        grant = registry.grant(a.token, 'claims', 1)
        registry.revoke(a.token)
        self.assertFalse(registry.consume(grant, 'claims', 1))
        self.assertIsNotNone(registry.get(b.token))
        a = registry.create(1, 'reviewer-a', 1004)
        grant = registry.grant(a.token, 'documents', 1)
        clock.return_value = 1004
        self.assertIsNone(registry.get(a.token))
        self.assertFalse(registry.consume(grant, 'documents', 1))
        self.assertIsNotNone(registry.get(b.token))

    @patch('assignment_registry.time.time', return_value=1000)
    def test_invalid_assignment_and_wrong_member_are_rejected(self, clock):
        registry = Registry()
        for claim, subject, expiry in ((0,'x',1100), (True,'x',1100), (1,'',1100), (1,'x',1000)):
            with self.assertRaises(ValueError):
                registry.create(claim, subject, expiry)
        a = registry.create(1, 'reviewer', 9999)
        self.assertEqual(a.expires_at, 1120)
        with self.assertRaises(PermissionError):
            registry.grant(a.token, 'policies', 1)
        with self.assertRaises(PermissionError):
            registry.grant(a.token, 'documents', 1, 9)

if __name__ == '__main__':
    unittest.main()
