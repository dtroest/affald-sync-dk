#!/usr/bin/env python3
"""Affald Calendar Sync (DK).

Reads the next waste-collection dates from Home Assistant sensors (the
`affalddk` integration) and mirrors them into Google Calendar as silent,
zero-length events — so collection days show up on every family calendar
without notifications or clutter.

Run daily via cron or a task scheduler. Events created by this script are
tagged in their description so re-runs replace them cleanly.

Setup: copy config.example.json to config.json and fill in your values.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GCAL_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
EVENT_TAG = "affald-sync"


def load_config():
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "config.json")
    return json.loads(path.read_text(encoding="utf-8"))


def get_access_token(cfg):
    creds = json.loads(Path(cfg["google_credentials_file"]).read_text())
    resp = requests.post(GOOGLE_TOKEN_URL, data={
        "client_id":     creds["client_id"],
        "client_secret": creds["client_secret"],
        "refresh_token": creds["refresh_token"],
        "grant_type":    "refresh_token",
    })
    resp.raise_for_status()
    return resp.json()["access_token"]


def get_sensor_dates(cfg):
    headers = {"Authorization": f"Bearer {cfg['ha_token']}"}
    dates = {}
    for sensor_id, label in cfg["sensors"].items():
        resp = requests.get(f"{cfg['ha_url']}/api/states/{sensor_id}",
                            headers=headers, timeout=10)
        if not resp.ok:
            print(f"  WARN: could not read {sensor_id}")
            continue
        date_str = resp.json().get("attributes", {}).get("date")
        if date_str:
            dates[label] = date_str
    return dates


def delete_existing(token, cfg):
    headers = {"Authorization": f"Bearer {token}"}
    past = (datetime.now(timezone.utc) - timedelta(days=365)).isoformat()
    future = (datetime.now(timezone.utc) + timedelta(days=120)).isoformat()
    resp = requests.get(GCAL_API, headers=headers, params={
        "q": cfg["event_prefix"],
        "timeMin": past,
        "timeMax": future,
        "singleEvents": "true",
        "maxResults": 50,
    })
    resp.raise_for_status()
    for event in resp.json().get("items", []):
        if (event.get("summary", "").startswith(cfg["event_prefix"])
                and event.get("description") == EVENT_TAG):
            del_resp = requests.delete(f"{GCAL_API}/{event['id']}", headers=headers)
            if del_resp.status_code in (200, 204):
                print(f"  Deleted: {event['summary']}")


def create_events(token, cfg, dates):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    for label, date_str in dates.items():
        body = {
            "summary": label,
            "description": EVENT_TAG,
            "start": {"dateTime": f"{date_str}T00:01:00", "timeZone": cfg["timezone"]},
            "end":   {"dateTime": f"{date_str}T00:02:00", "timeZone": cfg["timezone"]},
            "colorId": cfg.get("event_color_id", "8"),
            "reminders": {"useDefault": False, "overrides": []},
        }
        resp = requests.post(GCAL_API, headers=headers, json=body)
        resp.raise_for_status()
        print(f"  Created: {label} ({date_str})")


def main():
    cfg = load_config()
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M')}] Affald sync starting...")
    token = get_access_token(cfg)
    dates = get_sensor_dates(cfg)
    if not dates:
        print("No sensor data from Home Assistant — aborting.")
        return
    print(f"Found {len(dates)} collections:")
    for label, d in dates.items():
        print(f"  {label}: {d}")
    delete_existing(token, cfg)
    create_events(token, cfg, dates)
    print("Sync done.")


if __name__ == "__main__":
    main()
