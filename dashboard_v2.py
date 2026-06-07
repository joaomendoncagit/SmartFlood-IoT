import json
import os
from datetime import date

import boto3
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from openai import OpenAI

# export OPENAI_API_KEY="sk-..."
# streamlit run dashboard_v2.py


# -------------------------------------------------------------
# Configuration

AWS_REGION = "eu-west-2"
S3_BUCKET = "smartflood-data-eu-west-2"

MEASUREMENTS_PREFIX = "measurements/"
EVENTS_PREFIX = "events/"

OPEN_THRESHOLD_CM = 8
CLOSE_THRESHOLD_CM = 9

# For this small prototype, a jump of 1.5 cm from one stored
# measurement to the next is considered worth analysing.
ANOMALY_JUMP_THRESHOLD_CM = 1.5

# If a suspicious value quickly returns close to the previous value,
# classify it as a temporary anomaly.
RETURN_TO_PREVIOUS_TOLERANCE_CM = 0.5

# If the next value stays close to the suspicious value,
# classify it as a likely real water-level change.
STAYS_NEAR_CURRENT_TOLERANCE_CM = 0.3

MAX_ANOMALIES_SENT_TO_AI = 10

OPENAI_MODEL = "gpt-4o-mini"

EVENT_COLORS = {
    "system_start": "lightgreen",
    "system_stop": "lightcoral",
    "gate_opened": "yellowgreen",
    "gate_closed": "gold",
    "water_crossed_high_limit": "mediumpurple",
    "gate_open_cancelled": "orange",
    "camera_error": "darkmagenta",
    "sensor_error": "midnightblue",
}


# -------------------------------------------------------------
# Streamlit page setup

st.set_page_config(
    page_title="SmartFlood Dashboard v2",
    page_icon="🌊",
    layout="wide"
)


# -------------------------------------------------------------
# Utility functions

def format_selected_date(selected_day):
    """
    Converts a date object into a readable English date.

    Example:
    2026-06-04 -> June 4th 2026
    """

    if not isinstance(selected_day, date):
        return str(selected_day)

    day = selected_day.day

    if 11 <= day <= 13:
        suffix = "th"
    else:
        suffix = {
            1: "st",
            2: "nd",
            3: "rd"
        }.get(day % 10, "th")

    return selected_day.strftime(f"%B {day}{suffix} %Y")


def safe_round(value, digits=2):
    if pd.isna(value):
        return None

    return round(float(value), digits)


def event_count(events_df, event_type):
    if events_df.empty or "event_type" not in events_df.columns:
        return 0

    return int((events_df["event_type"] == event_type).sum())


def get_event_counts(events_df):
    if events_df.empty or "event_type" not in events_df.columns:
        return {}

    return {
        str(k): int(v)
        for k, v in events_df["event_type"].value_counts().to_dict().items()
    }


def get_distance_trend(first_distance, last_distance):
    """
    Important context:
    In this system, a smaller distance means the water is closer to the sensor,
    therefore the water level is higher.
    """

    if first_distance is None or last_distance is None:
        return "unknown"

    difference = last_distance - first_distance

    if abs(difference) < 0.2:
        return "mostly stable"

    if difference < 0:
        return "water level increased because the distance to the sensor decreased"

    return "water level decreased because the distance to the sensor increased"


# -------------------------------------------------------------
# S3 loading

@st.cache_data(ttl=10)
def load_s3_json_objects(prefix):
    s3 = boto3.client("s3", region_name=AWS_REGION)

    records = []
    paginator = s3.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=S3_BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]

            if key.endswith("/"):
                continue

            response = s3.get_object(Bucket=S3_BUCKET, Key=key)
            body = response["Body"].read().decode("utf-8")

            try:
                records.append(json.loads(body))
            except json.JSONDecodeError:
                st.warning(f"Could not read JSON file: {key}")

    return records


# -------------------------------------------------------------
# Data preparation

def prepare_measurements(records):
    rows = []

    for record in records:
        rows.append({
            "timestamp": record.get("timestamp"),
            "distance_cm": record.get("measurement", {}).get("value"),
            "unit": record.get("measurement", {}).get("unit"),
            "gate": record.get("actuator_state", {}).get("gate"),
            "open_below_cm": record.get("thresholds", {}).get("open_below_cm"),
            "close_above_cm": record.get("thresholds", {}).get("close_above_cm"),
        })

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df["distance_cm"] = pd.to_numeric(df["distance_cm"], errors="coerce")

    df = df.dropna(subset=["timestamp", "distance_cm"])
    df = df.sort_values("timestamp").reset_index(drop=True)

    return df


def prepare_events(records):
    rows = []

    for record in records:
        data = record.get("data", {})

        rows.append({
            "timestamp": record.get("timestamp"),
            "event_type": record.get("event_type"),
            "severity": record.get("severity"),
            "distance_cm": data.get("distance_cm"),
            "threshold_cm": data.get("threshold_cm"),
            "reason": data.get("reason"),
            "message": data.get("message"),
            "photo_path_local": data.get("photo_path_local"),
            "photo_sent_to_telegram": data.get("photo_sent_to_telegram"),
            "angle": data.get("angle"),
            "direction": data.get("direction"),
        })

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df["distance_cm"] = pd.to_numeric(df["distance_cm"], errors="coerce")
    df["threshold_cm"] = pd.to_numeric(df["threshold_cm"], errors="coerce")

    df = df.dropna(subset=["timestamp"])
    df = df.sort_values("timestamp").reset_index(drop=True)

    return df


# -------------------------------------------------------------
# Anomaly detection

def detect_measurement_anomalies(measurements_df):
    """
    Detects suspicious jumps between consecutive stored measurements.

    Logic:
    - 8.3 -> 7.9 is normal because the jump is only 0.4 cm.
    - 8.3 -> 7.5 is suspicious because the jump is 0.8 cm.
    - 8.3 -> 7.5 -> 7.9 is likely a temporary anomaly because it returned.
    - 8.3 -> 7.5 -> 7.6 is likely a real level change because it stayed near 7.5.
    """

    anomalies = []

    if measurements_df.empty or len(measurements_df) < 3:
        return anomalies

    df = measurements_df.sort_values("timestamp").reset_index(drop=True)

    for i in range(1, len(df) - 1):
        previous_row = df.iloc[i - 1]
        current_row = df.iloc[i]
        next_row = df.iloc[i + 1]

        previous_value = float(previous_row["distance_cm"])
        current_value = float(current_row["distance_cm"])
        next_value = float(next_row["distance_cm"])

        jump = current_value - previous_value
        abs_jump = abs(jump)

        if abs_jump < ANOMALY_JUMP_THRESHOLD_CM:
            continue

        return_to_previous_distance = abs(next_value - previous_value)
        stays_near_current_distance = abs(next_value - current_value)

        if return_to_previous_distance <= RETURN_TO_PREVIOUS_TOLERANCE_CM:
            classification = "temporary_anomaly"
            explanation = (
                "The value changed sharply and then moved back close to the previous value. "
                "This may indicate sensor noise, water surface disturbance, a splash, "
                "or a temporary obstruction."
            )
        elif stays_near_current_distance <= STAYS_NEAR_CURRENT_TOLERANCE_CM:
            classification = "likely_real_level_change"
            explanation = (
                "The value changed sharply and the following measurement stayed close to the new value. "
                "This suggests a real change in water level rather than a single bad reading."
            )
        else:
            classification = "uncertain_jump"
            explanation = (
                "The value changed sharply, but the next measurement did not clearly return "
                "to the previous value or remain close to the new value."
            )

        direction = (
            "distance_decreased_water_level_higher"
            if jump < 0
            else "distance_increased_water_level_lower"
        )

        anomalies.append({
            "time": current_row["timestamp"].strftime("%H:%M:%S"),
            "timestamp": current_row["timestamp"].isoformat(),
            "previous_distance_cm": round(previous_value, 2),
            "current_distance_cm": round(current_value, 2),
            "next_distance_cm": round(next_value, 2),
            "jump_cm": round(jump, 2),
            "abs_jump_cm": round(abs_jump, 2),
            "direction": direction,
            "classification": classification,
            "explanation": explanation,
        })

    anomalies = sorted(
        anomalies,
        key=lambda item: item["abs_jump_cm"],
        reverse=True
    )

    return anomalies


def build_anomaly_dataframe(anomalies):
    if not anomalies:
        return pd.DataFrame()

    return pd.DataFrame(anomalies)


# -------------------------------------------------------------
# Dashboard graph

def build_dashboard_graph(daily_measurements, daily_events, anomalies):
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=daily_measurements["timestamp"],
        y=daily_measurements["distance_cm"],
        mode="lines+markers",
        name="Measurements",
        line=dict(color="blue"),
        marker=dict(color="blue", size=7),
        hovertemplate=(
            "Time: %{x}<br>"
            "Distance: %{y:.2f} cm"
            "<extra></extra>"
        )
    ))

    fig.add_hline(
        y=OPEN_THRESHOLD_CM,
        line_dash="dash",
        line_color="purple",
        annotation_text=f"Open threshold: {OPEN_THRESHOLD_CM} cm"
    )

    fig.add_hline(
        y=CLOSE_THRESHOLD_CM,
        line_dash="dash",
        line_color="green",
        annotation_text=f"Close threshold: {CLOSE_THRESHOLD_CM} cm"
    )

    if not daily_events.empty:
        for event_type, group in daily_events.groupby("event_type"):
            color = EVENT_COLORS.get(event_type, "gray")

            event_points = []

            for _, event in group.iterrows():
                event_time = event["timestamp"]

                nearest_index = (
                    daily_measurements["timestamp"] - event_time
                ).abs().idxmin()

                nearest_distance = daily_measurements.loc[
                    nearest_index,
                    "distance_cm"
                ]

                event_points.append({
                    "timestamp": event_time,
                    "distance_cm": nearest_distance,
                    "event_type": event_type,
                    "severity": event.get("severity"),
                })

            event_df = pd.DataFrame(event_points)

            fig.add_trace(go.Scatter(
                x=event_df["timestamp"],
                y=event_df["distance_cm"],
                mode="markers",
                name=event_type,
                marker=dict(
                    color=color,
                    size=14,
                    symbol="circle",
                    line=dict(width=1, color="black")
                ),
                hovertemplate=(
                    "Event: %{customdata[0]}<br>"
                    "Severity: %{customdata[1]}<br>"
                    "Time: %{x}<br>"
                    "Nearest distance: %{y:.2f} cm"
                    "<extra></extra>"
                ),
                customdata=event_df[["event_type", "severity"]],
            ))

    if anomalies:
        anomaly_df = pd.DataFrame(anomalies)

        fig.add_trace(go.Scatter(
            x=pd.to_datetime(anomaly_df["timestamp"]),
            y=anomaly_df["current_distance_cm"],
            mode="markers",
            name="Detected jumps",
            marker=dict(
                color="red",
                size=16,
                symbol="x",
                line=dict(width=2, color="black")
            ),
            hovertemplate=(
                "Detected jump<br>"
                "Time: %{x}<br>"
                "Distance: %{y:.2f} cm<br>"
                "Classification: %{customdata[0]}<br>"
                "Jump: %{customdata[1]:.2f} cm"
                "<extra></extra>"
            ),
            customdata=anomaly_df[["classification", "jump_cm"]],
        ))

    fig.update_layout(
        title="SmartFlood daily measurements and events",
        xaxis_title="Time",
        yaxis_title="Distance to water surface (cm)",
        legend_title="Data",
        hovermode="closest"
    )

    return fig


# -------------------------------------------------------------
# AI summary preparation

def build_operational_summary_data(selected_day, daily_measurements, daily_events, anomalies):
    if daily_measurements.empty:
        return {}

    first_distance = safe_round(daily_measurements.iloc[0]["distance_cm"])
    last_distance = safe_round(daily_measurements.iloc[-1]["distance_cm"])

    min_row = daily_measurements.loc[daily_measurements["distance_cm"].idxmin()]
    max_row = daily_measurements.loc[daily_measurements["distance_cm"].idxmax()]

    temporary_anomalies = [
        a for a in anomalies
        if a["classification"] == "temporary_anomaly"
    ]

    likely_real_changes = [
        a for a in anomalies
        if a["classification"] == "likely_real_level_change"
    ]

    uncertain_jumps = [
        a for a in anomalies
        if a["classification"] == "uncertain_jump"
    ]

    summary_data = {
        "selected_date": str(selected_day),
        "readable_selected_date": format_selected_date(selected_day),

        "system_context": {
            "system_name": "SmartFlood",
            "description": (
                "Small-scale IoT dam prototype. "
                "A smaller distance means the water is closer to the sensor, "
                "so the water level is higher."
            ),
            "open_threshold_cm": OPEN_THRESHOLD_CM,
            "close_threshold_cm": CLOSE_THRESHOLD_CM,
            "anomaly_jump_threshold_cm": ANOMALY_JUMP_THRESHOLD_CM,
        },

        "measurement_summary": {
            "measurement_count": int(len(daily_measurements)),
            "first_distance_cm": first_distance,
            "last_distance_cm": last_distance,
            "minimum_distance_cm": safe_round(daily_measurements["distance_cm"].min()),
            "minimum_distance_time": min_row["timestamp"].strftime("%H:%M:%S"),
            "maximum_distance_cm": safe_round(daily_measurements["distance_cm"].max()),
            "maximum_distance_time": max_row["timestamp"].strftime("%H:%M:%S"),
            "average_distance_cm": safe_round(daily_measurements["distance_cm"].mean()),
            "trend": get_distance_trend(first_distance, last_distance),
        },

        "event_summary": {
            "event_counts": get_event_counts(daily_events),
            "gate_opened_count": event_count(daily_events, "gate_opened"),
            "gate_closed_count": event_count(daily_events, "gate_closed"),
            "gate_open_cancelled_count": event_count(daily_events, "gate_open_cancelled"),
            "high_water_event_count": event_count(daily_events, "water_crossed_high_limit"),
            "sensor_error_count": event_count(daily_events, "sensor_error"),
            "camera_error_count": event_count(daily_events, "camera_error"),
            "system_start_count": event_count(daily_events, "system_start"),
            "system_stop_count": event_count(daily_events, "system_stop"),
        },

        "anomaly_summary": {
            "total_detected_jumps": int(len(anomalies)),
            "temporary_anomaly_count": int(len(temporary_anomalies)),
            "likely_real_level_change_count": int(len(likely_real_changes)),
            "uncertain_jump_count": int(len(uncertain_jumps)),
            "most_relevant_anomalies": anomalies[:MAX_ANOMALIES_SENT_TO_AI],
        }
    }

    return summary_data


def generate_ai_summary(summary_data):
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "OPENAI_API_KEY is not set. "
            "Run: export OPENAI_API_KEY=\"sk-...\" before starting Streamlit."
        )

    client = OpenAI()

    system_prompt = """
You are an IoT monitoring assistant for a small-scale water dam prototype.

Your task is to generate a concise operational summary from pre-calculated data.

Rules:
- Do not say "today".
- Always refer to the selected date using the readable_selected_date field.
- Explain that smaller distance means higher water level when relevant.
- Mention how many times the gate opened and closed.
- Mention high-water events, cancelled actions, sensor errors and camera errors if present.
- Mention suspicious measurement jumps if present.
- Distinguish temporary anomalies from likely real water-level changes.
- Be careful: the AI is not controlling the dam. It is only summarising stored data.
- Do not invent events, values, causes or timestamps.
- Write in clear English.
- Maximum 180 words.
"""

    user_prompt = f"""
Generate an operational report for the SmartFlood dashboard.

Use only the following structured data:

{json.dumps(summary_data, indent=2)}

The report should sound natural, similar to:
"On June 4th 2026, the gate opened X times and closed Y times.
A suspicious jump was detected at HH:MM, where the distance changed from A cm to B cm.
Because the following value returned to C cm, this may have been a temporary anomaly."

Do not use bullet points unless necessary.
"""

    response = client.chat.completions.create(
        model=OPENAI_MODEL,
        messages=[
            {
                "role": "system",
                "content": system_prompt.strip()
            },
            {
                "role": "user",
                "content": user_prompt.strip()
            }
        ],
        temperature=0.3
    )

    return response.choices[0].message.content.strip()


# -------------------------------------------------------------
# Main dashboard

st.title("SmartFlood Dashboard v2")
st.caption("IoT water-level monitoring, event visualisation and AI-assisted summarization and reporting.")

measurements_raw = load_s3_json_objects(MEASUREMENTS_PREFIX)
events_raw = load_s3_json_objects(EVENTS_PREFIX)

measurements_df = prepare_measurements(measurements_raw)
events_df = prepare_events(events_raw)

if measurements_df.empty:
    st.warning("No measurements found in S3 yet.")
    st.stop()

latest = measurements_df.iloc[-1]

col1, col2, col3, col4 = st.columns(4)

col1.metric("Current distance", f"{latest['distance_cm']} cm")
col2.metric("Gate state", latest["gate"])
col3.metric("Measurements", len(measurements_df))
col4.metric("Events", len(events_df))

selected_day = st.date_input(
    "Select day",
    value=latest["timestamp"].date()
)

daily_measurements = measurements_df[
    measurements_df["timestamp"].dt.date == selected_day
].copy()

daily_events = events_df[
    events_df["timestamp"].dt.date == selected_day
].copy() if not events_df.empty else events_df.copy()

anomalies = detect_measurement_anomalies(daily_measurements)

# -------------------------------------------------------------
# Daily graph

st.subheader("Daily measurements and events")

if daily_measurements.empty:
    st.info("No measurements found for the selected day.")
else:
    fig = build_dashboard_graph(daily_measurements, daily_events, anomalies)
    st.plotly_chart(fig, use_container_width=True)


# -------------------------------------------------------------
# Selected-day metrics

st.subheader("Selected day overview")

if daily_measurements.empty:
    st.info("No selected-day metrics available.")
else:
    selected_col1, selected_col2, selected_col3, selected_col4 = st.columns(4)

    selected_col1.metric(
        "Selected date",
        format_selected_date(selected_day)
    )

    selected_col2.metric(
        "Daily measurements",
        len(daily_measurements)
    )

    selected_col3.metric(
        "Gate opened",
        event_count(daily_events, "gate_opened")
    )

    selected_col4.metric(
        "Gate closed",
        event_count(daily_events, "gate_closed")
    )

    selected_col5, selected_col6, selected_col7, selected_col8 = st.columns(4)

    selected_col5.metric(
        "High-water events",
        event_count(daily_events, "water_crossed_high_limit")
    )

    selected_col6.metric(
        "Cancelled openings",
        event_count(daily_events, "gate_open_cancelled")
    )

    selected_col7.metric(
        "Sensor errors",
        event_count(daily_events, "sensor_error")
    )

    selected_col8.metric(
        "Camera errors",
        event_count(daily_events, "camera_error")
    )


# -------------------------------------------------------------
# Important events table

st.subheader("Important events for selected day")

if daily_events.empty:
    st.info("No important events found for the selected day.")
else:
    st.dataframe(
        daily_events.sort_values("timestamp", ascending=False),
        use_container_width=True
    )


# -------------------------------------------------------------
# Anomaly section

st.subheader("Detected measurement jumps")

if daily_measurements.empty:
    st.info("No measurement data available for anomaly detection.")
elif not anomalies:
    st.success(
        f"No jumps of {ANOMALY_JUMP_THRESHOLD_CM} cm or more were detected "
        "between consecutive measurements for the selected day."
    )
else:
    anomaly_df = build_anomaly_dataframe(anomalies)

    st.info(
        f"{len(anomalies)} jump(s) of {ANOMALY_JUMP_THRESHOLD_CM} cm or more "
        "were detected between consecutive measurements."
    )

    st.dataframe(
        anomaly_df[[
            "time",
            "previous_distance_cm",
            "current_distance_cm",
            "next_distance_cm",
            "jump_cm",
            "classification",
            "explanation",
        ]],
        use_container_width=True
    )


# -------------------------------------------------------------
# AI summary section

st.subheader("Daily operational summary")

if daily_measurements.empty:
    st.info("No measurements found for the selected day.")
else:
    try:
        summary_data = build_operational_summary_data(
            selected_day=selected_day,
            daily_measurements=daily_measurements,
            daily_events=daily_events,
            anomalies=anomalies
        )

        with st.spinner("Generating summary..."):
            ai_summary = generate_ai_summary(summary_data)

        st.write(ai_summary)

    except Exception as e:
        st.error(f"Could not generate summary: {e}")

