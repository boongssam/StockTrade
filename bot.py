"""텔레그램 봇: 목표가 등록, 저녁 사전 승인, 장중 시세 감시 후 주문. 실행: python bot.py (Ctrl+C로 종료)

  /add 005930 매수 50000 1    국내 (6자리 코드)
  /add AAPL 매도 95.5 1       미국 (티커)
  /list                        목록
  /del 3                       3번 삭제
  /approve                     지금 승인 요청 받기 (매일 21:00에는 자동)
"""
import os
import sqlite3
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

from check_connection import kiwoom, kiwoom_token, load_env, post

APPROVAL_TIME = "21:00"  # 미국장 개장(22:30, 겨울 23:30) 전. 서버 시간대가 한국이어야 한다
CAP = {"KR": 50_000, "US": 100}  # 1회 최대 주문 금액 (원, 달러)
CHECK_EVERY = 10  # 시세 확인 간격(초)
NY = ZoneInfo("America/New_York")
HELP = __doc__.split("\n\n", 1)[1]
USAGE = "형식: /add 종목코드 매수|매도 가격 수량\n예) /add 005930 매수 50000 1"
STATUS = {"pending": "승인 대기", "approved": "승인됨", "ordering": "주문 중·앱에서 확인",
          "ordered": "주문 완료", "error": "실패"}
COLS = "id, market, code, name, side, price, qty, status, ref_price"
db = None
_token = [None, 0.0]


def open_db(path="trade.db"):
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE IF NOT EXISTS targets(
        id INTEGER PRIMARY KEY,
        market TEXT, code TEXT, side TEXT, price REAL, qty INTEGER,
        status TEXT DEFAULT 'pending',
        created TEXT DEFAULT (datetime('now', 'localtime')))""")
    for col in ("name TEXT", "exch TEXT", "ref_price REAL", "ord_no TEXT"):
        try:
            conn.execute(f"ALTER TABLE targets ADD COLUMN {col}")
        except sqlite3.OperationalError:  # 이미 있음
            pass
    conn.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    return conn


def tg(method, **body):
    return post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{method}", body)


def token():
    if time.time() - _token[1] > 3600:  # 한 시간마다 새로 받는다
        _token[:] = [kiwoom_token(), time.time()]
    return _token[0]


def quote(market, code, exch=None):
    """(현재가, 종목명, 거래소). 미국은 거래소를 모르면 나스닥·뉴욕·아멕스 순으로 찾는다."""
    if market == "KR":
        d = kiwoom("ka10001", "/api/dostk/stkinfo", {"stk_cd": code}, token())
        if not d.get("stk_nm") or not d.get("cur_prc"):
            raise ValueError(f"종목을 찾을 수 없어요: {code}")
        return abs(int(d["cur_prc"])), d["stk_nm"], "KRX"  # cur_prc는 "+70000"처럼 부호가 붙어 온다
    for ex in [exch] if exch else ["ND", "NY", "NA"]:
        try:
            d = kiwoom("usa20100", "/api/us/mrkcond", {"stex_tp": ex, "stk_cd": code}, token())
        except RuntimeError:
            continue
        if d.get("cur_prc") and float(d["cur_prc"]):
            return abs(float(d["cur_prc"])), d.get("stk_nm") or code, ex
    raise ValueError(f"종목을 찾을 수 없어요: {code}")


def order(market, code, exch, side, qty, price):
    """현재가 지정가 주문. 주문번호를 돌려준다."""
    if market == "KR":
        d = kiwoom("kt10000" if side == "매수" else "kt10001", "/api/dostk/ordr", {
            "dmst_stex_tp": "KRX", "stk_cd": code, "ord_qty": str(qty),
            "ord_uv": str(int(price)), "trde_tp": "0", "cond_uv": ""}, token())
    else:
        d = kiwoom("ust20000" if side == "매수" else "ust20001", "/api/us/ordr", {
            "stex_tp": exch, "stk_cd": code, "ord_qty": str(qty),
            "ord_uv": f"{price:.2f}", "trde_tp": "00", "stop_pric": ""}, token())
    return d.get("ord_no")


def market_open(market, now=None):
    if market == "KR":  # 15:20 이후는 종가 동시호가라 제외. 공휴일은 모름 → 주문이 거부되면 실패 처리
        now = now or datetime.now()
        return now.weekday() < 5 and "09:00" <= now.strftime("%H:%M") < "15:20"
    now = (now or datetime.now(NY)).astimezone(NY)
    return now.weekday() < 5 and "09:30" <= now.strftime("%H:%M") < "16:00"


def hit(target, ref, cur):
    # 등록 때 현재가보다 낮은 목표면 내려와야, 높은 목표면 올라가야 도달
    return cur <= target if target < ref else cur >= target


def money(market, v):
    return f"{int(v):,}원" if market == "KR" else f"${v:,.2f}"


def parse_add(args):
    if len(args) != 4:
        raise ValueError(USAGE)
    code, side, price, qty = args
    code = code.upper()
    market = "KR" if len(code) == 6 and code[0].isdigit() else "US"
    if market == "US" and not (len(code) <= 6 and code.replace(".", "").isalpha()):
        raise ValueError(f"종목코드를 확인해주세요: {code}\n국내는 6자리 숫자, 미국은 티커(AAPL)")
    if side not in ("매수", "매도"):
        raise ValueError("매수 또는 매도로 적어주세요\n" + USAGE)
    try:
        price, qty = float(price.replace(",", "")), int(qty)
    except ValueError:
        raise ValueError(USAGE) from None
    if not (0 < price < 1e9 and 0 < qty < 1e6):  # nan·inf도 여기서 걸러진다
        raise ValueError("가격과 수량은 0보다 큰 정상 숫자여야 해요")
    if market == "KR" and price != int(price):
        raise ValueError("국내 주식 가격은 원 단위 정수로 적어주세요")
    if price * qty > CAP[market]:
        raise ValueError(f"1회 한도를 넘어요: {money(market, price * qty)} (한도 {money(market, CAP[market])})")
    return market, code, side, price, qty


def fmt(row):
    id_, market, code, name, side, price, qty, status, ref = row
    cond = f" {'이하' if price < ref else '이상'}" if ref else ""
    return (f"#{id_} [{'국내' if market == 'KR' else '미국'}] {name or ''}({code}) "
            f"{money(market, price)}{cond} {side} x {qty}주 ({STATUS.get(status, status)})")


def approval_request(reset):
    """승인 요청 메시지와 버튼. reset=True면 어제 승인을 만료시키고 전체를 다시 묻는다."""
    if reset:
        db.execute("UPDATE targets SET status='pending' WHERE status='approved'")
        db.commit()
    rows = db.execute(f"SELECT {COLS} FROM targets WHERE status='pending' ORDER BY id").fetchall()
    if not rows:
        return None
    # 버튼에 요청 시각을 넣어, 이 메시지에 보인 목표만 승인되게 한다 (이후 /add 한 것은 제외)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    text = (f"[사전 승인 요청] {ts[5:16]}\n승인하면 오늘 밤 미국장과 다음 국내장에서만 유효해요.\n\n"
            + "\n".join(map(fmt, rows)))
    buttons = [[{"text": "전체 승인", "callback_data": f"ok|{ts}"},
                {"text": "거절", "callback_data": f"no|{ts}"}]]
    return text, {"inline_keyboard": buttons}


def on_button(data):
    action, _, ts = data.partition("|")
    if ts[:10] != date.today().isoformat():
        return "지난 승인 요청이라 처리하지 않았어요. /approve 로 다시 요청하세요"
    if action == "no":
        return "거절했어요. 이번에는 실행하지 않아요"
    if action != "ok":
        return "알 수 없는 버튼이에요"
    n = db.execute("UPDATE targets SET status='approved' WHERE status='pending' AND created <= ?", (ts,)).rowcount
    db.commit()
    return f"{n}건 승인했어요"


def check_targets():
    """승인된 목표 중 장이 열린 것의 시세를 보고, 도달하면 주문. 알림 메시지 목록을 돌려준다."""
    msgs = []
    rows = db.execute("SELECT id, market, code, name, exch, side, price, qty, ref_price FROM targets "
                      "WHERE status='approved' AND ref_price IS NOT NULL").fetchall()
    for id_, market, code, name, exch, side, target, qty, ref in rows:
        if not market_open(market):
            continue
        try:
            cur = quote(market, code, exch)[0]
        except Exception as e:  # 일시적 오류는 다음 바퀴에 다시
            print("시세 오류:", code, e)
            continue
        if not hit(target, ref, cur):
            continue
        label = f"#{id_} {name}({code}) {side} {qty}주 @ {money(market, cur)}"
        if cur * qty > CAP[market]:
            db.execute("UPDATE targets SET status='error' WHERE id=?", (id_,))
            db.commit()
            msgs.append(f"[주문 안 함] {label}\n금액 {money(market, cur * qty)}이 1회 한도 {money(market, CAP[market])}를 넘어요")
            continue
        # 주문 전에 상태부터 바꿔 둔다: 도중에 꺼져도 같은 주문이 두 번 나가지 않게
        db.execute("UPDATE targets SET status='ordering' WHERE id=?", (id_,))
        db.commit()
        try:
            ord_no = order(market, code, exch, side, qty, cur)
            db.execute("UPDATE targets SET status='ordered', ord_no=? WHERE id=?", (ord_no, id_))
            msgs.append(f"[주문 완료] {label}\n주문번호 {ord_no} (체결 여부는 키움 앱에서 확인)")
        except Exception as e:
            db.execute("UPDATE targets SET status='error' WHERE id=?", (id_,))
            msgs.append(f"[주문 실패] {label}\n{e}\n주문이 들어갔는지 키움 앱에서 확인해주세요")
        db.commit()
    return msgs


def handle(text):
    cmd, *args = text.split()
    if cmd == "/add":
        market, code, side, price, qty = parse_add(args)
        cur, name, exch = quote(market, code)
        new = db.execute("INSERT INTO targets(market, code, side, price, qty, name, exch, ref_price) "
                         "VALUES (?,?,?,?,?,?,?,?)", (market, code, side, price, qty, name, exch, cur)).lastrowid
        db.commit()
        row = db.execute(f"SELECT {COLS} FROM targets WHERE id=?", (new,)).fetchone()
        return f"등록했어요 (현재가 {money(market, cur)})\n{fmt(row)}"
    if cmd == "/list":
        rows = db.execute(f"SELECT {COLS} FROM targets ORDER BY id").fetchall()
        return "\n".join(map(fmt, rows)) or "등록된 목표가가 없어요"
    if cmd == "/del":
        if len(args) != 1 or not args[0].isdigit():
            raise ValueError("형식: /del 번호")
        n = db.execute("DELETE FROM targets WHERE id=?", (int(args[0]),)).rowcount
        db.commit()
        return f"#{args[0]} 삭제했어요" if n else f"#{args[0]} 은 없어요"
    if cmd == "/approve":
        return approval_request(reset=False) or "승인 대기 중인 목표가가 없어요"
    return HELP


def send(me, reply):
    text, markup = reply if isinstance(reply, tuple) else (reply, None)
    tg("sendMessage", chat_id=me, text=text, **({"reply_markup": markup} if markup else {}))


def on_update(u, me):
    if "callback_query" in u:
        q = u["callback_query"]
        if str(q["from"]["id"]) != me:
            return
        result = on_button(q.get("data", ""))
        tg("answerCallbackQuery", callback_query_id=q["id"])
        # 버튼을 없애 두 번 누르지 못하게 하고, 결과를 같은 메시지에 붙인다
        tg("editMessageText", chat_id=me, message_id=q["message"]["message_id"],
           text=q["message"]["text"] + "\n\n→ " + result)
        print("[버튼]", result)
        return
    m = u.get("message") or {}
    # 내 chat ID가 아닌 사람의 메시지는 무시 (봇은 누구나 검색해서 말을 걸 수 있다)
    if str(m.get("chat", {}).get("id")) != me or "text" not in m:
        return
    try:
        reply = handle(m["text"])
    except ValueError as e:
        reply = str(e)
    except Exception as e:
        reply = f"처리 중 오류: {e}"
    print(">", m["text"])
    send(me, reply)


def main():
    global db
    load_env()
    db = open_db()
    me = os.environ["TELEGRAM_CHAT_ID"]
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/getUpdates"
    offset = 0
    last_check = 0.0
    print(f"봇 실행 중... 매일 {APPROVAL_TIME} 승인 요청, 장중 {CHECK_EVERY}초마다 시세 확인 (종료: Ctrl+C)")
    while True:
        today = date.today().isoformat()
        asked = db.execute("SELECT v FROM meta WHERE k='asked'").fetchone()
        if datetime.now().strftime("%H:%M") >= APPROVAL_TIME and (asked or [None])[0] != today:
            try:
                req = approval_request(reset=True)
                if req:
                    send(me, req)
                db.execute("INSERT OR REPLACE INTO meta VALUES ('asked', ?)", (today,))
                db.commit()
                print("승인 요청", "보냄" if req else "없음(대기 목표 없음)")
            except Exception as e:  # 전송 실패 시 다음 바퀴에 다시 시도
                print("승인 요청 실패:", e)
        if time.time() - last_check >= CHECK_EVERY:
            last_check = time.time()
            for msg in check_targets():
                print(msg)
                try:
                    send(me, msg)
                except Exception as e:
                    print("알림 전송 실패:", e)
        try:
            # 대기 5초: 윈도우에서는 이 대기가 끝나야 Ctrl+C가 먹힌다
            updates = post(url, {"offset": offset, "timeout": 5}, timeout=15)["result"]
        except Exception as e:  # 인터넷 끊김 등: 봇이 죽지 않고 다시 시도
            print("수신 오류, 5초 후 재시도:", e)
            time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            try:
                on_update(u, me)
            except Exception as e:
                print("처리 중 오류:", e)


if __name__ == "__main__":
    main()
