"""Shutdown of the pellet boiler (PK) at a set time, e.g. for a pellet delivery.

Once the time is set and has passed, PK on/off switches the PK off, whatever
the rest of its logic says. Clearing the time ends the shutdown; the normal
logic then decides again in the next cycle.
"""

import datetime

import control


def parse_shutdown_at(value):
  """Parse an ISO date/time (as sent by <input type="datetime-local">).

  Empty values give None. Times with a zone are converted to local time,
  because the control loop compares against the naive local clock.
  """
  if value is None:
    return None
  if isinstance(value, datetime.datetime):
    at = value
  else:
    text = str(value).strip()
    if not text:
      return None
    at = datetime.datetime.fromisoformat(text)
  if at.tzinfo is not None:
    at = at.astimezone().replace(tzinfo=None)
  return at.replace(microsecond=0)


def format_shutdown_at(at):
  if at is None:
    return None
  return at.isoformat(timespec='minutes' if at.second == 0 else 'seconds')


class PkShutdown:
  def __init__(self):
    self.at = None

  def set_at(self, value):
    self.at = parse_shutdown_at(value)

  def at_str(self):
    return format_shutdown_at(self.at)

  def is_due(self, now):
    # Read self.at only once: BWK on/off calls this from its own thread
    # without PK on/off's parameter lock, and the web API may set it to None
    # in between (rebinding the attribute itself is atomic).
    at = self.at
    return at is not None and now >= at


def pk_shut_down(shutdown, pk_control, now):
  """True while the PK is off because of a due shutdown (BWK then heats solo).

  Requires the PK to be actually off, so the BWK does not heat alongside a
  PK that is still running (e.g. PK on/off disabled).
  """
  return shutdown.is_due(now) and pk_control == control.OFF
