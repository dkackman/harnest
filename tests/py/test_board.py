"""harness/board.py: the loop driver's view of lib/classify.jq's rows (R17)."""

import unittest

from harness import board
from harness.board import Row
from harness.scheduler import Item


def r(n, q, holder=None, parent=None, backend=None):
    return Row(n, q, parent, "why", holder, backend)


class ParseTest(unittest.TestCase):
    def test_parse(self):
        rows = board.parse(
            "1\timplementer:fix\t-\tready\t-\t-\n2\ttester:verify\t7\thanded off\tmini-ai\tcuda\nbad line\n"
        )
        self.assertEqual(
            rows,
            [
                Row(1, "implementer:fix", None, "ready", None),
                Row(2, "tester:verify", 7, "handed off", "mini-ai", "cuda"),
            ],
        )

    def test_parse_five_columns(self):
        self.assertEqual(board.parse("1\tlead:build\t-\tready\tlem"), [Row(1, "lead:build", None, "ready", "lem")])

    def test_parse_four_columns(self):
        self.assertEqual(board.parse("3\tdon\t-\tparked"), [Row(3, "don", None, "parked", None)])

    def test_status_rows(self):
        text = "  #12   status:fixed-pending-verify owner:tester       [lem] a title here\n  #3    open                     unowned            \n"
        self.assertEqual(
            board.status_rows(text),
            [[12, "status:fixed-pending-verify", "owner:tester", "[lem] a title here"], [3, "open", "unowned", ""]],
        )

    def test_numbers(self):
        self.assertEqual(board.numbers("4\n 9\nx\n"), [4, 9])
        self.assertEqual(board.numbers(None), [])


class ItemsTest(unittest.TestCase):
    def test_one_server(self):
        got = board.items({"lem": [r(1, "implementer:fix"), r(2, "wait"), r(3, "don"), r(4, "tester:verify")]})
        self.assertEqual(got, [Item("implementer:fix", 1, "lem", ("lem",)), Item("tester:verify", 4, "lem")])

    def test_claimed_goes_to_its_server(self):
        rows = {"lem": [r(5, "wait", "mini-ai")], "mini-ai": [r(5, "tester:verify", "mini-ai")]}
        self.assertEqual(board.items(rows), [Item("tester:verify", 5, "mini-ai")])

    def test_a_claim_whose_holder_is_not_driven_moves(self):
        # classify.jq offers it on mini-ai only while lem isn't driven: mini-ai's, and a move
        rows = {"mini-ai": [r(8, "tester:verify", "lem", backend="shared"), r(9, "tester:answer", backend="shared")]}
        got = board.items(rows, ("lem", "mini-ai"))
        self.assertEqual(got, [Item("tester:verify", 8, "mini-ai"), Item("tester:answer", 9, "mini-ai")])
        self.assertEqual(board.moved_from(got[0], rows["mini-ai"][0]), "lem")
        self.assertEqual(board.moved_from(got[1], rows["mini-ai"][1]), "lem")  # unclaimed is lem's

    def test_a_claim_run_by_its_holder_does_not_move(self):
        row = r(5, "tester:verify", "mini-ai")
        self.assertIsNone(board.moved_from(Item("tester:verify", 5, "mini-ai"), row))
        self.assertIsNone(board.moved_from(Item("tester:verify", 4, "lem"), r(4, "tester:verify")))
        # a server-free item runs anywhere: its claim never moves
        self.assertIsNone(
            board.moved_from(Item("implementer:fix", 6, "mini-ai", ("mini-ai",)), r(6, "implementer:fix", "lem"))
        )

    def test_unclaimed_fix_offered_by_both_gets_candidates(self):
        rows = {"lem": [r(6, "implementer:fix")], "mini-ai": [r(6, "implementer:fix")]}
        self.assertEqual(board.items(rows), [Item("implementer:fix", 6, "lem", ("lem", "mini-ai"))])

    def test_a_cuda_fix_is_offered_while_lem_is_busy(self):
        # server-free (spec section 0): verified on lem, written in any slot
        rows = {"lem": [r(6, "implementer:fix", backend="cuda")], "mini-ai": [r(6, "implementer:fix", backend="cuda")]}
        (got,) = board.items(rows)
        self.assertEqual((got.server, got.candidates), ("lem", ("lem", "mini-ai")))

    def test_an_mps_fix_is_verified_on_the_first_server_that_is_not_lem(self):
        rows = {"lem": [r(6, "implementer:fix", backend="mps")], "mini-ai": [r(6, "implementer:fix", backend="mps")]}
        self.assertEqual(board.items(rows), [Item("implementer:fix", 6, "mini-ai", ("mini-ai", "lem"))])

    def test_a_backend_names_its_server_even_when_it_is_not_driven(self):
        rows = {"mini-ai": [r(6, "implementer:fix", backend="cuda")]}
        self.assertEqual(board.items(rows), [Item("implementer:fix", 6, "lem", ("mini-ai",))])
        rows = {"lem": [r(7, "lead:build", backend="mps")]}
        self.assertEqual(board.items(rows, ("lem", "mini-ai")), [Item("lead:build", 7, "mini-ai", ("lem",))])
        self.assertEqual(board.items(rows), [Item("lead:build", 7, "lem", ("lem",))])

    def test_a_claim_names_the_verify_server_not_the_slot(self):
        rows = {"lem": [r(5, "lead:build", "mini-ai", backend="cuda")]}
        self.assertEqual(board.items(rows), [Item("lead:build", 5, "mini-ai", ("lem",))])
        rows = {"lem": [r(5, "reviewer:arch", "mini-ai")], "mini-ai": [r(5, "reviewer:arch", "mini-ai")]}
        self.assertEqual(board.items(rows), [Item("reviewer:arch", 5, "mini-ai", ("mini-ai", "lem"))])

    def test_server_free_reviews_and_spec_go_to_any_server(self):
        rows = {
            "lem": [r(8, "reviewer:docs"), r(9, "tester:spec")],
            "mini-ai": [r(8, "reviewer:docs"), r(9, "tester:spec")],
        }
        self.assertEqual(
            board.items(rows),
            [Item("reviewer:docs", 8, "lem", ("lem", "mini-ai")), Item("tester:spec", 9, "lem", ("lem", "mini-ai"))],
        )

    def test_a_handoff_goes_to_the_first_server(self):
        rows = {"lem": [r(8, "tester:handoff")], "mini-ai": [r(8, "tester:handoff")]}
        self.assertEqual(board.items(rows), [Item("tester:handoff", 8, "lem")])

    def test_a_delegate_ruling_runs_once_on_the_first_server(self):
        rows = {"lem": [r(9, "delegate:rule")], "mini-ai": [r(9, "delegate:rule")]}
        self.assertEqual(board.items(rows), [Item("delegate:rule", 9, "lem")])

    def test_a_claim_does_not_move_a_delegate_ruling(self):
        rows = {"lem": [r(9, "delegate:rule", "mini-ai")], "mini-ai": [r(9, "delegate:rule", "mini-ai")]}
        self.assertEqual(board.items(rows), [Item("delegate:rule", 9, "lem")])

    def test_unclaimed_design_and_decompose_get_candidates(self):
        rows = {
            "lem": [r(7, "lead:design"), r(6, "lead:decompose")],
            "mini-ai": [r(7, "lead:design"), r(6, "lead:decompose")],
        }
        self.assertEqual(
            board.items(rows),
            [Item("lead:design", 7, "lem", ("lem", "mini-ai")), Item("lead:decompose", 6, "lem", ("lem", "mini-ai"))],
        )

    def test_shared_moves_when_the_first_server_is_gone(self):
        rows = {"mini-ai": [r(7, "lead:design")]}
        self.assertEqual(board.items(rows, ("lem", "mini-ai")), [Item("lead:design", 7, "mini-ai", ("mini-ai",))])

    def test_stranded(self):
        rows = {
            "lem": [r(9, "stranded"), r(10, "stranded", "mini-ai"), r(11, "stranded", "nowhere")],
            "mini-ai": [r(9, "stranded"), r(10, "stranded", "mini-ai"), r(11, "stranded", "nowhere")],
        }
        self.assertEqual(board.items(rows), [Item("implementer:fix", 9, "lem"), Item("implementer:fix", 10, "mini-ai")])

    def test_an_item_carries_its_parent(self):
        rows = {"lem": [r(31, "lead:build", parent=30)], "mini-ai": [r(31, "lead:build", parent=30)]}
        (got,) = board.items(rows)
        self.assertEqual((got.parent, got.key), (30, ("lead:build", 31)))

    def test_not_board_queues(self):
        rows = {"lem": [r(1, "external"), r(2, "curator"), r(3, "tester:task"), r(4, "lead:build")]}
        self.assertEqual(board.items(rows), [Item("lead:build", 4, "lem", ("lem",))])

    def test_unreadable_target_offers_nothing(self):
        self.assertEqual(
            board.items({"lem": None, "mini-ai": [r(1, "lead:closeout")]}),
            [Item("lead:closeout", 1, "mini-ai", ("mini-ai",))],
        )
