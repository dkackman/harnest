import unittest

from harness.bench_approval import LABEL, approved


def issue(state="CLOSED", reason="COMPLETED", labels=("bench-approved",)):
    return {"state": state, "stateReason": reason, "labels": [{"name": n} for n in labels]}


class Approved(unittest.TestCase):
    def test_label_constant(self):
        self.assertEqual("bench-approved", LABEL)

    def test_closed_completed_with_the_label(self):
        self.assertTrue(approved(issue()))

    def test_without_the_label(self):
        self.assertFalse(approved(issue(labels=())))
        self.assertFalse(approved(issue(labels=("harness",))))

    def test_not_planned(self):
        self.assertFalse(approved(issue(reason="NOT_PLANNED")))

    def test_open_with_the_label(self):
        self.assertFalse(approved(issue(state="OPEN", reason="")))

    def test_missing_fields(self):
        self.assertFalse(approved({}))


if __name__ == "__main__":
    unittest.main()
