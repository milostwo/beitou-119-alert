import json, os, sys
from datetime import datetime, timedelta, timezone
import requests

TZ = timezone(timedelta(hours=8))
THRESHOLD = float(os.environ.get("COLD_THRESHOLD_C", "11"))
LOCATION = os.environ.get("TARGET_LOCATION", "北投區")
STATE_FILE = "cold_state.json"

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def parse_time(s):
    if not s:
        return None
    s = s.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=TZ)
        except ValueError:
            pass
    return None

def extract_value(ev):
    if isinstance(ev, list) and ev:
        ev = ev[0]
    if isinstance(ev, dict):
        for k in ("MinTemperature", "MinT", "Value", "value", "Temperature"):
            if k in ev:
                return ev[k]
        for v in ev.values():
            return v
    return ev

def find_periods(data):
    periods = []
    def walk(node, in_target=False):
        if isinstance(node, dict):
            name = node.get("LocationName") or node.get("locationName")
            here = in_target or (name == LOCATION)
            ename = node.get("ElementName") or node.get("elementName")
            if here and ename and ("最低" in ename or ename == "MinT"):
                for t in node.get("Time") or node.get("time") or []:
                    start = parse_time(t.get("StartTime") or t.get("startTime"))
                    end = parse_time(t.get("EndTime") or t.get("endTime"))
                    val = extract_value(t.get("ElementValue") or t.get("elementValue"))
                    try:
                        val = float(val)
                    except (TypeError, ValueError):
                        continue
                    if start:
                        periods.append((start, end, val))
            for v in node.values():
                walk(v, here)
        elif isinstance(node, list):
            for v in node:
                walk(v, in_target)
    walk(data)
    return sorted(periods)

def main():
    key = os.environ["CWA_API_KEY"]
    url = "https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-D0047-061"
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(url, params={"Authorization": key}, timeout=30)
            r.raise_for_status()
            data = r.json()
            break
        except Exception as e:
            last_err = e
            data = None
    if data is None:
        print(f"fetch failed: {last_err}")
        sys.exit(1)
    periods = find_periods(data)
    now = datetime.now(TZ)
    upcoming = [(s, e, v) for s, e, v in periods if (e or s) >= now and s <= now + timedelta(hours=36)]
    print(f"now={now.isoformat()} periods={len(periods)} upcoming={[(s.isoformat(), v) for s, e, v in upcoming]}")
    if not upcoming:
        # debug structure
        def keys(node, depth=0):
            if depth>4: return
            if isinstance(node, dict):
                print("  "*depth, list(node.keys())[:12])
                for v in list(node.values())[:3]: keys(v, depth+1)
            elif isinstance(node, list) and node:
                print("  "*depth, f"list[{len(node)}]")
                keys(node[0], depth+1)
        keys(data)
        # fallback: 36h county forecast for Taipei
        try:
            r = requests.get("https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-C0032-001",
                             params={"Authorization": key, "locationName": "臺北市"}, timeout=30)
            r.raise_for_status()
            d2 = r.json()
            for loc in d2.get("records", {}).get("location", []):
                for el in loc.get("weatherElement", []):
                    if el.get("elementName") == "MinT":
                        for t in el.get("time", []):
                            s = parse_time(t.get("startTime")); e = parse_time(t.get("endTime"))
                            try: v = float(t["parameter"]["parameterName"])
                            except Exception: continue
                            if s and (e or s) >= now and s <= now + timedelta(hours=36):
                                upcoming.append((s, e, v))
            upcoming.sort()
            print(f"fallback upcoming={[(s.isoformat(), v) for s,e,v in upcoming]}")
        except Exception as ex:
            print(f"fallback failed: {ex}")
    if not upcoming:
        print("no upcoming MinT periods found; check API structure")
        sys.exit(1)
    cold = [(s, e, v) for s, e, v in upcoming if v <= THRESHOLD]
    state = load_state()
    alerted = set(state.get("alerted_dates", []))
    if not cold:
        print(f"min forecast {min(v for _,_,v in upcoming)}C above threshold {THRESHOLD}C; no alert")
        save_state(state)
        return
    s, e, v = min(cold, key=lambda x: x[2])
    date_key = s.strftime("%Y-%m-%d")
    if date_key in alerted:
        print(f"already alerted for {date_key}; skip")
        return
    end_txt = e.strftime("%m/%d %H:%M") if e else ""
    msg = (f"🥶 北投低溫預警\n預報 {s.strftime('%m/%d %H:%M')}–{end_txt} 最低溫約 {v:.0f}°C"
           f"（門檻 ≤{THRESHOLD:.0f}°C）。\n外出／遛狗記得防風防水外套加保暖層，留意體感會更冷。")
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = os.environ["TELEGRAM_CHAT_ID"]
    resp = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                         json={"chat_id": chat, "text": msg}, timeout=30)
    resp.raise_for_status()
    alerted.add(date_key)
    state["alerted_dates"] = sorted(alerted)[-30:]
    state["last_alert_at"] = now.isoformat()
    state["last_min_temp"] = v
    save_state(state)
    print(f"alert sent for {date_key}: {v}C")

if __name__ == "__main__":
    main()
