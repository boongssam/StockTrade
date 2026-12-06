# 구글 클라우드(서울) 서버에 봇 올리기

목표: PC를 꺼도 구글 클라우드 서버에서 `bot.py`가 24시간 돌게 하기.

> **봇은 딱 한 곳에서만 실행하세요.** PC와 서버에서 동시에 켜면 텔레그램 메시지를 서로 뺏고,
> 각자 가진 `trade.db`로 **같은 주문이 두 번** 나갈 수 있어요.

> **꼭 서울 리전.** 키움은 해외 IP를 막아요(`Request Blocked`).

## 1. 계정 (직접 하셔야 해요)
- cloud.google.com → **무료로 시작하기**. 카드 등록이 필요해요. 무료 체험 크레딧 금액·기간은 가입 화면에서 확인하세요.
- 체험 중에는 직접 '유료 계정으로 업그레이드'를 누르기 전까지 크레딧을 넘는 요금이 청구되지 않아요.
  체험이 끝나면 업그레이드해야 서버가 계속 돌아요.
- 상단 프로젝트 선택 → **새 프로젝트** → 이름 `stocktrade`.
- 메뉴 → **결제 → 예산 및 알림**에서 월 예산(예: 10달러) 알림을 만들어 두세요.

## 2. 서버(VM) 만들기
메뉴 → **Compute Engine → VM 인스턴스** (처음이면 **API 사용 설정**을 눌러요) → **인스턴스 만들기**

| 항목 | 선택 |
|---|---|
| 이름 | stocktrade |
| 리전 | **asia-northeast3 (서울)**, 영역은 아무거나 |
| 머신 | **E2 → e2-micro** (봇은 작아서 충분해요. 서울은 무료 등급이 아니라 소액 요금이 나와요) |
| 부팅 디스크 | **변경 → Ubuntu → Ubuntu 24.04 LTS (x86/64)** |
| 방화벽 | HTTP·HTTPS 트래픽 허용 **체크하지 않음** |
| 네트워킹 → 네트워크 인터페이스 → 외부 IPv4 주소 | **고정 외부 IP 주소 예약** → 이름 `stocktrade-ip` |

**만들기** → 목록의 **외부 IP**를 키움 포털 **'계좌 App Key 관리'**에 등록하세요.
고정 IP는 VM에 붙어 있지 않으면 요금이 더 나와요. 그만 쓸 때는 VM과 함께 삭제하세요.

## 3. 서버 접속
VM 목록에서 **SSH** 버튼 → 브라우저에 서버 창이 열려요. 열쇠 파일은 필요 없어요.
붙여 넣기가 잘 안 되면 명령어를 **직접 입력**하세요.

## 4. 파일 올리기
서버 창 오른쪽 위 **파일 업로드(UPLOAD FILE)** → `bot.py`, `check_connection.py`, `.env`, `stocktrade.service` 4개 선택.
파일은 홈 폴더로 올라가요. `trade.db`는 올리지 마세요 (서버에서 새로 시작).

## 5. 서버 준비 (서버 창에서, 한 번만)
```bash
sudo timedatectl set-timezone Asia/Seoul
mkdir -p ~/StockTrade
mv bot.py check_connection.py .env stocktrade.service ~/StockTrade/
cd ~/StockTrade
sed -i "s/ubuntu/$USER/g" stocktrade.service
```
마지막 줄: 구글 클라우드는 접속 계정 이름이 `ubuntu`가 아니라 내 구글 계정 이름이라, 서비스 파일을 거기에 맞춰요.
`date`에 `KST`가 나오면 시간대 성공이에요.

## 6. 연결 확인 후 자동 실행 등록 (서버 창에서)
```bash
python3 check_connection.py
```
텔레그램에 잔고가 오면, PC의 봇이 꺼진 걸 확인하고:
```bash
sudo cp stocktrade.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now stocktrade
systemctl status stocktrade
```
`active (running)`이 보이면 끝 (`q`로 나가기). 텔레그램에 `/list`를 보내 확인하세요.

## 자주 쓰는 명령 (서버 창에서)
| 하고 싶은 것 | 명령 |
|---|---|
| 실시간 로그 보기 (나가기 Ctrl+C) | `journalctl -u stocktrade -f` |
| 봇 끄기 | `sudo systemctl stop stocktrade` |
| 봇 켜기 | `sudo systemctl start stocktrade` |
| 코드 바꾼 뒤 다시 시작 | 4단계로 파일 올리고 `mv bot.py ~/StockTrade/` 후 `sudo systemctl restart stocktrade` |

## 서버를 그만 쓸 때
VM **삭제** + **VPC 네트워크 → IP 주소**에서 `stocktrade-ip` **해제(삭제)**까지 해야 요금이 멈춰요.
