"""연결 확인: 키움 토큰 발급 → 국내 잔고·예수금, 미국 예수금 조회 → 텔레그램으로 전송.
조회만 하고 주문은 하지 않는다. 실행: python check_connection.py
"""
import json
import os
import urllib.error
import urllib.request
from datetime import datetime

BASE = "https://api.kiwoom.com"  # 실전. 모의투자는 https://mockapi.kiwoom.com (키도 따로)
KEYS = ["KIWOOM_APP_KEY", "KIWOOM_SECRET_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]


def load_env(path=".env"):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def post(url, body, headers=None, timeout=10):
    req = urllib.request.Request(
        url,
        json.dumps(body).encode(),
        # 키움 보안장비가 파이썬 기본 User-Agent(Python-urllib)를 서버 IP에서 막아서 바꿔 보낸다
        {"Content-Type": "application/json;charset=UTF-8", "User-Agent": "Mozilla/5.0", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        # 서버가 알려주는 실패 사유(IP 미등록, 키 오류 등)를 그대로 보여준다
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='replace')}") from None


def kiwoom(api_id, path, body, token):
    d = post(BASE + path, body, {"api-id": api_id, "authorization": f"Bearer {token}"})
    if str(d.get("return_code") or 0) != "0":
        raise RuntimeError(f"키움 {api_id} 오류 {d.get('return_code')}: {d.get('return_msg')}")
    return d


def kiwoom_token():
    d = post(BASE + "/oauth2/token", {
        "grant_type": "client_credentials",
        "appkey": os.environ["KIWOOM_APP_KEY"],
        "secretkey": os.environ["KIWOOM_SECRET_KEY"],
    })
    if not d.get("token"):
        raise RuntimeError(f"토큰 발급 실패 {d.get('return_code')}: {d.get('return_msg')}")
    return d["token"]


def won(s):
    # 키움 금액은 "-00000001234" 같은 0 채움 부호 문자열
    return f"{int(s or 0):,}원"


def domestic(token):
    dep = kiwoom("kt00001", "/api/dostk/acnt", {"qry_tp": "3"}, token)
    bal = kiwoom("kt00018", "/api/dostk/acnt", {"qry_tp": "1", "dmst_stex_tp": "KRX"}, token)
    lines = [
        "[국내]",
        f"예수금 {won(dep.get('entr'))} / 주문가능 {won(dep.get('ord_alow_amt'))}",
        f"총평가 {won(bal.get('tot_evlt_amt'))} / 손익 {won(bal.get('tot_evlt_pl'))} ({bal.get('tot_prft_rt')}%)",
    ]
    # shortcut: 연속조회(cont-yn) 없이 첫 페이지만 표시, 보유 종목이 많아지면 추가
    for s in bal.get("acnt_evlt_remn_indv_tot", []):
        lines.append(f"- {s['stk_nm']} {int(s['rmnd_qty'])}주 현재가 {won(s['cur_prc'])} ({s['prft_rt']}%)")
    return lines


def overseas(token):
    d = kiwoom("ust21110", "/api/us/acnt", {}, token)
    lines = ["[미국]", f"원화예수금 {won(d.get('krw_entra'))}"]
    for c in d.get("result_list", []):
        lines.append(f"{c.get('crnc_code')} 예수금 {c.get('fc_entra')} / 주문가능 {c.get('fc_ord_alowa')}")
    return lines


def telegram(text):
    post(
        f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
        {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text},
    )


def main():
    load_env()
    missing = [k for k in KEYS if not os.environ.get(k)]
    if missing:
        raise SystemExit(f".env 에 값을 채워주세요: {', '.join(missing)}")

    token = kiwoom_token()
    print("키움 토큰 발급 OK")
    lines = [f"연결 확인 {datetime.now():%Y-%m-%d %H:%M}", ""] + domestic(token) + [""]
    try:
        lines += overseas(token)
    except RuntimeError as e:  # 해외주식 미신청 계좌일 수 있으니 국내 결과는 그대로 보낸다
        lines += ["[미국] 조회 실패", str(e)]

    text = "\n".join(lines)
    print(text)
    telegram(text)
    print("텔레그램 전송 OK")


assert won("-00000001234") == "-1,234원" and won("000000000718000") == "718,000원" and won("") == "0원"

if __name__ == "__main__":
    main()
