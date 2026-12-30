"""Doubt: an empty broker address now takes the whole monitor down.

app.main() calls MQTTClient.start() before the web server is started, so an
exception from start() means the plant page never opens.
"""

import os
import socket
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mqtt_client import MQTTClient  # noqa: E402


def _refuse(*args, **kwargs):
    raise ConnectionRefusedError("no network in tests")


@pytest.mark.parametrize("broker", ["", None], ids=["empty-string", "yaml-blank"])
def test_start_survives_empty_broker(monkeypatch, broker):
    """Task: the plant page must open even without a reachable broker.

    Before the change this was logged and the monitor ran on without MQTT
    ("Monitor will run without MQTT sensor data"); that must still work.
    `broker:` left blank in config.yaml loads as None.
    """
    monkeypatch.setattr(socket, "create_connection", _refuse)
    client = MQTTClient({"mqtt": {
        "broker": broker,
        "port": 1883,
        "ecogarden_topic": "t/sensors",
        "publish_topic": "t/monitor",
    }})
    try:
        client.start()  # must not raise
        assert not client.is_connected()
    finally:
        client.stop()
