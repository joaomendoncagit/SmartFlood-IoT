# SmartFlood: IoT Smart Dam Monitoring and Control System

## Overview

SmartFlood is an Internet of Things (IoT) prototype designed to monitor water levels and automatically control a small-scale dam gate. The system combines embedded hardware, cloud services, remote notifications, and data visualisation to provide autonomous operation while allowing human intervention during critical events.

The project was developed using a Raspberry Pi, ultrasonic sensing, servo actuation, AWS IoT Core, Amazon S3, Telegram notifications, and a Streamlit dashboard.

---

## Features

### Real-time water level monitoring

* Ultrasonic sensor continuously measures the distance to the water surface.
* Multiple samples are combined to reduce measurement noise.
* Configurable thresholds determine when the gate should open or close.

### Automatic dam gate control

* Servo motor controls the dam gate.
* Gate opens automatically when water exceeds a predefined limit.
* Gate closes automatically when water returns to a safe level.

### Human-in-the-loop safety

When high water levels are detected:

1. A picture is taken.
2. A Telegram alert is sent.
3. The user has a configurable time window to cancel the operation.
4. If no cancellation is received, the gate opens automatically.

### AWS cloud integration

The system publishes:

* Water level measurements.
* Important operational events.

Using:

* AWS IoT Core
* MQTT over TLS
* Amazon S3

### Local fault tolerance

If cloud connectivity is unavailable:

* Measurements are stored locally.
* Events are logged locally.
* The system continues operating.

### Dashboard

A Streamlit dashboard provides:

* Daily measurement visualisation.
* Event timeline.
* Automatic anomaly detection.
* AI-generated operational summaries.
* Historical data analysis from Amazon S3.

---

# System Architecture

```
Ultrasonic Sensor
        |
        v
 Raspberry Pi
        |
        +------> Servo Motor
        |
        +------> USB Camera
    Smartphone
      Hotspot
        |
        +------> Telegram Alerts
        |
        +------> AWS IoT Core
                    |
                    v
               Amazon S3
                    |
                    v
                  Laptop
                    |
                    v
          Streamlit Dashboard
```

---

# Hardware

## Components

* Raspberry Pi
* HC-SR04 Ultrasonic Sensor
* SG90/MG996R Servo Motor
* USB Camera
* Breadboard and jumper wires
* External power supply

---

# Software Stack

## Embedded

* Python
* RPi.GPIO
* OpenCV
* Paho MQTT
* Requests

## Cloud

* AWS IoT Core
* Amazon S3
* MQTT over TLS

## Dashboard

* Streamlit
* Pandas
* Plotly
* Boto3
* OpenAI API

---

# Project Structure

```
smartflood/

├── dam_control_v2_1.py
├── aws_client.py
├── aws_test.py
├── aws_test_events.py
├── telegram_test.py
├── test_s3.py
├── dashboard_v1.py
├── dashboard_v2.py
├── requirements.txt
├── notes.md
├── Report_SmartFlood_IoT.pdf
│
├── aws_certs/
│
├── logs/
├── dam_photos/
│
└── README.md
```

Some files containing credentials or private keys are intentionally excluded from public use.

---

# Event Workflow

## Normal operation

* Read water level.
* Publish measurement.
* Store measurement.
* Continue monitoring.

## High water level

* Capture image.
* Send Telegram alert.
* Wait for cancellation.
* Open gate if not cancelled.
* Publish event.

## Water level returns to normal

* Close gate.
* Publish event.
* Continue monitoring.

---

# Cloud Data

## Measurements

Examples of stored information:

* Timestamp
* Water level
* Gate state
* Threshold configuration

## Events

Examples include:

* System start
* System stop
* High water detection
* Gate opened
* Gate closed
* Gate opening cancelled
* Sensor errors
* Camera errors

---

# Dashboard Features

The dashboard loads data directly from Amazon S3 and provides:

## Measurement graph

* Water level over time.
* Gate thresholds.
* Event markers.

## Event analysis

* Number of events.
* Operational timeline.
* Error tracking.

## Anomaly detection

The system detects sudden measurement changes and classifies them as:

* Temporary anomalies
* Likely real water-level changes
* Uncertain jumps

## AI operational summary

Using OpenAI, the dashboard generates a natural language summary of daily system behaviour.

---

# Installation

## Clone the repository

```bash
git clone https://github.com/yourusername/smartflood.git

cd smartflood
```

## Install dependencies

```bash
pip install -r requirements.txt
```

---

# Configuration

Create your own configuration files and credentials.

Required services include:

* Telegram Bot API
* AWS IoT Core
* AWS certificates
* Amazon S3 bucket
* OpenAI API key (optional for AI summaries)

Sensitive credentials should never be committed to GitHub.

---

# Running the Project

## Test Telegram

```bash
python3 telegram_test.py
```

## Test AWS measurements

```bash
python3 aws_test.py
```

## Test AWS events

```bash
python3 aws_test_events.py
```

## Run SmartFlood

```bash
python3 dam_control_v2_1.py
```

## Launch dashboard

```bash
streamlit run dashboard_v2.py
```

---

# Security Considerations

This repository should not include:

* AWS private keys.
* AWS certificates.
* Telegram bot tokens.
* API keys.
* User access keys.
* Environment files.

A `.gitignore` file should be configured to exclude sensitive information.

---

# Future Improvements

Possible future developments include:

* Multiple sensor support.
* Machine learning for flood prediction.
* Mobile application.
* AWS Lambda processing.
* DynamoDB integration.
* Real-time dashboard updates.
* Additional camera analytics.
* Multiple dam gate controllers.

---

# Educational Objectives

This project demonstrates practical applications of:

* Internet of Things (IoT)
* Embedded systems
* Cloud computing
* MQTT communication
* Edge computing
* Human-in-the-loop automation
* Data visualisation
* AI-assisted monitoring
