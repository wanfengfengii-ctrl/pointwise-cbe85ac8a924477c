import unittest

from tests.support import RadioTestCase, positions


class HoldScenarios(RadioTestCase):
    def hold(self, start=1, stop=3, hold_id="H", status=200):
        return self.call("POST", "/hold", status=status, program_id="P", hold_id=hold_id,
                         start=start, stop=stop)

    def release(self, hold_id="H", status=200):
        return self.call("POST", "/release_hold", status=status, program_id="P", hold_id=hold_id)

    def read_hold(self, hold_id="H", status=200):
        return self.call("GET", "/hold", status=status, program_id="P", hold_id=hold_id)

    def policy(self):
        value = self.read_hold()["policy"]
        self.assertIn(value, ("on_commit", "after_release_reservation"))
        return value

    def assert_air_order(self, entries, expected):
        self.assertEqual(positions(entries), [[i, source] for i, source in enumerate(expected, 1)])
        self.assertEqual([entry["sample"] for entry in entries], [f"采访 {i}" for i in expected])

    def assert_hold_progress(self, entries, pending=(), omitted=()):
        state = self.read_hold()
        self.assertEqual(sorted(state["pending"]), sorted(pending))
        self.assertEqual(sorted(state["omitted"]), sorted(omitted))
        self.assertEqual(sorted(positions(state["replayed"])), sorted(list(entry) for entry in entries))

    def assert_frozen(self, expected, held):
        live = self.feed()
        self.assert_air_order(live, expected)
        seal = self.close()
        self.assertEqual(seal["status"], "sealed")
        saved = self.replay(seal["replay_id"])
        self.assert_air_order(saved["entries"], expected)
        for entry, actual in zip(saved["entries"], live):
            for key in ("program_id", "source_sequence", "listen_sequence", "sample",
                        "delivery_id", "planned_tick", "received_tick"):
                self.assertEqual(entry[key], actual[key])
            self.assertEqual(entry.get("hold_id"), "H" if entry["source_sequence"] in held else None)
        self.restart()
        self.assertEqual(self.close(), seal)
        self.assertEqual(self.replay(seal["replay_id"]), saved)

    def test_reserved_before_hold_and_lost_first_play_reply(self):
        self.program()
        self.record(4)
        self.assertEqual(self.reserve("D1").queued_source, 1)
        self.read_hold(status=404)
        self.hold(start=3, stop=3, status=400)
        self.hold(stop=6, status=404)
        opened = self.hold()
        self.assertEqual(opened["status"], "held")
        self.assertEqual(self.read_hold()["status"], "held")
        self.hold(stop=4, status=409)
        self.hold(hold_id="Other", status=409)
        policy = self.policy()
        expected = [3, 1, 2, 4] if policy == "on_commit" else [3, 4, 1, 2]
        ordinary = self.tick("D2")
        self.assertEqual(ordinary["event"]["source_sequence"], 3)
        self.assert_hold_progress([], pending=(1, 2))
        self.assertEqual(self.close()["status"], "pending")
        released = self.release()
        self.assertEqual(released["status"], "released")
        self.restart()
        self.assertEqual(self.read_hold()["status"], "released")
        self.assertEqual(self.policy(), policy)
        self.assertEqual(self.tick("D1")["event"]["source_sequence"], expected[1])
        self.reserve("D3")
        self.commit_without_acknowledgment("D3")
        before_retry = self.feed()
        self.assert_air_order(before_retry, expected[:3])
        self.assert_hold_progress([(i, source) for i, source in enumerate(expected[:3], 1) if source in (1, 2)],
                                  pending=[source for source in (1, 2) if source not in expected[:3]])
        self.restart()
        receipt = self.tick("D3")
        self.assertEqual(receipt["status"], "played")
        for key in ("program_id", "source_sequence", "listen_sequence", "sample", "delivery_id", "planned_tick"):
            self.assertEqual(receipt["event"][key], before_retry[-1][key])
        self.assertEqual(self.feed(), before_retry)
        self.assertEqual(self.tick("D2"), ordinary)
        self.tick("D4")
        self.assertEqual(self.tick("D5")["status"], "empty")
        self.assertEqual(self.release(), released)
        self.assertEqual(self.hold(), opened)
        self.assert_hold_progress([(i, source) for i, source in enumerate(expected, 1) if source in (1, 2)])
        self.assert_frozen(expected, (1, 2))

    def test_delay_is_measured_at_the_reserved_tick(self):
        self.program(delay=2)
        self.record(1)
        self.assertEqual(self.reserve("D1").planned_tick, 1)
        for source in (2, 3):
            self.call("POST", "/ingest", program_id="P", source_sequence=source, sample=f"采访 {source}")
        self.hold()
        self.assertEqual(self.reserve("D2").planned_tick, 2)
        self.assertEqual(self.tick("D3")["event"]["source_sequence"], 3)
        self.release()
        old = self.tick("D1")
        self.assertEqual((old["tick"], old["status"], old["event"]), (1, "empty", None))
        middle = self.tick("D2")
        if self.policy() == "on_commit":
            self.assertEqual(middle["event"]["source_sequence"], 1)
        else:
            self.assertEqual(middle["status"], "empty")
        self.tick("D4")
        self.tick("D5")
        self.assert_frozen([3, 1, 2], (1, 2))

    def test_priority_can_move_the_next_ordinary_source_backward(self):
        self.program()
        self.record(4)
        self.hold(start=2, stop=4)
        self.release()
        for delivery_id in ("D1", "D2", "D3", "D4"):
            self.tick(delivery_id)
        self.assert_frozen([2, 3, 1, 4], (2, 3))

    def test_permanent_deletion_and_close_without_other_pending_work(self):
        self.program()
        self.record(5)
        self.cut(5, 6, cut_id="Earlier")
        self.hold(start=5, stop=6, status=409)
        self.assertEqual(self.tick("D1")["event"]["source_sequence"], 1)
        self.hold(1, 2, status=409)
        self.hold(2, 4)
        self.assertEqual(self.cut(3, 4)["omitted"], [3])
        self.assertEqual(self.tick("D2")["event"]["source_sequence"], 4)
        self.assert_hold_progress([], pending=(2,), omitted=(3,))
        self.assertEqual(self.close()["status"], "pending")
        self.release()
        self.assertEqual(self.close()["status"], "pending")
        self.assertEqual(self.tick("D3")["event"]["source_sequence"], 2)
        self.assert_hold_progress([(3, 2)], omitted=(3,))
        self.assert_frozen([1, 4, 2], (2,))


if __name__ == "__main__":
    unittest.main()
