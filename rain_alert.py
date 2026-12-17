import os
import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

message = (
    "☔ 降雨提醒系統測試成功！\n\n"
    "📍 目前測試地點：臺北市北投區\n"
    "✅ GitHub Actions 已成功連接 Telegram\n\n"
    "下一步將加入即時降雨監測。"
)

url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

response = requests.post(
    url,
    data={
        "chat_id": CHAT_ID,
        "text": message
    },
    timeout=30
)

response.raise_for_status()
print("Telegram 通知發送成功")
