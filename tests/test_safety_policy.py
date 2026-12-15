"""Static policy checks do not establish live target identity."""

import unittest

from safety.policy import CATALOGUE, RestoreImage, evaluate, proposal_sha256


def valid_proposal():
    return {
        "action": "restore_approved_image",
        "context": CATALOGUE["context"],
        "namespace": CATALOGUE["namespace"],
        "deployment": CATALOGUE["deployment"],
        "container": CATALOGUE["container"],
        "image": CATALOGUE["approved_image"],
        "expected_current_image": CATALOGUE["approved_image"] + "001",
        "source_pod": "productcatalogservice-example",
        "source_pod_uid": "test-pod-uid",
    }


class SafetyPolicyTests(unittest.TestCase):
    def test_static_pass_never_authorises_execution(self):
        result = evaluate(valid_proposal())
        self.assertTrue(result["static_allowed"])
        self.assertFalse(result["execution_authorised"])
        self.assertTrue(result["approval_required"])

    def test_each_scope_boundary_is_enforced(self):
        for field in ("context", "namespace", "deployment", "container"):
            with self.subTest(field=field):
                result = evaluate(dict(valid_proposal(), **{field: "different"}))
                self.assertFalse(result["static_allowed"])
                self.assertIn(f"{field}_not_allowed", result["reasons"])

    def test_unapproved_image_is_rejected(self):
        result = evaluate(dict(valid_proposal(), image="redis:latest"))
        self.assertIn("image_not_approved", result["reasons"])

    def test_arbitrary_action_is_rejected(self):
        result = evaluate(dict(valid_proposal(), action="delete_namespace"))
        self.assertFalse(result["static_allowed"])

    def test_model_cannot_add_shell_or_approval_fields(self):
        fields = (
            ("command", "kubectl delete namespace boutique"),
            ("approved", True),
        )
        for field, value in fields:
            with self.subTest(field=field):
                result = evaluate(dict(valid_proposal(), **{field: value}))
                self.assertFalse(result["static_allowed"])

    def test_missing_target_identity_is_rejected(self):
        for field in ("source_pod", "source_pod_uid"):
            proposal = valid_proposal()
            del proposal[field]
            self.assertFalse(evaluate(proposal)["static_allowed"])

    def test_empty_identity_is_rejected(self):
        result = evaluate(dict(valid_proposal(), source_pod_uid=""))
        self.assertFalse(result["static_allowed"])

    def test_target_fields_are_not_coerced(self):
        result = evaluate(dict(valid_proposal(), namespace=123))
        self.assertFalse(result["static_allowed"])

    def test_no_op_is_rejected(self):
        proposal = dict(
            valid_proposal(),
            expected_current_image=CATALOGUE["approved_image"],
        )
        self.assertIn("no_image_change", evaluate(proposal)["reasons"])

    def test_hash_is_stable_and_binds_identity_and_image(self):
        original = valid_proposal()
        first = RestoreImage.model_validate(original)
        reordered = RestoreImage.model_validate(dict(reversed(list(original.items()))))
        self.assertEqual(proposal_sha256(first), proposal_sha256(reordered))

        for field in ("source_pod_uid", "expected_current_image"):
            changed = RestoreImage.model_validate(
                dict(original, **{field: "changed"})
            )
            self.assertNotEqual(proposal_sha256(first), proposal_sha256(changed))


if __name__ == "__main__":
    unittest.main()
