#!/usr/bin/env python3
"""京都市バスの車両位置を取得し、Google スプレッドシートへ追記する。"""

from __future__ import annotations

import time
import urllib.error
import urllib.parse
import urllib.request
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import gspread

# ===== 設定：ここを環境に合わせて変更してください =====
ROUTE_KEYS = ["10393"]  # 取得したい routeKey を指定。複数なら ["9759", "9760"]
FROM_DISPLAY_PASS_NO = "1"
POLL_INTERVAL_SECONDS = 60

SPREADSHEET_ID = "1D_Js8qJ1YKSJgwwKKQiGNFXeU6ixesd7JoTW21m3lF4"
WORKSHEET_NAME = "datasheet"
SERVICE_ACCOUNT_FILE = "service-account.json"
# ======================================================

UPSTREAM_URL = (
    "https://kyotocity.bus-navigation.jp/wgsys/wgs_kyt/"
    "getMapApproachIcon.htm"
)
JST = ZoneInfo("Asia/Tokyo")
HEADERS = [
    "取得時刻（日本時間）",
    "routeKey",
    "緯度",
    "経度",
    "busCode",
    "congestionLevel",
    "busMarkImg",
]


def fetch_bus_data(route_keys: list[str]) -> list[dict]:
    """バス接近情報サイトからデータを取得する。"""
    route_key = route_keys[0]

    form = urllib.parse.urlencode({
        "locale": "ja",
        "language": "ja",
        "routeKeys": route_key,
        "fromDisplayPassNo": FROM_DISPLAY_PASS_NO,
        "fromSignpoleStringKey": "0",
        "destinationCd": "",
        "routeSelectNo": "0",
    }).encode("utf-8")

    request = urllib.request.Request(
        UPSTREAM_URL,
        data=form,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "User-Agent": "Mozilla/5.0 (compatible; BusPositionLogger/1.0)",
        },
    )

    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))

    items = payload.get("mapApproachData", [])
    if not isinstance(items, list):
        raise ValueError("応答の mapApproachData がリストではありません")

    # 添付のビューアと同様、type == "9" の車両情報だけを対象にする。
    return [item for item in items if str(item.get("type")) == "9"]


def open_worksheet():
    """サービスアカウントでスプレッドシートを開き、ヘッダーを準備する。"""
    client = gspread.service_account(filename=SERVICE_ACCOUNT_FILE)
    spreadsheet = client.open_by_key(SPREADSHEET_ID)

    try:
        worksheet = spreadsheet.worksheet(WORKSHEET_NAME)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=WORKSHEET_NAME, rows=1000, cols=len(HEADERS)
        )

    if worksheet.row_values(1) != HEADERS:
        if not worksheet.get("A1:G1") or not any(worksheet.row_values(1)):
            worksheet.update(range_name="A1:G1", values=[HEADERS])
        else:
            print("警告: 1行目が想定ヘッダーと異なるため、既存のヘッダーは変更しません。")
    return worksheet


def append_positions(worksheet, vehicles: list[dict], route_keys: list[str]) -> int:
    """今回の取得時刻を付け、車両ごとに1行ずつ追記する。"""
    acquired_at = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    rows = []

    for vehicle in vehicles:
        lat = vehicle.get("lat")
        lng = vehicle.get("lng")
        # 緯度・経度がないレコードはログに追加しない。
        if lat is None or lng is None:
            continue

        route_key = vehicle.get("routeKey")
        if route_key is None:
            # 応答に routeKey が含まれない場合、対象 routeKey が1件なら補完する。
            route_key = route_keys[0] if len(route_keys) == 1 else ""

        rows.append([
            acquired_at,
            str(route_key),
            lat,
            lng,
            vehicle.get("busCode", ""),
            vehicle.get("congestionLevel", ""),
            vehicle.get("busMarkImg"),
        ])

    if rows:
        worksheet.append_rows(rows, value_input_option="RAW")
    return len(rows)


def main() -> None:
    if not ROUTE_KEYS or any(not key.isdigit() for key in ROUTE_KEYS):
        raise ValueError("ROUTE_KEYS には数字のみの routeKey を指定してください")
    if SPREADSHEET_ID == "1lNWSPHftC3XDA5UazfUITNCbjJFcPQzRvXDpTpG9WwY":
        raise ValueError("SPREADSHEET_ID を設定してください")

    worksheet = open_worksheet()
    print(f"記録を開始します。routeKey={ROUTE_KEYS}, 間隔={POLL_INTERVAL_SECONDS}秒")
    print("終了するには Ctrl+C を押してください。")

    while True:
        started = time.monotonic()
        try:
            total_vehicles = 0
            total_written = 0

            for route_key in ROUTE_KEYS:
                vehicles = fetch_bus_data([route_key])

                # 応答にrouteKeyがない場合も、指定したrouteKeyを記録する
                for vehicle in vehicles:
                    vehicle["routeKey"] = route_key

                count = append_positions(worksheet, vehicles, [route_key])

                total_vehicles += len(vehicles)
                total_written += count

                print(
                    f"routeKey={route_key}: "
                    f"車両データ {len(vehicles)} 件、シート追記 {count} 件"
                )
            now = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
            print(
                f"[{now}] 合計: 車両データ {total_vehicles} 件、"
                f"シート追記 {total_written} 件"
            )
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError,
                gspread.GSpreadException, ValueError) as exc:
            print(f"取得またはシート書き込みエラー: {exc}")
        except Exception as exc:
            # 想定外の例外も表示し、定期実行自体は継続する。
            print(f"予期しないエラー: {type(exc).__name__}: {exc}")

        elapsed = time.monotonic() - started
        time.sleep(max(0, POLL_INTERVAL_SECONDS - elapsed))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n記録を終了しました。")
