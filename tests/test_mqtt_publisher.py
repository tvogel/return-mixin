import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mqtt_publisher import MqttPublisher  # noqa: E402


class FakeInfo:
    def wait_for_publish(self, timeout=None):
        pass


class FakeClient:
    def __init__(self, fail=False):
        self.published = []
        self.will = None
        self.fail = fail
        self.started = False
        self.stopped = False

    def will_set(self, topic, payload=None, qos=0, retain=False):
        self.will = (topic, payload, qos, retain)

    def connect_async(self, host, port, keepalive=60):
        self.address = (host, port)

    def loop_start(self):
        self.started = True

    def loop_stop(self):
        self.stopped = True

    def disconnect(self):
        pass

    def publish(self, topic, payload, qos=0, retain=False):
        if self.fail:
            raise OSError("broker gone")
        self.published.append((topic, payload, qos, retain))
        return FakeInfo()


def make(client=None):
    return MqttPublisher("broker", 8883, prefix="glt/ctl", client_id="test", client=client or FakeClient())


class MqttPublisherTest(unittest.TestCase):
    def test_last_will_marks_the_service_offline(self):
        publisher = make()
        self.assertEqual(publisher.client.will, ("glt/ctl/status", "offline", 1, True))

    def test_diagnostics_are_not_retained_and_parameters_are(self):
        publisher = make()
        publisher.publish_diagnostics("return-mixin", {"dt": 5.0, "P": 0.1, "nested": {"x": 1}})
        publisher.publish_parameters("return-mixin", {"Kp": 0.1, "enabled": True})
        (diag, params) = publisher.client.published
        self.assertEqual(diag[0], "glt/ctl/return-mixin/diag")
        self.assertFalse(diag[3])
        self.assertEqual(json.loads(diag[1])["nested"], {"x": 1})
        self.assertEqual(params[0], "glt/ctl/return-mixin/params")
        self.assertTrue(params[3])

    def test_non_finite_numbers_become_null(self):
        publisher = make()
        publisher.publish_diagnostics("m", {"a": float("nan"), "b": [float("inf"), 1.0]})
        self.assertEqual(json.loads(publisher.client.published[0][1]), {"a": None, "b": [None, 1.0]})

    def test_publish_errors_never_reach_the_control_loop(self):
        publisher = make(FakeClient(fail=True))
        publisher.publish_diagnostics("m", {"a": 1})
        publisher.publish_parameters("m", {"a": 1})

    def test_connect_reports_online_and_republishes_all_parameters(self):
        publisher = make()
        publisher.start(lambda: {"a": {"x": 1}, "b": {"y": 2}})
        publisher._on_connect(publisher.client, None, None, 0)
        topics = [(t, r) for t, _, _, r in publisher.client.published]
        self.assertEqual(topics, [("glt/ctl/status", True), ("glt/ctl/a/params", True), ("glt/ctl/b/params", True)])

    def test_stop_reports_offline(self):
        publisher = make()
        publisher.stop()
        self.assertEqual(publisher.client.published[-1][:2], ("glt/ctl/status", "offline"))
        self.assertTrue(publisher.client.stopped)

    def test_from_env_can_be_disabled(self):
        with mock.patch.dict(os.environ, {"MQTT_CTL_ENABLED": "false"}):
            self.assertIsNone(MqttPublisher.from_env())


if __name__ == "__main__":
    unittest.main()
