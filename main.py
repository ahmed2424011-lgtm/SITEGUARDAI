# Raspberry Pi Pico W helmet monitor. Set Wi-Fi credentials on the Pico only.
WIFI_NAME = "YOUR_2_4_GHZ_WIFI_NAME"
WIFI_PASSWORD = "YOUR_WIFI_PASSWORD"
TOPIC = "SITEGUARDAI"
WORKER_ID = "W01"
SIMULATE_POSITION = True

import json
import math
import random
import network
from time import sleep_ms, ticks_ms, ticks_diff
from machine import Pin, I2C

SITE_WIDTH, SITE_HEIGHT = 20, 15
BOUNDARY = (10, 18, 7, 14)
DANGER_ZONE = (11, 17, 8, 13)
WARNING_ANGLE, DANGER_ANGLE, EXTREME_ANGLE = 15, 30, 45
WARNING_ROTATION, DANGER_ROTATION, EXTREME_ROTATION = 60, 150, 250
WARNING_ACCELERATION, DANGER_ACCELERATION, EXTREME_ACCELERATION = 0.25, 0.8, 1.5
ALERT_DELAY = 2000
STATUS_LEVEL = {"SAFE": 0, "WARNING": 1, "DANGER": 2, "EXTREME DANGER": 3}

i2c = I2C(0, scl=Pin(1), sda=Pin(0), freq=400000)
buzzer = Pin(15, Pin.OUT)
buzzer.off()
MPU_ADDR = 0x68

if MPU_ADDR not in i2c.scan():
    raise OSError("MPU6050 not detected; check I2C wiring.")


def write_reg(register, value):
    i2c.writeto_mem(MPU_ADDR, register, bytes([value]))


def read_data(register, length):
    return i2c.readfrom_mem(MPU_ADDR, register, length)


write_reg(0x6B, 0)
write_reg(0x1C, 0)
write_reg(0x1B, 0)
sleep_ms(100)


def signed_value(high, low):
    value = (high << 8) | low
    return value - 65536 if value >= 32768 else value


def read_mpu():
    data = read_data(0x3B, 14)
    ax = signed_value(data[0], data[1]) / 16384
    ay = signed_value(data[2], data[3]) / 16384
    az = signed_value(data[4], data[5]) / 16384
    gx = signed_value(data[8], data[9]) / 131
    gy = signed_value(data[10], data[11]) / 131
    gz = signed_value(data[12], data[13]) / 131
    acceleration = math.sqrt(ax * ax + ay * ay + az * az)
    rotation = math.sqrt(gx * gx + gy * gy + gz * gz)
    roll = math.degrees(math.atan2(ay, az))
    pitch = math.degrees(math.atan2(-ax, math.sqrt(ay * ay + az * az)))
    return ax, ay, az, gx, gy, gz, acceleration, rotation, roll, pitch


worker_x, worker_y = 3.0, 3.0


def inside_rectangle(x, y, rectangle):
    xmin, xmax, ymin, ymax = rectangle
    return xmin <= x <= xmax and ymin <= y <= ymax


def get_location_status():
    x, y = round(worker_x), round(worker_y)
    if inside_rectangle(x, y, DANGER_ZONE):
        return "DANGER"
    if inside_rectangle(x, y, BOUNDARY):
        return "WARNING"
    return "SAFE"


def update_position():
    global worker_x, worker_y
    worker_x = max(0, min(SITE_WIDTH, worker_x + random.uniform(-1.0, 1.0)))
    worker_y = max(0, min(SITE_HEIGHT, worker_y + random.uniform(-1.0, 1.0)))


def classify_motion(acceleration, rotation, roll, pitch):
    deviation = abs(acceleration - 1.0)
    tilt = max(abs(roll), abs(pitch))
    if (tilt > EXTREME_ANGLE or rotation > EXTREME_ROTATION
            or deviation > EXTREME_ACCELERATION):
        return "EXTREME DANGER"
    if (tilt > DANGER_ANGLE or rotation > DANGER_ROTATION
            or deviation > DANGER_ACCELERATION):
        return "DANGER"
    if (tilt > WARNING_ANGLE or rotation > WARNING_ROTATION
            or deviation > WARNING_ACCELERATION):
        return "WARNING"
    return "SAFE"


def final_status(motion_status, location_status):
    return max((motion_status, location_status), key=lambda status: STATUS_LEVEL[status])


active_status = "SAFE"
pending_status = None
pending_since = ticks_ms()


def update_alert_status(candidate):
    global active_status, pending_status, pending_since
    now = ticks_ms()
    if candidate == "EXTREME DANGER":
        active_status, pending_status = candidate, None
    elif candidate == "SAFE":
        active_status, pending_status = "SAFE", None
    else:
        if candidate != pending_status:
            pending_status, pending_since = candidate, now
        elif ticks_diff(now, pending_since) >= ALERT_DELAY:
            active_status, pending_status = candidate, None
    return active_status


last_buzzer_status = None
buzzer_phase = False
last_buzzer_change = ticks_ms()


def control_buzzer(status):
    global last_buzzer_status, buzzer_phase, last_buzzer_change
    now = ticks_ms()
    if status != last_buzzer_status:
        last_buzzer_status, buzzer_phase, last_buzzer_change = status, False, now
        buzzer.off()
    if status == "SAFE":
        buzzer.off()
        return False
    on_time, off_time = {
        "WARNING": (250, 750),
        "DANGER": (120, 120),
        "EXTREME DANGER": (50, 50)
    }[status]
    interval = on_time if buzzer_phase else off_time
    if ticks_diff(now, last_buzzer_change) >= interval:
        buzzer_phase = not buzzer_phase
        last_buzzer_change = now
        buzzer.value(1 if buzzer_phase else 0)
    return bool(buzzer_phase)


wlan = network.WLAN(network.STA_IF)
wlan.active(True)
mqtt_client = None
last_wifi_attempt = ticks_ms() - 5000
last_mqtt_attempt = ticks_ms() - 5000
last_position_update = ticks_ms()
last_report = ticks_ms()
last_publish = ticks_ms()
last_state = {}


def ensure_wifi():
    global last_wifi_attempt
    now = ticks_ms()
    if wlan.isconnected() or ticks_diff(now, last_wifi_attempt) < 5000:
        return
    last_wifi_attempt = now
    try:
        wlan.connect(WIFI_NAME, WIFI_PASSWORD)
        print("Connecting to Wi-Fi...")
    except OSError as error:
        print("Wi-Fi connection error:", error)


def ensure_mqtt():
    global mqtt_client, last_mqtt_attempt
    now = ticks_ms()
    if (mqtt_client is not None or not wlan.isconnected()
            or ticks_diff(now, last_mqtt_attempt) < 5000):
        return
    last_mqtt_attempt = now
    try:
        try:
            from umqtt.simple import MQTTClient
        except ImportError:
            import mip
            mip.install("umqtt.simple")
            from umqtt.simple import MQTTClient
        mqtt_client = MQTTClient("helmet-" + WORKER_ID, "broker.hivemq.com", keepalive=60)
        mqtt_client.connect()
        print("MQTT connected; publishing to", TOPIC)
    except (OSError, ImportError) as error:
        print("MQTT connection error:", error)
        mqtt_client = None


print("Helmet monitor starting. Stand still while the sensor initializes.")
while True:
    now = ticks_ms()
    ensure_wifi()
    if not wlan.isconnected() and mqtt_client is not None:
        mqtt_client = None
        print("Wi-Fi disconnected; waiting to reconnect.")
    ensure_mqtt()

    try:
        ax, ay, az, gx, gy, gz, acc, rot, roll, pitch = read_mpu()
        if ticks_diff(now, last_position_update) >= 2000:
            update_position()
            last_position_update = now

        motion = classify_motion(acc, rot, roll, pitch)
        location = get_location_status() if SIMULATE_POSITION else "SAFE"
        candidate = final_status(motion, location)
        status = update_alert_status(candidate)
        buzzer_on = control_buzzer(status)
        countdown = None
        if pending_status is not None:
            countdown = max(0, ALERT_DELAY - ticks_diff(now, pending_since)) / 1000

        last_state = {
            "id": WORKER_ID,
            "fault": False,
            "ax": round(ax, 3), "ay": round(ay, 3), "az": round(az, 3),
            "gx": round(gx, 2), "gy": round(gy, 2), "gz": round(gz, 2),
            "acc": round(acc, 2), "rot": round(rot, 2),
            "roll": round(roll, 2), "pitch": round(pitch, 2),
            "motion": motion, "location": location,
            "candidate": candidate, "status": status,
            "alarm": STATUS_LEVEL[status],
            "countdown": round(countdown, 1) if countdown is not None else None,
            "x": round(worker_x, 1), "y": round(worker_y, 1),
            "sim": SIMULATE_POSITION, "buzzer": buzzer_on
        }
    except OSError as error:
        buzzer.off()
        last_state = {"id": WORKER_ID, "fault": True, "error": str(error)}
        print("Sensor read error:", error)

    if mqtt_client is not None and ticks_diff(now, last_publish) >= 500:
        try:
            mqtt_client.publish(TOPIC, json.dumps(last_state))
            last_publish = now
        except OSError as error:
            print("MQTT publish error; reconnecting:", error)
            mqtt_client = None

    if ticks_diff(now, last_report) >= 500:
        if last_state.get("fault"):
            print("SENSOR FAULT:", last_state.get("error", "unknown error"))
        else:
            print("Status:", last_state["status"],
                  "| tilt roll/pitch:", last_state["roll"], last_state["pitch"],
                  "| rot:", last_state["rot"], "| acc:", last_state["acc"],
                  "| position:", last_state["x"], last_state["y"])
        last_report = now

    sleep_ms(50)
