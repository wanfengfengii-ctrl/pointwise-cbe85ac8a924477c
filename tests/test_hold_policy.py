import unittest

import hold.orders as hold_orders
import hold.state as hold_state
from tests.support import RadioTestCase, positions


class TestAfterReleaseReservationPolicy(RadioTestCase):
    """The station publishes one policy via hold.orders.HOLD_POLICY.

    These cases pin the alternative wording: only deliveries first reserved
    after the release may catch up detained frames.
    """

    def setUp(self):
        super().setUp()
        self._original = hold_orders.HOLD_POLICY
        hold_orders.HOLD_POLICY = 'after_release_reservation'
        hold_state.HOLD_POLICY = 'after_release_reservation'

    def tearDown(self):
        hold_orders.HOLD_POLICY = self._original
        hold_state.HOLD_POLICY = self._original
        super().tearDown()
    def hold(self, start=1, stop=3, hold_id='H', status=200):
        return self.call('POST', '/hold', status=status, program_id='P',
                         hold_id=hold_id, start=start, stop=stop)

    def release(self, hold_id='H'):
        return self.call('POST', '/release_hold', program_id='P', hold_id=hold_id)

    def read_hold(self, hold_id='H'):
        return self.call('GET', '/hold', program_id='P', hold_id=hold_id)

    def test_only_post_release_reservations_catch_up(self):
        self.program()
        self.record(4)
        self.assertEqual(self.reserve('D1').planned_tick, 1)
        self.hold()
        self.assertEqual(self.tick('D2')['event']['source_sequence'], 3)
        self.assertEqual(self.close()['status'], 'pending')
        self.release()
        # D1 was reserved before release: it cannot take detained frames 1/2,
        # but the ordinary due frame 4 still airs.
        self.assertEqual(self.tick('D1')['event']['source_sequence'], 4)
        # Post-release reservations catch up the detained frames in source order.
        self.assertEqual(self.tick('D3')['event']['source_sequence'], 1)
        self.assertEqual(self.tick('D4')['event']['source_sequence'], 2)
        self.assertEqual(self.tick('D5')['status'], 'empty')
        self.assertEqual(positions(self.feed()), [[1, 3], [2, 4], [3, 1], [4, 2]])
        state = self.read_hold()
        self.assertEqual(state['policy'], 'after_release_reservation')
        self.assertEqual(state['pending'], [])
        self.assertEqual([(item['listen_sequence'], item['source_sequence']) for item in state['replayed']],
                         [(3, 1), (4, 2)])
        seal = self.close()
        self.assertEqual(seal['status'], 'sealed')
        entries = self.replay(seal['replay_id'])['entries']
        self.assertEqual([entry['hold_id'] for entry in entries], [None, None, 'H', 'H'])

    def test_released_before_any_reservation_lets_everyone_catch_up(self):
        self.program()
        self.record(4)
        self.hold(start=2, stop=4)
        self.release()
        for delivery_id in ('D1', 'D2', 'D3', 'D4'):
            self.tick(delivery_id)
        self.assertEqual(positions(self.feed()), [[1, 2], [2, 3], [3, 1], [4, 4]])


if __name__ == '__main__':
    unittest.main()
