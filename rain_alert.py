"""QPESUMS next-hour rainfall alert for Telegram.

Environment: CWA_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
Optional: TARGET_LAT, TARGET_LON (WGS84), TARGET_NAME, RAIN_THRESHOLD_MM.
Persistent state: rain_state.json (commit this file in the GitHub Actions workflow).
"""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from pyproj import Transformer

DATA_ID = "F-B0046-001"
API_URL = f"https://opendata.cwa.gov.tw/fileapi/v1/opendataapi/{DATA_ID}"
STATE_FILE = Path("rain_state.json")
TZ = timezone(timedelta(hours=8))
MAX_AGE_MINUTES = 35


def required(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing environment variable: {name}")
    return value


def fetch_forecast():
    response = requests.get(
        API_URL,
        headers={"Authorization": required("CWA_API_KEY")},
        params={"format": "JSON"},
        timeout=90,
    )
    response.raise_for_status()
    root = response.json()["cwaopendata"]
    if root.get("dataid") != DATA_ID:
        raise ValueError("Unexpected dataset ID")
    return root


def forecast_at(root, lat_wgs84, lon_wgs84):
    dataset = root["dataset"]
    meta = dataset["datasetInfo"]["parameterSet"]
    contents = dataset["contents"]
    desc = contents.get("contentDescription", "")
    if "先依次經向遞增，再緯向遞增" not in desc or "TWD67" not in desc:
        raise ValueError("Unrecognized grid orientation or coordinate system")
    if meta.get("Precipitation") != "mm":
        raise ValueError("Unexpected precipitation unit")

    issued = datetime.fromisoformat(meta["DateTime"])
    if issued.tzinfo is None:
        raise ValueError("Forecast time lacks timezone")
    age = datetime.now(TZ) - issued.astimezone(TZ)
    if not timedelta(minutes=-10) <= age <= timedelta(minutes=MAX_AGE_MINUTES):
        raise ValueError(f"Forecast is stale or future-dated: {issued.isoformat()}")

    # WGS84 GPS -> TWD67 geographic longitude/latitude.
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:3821", always_xy=True)
    lon, lat = transformer.transform(lon_wgs84, lat_wgs84)
    x0 = float(meta["StartPointLongitude"])
    y0 = float(meta["StartPointLatitude"])
    resolution = float(meta["GridResolution"])
    nx = int(meta["GridDimensionX"])
    ny = int(meta["GridDimensionY"])
    if resolution <= 0 or nx <= 0 or ny <= 0:
        raise ValueError("Invalid grid dimensions")
    col = round((lon - x0) / resolution)
    row = round((lat - y0) / resolution)
    if not (0 <= col < nx and 0 <= row < ny):
        raise ValueError("Target is outside QPESUMS coverage")
    values = contents["content"].strip().split(",")
    if len(values) != nx * ny:
        raise ValueError(f"Grid size mismatch: {len(values)} != {nx * ny}")
    # Longitude changes fastest; first point is lower-left.
    # 目標格點可能是 -99（無資料），往外找最近的有效格點（最多 5 格）。
    def cell_value(r, c):
        try:
            v = float(values[r * nx + c])
        except (ValueError, IndexError):
            return None
        return v if math.isfinite(v) and v >= 0 else None

    amount = cell_value(row, col)
    if amount is None:
        found = None
        for radius in range(1, 6):
            candidates = []
            for dr in range(-radius, radius + 1):
                for dc in range(-radius, radius + 1):
                    if max(abs(dr), abs(dc)) != radius:
                        continue
                    r, c = row + dr, col + dc
                    if 0 <= r < ny and 0 <= c < nx:
                        v = cell_value(r, c)
                        if v is not None:
                            candidates.append(v)
            if candidates:
                # 同一圈取最大值，寧可早提醒也不要漏掉附近的雨
                found = max(candidates)
                print(f"目標格點無資料，改用距離 {radius} 格內的鄰近格點最大值 {found:.1f} mm")
                break
        amount = found
    if amount is None:
        print("警告：目標附近 5 格內都沒有有效雨量資料，本次跳過檢查。")
        return None, issued
    return amount, issued


def load_state():
    if not STATE_FILE.exists():
        return {}
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def send_telegram(message):
    token = required("TELEGRAM_BOT_TOKEN")
    chat_id = required("TELEGRAM_CHAT_ID")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": message},
        timeout=30,
    )
    response.raise_for_status()
    if response.json().get("ok") is not True:
        raise RuntimeError("Telegram API returned ok=false")


def main():
    lat = float(os.getenv("TARGET_LAT", "25.1325"))
    lon = float(os.getenv("TARGET_LON", "121.5020"))
    name = os.getenv("TARGET_NAME", "北投區測試點").strip()[:80]
    threshold = float(os.getenv("RAIN_THRESHOLD_MM", "1.0"))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and threshold > 0):
        raise ValueError("Invalid coordinates or threshold")

    amount, issued = forecast_at(fetch_forecast(), lat, lon)
    if amount is None:
        print("No valid rainfall data near target; skipping this run.")
        return
    print(f"Forecast: {issued.isoformat()}, {name}, next-hour rainfall {amount:.1f} mm")
    state = load_state()
    target_key = f"{lat:.5f},{lon:.5f}:{threshold:.2f}"
    # A dry forecast resets the alert latch. It only re-arms after a dry observation.
    if state.get("target") != target_key:
        state = {"target": target_key, "alerted": False}
    if amount < threshold:
        state["alerted"] = False
        state["last_alert_at"] = None
        state["last_forecast"] = issued.isoformat()
        save_state(state)
        print("Below threshold; alert re-armed.")
        return
    if state.get("alerted"):
        last= state.get("last_alert_at")
        try:
            last_dt= datetime.fromisoformat(last) if last else None
        except ValueError:
               last_dt= None
              if  last_dt  is  not  None  and  datetime.now(TZ)  -  last_dt  <  timedelta(hours=3):
                 print("Same rain episode; last alert within 3 hours, skipping.")
                  return
                print("Rain continuing; 3 hours since last alert, reminding again.")

    message = (
        f"☔ 未來一小時降雨提醒\n"
        f"📍 {name}\n"
        f"🌧️ 預測累積雨量：{amount:.1f} mm\n"
        f"⚠️ 已達 {threshold:g} mm 提醒門檻，建議攜帶雨具。\n"
        f"🕒 預報時間：{issued.astimezone(TZ):%Y/%m/%d %H:%M}\n"
        "資料來源：中央氣象署 QPESUMS\n"
        "註：此為未來一小時總雨量預測，非精確降雨開始時間。"
    )
    send_telegram(message)
    state.update(alerted=True, last_forecast=issued.isoformat(), last_alert_at=datetime.now(TZ).isoformat())
    save_state(state)
    print("Telegram rain alert sent.")


if __name__ == "__main__":
    main()
