# GuardAI

A live construction helmet safety monitoring dashboard.

The dashboard connects to the HiveMQ public MQTT broker over WebSockets and subscribes to the `SITEGUARDAI` topic.

## Raspberry Pi Pico W

1. In `main.py`, set `WIFI_NAME` and `WIFI_PASSWORD` to your 2.4 GHz Wi-Fi credentials. Keep real credentials off GitHub.
2. Copy `main.py` to the Pico W as its `main.py` and restart the board. It reads an MPU6050 on I2C0 (SDA GP0, SCL GP1) and drives the buzzer on GP15.
3. Keep the website open. The Pico publishes readings to `broker.hivemq.com` on the `SITEGUARDAI` topic; the dashboard subscribes to that same topic.

The dashboard displays every field in each incoming JSON message, including accelerometer and gyroscope axes, acceleration/rotation magnitudes, roll/pitch, motion and location assessments, candidate/active alert, countdown, buzzer state, and simulated worker position.

The public broker is for testing only: messages are not private or authenticated. Use a private, authenticated MQTT broker for real deployments.
