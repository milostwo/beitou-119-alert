#!/usr/bin/env python3
"""北投區 119 火災 Telegram 預警。
資料來源：https://dawn.tw/119/（POST 回傳 JSON 陣列）
環境變數：TELEGRAM_BOT_TOKEN、TELEGRAM_CHAT_ID
狀態檔：fire_state.json（記錄已通知案件，避免重複）
"""
import json, os, time, urllib.parse, urllib.request
from pathlib import Path

URL = "https://dawn.tw/119/"
STATE_FILE = Path(__file__).with_name("fire_state.json")
DISTRICT = os.getenv("DISTRICT", "北投區")
KEYWORD = os.getenv("KEYWORD", "火災")

def fetch_cases():
    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(URL, data=b"", method="POST",
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
                         "X-Requested-With": "XMLHttpRequest",
                         "Referer": URL,
                         "Accept": "application/json, text/javascript, */*; q=0.01"})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode("utf-8", "replace").strip()
            if not raw:
                raise ValueError("empty response")
            return json.loads(raw)
        except Exception as e:
            last_err = e
            print(f"fetch attempt {attempt+1} failed: {e}")
            time.sleep(5)
    raise last_err

def send_telegram(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = os.environ["TELEGRAM_CHAT_ID"]
    body = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def main():
    cases = fetch_cases()
    state = {}
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    seen = state.get("seen", {})  # key -> 上次執行狀況
    for c in cases:
        place = c.get("csPlaceFuzzy", "")
        kind = c.get("csKindName", "")
        if DISTRICT not in place or KEYWORD not in kind:
            continue
        key = f"{c.get('inTime')}|{place}"
        status = c.get("caseStatus", "")
        if key not in seen:
            msg = (f"🚨 北投區火災案件\n"
                   f"🕒 受理時間：{c.get('inTime')}\n"
                   f"🔥 案類：{kind}\n"
                   f"📍 地點：{place}\n"
                   f"📋 執行狀況：{status}\n"
                   f"{URL}")
            send_telegram(msg)
            print("已通知新案件:", key)
        elif seen[key] != status:
            msg = (f"🔄 北投區火災案件更新\n"
                   f"🕒 受理時間：{c.get('inTime')}\n"
                   f"📍 地點：{place}\n"
                   f"📋 執行狀況：{seen[key]} → {status}\n"
                   f"{URL}")
            send_telegram(msg)
            print("已通知狀態更新:", key)
        seen[key] = status
    # 只保留最近 50 件
    state["seen"] = dict(list(seen.items())[-50:])
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"檢查完成，共 {len(cases)} 件案件")

if __name__ == "__main__":
    main()
