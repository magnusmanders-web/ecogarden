"""Doubt: a message that json cannot convert still ends paho's network thread.

The type check added to _on_message only runs after json.loads() succeeds.
json.loads() also raises errors that are not JSONDecodeError: a plain
ValueError for an integer over Python's digit limit, and RecursionError for
very deep nesting. paho re-raises them in its network thread, which now also
owns every reconnect, so MQTT stays down until a manual restart.
"""

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mqtt_client import MQTTClient  # noqa: E402


@pytest.mark.parametrize(
    "raw",
    [
        b"1" * 5000,
        b'{"water_temperature": ' + b"1" * 5000 + b"}",
        b"[" * 200000,
    ],
    ids=["huge-integer", "huge-integer-in-object", "deep-nesting"],
)
def test_unconvertible_payload_does_not_raise_into_network_thread(raw):
    """The changed code promises it (comment in _on_message: "An exception
    here would end paho's network thread for good"), and the task asks that
    everything MQTT keeps coming back without a manual restart.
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
