import json
import logging
import threading
import time

import paho.mqtt.client as mqtt

log = logging.getLogger(__name__)


class MQTTClient:
    """MQTT client for EcoGarden sensor data and monitor events."""

    def __init__(self, config):
        self.config = config
        self.broker = config["mqtt"]["broker"]
        self.port = config["mqtt"]["port"]
        self.ecogarden_topic = config["mqtt"]["ecogarden_topic"]
        self.publish_topic = config["mqtt"]["publish_topic"]

        self._sensor_data = {"temp_c": None}
        self._lock = threading.Lock()
        self._connected = False

        self.client = mqtt.Client(
            client_id="ecogarden-monitor",
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        )
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        if rc == 0:
            log.info("Connected to MQTT broker %s:%d", self.broker, self.port)
            self._connected = True
            client.subscribe(self.ecogarden_topic)
            log.info("Subscribed to %s", self.ecogarden_topic)
        else:
            log.error("MQTT connection failed with code %s", rc)

    def _on_disconnect(self, client, userdata, flags, rc, properties=None):
        self._connected = False
        if rc != 0:
            log.warning("Unexpected MQTT disconnect (rc=%s), will reconnect", rc)

    def _on_message(self, client, userdata, msg):
        # An exception here would end paho's network thread for good.
        try:
            payload = json.loads(msg.payload.decode())
        except (ValueError, RecursionError):
            # ValueError covers bad JSON, bad UTF-8 and integers too long to
            # convert; RecursionError is nesting too deep to parse.
            return
        if not isinstance(payload, dict):
            return

        with self._lock:
            if "water_temperature" in payload:
                self._sensor_data["temp_c"] = payload["water_temperature"]
            elif "temperature" in payload:
                self._sensor_data["temp_c"] = payload["temperature"]
            elif "temp" in payload:
                self._sensor_data["temp_c"] = payload["temp"]
            if "lux" in payload:
                self._sensor_data["lux"] = payload["lux"]

    def start(self):
        """Connect to broker and start the network loop in a background thread."""
        self.client.on_connect_fail = lambda client, userdata: log.warning(
            "MQTT broker %s:%d unreachable, will retry", self.broker, self.port
        )
        # connect_async + loop_start: paho's thread makes the first connection
        # too, and retries it, so a broker that is late after boot is picked up.
        try:
            self.client.connect_async(self.broker, self.port, keepalive=60)
        except (TypeError, ValueError) as e:
            # Unusable broker or port in config.yaml: retrying cannot help.
            log.error("Invalid MQTT broker or port: %s", e)
            log.info("Monitor will run without MQTT sensor data")
            return
        self.client.loop_start()
        log.info("MQTT client started")

        # Start heartbeat thread
        thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        thread.start()

    def stop(self):
        """Disconnect from broker."""
        self.client.loop_stop()
        self.client.disconnect()

    def get_latest_sensor_data(self):
        """Return a copy of the latest sensor readings."""
        with self._lock:
            return dict(self._sensor_data)

    def is_connected(self):
        return self._connected

    def publish_analysis(self, analysis, plants):
        """Publish analysis results to MQTT."""
        if not self._connected:
            return

        # Find plant closest to harvest
        next_harvest = None
        min_days = float("inf")
        for p in analysis.get("plants", []):
            days = p.get("days_to_harvest")
            if isinstance(days, (int, float)) and days < min_days:
                min_days = days
                next_harvest = f"{p['name']} (~{int(days)} days)"
            elif isinstance(days, str) and "ready" in days.lower():
                next_harvest = f"{p['name']} (ready now!)"
                min_days = 0

        payload = {
            "plant_count": len(plants),
            "overall_health": analysis.get("overall_health", 0),
            "days_since_planted": None,
            "next_harvest": next_harvest or "unknown",
            "alerts": analysis.get("alerts", []),
        }

        # Calculate days since earliest planting
        from knowledge import get_plant_age
        ages = [get_plant_age(p["planted_date"]) for p in plants]
        if ages:
            payload["days_since_planted"] = max(ages)

        try:
            self.client.publish(
                self.publish_topic,
                json.dumps(payload),
                retain=True,
            )
            log.info("Published analysis to MQTT")
        except Exception as e:
            log.error("Failed to publish analysis: %s", e)

    def _heartbeat_loop(self):
        """Publish heartbeat every 5 minutes."""
        while True:
            time.sleep(300)
            if self._connected:
                try:
                    self.client.publish(
                        self.publish_topic + "/heartbeat",
                        json.dumps({"status": "online", "timestamp": time.time()}),
                    )
                except Exception:
                    pass
