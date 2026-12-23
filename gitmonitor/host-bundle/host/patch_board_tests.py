TEST = "/opt/muse-pings/gitmonitor/test_snapshot.py"
src = open(TEST, encoding="utf-8").read()

old = """from .snapshot import (
    ORG_AUTH_SPEC,
    ORG_REPOS,
    build_snapshot,"""
new = """from .snapshot import (
    ORG_AUTH_SPEC,
    ORG_REPOS,
    board_items_from_tsvs,
    build_snapshot,"""
assert old in src
src = src.replace(old, new, 1)

tests = '''

TSV_HEADER = ("id\\towner\\tstate\\tblocked_by\\tlease_until\\tgen\\tref\\t"
              "title\\tupdated\\tkind\\tsrc\\tdue\\tholder\\tmeta\\tbranch\\t"
              "next\\two")


def tsv(row_id, owner, state, ref, blocked_by="", updated=NOW - 300,
        created=NOW - 9000, title="row title"):
    row = [str(row_id), owner, state, blocked_by, "", "1", ref, title,
           str(updated), "work", "", "", "",
           f"created_at={created}", "", "", ""]
    return TSV_HEADER + "\\n" + "\\t".join(row) + "\\n"


class BoardWiring(unittest.TestCase):
    def test_tsv_normalization_and_archived_blocker_dropped(self):
        items = board_items_from_tsvs({
            "101": tsv(101, "bai5", "doing", "ops#801",
                       blocked_by="102 999"),
            "102": tsv(102, "pool", "ready", "ops#802"),
        })
        by_id = {x["id"]: x for x in items}
        row = by_id["board:101"]
        self.assertEqual(row["state"], "open")
        self.assertEqual(row["board_state"], "doing")
        self.assertEqual(row["repo"], "by940528-sudo/muse-ops")
        self.assertEqual(row["number"], 801)
        self.assertEqual(row["created_at"], NOW - 9000)
        # 999 is not in the loaded set (archived): dropped, not fatal.
        self.assertEqual(row["blocked_by"], ["board:102"])

    def _status(self, items, ref="ops#1"):
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        got = {x["ref"]: x for x in snap["items"]}
        return got[ref]["work_status"], got[ref]["work_owners"]

    def _issue(self, number=1):
        return item(f"by940528-sudo/muse-ops#{number}",
                    number=number)

    def _board(self, row_id, state, owner="pool", ref="ops#1",
               blocked_by=None):
        return item(f"board:{row_id}", kind="board", repo="",
                    number=None, ref=ref, owner=owner,
                    state="closed" if state in ("done", "cancelled")
                    else "open",
                    board_state=state, blocked_by=blocked_by or [])

    def test_doing_names_the_worker(self):
        ws, wo = self._status([self._issue(),
                               self._board(1, "doing", owner="bai5")])
        self.assertEqual((ws, wo), ("doing", ["bai5"]))

    def test_ready_blocked_awaiting_close_no_row(self):
        self.assertEqual(self._status([self._issue(),
                                       self._board(1, "ready")])[0],
                         "ready")
        self.assertEqual(self._status(
            [self._issue(), self._board(1, "doing", owner="bai5"),
             self._board(2, "ready")])[0], "doing")
        self.assertEqual(self._status([self._issue(),
                                       self._board(1, "done")])[0],
                         "awaiting_close")
        self.assertEqual(self._status([self._issue()])[0], "no_row")
        # Cancelled rows are not substantive: they establish nothing.
        self.assertEqual(self._status([self._issue(),
                                       self._board(1, "cancelled")])[0],
                         "no_row")

    def test_blocked_row_with_open_blocker(self):
        ws, _ = self._status([
            self._issue(),
            self._board(1, "blocked", blocked_by=["board:2"]),
            item("board:2", kind="board", repo="", number=None,
                 ref="ops#9", owner="bai5", board_state="doing"),
        ])
        self.assertEqual(ws, "blocked")

'''
anchor = '\n\nif __name__ == "__main__":'
assert anchor in src
src = src.replace(anchor, tests + anchor, 1)
open(TEST, "w", encoding="utf-8").write(src)
print("tests added")
