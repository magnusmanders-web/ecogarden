"""Acceptance tests: MQTT must come back by itself after a power cut.

No sockets are opened. paho's ``mqtt.Client`` is replaced by a stand-in that
follows paho's public behaviour, talking to an in-memory broker:

* connect()/reconnect() try once, in the caller's thread, and raise on failure
* connect_async() only remembers the address
* loop_start() runs a thread that connects and keeps retrying
"""

import errno
import io
import json
import os
import socket
import sys
import threading
import time
import types
import urllib.request

import paho.mqtt.client as paho_client
import pytest

MONITOR_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MONITOR_DIR)

from mqtt_client import MQTTClient  # noqa: E402

SENSOR_TOPIC = "ecogarden/test/sensors"
PUBLISH_TOPIC = "ecogarden/test/monitor"
TIMEOUT = 5  # upper bound only; every wait returns as soon as it is satisfied
TICK = 0.01
_real_sleep = time.sleep


def wait_until(condition, timeout=TIMEOUT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        _real_sleep(TICK)
    return bool(condition())


class FakeBroker:
    """In-memory broker. It starts out down."""

    def __init__(self):
        self.is_up = False
        self.boot_errors = []  # raised by the next connection attempts
        self.hang = None  # an Event: attempts get no answer until it is set
        self.clients = []
        self.subscriptions = []
        self.published = []
        self.accepted = 0

    def up(self):
        self.is_up = True

    def accept(self):
        if self.hang is not None:
            self.hang.wait(TIMEOUT)
            raise socket.timeout("timed out")
        if self.boot_errors:
            raise self.boot_errors.pop(0)
        if not self.is_up:
            raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        self.accepted += 1

    def send(self, payload):
        message = types.SimpleNamespace(
            topic=SENSOR_TOPIC,
            payload=json.dumps(payload).encode(),
            qos=0,
            retain=False,
        )
        for client in self.clients:
            if client.linked and SENSOR_TOPIC in client.topics:
                client.inbox.append(message)

    def drop_clients(self):
        for client in self.clients:
            if client.linked:
                client.drop_requested = True


class FakePahoClient:
    """Stand-in for paho.mqtt.client.Client."""

    def __init__(self, broker):
        self.broker = broker
        self.on_connect = None
        self.on_connect_fail = None
        self.on_disconnect = None
        self.on_message = None
        self.address = None
        self.userdata = None
        self.linked = False
        self.connack_pending = False
        self.drop_requested = False
        self.closing = False
        self.topics = set()
        self.inbox = []
        self._stop = threading.Event()
        self._thread = None
        broker.clients.append(self)

    # Settings that do not matter to the stand-in.
    def reconnect_delay_set(self, *args, **kwargs):
        pass

    def enable_logger(self, *args, **kwargs):
        pass

    def username_pw_set(self, *args, **kwargs):
        pass

    def will_set(self, *args, **kwargs):
        pass

    def user_data_set(self, userdata):
        self.userdata = userdata

    def connect_async(self, host, port=1883, *args, **kwargs):
        self.address = (host, port)
        self.closing = False

    def connect(self, host, port=1883, *args, **kwargs):
        self.connect_async(host, port)
        return self.reconnect()

    def reconnect(self):
        self.linked = False
        self.broker.accept()
        self.topics = set()
        self.linked = True
        self.connack_pending = True
        return 0

    def is_connected(self):
        return self.linked and not self.connack_pending

    def subscribe(self, topic, *args, **kwargs):
        if not self.linked:
            return (4, None)
        self.topics.add(topic)
        self.broker.subscriptions.append(topic)
        return (0, len(self.broker.subscriptions))

    def publish(self, topic, payload=None, *args, **kwargs):
        rc = 0 if self.linked else 4
        if self.linked:
            self.broker.published.append((topic, payload))
        return types.SimpleNamespace(
            rc=rc,
            mid=len(self.broker.published),
            wait_for_publish=lambda *a, **k: None,
            is_published=lambda: rc == 0,
        )

    def _closed(self, rc):
        self.linked = False
        self.connack_pending = False
        self.drop_requested = False
        if self.on_disconnect:
            self.on_disconnect(self, self.userdata, None, rc, None)

    def disconnect(self, *args, **kwargs):
        self.closing = True
        if self.linked:
            self._closed(0)
        return 0

    def loop(self, timeout=1.0):
        if self.drop_requested:
            self._closed(1)
        if not self.linked:
            _real_sleep(TICK)
            return 7
        if self.connack_pending:
            self.connack_pending = False
            if self.on_connect:
                self.on_connect(self, self.userdata, {}, 0, None)
        while self.inbox:
            message = self.inbox.pop(0)
            if self.on_message:
                self.on_message(self, self.userdata, message)
        _real_sleep(TICK)
        return 0

    def loop_forever(self, timeout=1.0, retry_first_connection=False):
        first = not self.linked
        while not self._stop.is_set() and not self.closing:
            if not self.linked and self.address:
                try:
                    self.reconnect()
                except OSError:
                    if first and not retry_first_connection:
                        raise
                    if self.on_connect_fail:
                        self.on_connect_fail(self, self.userdata)
                    _real_sleep(TICK)
                    continue
            first = False
            self.loop()
        return 0

    def loop_start(self):
        if self._thread is not None:
            return 3
        self._stop.clear()
        self._thread = threading.Thread(
            target=self.loop_forever,
            kwargs={"retry_first_connection": True},
            daemon=True,
        )
        self._thread.start()
        return 0

    def loop_stop(self, *args, **kwargs):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(TIMEOUT)
        self._thread = None
        return 0


@pytest.fixture
def broker(monkeypatch):
    fake = FakeBroker()
    monkeypatch.setattr(
        paho_client, "Client", lambda *args, **kwargs: FakePahoClient(fake)
    )
    # Fast-forward retry delays and the minutes-long heartbeat interval.
    monkeypatch.setattr(time, "sleep", lambda s: _real_sleep(min(s, 0.05)))
    yield fake
    if fake.hang is not None:
        fake.hang.set()
    for client in fake.clients:
        client.closing = True
        client.loop_stop()


@pytest.fixture
def make_client(broker):
    clients = []

    def make():
        client = MQTTClient({
            "mqtt": {
                "broker": "broker.invalid",
                "port": 1883,
                "ecogarden_topic": SENSOR_TOPIC,
                "publish_topic": PUBLISH_TOPIC,
            }
        })
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.stop()


def start_while_broker_down(client, broker):
    client.start()
    _real_sleep(0.1)  # let any background first attempt be refused
    assert not client.is_connected()
    broker.up()


def assert_online(client, broker):
    assert wait_until(
        lambda: client.is_connected() and SENSOR_TOPIC in broker.subscriptions
    ), "client never connected and subscribed by itself"


def test_connects_and_receives_data_when_broker_appears_after_start(
    broker, make_client
):
    client = make_client()
    start_while_broker_down(client, broker)
    assert_online(client, broker)

    broker.send({"water_temperature": 21.5, "lux": 300})

    assert wait_until(lambda: client.get_latest_sensor_data().get("lux") == 300)
    assert client.get_latest_sensor_data()["temp_c"] == 21.5


def test_analysis_is_published_after_late_broker(broker, make_client):
    client = make_client()
    start_while_broker_down(client, broker)
    assert_online(client, broker)

    client.publish_analysis(
        {"overall_health": 4, "plants": [], "alerts": []},
        [{"name": "Basil", "planted_date": "2026-01-01"}],
    )

    assert wait_until(lambda: any(t == PUBLISH_TOPIC for t, _ in broker.published))
    payload = json.loads(dict(broker.published)[PUBLISH_TOPIC])
    assert payload["overall_health"] == 4
    assert payload["plant_count"] == 1


def test_heartbeat_runs_after_late_broker(broker, make_client):
    client = make_client()
    start_while_broker_down(client, broker)
    assert_online(client, broker)

    heartbeat = PUBLISH_TOPIC + "/heartbeat"
    assert wait_until(lambda: any(t == heartbeat for t, _ in broker.published))


@pytest.mark.parametrize(
    "boot_error",
    [OSError(errno.ENETUNREACH, "Network is unreachable"), socket.timeout("timed out")],
    ids=["network-not-up-yet", "connect-timeout"],
)
def test_recovers_from_other_boot_time_errors(broker, make_client, boot_error):
    broker.up()
    broker.boot_errors.append(boot_error)
    client = make_client()
    client.start()

    assert_online(client, broker)


def test_start_does_not_block_while_broker_does_not_answer(broker, make_client):
    broker.hang = threading.Event()
    client = make_client()
    returned = threading.Event()

    def start():
        client.start()
        returned.set()

    starter = threading.Thread(target=start, daemon=True)
    starter.start()
    try:
        assert returned.wait(1), "start() blocked on the unanswered connection"
    finally:
        broker.hang.set()
        starter.join(TIMEOUT)


def test_plant_page_opens_while_broker_is_down(broker, make_client, monkeypatch):
    from web import create_app

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *args, **kwargs: io.BytesIO(b'{"value": 19.5}'),
    )
    client = make_client()
    client.start()
    app = create_app(
        {
            "ecogarden": {"device_ip": "device.invalid"},
            "plants": [{
                "name": "Basil",
                "species": "basil",
                "position": "left",
                "planted_date": "2026-01-01",
            }],
            "storage": {
                "analysis_dir": os.path.join(MONITOR_DIR, "tests", "no-analysis"),
            },
        },
        {"mqtt_client": client},
    )
    web = app.test_client()

    assert web.get("/").status_code == 200
    response = web.get("/api/status")
    assert response.status_code == 200
    data = response.get_json()
    assert data["mqtt_connected"] is False
    assert data["sensors"]["temp_c"] == 19.5
    assert [p["name"] for p in data["plants"]] == ["Basil"]


def test_broker_up_at_start_still_works(broker, make_client):
    broker.up()
    client = make_client()
    client.start()
    assert_online(client, broker)

    broker.send({"temperature": 18.0})

    assert wait_until(lambda: client.get_latest_sensor_data()["temp_c"] == 18.0)


def test_reconnects_and_resubscribes_after_broker_drops_connection(
    broker, make_client
):
    broker.up()
    client = make_client()
    client.start()
    assert_online(client, broker)

    broker.drop_clients()

    assert wait_until(lambda: len(broker.subscriptions) >= 2)
    assert wait_until(client.is_connected)


def test_stop_while_broker_is_down_ends_the_retrying(broker, make_client):
    client = make_client()
    client.start()
    _real_sleep(0.1)

    client.stop()
    broker.up()

    assert not wait_until(lambda: broker.accepted > 0, timeout=0.5)
    assert not client.is_connected()
