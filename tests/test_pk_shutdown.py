import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import control  # noqa: E402
from pk_shutdown import PkShutdown, parse_shutdown_at, pk_shut_down  # noqa: E402

T = datetime.datetime(2026, 12, 3, 7, 30)
BEFORE = T - datetime.timedelta(minutes=1)
AFTER = T + datetime.timedelta(minutes=1)


class ParseTest(unittest.TestCase):
  def test_datetime_local_input(self):
    self.assertEqual(parse_shutdown_at('2026-12-03T07:30'), T)

  def test_empty_means_no_shutdown(self):
    for value in (None, '', '  '):
      self.assertIsNone(parse_shutdown_at(value))

  def test_zoned_time_becomes_naive_local_time(self):
    at = parse_shutdown_at('2026-12-03T06:30:00+00:00')
    self.assertIsNone(at.tzinfo)
    self.assertEqual(at, datetime.datetime(2026, 12, 3, 6, 30, tzinfo=datetime.timezone.utc).astimezone().replace(tzinfo=None))

  def test_garbage_is_rejected(self):
    with self.assertRaises(ValueError):
      parse_shutdown_at('tomorrow')

  def test_round_trip_through_the_parameters(self):
    shutdown = PkShutdown()
    shutdown.set_at('2026-12-03T07:30')
    self.assertEqual(parse_shutdown_at(shutdown.at_str()), T)


class ShutdownTest(unittest.TestCase):
  def test_due_only_once_the_time_has_passed(self):
    shutdown = PkShutdown()
    self.assertFalse(shutdown.is_due(AFTER))
    shutdown.set_at(T)
    self.assertFalse(shutdown.is_due(BEFORE))
    self.assertTrue(shutdown.is_due(T))
    self.assertTrue(shutdown.is_due(AFTER + datetime.timedelta(days=1)))

  def test_clearing_ends_the_shutdown(self):
    shutdown = PkShutdown()
    shutdown.set_at(T)
    shutdown.set_at('')
    self.assertFalse(shutdown.is_due(AFTER))


class BwkSoloTest(unittest.TestCase):
  def test_solo_only_while_the_due_shutdown_holds_the_pk_off(self):
    shutdown = PkShutdown()
    shutdown.set_at(T)
    self.assertTrue(pk_shut_down(shutdown, control.OFF, AFTER))
    self.assertFalse(pk_shut_down(shutdown, control.ON, AFTER))
    self.assertFalse(pk_shut_down(shutdown, control.OFF, BEFORE))
    shutdown.set_at(None)
    self.assertFalse(pk_shut_down(shutdown, control.OFF, AFTER))


if __name__ == '__main__':
  unittest.main()
