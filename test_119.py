import requests
from bs4 import BeautifulSoup

URL = "https://service119.119.gov.taipei/service119/accCase"

print("開始測試臺北市119網站...")

response = requests.get(
    URL,
    timeout=30,
    headers={"User-Agent": "Mozilla/5.0"}
)

print("HTTP 狀態碼:", response.status_code)

response.raise_for_status()

soup = BeautifulSoup(response.text, "html.parser")

rows = soup.select("tr")

print("找到表格列數:", len(rows))

matches = []

for row in rows:
    columns = [
        col.get_text(" ", strip=True)
        for col in row.select("td")
    ]

    if len(columns) < 4:
        continue

    time, category, location, status = columns[:4]

    if "北投區" in location and "火災" in category:
        matches.append({
            "time": time,
            "category": category,
            "location": location,
            "status": status
        })

print("符合條件案件數:", len(matches))

for case in matches:
    print(case)

if not rows:
    print("未找到 HTML 表格，可能需要改用 JSON API。")
