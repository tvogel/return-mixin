"""Publish diagnostics and parameters of the control modules via MQTT.

Topics (prefix ``MQTT_CTL_PREFIX``, default ``glt/ctl``):

- ``<prefix>/<module>/diag``    every control loop iteration, not retained
- ``<prefix>/<module>/params``  current parameters, retained
- ``<prefix>/status``           ``online`` / ``offline``, retained (Last Will)

Configuration from the environment (``.env``):

- ``MQTT_CTL_ENABLED`` (default ``true``)
- ``MQTT_HOST`` (default ``mqtt.uferwerk.org``), ``MQTT_PORT`` (default ``8883``)
- ``MQTT_TLS`` (default ``true``)
- ``MQTT_USER``, ``MQTT_PASSWORD``
- ``MQTT_CTL_PREFIX``, ``MQTT_CTL_CLIENT_ID`` (default ``return-mixin-ctl-<host>``)

Publishing never raises into the control loops: errors are logged and the
message is dropped. paho runs its own network thread (``loop_start``) because
several control loop threads publish concurrently.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class MqttPublisher:
    def __init__(
        self,
        host: str,
        port: int,
        username: Optional[str] = None,
        password: Optional[str] = None,
        tls: bool = True,
        prefix: str = "glt/ctl",
        client_id: Optional[str] = None,
        client: Any = None,
    ):
        self.host = host
        self.port = port
        self.prefix = prefix.strip("/")
        self.client_id = client_id or f"return-mixin-ctl-{socket.gethostname()}"
        self._parameters_provider: Optional[Callable[[], Dict[str, Any]]] = None
        self._lock = threading.Lock()
        self.client = client if client is not None else self._make_client(username, password, tls)
        self.client.will_set(self.status_topic, payload="offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    def _make_client(self, username: Optional[str], password: Optional[str], tls: bool) -> Any:
        import paho.mqtt.client as mqtt

        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id)
        if username:
            client.username_pw_set(username, password)
        if tls:
            client.tls_set()
        client.reconnect_delay_set(min_delay=1, max_delay=60)
        return client

    @classmethod
    def from_env(cls) -> Optional["MqttPublisher"]:
        """Publisher from the environment, or None if disabled or paho is missing."""
        if not _env_bool("MQTT_CTL_ENABLED", True):
            logger.info("MQTT publishing of control modules disabled (MQTT_CTL_ENABLED)")
            return None
        try:
            return cls(
                host=os.getenv("MQTT_HOST") or "mqtt.uferwerk.org",
                port=int(os.getenv("MQTT_PORT") or 8883),
                username=os.getenv("MQTT_USER"),
                password=os.getenv("MQTT_PASSWORD"),
                tls=_env_bool("MQTT_TLS", True),
                prefix=os.getenv("MQTT_CTL_PREFIX") or "glt/ctl",
                client_id=os.getenv("MQTT_CTL_CLIENT_ID") or None,
            )
        except ImportError:
            logger.warning("paho-mqtt is not installed; control modules are not published via MQTT")
            return None

    # Topics -----------------------------------------------------------------

    @property
    def status_topic(self) -> str:
        return f"{self.prefix}/status"

    def diag_topic(self, module: str) -> str:
        return f"{self.prefix}/{module}/diag"

    def params_topic(self, module: str) -> str:
        return f"{self.prefix}/{module}/params"

    # Lifecycle --------------------------------------------------------------

    def start(self, parameters_provider: Optional[Callable[[], Dict[str, Any]]] = None) -> None:
        """Connect in the background; ``parameters_provider`` returns {module: params}
        and is published (retained) after every (re)connect."""
        self._parameters_provider = parameters_provider
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

    def stop(self, timeout: float = 5.0) -> None:
        try:
            info = self.client.publish(self.status_topic, "offline", qos=1, retain=True)
            info.wait_for_publish(timeout)
        except Exception:  # noqa: BLE001 - not connected; the Last Will covers it
            pass
        self.client.disconnect()
        self.client.loop_stop()

    def _on_connect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        if getattr(reason_code, "is_failure", False):
            logger.error("MQTT connection refused: %s", reason_code)
            return
        logger.info("MQTT connected to %s:%s", self.host, self.port)
        client.publish(self.status_topic, "online", qos=1, retain=True)
        if self._parameters_provider is not None:
            try:
                parameters = self._parameters_provider()
            except Exception:  # noqa: BLE001
                logger.exception("Could not read parameters for MQTT")
                return
            for module, params in parameters.items():
                self.publish_parameters(module, params)

    def _on_disconnect(self, client: Any, userdata: Any, flags: Any = None, reason_code: Any = None, properties: Any = None) -> None:
        logger.warning("MQTT disconnected: %s", reason_code)

    # Publishing -------------------------------------------------------------

    def _publish(self, topic: str, payload: Any, retain: bool) -> None:
        try:
            body = json.dumps(payload, default=str, allow_nan=False)
        except ValueError:
            # NaN/inf are not valid JSON; publish them as null.
            body = json.dumps(_replace_non_finite(payload), default=str)
        try:
            self.client.publish(topic, body, qos=1, retain=retain)
        except Exception:  # noqa: BLE001 - never disturb the control loops
            logger.exception("MQTT publish to %s failed", topic)

    def publish_diagnostics(self, module: str, entry: Any) -> None:
        self._publish(self.diag_topic(module), entry, retain=False)

    def publish_parameters(self, module: str, params: Any) -> None:
        self._publish(self.params_topic(module), params, retain=True)


def _replace_non_finite(value: Any) -> Any:
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    if isinstance(value, dict):
        return {k: _replace_non_finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_replace_non_finite(v) for v in value]
    return value
