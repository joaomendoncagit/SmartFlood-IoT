import json

import boto3
import pandas as pd
import plotly.graph_objects as go
import streamlit as st


AWS_REGION = "eu-west-2"
S3_BUCKET = "smartflood-data-eu-west-2"

MEASUREMENTS_PREFIX = "measurements/"
EVENTS_PREFIX = "events/"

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

st.set_page_config(
    page_title="SmartFlood Dashboard",
    page_icon="🌊",
    layout="wide"
)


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

    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.dropna(subset=["timestamp", "distance_cm"])
    df = df.sort_values("timestamp")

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
        })

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.dropna(subset=["timestamp"])
    df = df.sort_values("timestamp")

    return df


def build_dashboard_graph(daily_measurements, daily_events):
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
        y=8,
        line_dash="dash",
        line_color="purple",
        annotation_text="Open threshold: 8 cm"
    )

    fig.add_hline(
        y=9,
        line_dash="dash",
        line_color="green",
        annotation_text="Close threshold: 9 cm"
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

    fig.update_layout(
        title="SmartFlood daily measurements and events",
        xaxis_title="Time",
        yaxis_title="Distance to water surface (cm)",
        legend_title="Data",
        hovermode="closest"
    )

    return fig


st.title("SmartFlood Dashboard")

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
]

daily_events = events_df[
    events_df["timestamp"].dt.date == selected_day
] if not events_df.empty else events_df

st.subheader("Daily measurements and events")

if daily_measurements.empty:
    st.info("No measurements found for the selected day.")
else:
    fig = build_dashboard_graph(daily_measurements, daily_events)
    st.plotly_chart(fig, width="stretch")

st.subheader("Important events for selected day")

if daily_events.empty:
    st.info("No important events found for the selected day.")
else:
    st.dataframe(
        daily_events.sort_values("timestamp", ascending=False),
        width="stretch"
    )