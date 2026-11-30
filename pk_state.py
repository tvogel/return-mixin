"""Operating state of the pellet boiler (HDG) from MBPP, read via MQTT.

The PLC flags used by ``PK.is_available()`` do not notice every time the boiler
stops heating. In the states "Ausbrennen" (6) and "Reinigung" (14) the boiler
delivers no heat, so the BWK has to cover for it (solo mode), as with a fault.

MBPP publishes the HDG register 21 (retained) on ``pk/view/dashboard/state``;
the payload is JSON with ``raw_value`` (the register value).

Configuration from the environment (``.env``, same broker and credentials as
``mqtt_publisher.py``):

- ``MQTT_PK_STATE_TOPIC`` (default ``pk/view/dashboard/state``)
- ``MQTT_HOST``, ``MQTT_PORT``, ``MQTT_TLS``, ``MQTT_USER``, ``MQTT_PASSWORD``
- ``MQTT_PK_STATE_MAX_AGE_HOURS`` (default ``0`` = no limit): ignore a state
  older than this

Fail-safe: while the state is unknown (no message yet, no connection, paho missing) it never vetoes anything, so the behaviour is exactly the one
without this module. The message is retained, so the state is known right after
connecting.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from typing import Any, Optional

import control

logger = logging.getLogger(__name__)

# HDG register 21 "Anlage Zustand"
BURNOUT = 6
CLEANING = 14
NO_HEATING_STATES = frozenset({BURNOUT, CLEANING})

DEFAULT_TOPIC = 'pk/view/dashboard/state'


def _env_bool(name: str, default: bool) -> bool:
  value = os.getenv(name)
  if value is None or value.strip() == '':
    return default
  return value.strip().lower() in ('1', 'true', 'yes', 'on')


def parse_state(payload: Any) -> Optional[int]:
  """Register value from an MBPP payload, or None if it is not readable."""
  try:
    if isinstance(payload, (bytes, bytearray)):
      payload = payload.decode('utf-8')
    data = json.loads(payload) if isinstance(payload, str) else payload
    if isinstance(data, dict):
      data = data.get('raw_value', data.get('value'))
    if isinstance(data, bool) or data is None:
      return None
    return int(data)
  except (ValueError, TypeError, UnicodeDecodeError):
    return None


class PkState:
  def __init__(self, topic: str = DEFAULT_TOPIC, max_age_seconds: float = 0, clock=time.monotonic):
    self.topic = topic
    self.max_age_seconds = max_age_seconds
    self._clock = clock
    self._lock = threading.Lock()
    self._state: Optional[int] = None
    self._received_at: Optional[float] = None
    self.client: Any = None

  # State -------------------------------------------------------------------

  def update(self, state: Optional[int]) -> None:
    if state is None:
      return
    with self._lock:
      self._state = state
      self._received_at = self._clock()

  def state(self) -> Optional[int]:
    with self._lock:
      if self._state is None:
        return None
      if self.max_age_seconds and self._clock() - self._received_at > self.max_age_seconds:
        return None
      return self._state

  def is_not_heating(self) -> bool:
    """True while the boiler burns out or cleans itself; False if unknown."""
    return self.state() in NO_HEATING_STATES

  def is_unexpectedly_not_heating(self, pk_control: Any) -> bool:
    """Like is_not_heating(), but False if the PK was switched off on purpose
    (e.g. by PK on/off): it may then be started again with priority, so the
    BWK must not take over because of the burnout."""
    return pk_control != control.OFF and self.is_not_heating()

  # MQTT --------------------------------------------------------------------

  def _on_connect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
    if getattr(reason_code, 'is_failure', False):
      logger.error('PK state: MQTT connection refused: %s', reason_code)
      return
    client.subscribe(self.topic, qos=1)

  def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
    state = parse_state(message.payload)
    if state is None:
      logger.warning('PK state: unreadable payload on %s: %r', message.topic, message.payload)
      return
    self.update(state)

  def start(self, host: str, port: int, username: Optional[str] = None, password: Optional[str] = None,
            tls: bool = True, client: Any = None) -> None:
    if client is None:
      import paho.mqtt.client as mqtt
      client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                           client_id=f'return-mixin-pk-state-{socket.gethostname()}')
      if username:
        client.username_pw_set(username, password)
      if tls:
        client.tls_set()
      client.reconnect_delay_set(min_delay=1, max_delay=60)
    self.client = client
    client.on_connect = self._on_connect
    client.on_message = self._on_message
    client.connect_async(host, port, keepalive=60)
    client.loop_start()

  def stop(self) -> None:
    if self.client is not None:
      self.client.disconnect()
      self.client.loop_stop()


_instance: Optional[PkState] = None
_instance_lock = threading.Lock()


def get() -> Optional[PkState]:
  """Shared PkState connected from the environment; None if disabled or paho is missing."""
  global _instance
  with _instance_lock:
    if _instance is not None:
      return _instance
    # bwk_onoff is instantiated while web_api is still importing, i.e. before
    # feed_121517 / tww_11 call load_dotenv(): load the .env here, too.
    try:
      from dotenv import load_dotenv
      load_dotenv()
    except ImportError:
      pass
    try:
      instance = PkState(
        topic=os.getenv('MQTT_PK_STATE_TOPIC') or DEFAULT_TOPIC,
        max_age_seconds=float(os.getenv('MQTT_PK_STATE_MAX_AGE_HOURS') or 0) * 3600,
      )
      instance.start(
        host=os.getenv('MQTT_HOST') or 'mqtt.uferwerk.org',
        port=int(os.getenv('MQTT_PORT') or 8883),
        username=os.getenv('MQTT_USER'),
        password=os.getenv('MQTT_PASSWORD'),
        tls=_env_bool('MQTT_TLS', True),
      )
    except ImportError:
      logger.warning('paho-mqtt is not installed; PK state is not read via MQTT')
      return None
    except Exception:  # noqa: BLE001 - never prevent the control loop from starting
      logger.exception('PK state: could not start MQTT client')
      return None
    _instance = instance
    return _instance
