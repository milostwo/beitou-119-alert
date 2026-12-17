import os
import requests

API_KEY = os.environ["CWA_API_KEY"]

url = (
    "https://opendata.cwa.gov.tw/api/v1/rest/datastore/"
    "F-D0047-061"
)

response = requests.get(
    url,
    headers={"Authorization": API_KEY},
    params={"format": "JSON"},
    timeout=30
)

response.raise_for_status()

data = response.json()

if data.get("success") != "true":
    raise RuntimeError(f"氣象 API 回傳異常：{data}")

print("中央氣象署 API 連線成功！")
print("資料集：臺北市未來3天天氣預報")
print("回傳資料欄位：", list(data.keys()))
