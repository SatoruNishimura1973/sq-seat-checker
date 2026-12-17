# ===== 実行期間制御 =====
import sys
from datetime import date

FLIGHT_DATE = date(2027, 1, 29)

_today = date.today()
if _today > FLIGHT_DATE:
    print(f"フライト日（{FLIGHT_DATE}）を過ぎています。ワークフローを停止します。")
    import os, requests
    def _disable():
        repo    = os.environ.get('GITHUB_REPOSITORY', '')
        wf_name = os.environ.get('GITHUB_WORKFLOW', '')
        headers = {
            'Authorization': f'Bearer {os.environ["GITHUB_TOKEN"]}',
            'Accept': 'application/vnd.github+json'
        }
        r = requests.get(f'https://api.github.com/repos/{repo}/actions/workflows', headers=headers)
        for wf in r.json().get('workflows', []):
            if wf['name'] == wf_name:
                requests.put(
                    f'https://api.github.com/repos/{repo}/actions/workflows/{wf["id"]}/disable',
                    headers=headers
                )
                print(f"ワークフロー '{wf_name}' を自動無効化しました")
                break
    _disable()
    sys.exit(0)

print(f"フライトまで残り {(FLIGHT_DATE - _today).days} 日")
# =======================

import asyncio
import os
import requests
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

BOOKING_REF  = os.environ['BOOKING_REF']
LAST_NAME    = os.environ['LAST_NAME']
GITHUB_TOKEN = os.environ['GITHUB_TOKEN']
GITHUB_REPO  = os.environ['GITHUB_REPOSITORY']
CURRENT_SEAT = '31B'

AISLE_COLS = {'C', 'D', 'G', 'H', 'J'}

def notify_issue(aisle_seats):
    url = f"https://api.github.com/repos/{GITHUB_REPO}/issues"
    headers = {
        'Authorization': f'Bearer {GITHUB_TOKEN}',
        'Accept': 'application/vnd.github+json'
    }
    body = f"""## 通路側席が空きました！

**予約番号:** {BOOKING_REF}
**現在の座席:** {CURRENT_SEAT}
**空き通路側席:** {', '.join(sorted(aisle_seats))}

### 今すぐ座席を変更する
👉 https://www.singaporeair.com/en_UK/jp/plan-travel/yourbooking/managebooking/

---

### 変更が完了したら — 自動チェックを手動で止める方法

1. 以下のURLを開く
   👉 https://github.com/{GITHUB_REPO}/actions/workflows/check_seats.yml

2. 右上の「**...**」（三点メニュー）をクリック

3. 「**Disable workflow**」を選択

4. 確認ダイアログで「**Disable workflow**」をクリックして完了

> ※ 自動停止は {FLIGHT_DATE}（フライト翌日）に行われますが、
> 座席変更が完了次第、上記手順での即時停止をお勧めします。

---
*GitHub Actionsによる自動通知*
"""
    r = requests.post(url, json={
        'title': f'[SQ] 通路側席が空きました - {BOOKING_REF}',
        'body': body
    }, headers=headers)
    print(f"Issue作成: {r.status_code} {r.json().get('html_url', '')}")

async def check():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=[
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-blink-features=AutomationControlled',
            ]
        )
        ctx = await browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            viewport={'width': 1280, 'height': 800},
            extra_http_headers={
                'Accept-Language': 'ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            }
        )
        page = await ctx.new_page()

        # ボット検出回避：navigator.webdriver フラグを削除
        await page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            window.chrome = { runtime: {} };
        """)

        try:
            print("Manage Bookingにアクセス中...")
            await page.goto(
                'https://www.singaporeair.com/en_UK/jp/plan-travel/yourbooking/managebooking/',
                timeout=60000, wait_until='domcontentloaded'
            )
            for sel in ['#onetrust-accept-btn-handler', 'button:text("Accept All")']:
                try:
                    await page.click(sel, timeout=4000)
                    break
                except:
                    pass
            await page.wait_for_selector('input', timeout=20000)
            inputs = await page.query_selector_all('input[type="text"], input:not([type])')
            if len(inputs) >= 2:
                await inputs[0].fill(BOOKING_REF)
                await inputs[1].fill(LAST_NAME)
            await page.click('button[type="submit"]')
            await page.wait_for_load_state('networkidle', timeout=60000)
            for text in ['Seat', '座席']:
                try:
                    await page.click(f'a:text("{text}"), button:text("{text}")', timeout=5000)
                    await page.wait_for_load_state('networkidle', timeout=15000)
                    break
                except:
                    pass
            seat_elements = await page.query_selector_all(
                '[data-seat], [aria-label*="seat"], [class*="seat-btn"], [class*="seatBtn"]'
            )
            aisle_found = set()
            for el in seat_elements:
                seat_id = (
                    await el.get_attribute('data-seat') or
                    await el.get_attribute('aria-label') or
                    await el.text_content() or ''
                ).strip().upper()
                class_name  = (await el.get_attribute('class') or '').lower()
                is_occupied = any(w in class_name for w in
                                  ['unavailable', 'occupied', 'taken', 'disabled', 'selected'])
                is_disabled = await el.get_attribute('aria-disabled') == 'true'
                if seat_id and not is_occupied and not is_disabled:
                    for col in AISLE_COLS:
                        if seat_id.endswith(col):
                            aisle_found.add(seat_id)
            print(f"空き通路側席: {aisle_found or 'なし'}")
            if aisle_found:
                notify_issue(aisle_found)
        except PWTimeout:
            print("タイムアウト発生（SQサイトがアクセスを制限している可能性があります）")
        except Exception as e:
            print(f"エラー: {type(e).__name__}: {e}")
            raise
        finally:
            await page.screenshot(path='screenshot.png')
            await browser.close()

if __name__ == '__main__':
    asyncio.run(check())
