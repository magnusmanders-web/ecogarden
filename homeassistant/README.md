# Home Assistant + Grafana Setup for EcoGarden

This folder contains the Home Assistant configuration for monitoring and controlling the EcoGarden.

## Quick Start

```bash
cd homeassistant
cp .env.example .env   # then put your own values in it
docker compose up -d
```

## Services

| Service | URL | Default Login |
|---------|-----|---------------|
| Home Assistant | http://localhost:8123 | (create on first run) |
| Grafana | http://localhost:3000 | admin / from `.env` |
| InfluxDB | http://localhost:8086 | admin / from `.env` |

## Features

### Automations
- **Grow light schedule**: ON at 06:00, OFF at 22:00 (16 hours for optimal plant growth)
- **Fish feeding**: 08:00 and 18:00 daily
- **Temperature alerts**: Warning if water < 18°C or > 28°C
- **Low light warning**: Alert if light level drops below 10% for 30 minutes

### Grafana Dashboard
- Water temperature over time with safe zone thresholds
- Light level monitoring
- Current gauges for temperature and light
- Grow light status

## Configuration

### EcoGarden Device
The EcoGarden ESP8266 device should be at `192.168.1.196`. Update `config/configuration.yaml` if your device has a different IP.

### Timezone
Set to `Europe/Stockholm`. Change in `config/configuration.yaml` if needed.

## Security Note
No password or token is kept in this repository. Put your own in `.env` (see `.env.example`) and the InfluxDB
token also in `config/secrets.yaml` as `influxdb_token`. Both files are ignored by git. The values that stood here
before 2026-12-30 have been replaced and no longer work.

## File Structure
```
homeassistant/
├── docker-compose.yml      # Container definitions
├── config/
│   ├── configuration.yaml  # Home Assistant config
│   └── automations.yaml    # Automation rules
└── grafana/
    └── provisioning/
        ├── datasources/    # InfluxDB connection
        └── dashboards/     # EcoGarden dashboard
```
