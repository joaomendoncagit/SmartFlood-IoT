import RPi.GPIO as GPIO
import time
import os
import cv2
import json
import ssl
import requests
import paho.mqtt.client as mqtt
from datetime import datetime

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

# -------------------------------------------------------------
# GPIO setup

TRIG = 7
ECHO = 24
SERVO = 9

GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

GPIO.setup(TRIG, GPIO.OUT)
GPIO.setup(ECHO, GPIO.IN)
GPIO.setup(SERVO, GPIO.OUT)

GPIO.output(TRIG, False)

pwm = GPIO.PWM(SERVO, 50)
pwm.start(0)

# -------------------------------------------------------------
# Main settings

OPEN_ANGLE = 160
CLOSED_ANGLE = 0

OPEN_BELOW_CM = 8
CLOSE_ABOVE_CM = 9

LOOP_DELAY = 1.0
CANCEL_WINDOW_SECONDS = 15

CAMERA_INDEX = 0
PHOTO_DIR = "dam_photos"

LOG_DIR = "logs"
MEASUREMENTS_LOG_FILE = os.path.join(LOG_DIR, "measurements.jsonl")
EVENTS_LOG_FILE = os.path.join(LOG_DIR, "events.jsonl")

os.makedirs(PHOTO_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# -------------------------------------------------------------
# AWS IoT settings

AWS_ENDPOINT = "a2gfeurc0w7f40-ats.iot.eu-west-2.amazonaws.com"
AWS_CLIENT_ID = "smartflood-dam-controller-001"

AWS_TOPIC_MEASUREMENTS = "smartflood/dam-controller-001/measurements"
AWS_TOPIC_EVENTS = "smartflood/dam-controller-001/events"

AWS_CERT_PATH = "aws_certs/device.pem.crt"
AWS_KEY_PATH = "aws_certs/private.pem.key"
AWS_CA_PATH = "aws_certs/AmazonRootCA1.pem"

IMPORTANT_EVENT_TYPES = {
    "system_start",
    "system_stop",
    "water_crossed_high_limit",
    "gate_opened",
    "gate_open_cancelled",
    "gate_closed",
    "camera_error",
    "sensor_error",
}

aws_connected = False

aws_client = mqtt.Client(client_id=AWS_CLIENT_ID)

aws_client.tls_set(
    ca_certs=AWS_CA_PATH,
    certfile=AWS_CERT_PATH,
    keyfile=AWS_KEY_PATH,
    tls_version=ssl.PROTOCOL_TLSv1_2
)

def on_aws_connect(client, userdata, flags, rc):
    global aws_connected

    if rc == 0:
        aws_connected = True
        print("Connected to AWS IoT")
    else:
        aws_connected = False
        print(f"AWS IoT connection failed. Code: {rc}")

aws_client.on_connect = on_aws_connect

def connect_aws():
    try:
        print("Connecting to AWS IoT...")
        aws_client.connect(AWS_ENDPOINT, 8883)
        aws_client.loop_start()
    except Exception as e:
        print(f"AWS connection error: {e}")

# -------------------------------------------------------------
# Payload builders

def now_iso():
    return datetime.now().astimezone().isoformat()

def make_measurement_payload(distance_cm, gate_open):
    return {
        "schema": "saref4watr-inspired",
        "record_type": "measurement",
        "timestamp": now_iso(),
        "device_id": AWS_CLIENT_ID,
        "system": "smartflood",
        "feature_of_interest": "water_body",
        "observed_property": "water_level_distance",
        "measurement": {
            "value": distance_cm,
            "unit": "cm"
        },
        "actuator_state": {
            "actuator": "dam_gate",
            "gate": "open" if gate_open else "closed",
            "angle_degrees": OPEN_ANGLE if gate_open else CLOSED_ANGLE
        },
        "thresholds": {
            "open_below_cm": OPEN_BELOW_CM,
            "close_above_cm": CLOSE_ABOVE_CM
        }
    }

def make_event_payload(event_type, data, severity="info"):
    return {
        "schema": "saref4watr-inspired",
        "record_type": "event",
        "event_type": event_type,
        "severity": severity,
        "timestamp": now_iso(),
        "device_id": AWS_CLIENT_ID,
        "system": "smartflood",
        "data": data
    }

def get_event_severity(event_type):
    if event_type in {"camera_error", "sensor_error"}:
        return "error"

    if event_type in {
        "water_crossed_high_limit",
        "gate_opened",
        "gate_open_cancelled"
    }:
        return "warning"

    return "info"

# -------------------------------------------------------------
# Local logging

def write_jsonl(path, record):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

def log_measurement(payload):
    write_jsonl(MEASUREMENTS_LOG_FILE, payload)

def log_event(payload):
    write_jsonl(EVENTS_LOG_FILE, payload)

# -------------------------------------------------------------
# AWS publishing

def send_measurement_to_aws(distance_cm, gate_open):
    payload = make_measurement_payload(distance_cm, gate_open)

    log_measurement(payload)

    if not aws_connected:
        print("AWS is not connected. Measurement saved locally only.")
        return False

    try:
        result = aws_client.publish(AWS_TOPIC_MEASUREMENTS, json.dumps(payload))
        result.wait_for_publish(timeout=5)

        print("Sent measurement to AWS")
        return True

    except Exception as e:
        print(f"AWS measurement publish error: {e}")
        return False

def send_important_event_to_aws(event_type, data):
    if event_type not in IMPORTANT_EVENT_TYPES:
        print(f"Not sending local-only event to AWS: {event_type}")
        return False

    severity = get_event_severity(event_type)
    payload = make_event_payload(event_type, data, severity)

    log_event(payload)

    if not aws_connected:
        print("AWS is not connected. Event saved locally only.")
        return False

    try:
        result = aws_client.publish(AWS_TOPIC_EVENTS, json.dumps(payload))
        result.wait_for_publish(timeout=5)

        print(f"Sent important event to AWS: {event_type}")
        return True

    except Exception as e:
        print(f"AWS event publish error: {e}")
        return False

def publish_event(event_type, data, telegram_message=None):
    send_important_event_to_aws(event_type, data)

    if telegram_message:
        send_telegram_message(telegram_message)

# -------------------------------------------------------------
# Telegram

def telegram_api_url(method):
    return f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"

def send_telegram_message(message):
    try:
        response = requests.post(
            telegram_api_url("sendMessage"),
            data={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": message
            },
            timeout=10
        )

        print("Telegram message status:", response.status_code)
        return response.status_code == 200

    except Exception as e:
        print(f"Telegram message error: {e}")
        return False

def send_telegram_photo(photo_path, caption):
    if photo_path is None:
        return False

    if not os.path.exists(photo_path):
        print(f"Photo does not exist: {photo_path}")
        return False

    try:
        with open(photo_path, "rb") as photo:
            response = requests.post(
                telegram_api_url("sendPhoto"),
                data={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "caption": caption
                },
                files={
                    "photo": photo
                },
                timeout=20
            )

        print("Telegram photo status:", response.status_code)
        return response.status_code == 200

    except Exception as e:
        print(f"Telegram photo error: {e}")
        return False

def get_telegram_updates(offset=None):
    try:
        params = {"timeout": 5}

        if offset is not None:
            params["offset"] = offset

        response = requests.get(
            telegram_api_url("getUpdates"),
            params=params,
            timeout=10
        )

        if response.status_code != 200:
            print("getUpdates error:", response.text)
            return []

        data = response.json()
        return data.get("result", [])

    except Exception as e:
        print(f"getUpdates exception: {e}")
        return []

def get_latest_update_id():
    updates = get_telegram_updates()

    if not updates:
        return None

    return updates[-1]["update_id"]

def wait_for_cancel(seconds):
    print(f"Waiting {seconds} seconds for /cancel...")

    last_update_id = get_latest_update_id()
    offset = last_update_id + 1 if last_update_id is not None else None

    start_time = time.time()

    while time.time() - start_time < seconds:
        updates = get_telegram_updates(offset=offset)

        for update in updates:
            offset = update["update_id"] + 1

            message = update.get("message", {})
            text = message.get("text", "").strip().lower()
            chat_id = str(message.get("chat", {}).get("id", ""))

            print("Received Telegram text:", text)

            if chat_id == str(TELEGRAM_CHAT_ID) and text == "/cancel":
                print("User cancelled action via Telegram")
                send_telegram_message("Ação cancelada. A comporta não será aberta.")
                return True

        time.sleep(1)

    return False

# -------------------------------------------------------------
# Camera

def take_picture(reason, distance_cm):
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = os.path.join(
        PHOTO_DIR,
        f"{timestamp}_{reason}_{distance_cm:.2f}cm.jpg"
    )

    camera = cv2.VideoCapture(CAMERA_INDEX)

    if not camera.isOpened():
        print("ERROR: Could not open USB camera")

        publish_event("camera_error", {
            "reason": reason,
            "distance_cm": distance_cm,
            "message": "Could not open USB camera"
        })

        return None

    time.sleep(0.5)

    success, frame = camera.read()
    camera.release()

    if not success:
        print("ERROR: Could not capture image")

        publish_event("camera_error", {
            "reason": reason,
            "distance_cm": distance_cm,
            "message": "Could not capture image"
        })

        return None

    saved = cv2.imwrite(filename, frame)

    if not saved:
        print("ERROR: Could not save image")

        publish_event("camera_error", {
            "reason": reason,
            "distance_cm": distance_cm,
            "message": "Could not save image",
            "photo_path": filename
        })

        return None

    print(f"Picture saved locally: {filename}")
    return filename

# -------------------------------------------------------------
# Servo

def angle_to_duty(angle):
    return 2 + (angle / 18)

def move_servo(angle):
    angle = min(angle, 160)
    duty = angle_to_duty(angle)

    print(f"Moving servo to {angle} degrees; Duty: {duty:.2f}%")

    pwm.ChangeDutyCycle(duty)
    time.sleep(0.6)
    pwm.ChangeDutyCycle(0)

# -------------------------------------------------------------
# Ultrasonic

def get_distance():
    GPIO.output(TRIG, False)
    time.sleep(0.02)

    GPIO.output(TRIG, True)
    time.sleep(0.00001)
    GPIO.output(TRIG, False)

    start_wait = time.time()
    pulse_start = time.time()

    while GPIO.input(ECHO) == 0:
        pulse_start = time.time()

        if pulse_start - start_wait > 0.03:
            return None

    start_wait = time.time()
    pulse_end = time.time()

    while GPIO.input(ECHO) == 1:
        pulse_end = time.time()

        if pulse_end - start_wait > 0.03:
            return None

    pulse_duration = pulse_end - pulse_start
    distance = (pulse_duration * 34300) / 2

    return round(distance, 2)

def get_stable_distance(samples=5):
    readings = []

    for _ in range(samples):
        d = get_distance()

        if d is not None and 2 <= d <= 400:
            readings.append(d)

        time.sleep(0.05)

    if not readings:
        return None

    readings.sort()
    return readings[len(readings) // 2]

# -------------------------------------------------------------
# Main program

print("Starting SmartFlood dam control v2.1...")
print(f"Open below: {OPEN_BELOW_CM} cm")
print(f"Close above: {CLOSE_ABOVE_CM} cm")
print(f"Photos directory: {PHOTO_DIR}")
print(f"Measurements local log file: {MEASUREMENTS_LOG_FILE}")
print(f"Events local log file: {EVENTS_LOG_FILE}")
print(f"AWS measurements topic: {AWS_TOPIC_MEASUREMENTS}")
print(f"AWS events topic: {AWS_TOPIC_EVENTS}")

connect_aws()

gate_open = False

try:
    move_servo(CLOSED_ANGLE)
    print("Dam starts CLOSED at 0 degrees")

    publish_event("system_start", {
        "open_below_cm": OPEN_BELOW_CM,
        "close_above_cm": CLOSE_ABOVE_CM,
        "open_angle": OPEN_ANGLE,
        "closed_angle": CLOSED_ANGLE
    })

    while True:
        distance = get_stable_distance()

        if distance is None:
            print("No valid reading")

            publish_event("sensor_error", {
                "message": "No valid ultrasonic reading"
            })

            time.sleep(LOOP_DELAY)
            continue

        print(f"Distance: {distance:.2f} cm")

        send_measurement_to_aws(distance, gate_open)

        if (not gate_open) and (distance <= OPEN_BELOW_CM):
            print("Water crossed high limit -> taking photo and sending Telegram alert")

            photo_path = take_picture(
                reason="water_high_before_opening",
                distance_cm=distance
            )

            photo_sent_to_telegram = False

            alert_message = (
                "ALERTA SmartFlood\n"
                "A água passou o limite superior.\n"
                f"Distância ao sensor: {distance:.2f} cm\n"
                f"Limiar de abertura: {OPEN_BELOW_CM} cm\n"
                f"A comporta será aberta em {CANCEL_WINDOW_SECONDS} segundos.\n"
                "Enviar /cancel para cancelar a atuação."
            )

            if photo_path is not None:
                photo_sent_to_telegram = send_telegram_photo(
                    photo_path,
                    caption=f"Água acima do limite. Distância: {distance:.2f} cm"
                )

            publish_event(
                "water_crossed_high_limit",
                {
                    "direction": "above_limit",
                    "distance_cm": distance,
                    "threshold_cm": OPEN_BELOW_CM,
                    "gate_open": gate_open,
                    "photo_path_local": photo_path,
                    "photo_sent_to_telegram": photo_sent_to_telegram
                },
                telegram_message=alert_message
            )

            cancelled = wait_for_cancel(CANCEL_WINDOW_SECONDS)

            if cancelled:
                print("Opening cancelled by user")

                publish_event(
                    "gate_open_cancelled",
                    {
                        "reason": "telegram_cancel",
                        "distance_cm": distance,
                        "threshold_cm": OPEN_BELOW_CM,
                        "photo_path_local": photo_path,
                        "photo_sent_to_telegram": photo_sent_to_telegram
                    },
                    telegram_message="Abertura cancelada por Telegram. A comporta continua fechada."
                )

            else:
                print("No cancel received -> opening dam")

                move_servo(OPEN_ANGLE)
                gate_open = True

                publish_event(
                    "gate_opened",
                    {
                        "reason": "water_crossed_high_limit",
                        "distance_cm": distance,
                        "threshold_cm": OPEN_BELOW_CM,
                        "angle": OPEN_ANGLE,
                        "photo_path_local": photo_path,
                        "photo_sent_to_telegram": photo_sent_to_telegram
                    },
                    telegram_message=f"Comporta aberta automaticamente. Distância: {distance:.2f} cm."
                )

        elif gate_open and (distance >= CLOSE_ABOVE_CM):
            print("Water crossed low limit -> closing dam")

            move_servo(CLOSED_ANGLE)
            gate_open = False

            publish_event(
                "gate_closed",
                {
                    "reason": "water_crossed_low_limit",
                    "direction": "below_limit",
                    "distance_cm": distance,
                    "threshold_cm": CLOSE_ABOVE_CM,
                    "angle": CLOSED_ANGLE
                },
                telegram_message=f"Comporta fechada. Distância: {distance:.2f} cm."
            )

        else:
            if gate_open:
                print("Dam remains OPEN")
            else:
                print("Dam remains CLOSED")

        time.sleep(LOOP_DELAY)

except KeyboardInterrupt:
    print("\nStopping program...")

    move_servo(CLOSED_ANGLE)

    publish_event("system_stop", {
        "reason": "keyboard_interrupt",
        "final_action": "closed_gate"
    })

finally:
    try:
        aws_client.loop_stop()
        aws_client.disconnect()
    except Exception:
        pass

    try:
        pwm.stop()
        GPIO.cleanup()
    except Exception:
        pass