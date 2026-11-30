import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import control  # noqa: E402
from pk_state import PkState, parse_state  # noqa: E402


class Clock:
  def __init__(self):
    self.now = 0.0

  def __call__(self):
    return self.now


class ParseStateTest(unittest.TestCase):
  def test_reads_raw_value_of_the_mbpp_payload(self):
    self.assertEqual(parse_state(b'{"raw_value": 6, "value": 6, "label": "Ausbrennen"}'), 6)

  def test_accepts_a_plain_number_and_float_values(self):
    self.assertEqual(parse_state('14'), 14)
    self.assertEqual(parse_state('{"value": 14.0}'), 14)

  def test_unreadable_payloads_give_none(self):
    for payload in (b'', b'null', b'garbage', b'{"label": "x"}', b'true', b'\xff'):
      self.assertIsNone(parse_state(payload), payload)


class PkStateTest(unittest.TestCase):
  def test_unknown_state_never_vetoes(self):
    self.assertFalse(PkState().is_not_heating())

  def test_burnout_and_cleaning_mean_not_heating_other_states_do_not(self):
    state = PkState()
    for value, expected in ((6, True), (14, True), (16, False), (10, False), (3, False)):
      state.update(value)
      self.assertEqual(state.is_not_heating(), expected, value)

  def test_a_deliberately_switched_off_pk_is_not_unexpectedly_idle(self):
    state = PkState()
    state.update(6)
    self.assertTrue(state.is_unexpectedly_not_heating(control.AUTO))
    self.assertTrue(state.is_unexpectedly_not_heating(control.ON))
    self.assertFalse(state.is_unexpectedly_not_heating(control.OFF))
    self.assertFalse(PkState().is_unexpectedly_not_heating(control.AUTO))

  def test_unreadable_message_keeps_the_last_state(self):
    state = PkState()
    state._on_message(None, None, SimpleNamespace(topic='t', payload=b'{"raw_value": 6}'))
    state._on_message(None, None, SimpleNamespace(topic='t', payload=b'garbage'))
    self.assertTrue(state.is_not_heating())

  def test_old_state_is_ignored_when_a_maximum_age_is_set(self):
    clock = Clock()
    state = PkState(max_age_seconds=3600, clock=clock)
    state.update(6)
    clock.now = 3599
    self.assertTrue(state.is_not_heating())
    clock.now = 3601
    self.assertFalse(state.is_not_heating())


if __name__ == '__main__':
  unittest.main()
