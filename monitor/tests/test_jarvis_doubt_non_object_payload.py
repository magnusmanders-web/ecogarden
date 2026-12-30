"""Doubt: one odd message can still leave MQTT dead until a manual restart.

The first connection and all retries now live in paho's network thread. paho
re-raises exceptions from on_message in that thread (suppress_exceptions is
off by default), which ends it, and nothing starts it again. Valid JSON that
is not an object makes `"water_temperature" in payload` raise TypeError.
"""

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mqtt_client import MQTTClient  # noqa: E402


@pytest.mark.parametrize("raw", [b"21.5", b"0", b"null", b"true"])
def test_non_object_json_does_not_raise_into_network_thread(raw):
    """Task: everything MQTT must keep coming back by itself, without a
    manual restart. A retained message like this is delivered right after
    every subscribe.
    """
    client = MQTTClient({"mqtt": {
        "broker": "broker.invalid",
        "port": 1883,
        "ecogarden_topic": "t/sensors",
        "publish_topic": "t/monitor",
    }})
    message = types.SimpleNamespace(topic="t/sensors", payload=raw)

    client.client.on_message(client.client, None, message)  # must not raise

    assert client.get_latest_sensor_data() == {"temp_c": None}
