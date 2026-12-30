"""Doubt: an unusable port value now takes the whole monitor down.

paho's connect_async() validates the port in the caller's thread: 0 raises
ValueError, while a blank or quoted value raises TypeError. app.main() calls
start() before the web server, so any of these stops the plant page.
"""

import os
import socket
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mqtt_client import MQTTClient  # noqa: E402


def _refuse(*args, **kwargs):
    raise ConnectionRefusedError("no network in tests")


@pytest.mark.parametrize(
    "port", [0, None, "1883"], ids=["zero", "yaml-blank", "quoted"]
)
def test_start_survives_unusable_port(monkeypatch, port):
    """What worked before must still work: a failing MQTT setup was logged
    and the monitor (and so the plant page) started anyway.
    """
    monkeypatch.setattr(socket, "create_connection", _refuse)
    client = MQTTClient({"mqtt": {
        "broker": "broker.invalid",
        "port": port,
        "ecogarden_topic": "t/sensors",
        "publish_topic": "t/monitor",
    }})
    try:
        client.start()  # must not raise
        assert not client.is_connected()
    finally:
        client.stop()
