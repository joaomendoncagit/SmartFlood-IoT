import ssl
import json
import time
import paho.mqtt.client as mqtt
from datetime import datetime

AWS_ENDPOINT = "a2gfeurc0w7f40-ats.iot.eu-west-2.amazonaws.com"
CLIENT_ID = "smartflood-dam-controller-001"
TOPIC = "smartflood/dam-controller-001/measurements"

CERT_PATH = "aws_certs/device.pem.crt"
KEY_PATH = "aws_certs/private.pem.key"
CA_PATH = "aws_certs/AmazonRootCA1.pem"

def on_connect(client, userdata, flags, rc):
    print("Connected to AWS IoT with result code:", rc)

client = mqtt.Client(client_id=CLIENT_ID)

client.tls_set(
    ca_certs=CA_PATH,
    certfile=CERT_PATH,
    keyfile=KEY_PATH,
    tls_version=ssl.PROTOCOL_TLSv1_2
)

client.on_connect = on_connect

print("Connecting to AWS IoT...")
client.connect(AWS_ENDPOINT, 8883)

client.loop_start()

while True:
    payload = {
        "schema": "saref4watr-inspired",
        "record_type": "measurement",
        "timestamp": datetime.now().astimezone().isoformat(),
        "device_id": CLIENT_ID,
        "system": "smartflood",
        "feature_of_interest": "water_body",
        "observed_property": "water_level_distance",
        "measurement": {
            "value": 9.5,
            "unit": "cm"
        },
        "actuator_state": {
            "gate": "closed"
        }
    }

    client.publish(TOPIC, json.dumps(payload))
    print("Sent:", payload)

    time.sleep(5)