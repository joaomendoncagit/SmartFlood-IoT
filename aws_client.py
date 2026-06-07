import ssl
import json
import paho.mqtt.client as mqtt

AWS_ENDPOINT = "YOUR_ENDPOINT_HERE"
CLIENT_ID = "smartflood-rpi"
TOPIC = "smartflood/data"

CERT_PATH = "aws_certs/device.pem.crt"
KEY_PATH = "aws_certs/private.pem.key"
CA_PATH = "aws_certs/AmazonRootCA1.pem"

client = mqtt.Client(client_id=CLIENT_ID)

client.tls_set(
    ca_certs=CA_PATH,
    certfile=CERT_PATH,
    keyfile=KEY_PATH,
    tls_version=ssl.PROTOCOL_TLSv1_2
)

def connect():
    print("Connecting to AWS IoT...")
    client.connect(AWS_ENDPOINT, 8883)
    client.loop_start()

def send(data):
    payload = json.dumps(data)
    client.publish(TOPIC, payload)