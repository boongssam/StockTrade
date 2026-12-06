"""실행: python test_bot.py  (키움·텔레그램·실제 DB는 건드리지 않음. 시세와 주문은 가짜로 바꿔 끼움)"""
from datetime import datetime

import bot

bot.db = bot.open_db(":memory:")
prices = {"005930": 55000, "AAPL": 90.0, "000660": 39000}
names = {"005930": "삼성전자", "AAPL": "애플", "000660": "SK하이닉스"}
orders = []
bot.quote = lambda market, code, exch=None: (prices[code], names[code], "KRX" if market == "KR" else "ND")
bot.order = lambda *a: orders.append(a) or f"N{len(orders)}"


def expect_error(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("ValueError가 나야 함")


# 입력 검사와 1회 한도 (국내 5만원, 미국 100달러)
assert bot.parse_add(["005930", "매수", "50,000", "1"]) == ("KR", "005930", "매수", 50000.0, 1)
assert bot.parse_add(["aapl", "매도", "95.5", "1"]) == ("US", "AAPL", "매도", 95.5, 1)
assert bot.parse_add(["BRK.B", "매수", "50", "1"])[0] == "US"
for bad in (["005930", "매수", "50000"], ["005930", "사자", "50000", "1"], ["005930", "매수", "500.5", "1"],
            ["005930", "매수", "nan", "1"], ["AAPL", "매수", "-1", "1"], ["AAPL", "매수", "10", "0"],
            ["AAPL", "매수", "abc", "1"], ["12AB", "매수", "10", "1"],
            ["005930", "매수", "50000", "2"], ["AAPL", "매수", "60", "2"]):  # 마지막 둘: 한도 초과
    expect_error(lambda: bot.parse_add(bad))

# 등록: 현재가 대비 방향(이하/이상)이 붙는다
assert "삼성전자(005930) 50,000원 이하 매수 x 1주 (승인 대기)" in bot.handle("/add 005930 매수 50000 1")
assert "애플(AAPL) $95.50 이상 매도 x 1주" in bot.handle("/add AAPL 매도 95.5 1")
assert bot.handle("/list").count("\n") == 1
assert "삭제" in bot.handle("/del 1") and "없어요" in bot.handle("/del 1")
assert "/add" in bot.handle("/start")

# 사전 승인: #2만 남아 있음
text, markup = bot.handle("/approve")
assert "#2" in text and "#1" not in text
ok, no = (b["callback_data"] for b in markup["inline_keyboard"][0])
assert len(ok.encode()) <= 64  # 텔레그램 callback_data 한도
bot.db.execute("UPDATE targets SET created='2000-01-01 00:00:00'")  # 요청 이전에 등록된 것처럼
bot.handle("/add 000660 매수 40000 1")
bot.db.execute("UPDATE targets SET created='2999-01-01 00:00:00' WHERE code='000660'")  # 요청 이후 등록
assert bot.on_button(no).startswith("거절") and "승인됨" not in bot.handle("/list")
assert bot.on_button(ok) == "1건 승인했어요"
assert "(AAPL) $95.50 이상 매도 x 1주 (승인됨)" in bot.handle("/list") and "(000660) 40,000원 이상 매수 x 1주 (승인 대기)" in bot.handle("/list")
assert bot.on_button("ok|2000-01-01 21:00:00").startswith("지난")  # 지난 요청 버튼은 무시
assert bot.on_button("hack|" + ok.split("|")[1]) == "알 수 없는 버튼이에요"
text, _ = bot.approval_request(reset=True)  # 다음 날 저녁: 어제 승인은 만료
assert "#2" in text and "000660" in text and "승인됨" not in bot.handle("/list")

# 장 시간
assert bot.market_open("KR", datetime(2026, 12, 7, 9, 0))           # 월 09:00
assert not bot.market_open("KR", datetime(2026, 12, 7, 15, 25))     # 종가 동시호가
assert not bot.market_open("KR", datetime(2026, 12, 5, 10, 0))      # 토요일
assert bot.market_open("US", datetime(2026, 12, 7, 9, 30, tzinfo=bot.NY))
assert not bot.market_open("US", datetime(2026, 12, 7, 16, 0, tzinfo=bot.NY))
assert bot.market_open("US", datetime(2026, 12, 7, 23, 30, tzinfo=bot.ZoneInfo("Asia/Seoul")))  # 한국 23:30 = 뉴욕 09:30 (겨울)
assert bot.hit(50000, 55000, 50000) and not bot.hit(50000, 55000, 50100)  # 내려와야 도달
assert bot.hit(95.5, 90, 96) and not bot.hit(95.5, 90, 95)                # 올라가야 도달

# 시세 감시 → 주문 (장은 열렸다고 가정)
bot.market_open = lambda market: True
bot.db.execute("UPDATE targets SET status='approved'")
assert bot.check_targets() == [] and orders == []              # 아직 도달 안 함
prices["AAPL"] = 96.0
msgs = bot.check_targets()
assert len(msgs) == 1 and msgs[0].startswith("[주문 완료]") and orders == [("US", "AAPL", "ND", "매도", 1, 96.0)]
assert bot.check_targets() == [] and len(orders) == 1          # 같은 주문이 다시 나가지 않음
assert "(주문 완료)" in bot.handle("/list")

prices["000660"] = 51000  # 도달했지만 지금 가격으론 한도(5만원) 초과
assert bot.check_targets()[0].startswith("[주문 안 함]") and len(orders) == 1

bot.handle("/add 005930 매도 49000 1")  # 현재가 56000 → 49000 이하로 내려오면 매도
bot.db.execute("UPDATE targets SET status='approved' WHERE status='pending'")
prices["005930"] = 48000


def broken(*a):
    raise RuntimeError("키움 8005: 테스트")


bot.order = broken
assert bot.check_targets()[0].startswith("[주문 실패]") and "(실패)" in bot.handle("/list")
assert bot.check_targets() == []                                # 실패한 것도 다시 주문하지 않음
print("OK")
