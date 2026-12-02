# AI 오피스 — 작업 지침 (AI 코딩 도구용)

이 저장소는 **자동화를 실행하고 상태를 보여 주는 대시보드**다(2026-10-02 픽셀 사무실 화면에서 일반 대시보드로 전환 — 사용자 결정). 한 사이트에 사무실(`/assembly`, `/home`, `/side`)이 여럿 있고, 각 사무실은 `app/workspaces/<id>.ts` 한 파일로 정의된다.

- **한국어로 대화한다.** 사용자는 개발자가 아니므로 전문용어 대신 쉬운 말로 안내한다.
- 대시보드: https://ai-office.smartjohn-d34.workers.dev — `/assembly`(국회) `/home`(홈) `/side`(부업). 주소는 비공개 취급(주소를 아는 사람은 누구나 시작 버튼을 누를 수 있다).
- 부업 사무실(`/side`, 2026-09-11)은 **팀 = 플랫폼(인스타 게시글·릴스·쇼츠·블로그), 자동화 = 계정**. 계정별 자동화 id 는 `insta_<계정>` 처럼 짓고, 코드는 플랫폼당 한 벌(`automations/insta/`)에 워크플로 입력값 `account` 와 계정별 비밀값으로 구분한다. 한 팀에 계정 3개(직원 6명)까지, 넘으면 같은 플랫폼 2팀을 연다. 새 사무실 추가 절차는 `new-automation` 스킬 부록.
- 설계 문서: `docs\superpowers\specs\2026-09-10-오피스-실행구조-재설계-design.md` (상태 규칙·실행 경로·화면 구성의 근거). 계획: `docs\superpowers\plans\`.

> **이 폴더 = 저장소 (사용자 결정 2026-09-10).** 이 폴더(`G:\내 드라이브\dev\자동화`) 자체가 git 저장소(GitHub `Junjaee/ai-office`, **공개**)이자 **구글 드라이브 동기화 폴더**다.
> **저장소가 공개라서**(2026-09-16 확인, 사용자 결정: 그대로 둔다) 커밋되는 것은 누구나 본다 — 코드·워크플로·상태 파일(`public/status/`)·실행 일지(`history/`) 전부. 그래서 **메일 제목·보낸사람·일정 내용처럼 의원실 내부 정보는 상태 파일·일지에 넣지 않고 건수만 남긴다**(`automations/mail/mail_gmail.py` 의 `safe_lines()` 가 본보기). 자세한 내용은 텔레그램 등 받는 사람에게만 보낸다. 개인 폴더(`ai-*/`)와 비밀값은 `.gitignore` 로 막혀 있다. 코드·워크플로·대시보드·문서·템플릿이 전부 여기 있고, 커밋·푸시하면 GitHub Actions·대시보드에 반영된다. 다른 곳에 복사본을 두고 작업하지 않는다.
> - 코드는 `automations/<id>/`, 개인 설정·메모는 `ai-<사무실>/NN_<이름>/`(예 `ai-assembly/01_국회회의록/`, `ai-home/01_가계부/`, `ai-side/01_인스타게시글_<계정>/`). 개인 폴더는 `.gitignore` 로 제외돼 GitHub 에 올라가지 않는다.
> - **비밀값 파일(`config.yaml`·`token.json`·`client_secret.json` 등)은 개인 폴더에 둬도 된다** — 드라이브에 올라가는 것은 괜찮다(사용자 결정 2026-09-10). 단 **커밋·코드·문서·채팅에는 절대 적지 않는다.** 자동화 실행용 값은 GitHub Secrets, 대시보드용은 Cloudflare Worker 비밀값·`.dev.vars`(gitignore). 코드는 `os.environ` 으로만 읽는다.
> - 비밀값 파일은 열어 보지 않는다. 필요하면 키 이름만 확인한다.
> - 새 자동화는 `/new-automation <이름>` 스킬(`.claude/skills/`)로 시작하고, 뼈대는 `templates/automation/` 을 복사한다.
> - **드라이브 폴더라서 생기는 제약**: `node_modules` 는 이 폴더에 설치하지 않는다(파일 수만 개가 클라우드로 올라가고, 드라이브 가상 디스크는 연결(junction)도 안 된다). npm 명령은 `bash scripts/npm.sh …` 로 돌린다 — 소스를 이 PC 의 로컬 작업 폴더(`%LOCALAPPDATA%\ai-office-node`)로 복사해 거기서 실행한다. git 작업 중 이상한 충돌이 나면 드라이브 동기화를 잠시 멈춘다.

---

## 화면이 보여 주는 것 (바꾸지 말 것)

- 직원 = 자동화의 하위 작업(`automations[].tasks[]`). **직원 이름은 직업 이름**(`tasks[].title` — "속기사", "사서", "메일 연락관"; 사용자 결정 2026-11-24)이고, 업무명(`tasks[].name`)은 그 아래 설명으로 쓴다. 사람 이름("김대리")은 쓰지 않는다 — 이름만 봐도 하는 일을 알 수 있어야 한다. 같은 일을 하는 직원이 여럿이면 앞에 구분을 붙인다(메일 연락관·회의 연락관). 사무실 안에서 겹치지 않아야 하고, 실제로 도는 자동화의 직원은 반드시 짓는다(`tests/board-rules.test.mjs` 가 검사). 화면에서는 `app/board-rules.ts` 의 `staffName()` 으로 읽는다.
- 직원 상태는 네 가지뿐: **쉬는 중 · 일하는 중 · 끝남 · 오류** (+ 아직 자동화 안 된 업무는 "준비 중"). 상태는 색만으로 구분하지 않고 **아이콘 + 글자**를 함께 쓴다(그림 문자 대신 선 아이콘).
- **화면 구성(대시보드, 2026-10-02 · 직원 중심으로 2026-11-24)**: 머리글(사무실 탭·마지막 확인) → 제목·전체 시작 → 배너 → 요약 5칸(상태별 직원 수 4칸 + 그 날 실행 횟수) → **조직도**(사무실 → 팀 → 업무 → 직원, 직원마다 상태. 한 팀이 서로 다른 일 둘을 맡기도 해서 팀 안에서도 업무별로 나눈다) → **업무 목록**(상태별 묶음: 일하는 중 → 오류 → 끝남 → 쉬는 중) + **고른 업무**(시작 단추·일하는 때·마지막 실행·걸린 시간·방식·다음 실행·누적·검토 칸·직원 순서대로의 작업 기록·로그·실시간 보기·결과 폴더) → 시간대별 실행 횟수 막대·언제 실행되나 → 실행 이력 표(30줄 넘으면 "더 보기"). 조직도에서 팀을 누르면 목록이 그 팀 업무만, 업무 이름이나 직원을 누르면 그 업무가 펼쳐진다. 처음 열면 목록 맨 위(일하는 중·오류)가 펼쳐져 있다. 자동화 카드 격자는 없앴다(사용자가 시안 5종 가운데 "조직도 + 업무 목록·작업 기록"을 골랐다). 보이는 팀·업무 = 실제로 도는 자동화(워크플로 또는 local)가 붙은 부서의 자동화. 본문은 `app/office/StaffBoard.tsx`·`app/board.css`, 묶음 순서·기본 선택은 `app/board-rules.ts`. 픽셀 사무실(월드·캐릭터)은 화면에서 뺐다 — `app/game/`·`app/office.css` 는 남아 있지만 쓰지 않는다(되살릴 일이 없으면 지워도 된다). 모양은 `app/dashboard.css`, 색 토큰은 `app/globals.css`(`--accent` = 사무실 대표 색).
- **흐름 화면**(`/<사무실>/flow`, 2026-11-09): 머리글의 "흐름 보기"로 연다. 자동화를 **무엇이 깨우는지**로 묶고(일이 생기면 · 정해진 시각에 · 사람이 시작할 때만 · 이 PC 에서), 자동화마다 작업(직원)을 화살표로 이어 그린다. 칸 색은 대시보드와 같은 상태다. 묶는 규칙은 `app/flow-rules.ts`(순수, `import type` 만), 화면은 `app/office/FlowBoard.tsx`·`app/flow.css`. **자료는 전부 사무실 설정에서 읽으므로 자동화를 더하면 그림도 저절로 늘어난다** — 손으로 그린 그림은 두지 않는다. 시각이 아니라 일이 생겼을 때 도는 자동화는 설정에 `wake: "새 상임위 메일이 오면"` 한 줄을 적는다(깨우는 쪽 코드가 있어야 한다 — `tests/flow-rules.test.mjs` 가 검사).
- 요약 줄의 **전체 시작**, 카드마다 **시작** 버튼이 실제로 GitHub Actions 를 실행한다(`POST /api/run`). **전체 시작은 따라다니는 머리글(sticky nav)에 두지 않는다** — 스크롤하면 카드의 ▶ 시작 자리와 겹쳐 개별 시작 대신 전체가 눌렸다(2026-09-10). 버튼 보호는 없다(사이트 주소를 아는 사람은 누구나 실행 가능). 중복 실행 방지·하루 50회 상한은 Worker 가 지킨다.
- **사이트 변경은 모든 사무실에 함께 적용한다.** 사무실 하나만 고치는 요청이라도 나머지 사무실에서 깨지지 않는지 본다.
- **이 PC 자동화(local)와 실시간 화면**(2026-09-29): 사무실 설정의 자동화에 `local: true` 를 주면 GitHub 워크플로 없이도 실제 자동화로 그려진다(시작 단추 없음). 상태는 그 프로그램이 5초~60초마다 `POST /api/live` 로 보내는 작업별 신호로 정한다(Worker 비밀값 `LIVE_TOKEN` 을 두면 헤더 `X-Live-Token` 을 검사하고, 없으면 검사 없이 받는다 — **사용자 결정 2026-09-29: 나만 보는 사이트라 토큰 없이 운영**, 주소를 아는 사람은 누구나 써 넣을 수 있음) — 90초 안 신호면 일하는 중, 끊기면 오류(`app/status-rules.ts` 3.7절). `live: { kind: "orderbook" }` 를 주면 카드에 **📡 실시간 보기** 단추가 붙고 `/<사무실>/live/<id>` 전광판이 `/api/live` 를 5초마다 읽는다. 저장은 R2 버킷 `ai-office-live`(바인딩 `LIVE`, `vite.config.ts`). 표준 구현은 `automations/toss_record/`(홈 `orderbook`).
- **검토 칸**: 사무실 설정의 자동화에 `review: { kind: "topics" }` 를 주면 카드 안에 후보 목록(체크 → 만들기)이 붙는다. 자동화는 `public/review/<사무실>/<id>.json` 에 후보·예약을 쓰고, Worker `/api/review` 가 읽고, `/api/run` 의 `inputs`(허용 목록: `mode`·`picks`)로 워크플로에 전달한다. 표준 구현은 `automations/insta/`(README "주제 검토 방식"). 인스타는 06:30 후보 → 고정 시간대 07:30·12:30·18:30 에 게시, 07:30 에 예약이 없으면 1순위 자동(사용자 결정 2026-09-12).
- **주식 분석 화면**(2026-10-05): 사무실 설정의 자동화에 `page: { href, label }` 을 주면 카드에 그 화면으로 가는 단추가 붙는다. 홈의 `analyst`("주식 분석")는 `/home/stock`(관심 종목 판)과 `/home/stock/us/<기호>`(종목 한 장)를 연다. 자료는 `automations/analyst/` 가 매일(화~토 07:00) 야후 파이낸스에서 받아 계산해 Worker `/api/stock/ingest` → R2 `stock/` 에 둔다. **AI 호출 없음.** 공개 저장소에는 건수만 남기고 종목 기호·관심 목록은 적지 않는다. 등급·목표가·매수 추천을 만들지 않는다. 설계 `docs/superpowers/specs/2026-10-05-주식-분석-봇-design.md`, 문턱값 `automations/analyst/rules.yaml`.
  - **국내 시장**(2026-10-06): `market=kr` 로 월~금 16:30 에 같은 카드(`analyst`)가 도는 두 번째 실행. 코스피 250 + 코스닥 100(`universe_kr.txt`), 자료는 야후 파이낸스(`.KS`/`.KQ`), 지수는 코스피, **공시는 받지 않는다**(사건 관점은 가격 조건만). 금액은 원(`₩`·`억 원`).
  - 화면은 `?market=kr`(`/home/stock?market=kr`, `/home/stock/discover?market=kr`)이고 종목 한 장은 `/home/stock/kr/<6자리 코드>`. 머리글의 `미국`/`국내` 단추로 바꾼다.
  - **발굴 판**(2단계, `/home/stock/discover`): 봇이 네 관점(싸고 탄탄·실적 개선·사건·돈 몰림)으로 종목을 걸러 카드로 보여 준다. 문턱값은 `rules.yaml` 의 `lenses:`. 사건 관점의 공시는 EDGAR 에서 받고(GitHub Secrets `SEC_USER_AGENT`("이름 이메일")가 있을 때만 받는다), 못 받으면 가격 조건만으로 판정한다. 매일의 관점 결과는 `stock/lens-log/<시장>/<날짜>.json` 에 쌓고(채점은 3단계), 화면은 `app/office/StockDiscover.tsx`.
  - **해석·채점**(3단계): 사용자가 "○○ 해석해 줘"라고 하면 `stock-opinion` 스킬 절차대로 써서 `automations/analyst/save_opinion.py` 로 저장한다(Worker `/api/stock/opinion`, R2 `stock/opinions/`; 금지어는 저장 스크립트가 막는다). 종목 한 장은 해석이 30일 지나거나 실적 발표가 있었거나 주가가 ±20% 움직이면 "오래됨"으로 표시하고, 해석 뒤 1주·1개월·3개월 수익률을 지수와 나란히 보여 준다(맞고 틀림은 매기지 않음).
  - 발굴 관점 채점은 매일 실행이 `lens-history.json` 에 걸린 종목을 쌓아 계산하고 발굴 판 아래에 보여 주며, 표본이 30건이 되기 전에는 판단을 보류한다. 기사 제목은 관심 종목만 받는다(R2 에만, 공개 로그·상태 파일에는 건수만).

## 자동화를 만들거나 고치기 전에 `자동화_목록.md` 부터 읽는다 (사용자 결정 2026-11-26)

저장소 맨 위의 **`자동화_목록.md`** 에 우리가 가진 자동화가 전부 있다 — 무엇이 깨우는지, 무엇을 받아 무엇을 내놓는지, 서로 어떻게 이어지는지, 직원과 코드 위치까지.
새 자동화를 만들거나 있는 것을 고칠 때는 **코드를 열기 전에 이 문서를 먼저 읽고**, 이미 있는 자동화가 내놓는 것을 받아 쓸 수 있는지·같은 일을 하는 자동화가 있는지 본 뒤 사용자에게 "○○ 에 이어 붙이면 된다"를 먼저 말한다.
(인사청문회 날 발언 요약이 안 깨어난 뒤, 의사일정을 캘린더에 넣는 자동화를 새로 짜려다 — 이미 메일·수신함 정리가 그 파일을 받아 회의 폴더까지 만들고 있었다.)

- 이 문서는 **손으로 고치지 않는다.** `node scripts/automation-list.mjs` 가 사무실 설정과 예약표(`worker/schedule.ts`)에서 만든다. 자동화를 더하거나 고쳤으면 다시 돌려 함께 커밋한다 — 어긋나면 `tests/automation-list.test.mjs` 가 실패한다.
- 실제로 도는 자동화는 설정에 **받는 것 `takes` · 내놓는 것 `gives`** 를 적는다(이름은 `app/workspaces/types.ts` 의 `Resource` 목록에서 고르고, 없으면 거기에 먼저 더한다). 두 자동화가 같은 이름을 쓰면 이어진 것으로 보고 목록의 "이어져 있는 것" 표에 나온다. 받는 자동화가 없는 줄이 새 자동화를 붙일 자리다.

## 자동화에 일이 늘면 직원을 만든다 (사용자 결정 2026-11-09)

새 자동화를 만들 때뿐 아니라 **이미 있는 자동화에 기능을 더할 때도** 그 일을 직원(`tasks[]`) 하나로 만들어 사이트에서 보이게 한다.
사용자는 코드가 아니라 화면(카드·흐름)으로 자동화를 파악한다 — 화면에 없는 일은 없는 일이 된다.
(질의순서 이미지 보내기를 메일의 `notify` 안에 넣었다가 흐름 화면에서 안 보여 지적받았다.)
① `app/workspaces/<사무실>.ts` 의 `tasks[]`(직업 이름 `title` 포함) ② `automations/<id>/config.actions.yaml` 의 `tasks:` ③ 파이썬 `report(..., tasks=[...])` — 셋이 같아야 하고, 어긋나면 `tests/workspaces.test.mjs` 가 잡는다.
**부서의 직원 수에 상한은 없다** — 6명이 넘으면 7명, 8명으로 늘린다(사용자 결정 2026-12-01: "6명 꽉찬게 어딨어. 7명으로 늘리면 되는거지"). 늘린 뒤 조직도·업무 목록이 깨지지 않는지만 본다.

## 새 자동화 붙이기

1. **먼저 `/new-automation <이름>` 스킬을 부른다.** 질문 3개 → 템플릿 복사 → 등록 → 검증 → 배포 순서를 안내한다.
2. 파이썬: `automations/<id>/` 에 코드와 `config.actions.yaml`(`tasks:` 목록 포함). 끝나면 `automations/common/report_status.py` 의 `report(..., workspace="<사무실>", tasks=[...])` 로 상태 파일을 커밋한다. 모듈 이름은 다른 자동화와 겹치지 않게 짓는다(예 `news_store.py`).
3. 워크플로: `.github/workflows/<id>.yml` — `workflow_dispatch` 에 `request_id` 입력, `run-name` 에 그 값을 넣는다(`templates/automation/workflow.yml`).
4. 사무실 설정: `app/workspaces/<사무실>.ts` 의 `AUTOMATIONS` 에 `{ id, dept, name, workflow: "<id>.yml", schedule?, tasks[] }`. `tasks[].id` 는 yaml 의 `tasks:` 와 같아야 한다(`tests/workspaces.test.mjs` 가 검사).
5. 실행기: 워크플로의 `runs-on` 라벨이 맞는 실행기가 켜져 있어야 한다(아래 "실행 위치", `automations/runner/README.md`).
6. **끝났다고 말하기 전에** 스킬의 완료 체크리스트를 전부 통과시킨다(테스트, 로컬 1회 실행, 사이트에서 시작 버튼 1회).

## 예약 (시계는 Cloudflare 가 맡는다)

- **워크플로에 `schedule:`(cron)을 넣지 않는다.** 예약은 `worker/schedule.ts` 의 `SCHEDULES` 에 UTC cron 한 줄로 적고,
  Worker 가 1분마다 깨어나(`vite.config.ts` 의 `triggers.crons`) 그 시각에 맞는 워크플로를 `workflow_dispatch` 로 실행한다.
- 이유(2026-09-17 사용자 결정): GitHub 예약은 "부하가 높으면 지연되고 **일부는 버려진다**"고 공식 문서에 적혀 있다.
  실측으로 5분 예약이 4시간 43분 동안 1번, 매시 예약이 하루 24회 중 4회만 돌았다. 러너 대기가 아니라 트리거 자체가 안 생긴다.
- 같은 분에 같은 워크플로가 여러 번 맞으면 **예약표에서 앞선 것 하나만** 실행한다(인스타 06:30 후보 vs 매시 게시 확인).
- 예약 실행의 요청 번호는 `cron-YYYYMMDDHHmm`(UTC). 하루 실행 상한(사무실당 50회)은 사람이 누르는 `/api/run` 에만 적용되고 예약은 거치지 않는다.
- **시각이 아니라 '일이 생겼을 때' 도는 자동화**도 있다: 상임위 메일(`mail.yml`)은 예약표에 없고, Worker 가 1분마다 지메일을 확인해 정리 안 된 국회 메일이 있을 때만 깨운다(`worker/gmail.ts`, 사용자 결정 2026-09-17). 빈 실행이 하루 1,440건 쌓이는 것을 막으려는 것이다. 확인에 필요한 `GOOGLE_*` 는 **Cloudflare Worker 비밀값**에도 넣어야 한다(GitHub Secrets 와 별개).

- **깨우는 조건은 '끝나면 사라지는 것'이어야 한다 (2026-10-02 사고).** 가계부(`ledger.yml`)도 새 카드 문자(`[카드SMS]`, 완료 라벨 없는 것)가 있으면 Worker 가 깨운다. 10월 탭이 시트에 없어 문자 5건이 라벨 없이 남자 이틀 동안 832번 실행됐다. 그래서 ① 처리 못 하고 보류하는 것에는 **대기 라벨**(`카드동기화대기`)을 붙이고 Worker 감시 검색어에서 뺀다(보류분은 6시간 예약·다음 새 문자 때 재시도), ② 월 탭 이름은 코드에 적어 두지 않고 `"YYYY년 M월"` 로 계산해 시트에 실제로 있는지 보고, 없으면 `샘플(매월복사)` 탭을 복사해 만든다(지난달~다음 달만, 사용자 결정 2026-10-02), ③ **쉬는 시간은 Worker 메모리만 믿지 않는다** — 1분마다 깨어날 때 메모리가 비워지는 일이 잦아, 깨우기 직전에 GitHub 실행 기록(`lastRunMs`)으로 다시 확인한다.

## 절대 규칙

- 부서 `id` 12개(`research brand strategy1 qa strategy2 reels carousel partner finance review ops secretary`)는 바꾸지 않는다. 안 쓰는 부서는 `HIDDEN_DEPARTMENTS` 로 숨긴다.
- 상태 판정 규칙은 `app/status-rules.ts` 한 곳에만 둔다(`import type` 만 허용, `node --test` 가 직접 실행). 화면·엔진에서 규칙을 다시 만들지 않는다.
- 비밀값(`GITHUB_TOKEN`, Google 토큰, Open API 키)은 코드·문서·채팅·커밋에 적지 않는다. 배포용은 Cloudflare 대시보드의 Worker 비밀값, 로컬은 `.dev.vars`(gitignore).
- `.dev.vars` 와 개인 폴더(`ai-*/`)의 설정 파일은 커밋 금지(`.gitignore` 로 막혀 있다).
- **사용자 본인에게만 보내는 텔레그램 알림은 `TELEGRAM_MY_CHAT_ID`**(내 텔레그램 번호, GitHub Secrets·이 PC 환경변수, 사용자 결정 2026-12-01)를 쓴다 — 새 이름을 만들지 않는다. 어느 봇이든 사용자가 그 봇에서 '시작'을 눌러 둬야 간다(안 눌렀으면 텔레그램이 "chat not found" 로 거절한다). `TELEGRAM_CHAT_ID` 는 주말 일정 알림용, `NOTICE_530_CHAT_ID` 는 530 알림방이다.
- **실행 위치의 기본은 GitHub 서버(`ubuntu-latest`).** 국회 사이트(assembly.go.kr)처럼 해외 IP 를 막는 곳을 쓰거나 이 PC 에만 있는 것이 필요할 때만 사무실 PC 실행기(`runs-on: [self-hosted, windows, kr-office]`)를 쓴다. (사용자 결정 2026-09-10)

## 이 PC 환경

- Windows 11 ARM. arm64 빌드가 없는 모듈(workerd 등) 때문에 npm 은 x64 Node 로 돌린다 — `scripts/npm.sh` 가 `%LOCALAPPDATA%\node-x64\node` 를 찾아 알아서 쓴다.
- Python 3.13(requests, bs4, lxml, PyYAML, pytest, google-api-python-client) 있음. `pwsh` 없음(Windows PowerShell 5.1).
- **이 PC 에서 도는 녹음·백필 자료는 `%USERPROFILE%\ai-office-data\{kis-record,toss-record}`** (2026-09-29). AppData 를 쓰지 않는 이유: Claude 앱(MSIX)이 띄운 프로세스의 `%LOCALAPPDATA%` 쓰기는 앱 전용 폴더(`Packages\…\LocalCache\Local`)로 우회돼 작업 스케줄러 등 밖의 프로세스와 서로 다른 폴더를 본다. **몇 시간 도는 작업은 도구 셸에서 띄우지 말고 작업 스케줄러 작업(`Toss-record`·`Toss-backfill`·`KIS-backfill`)으로 `schtasks /Run`** — 도구 셸이 재시작되면 자식 프로세스가 같이 죽는다(실측). `bash` 는 `/usr/bin/bash` 로 부른다(PATH 순서에 따라 WSL 이 잡힘).

## 확인 명령 (저장소 폴더에서, Git Bash)

```bash
bash scripts/npm.sh tsc      # 타입 검사, 오류 0
bash scripts/npm.sh test     # tests/*.test.mjs
bash scripts/npm.sh build
bash scripts/npm.sh dev --port 3011   # 화면 확인: /assembly?mock=running|done|error|idle|queued|runner_waiting|finishing|schedule_missed|static|no_token
python -m pytest -q automations
```

## 구조

- `app/workspaces/` 사무실 설정(`types.ts`, `assembly.ts`, `home.ts`, `index.ts`). `company.config.ts` 는 현재 사무실을 내보내는 한 줄짜리 파일.
- `app/status-rules.ts` 상태 파일 v2 + GitHub run + 로컬 요청 → 화면 상태(순수). `app/status.ts` 조회·폴링 훅(`/api/status` → 정적 파일 폴백). `app/history.ts`·`app/history-rules.ts` 실행 이력(날짜별) 조회 훅·순수 규칙.
- `app/office/FlowBoard.tsx` 흐름 화면(`/<사무실>/flow`, 모양 `app/flow.css`, 규칙 `app/flow-rules.ts`). `app/office/Pill.tsx` 상태 pill·선 아이콘(대시보드와 공용).
- `app/office/StaffBoard.tsx` 대시보드 본문(조직도 + 업무 목록·작업 기록, 모양 `app/board.css`, 규칙 `app/board-rules.ts`).
- `app/office/OfficeApp.tsx` 단일 페이지 대시보드 화면(모양 `app/dashboard.css`) — 머리글·요약·실행 이력과 실행 요청(`run`)을 맡고 본문은 StaffBoard 에 넘긴다. 하루 집계·시간대별 횟수는 `app/history-rules.ts`(`dayStats`·`hourBuckets`). `app/game/`(옛 픽셀 사무실 월드·엔진)와 `app/office.css` 는 2026-10-02 부터 화면에서 쓰지 않는다.
- `worker/` Cloudflare Worker: `index.ts`(라우팅) `run-api.ts`(`/api/run`, `/api/status`, `/api/history`) `github.ts`(dispatch·runs·Contents) `config.ts` `stock.ts`(`/api/stock`: 주식 분석 자료·관심 목록)(발굴 판은 `lensDays`·관점 기록 포함, 화면 `app/office/StockDiscover.tsx`).
- `automations/insta/` 인스타 게시글(콘텐츠 제작·게시형의 표준 구현: 소재→글→카드→업로드, 주제 프로필·계정별 자동화). 새 계정·새 플랫폼은 `automations/insta/README.md` 참고.
- `automations/speech/` 회의 발언 요약(2026-11-06): 재경위·예결위 생중계 자막 → 호명으로 위원별 구간 → Claude 요약(주제별 `◯` 줄) → 530 알림(10명 묶음, 이준석 단독). **Worker 는 국회 사이트를 안 부르고 캘린더(530호 일정)로만 깨운다**(`worker/webcast.ts`), 상태·표시는 R2 `speech/`(`worker/speech-state.ts`, `/api/speech/state|mark|next`). 이준석 위원이 질의하는 날만 돈다(질의순서 HWP, `order_hwp.py`). 전송은 `notify_target: preview`(개인 대화방)로 시작해 품질 확인 뒤 `group`. 설계 `docs/superpowers/specs/2026-11-05-회의-발언-요약-알림-design.md`, 상세 `automations/speech/README.md`.
- `automations/broadcast/` 방송 출연 기록(2026-12-01): 530호 캘린더의 방송·라디오·유튜브 출연 → 유튜브 공식 창구로 그 방송의 영상 찾기 → 자막은 **Worker 의 `/api/caption` 을 거쳐** 받는다(GitHub 서버에서는 유튜브가 막는다, `worker/caption.ts` — 이 경로만 `CAPTION_TOKEN` 필수) → 클로드는 말한 사람이 바뀌는 자리만 알려 주고 글은 원본 조각으로 조립한다(낱말이 바뀔 수 없다) → 드라이브 `01. 의정활동/13. 방송_인터뷰` + 알림. 상태는 드라이브의 `_기록.json`. **출력·상태 파일에는 건수만**(일정 제목·프로그램 이름·영상 주소 금지). 프로그램 목록 `programs.yaml`. **날짜를 손으로 주면 지난 방송 소급**(2단계, 2026-12-01): 알림 없음·포기 없음·한 달 넘은 방송은 채널 안 검색(yt-dlp)으로 영상을 찾고, 같은 범위를 다시 돌리면 남은 것만 한다(5시간째에 스스로 멈춤). **지면 인터뷰(3단계, 2026-12-01)**: 캘린더 제목에 매체 이름(`programs.yaml` 의 `press:`)과 "인터뷰"가 함께 있으면, 끝난 뒤 구글 뉴스에서 그 매체의 기사를 찾아 본문을 `기사.md` 로 저장한다(`broadcast_press.py`, 직원 `article`). 구글 뉴스는 지난 기사를 거의 주지 않아 **오래된 인터뷰는 찾지 않는다**(사용자 결정) — 기다리는 기간(14~45일) 안의 것만. 설계 `docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md`, 상세 `automations/broadcast/README.md`.
- `automations/officemail/` 의원실 메일(2026-12-02): 의원실 공용 메일함은 구글이 외부 앱 접근을 막아 직접 못 읽는다 → 공용 메일함 필터가 재경위·예결위를 뺀 나머지를 개인 지메일로 전달하고, 개인 지메일 필터가 `의원실` 라벨을 붙인다. Worker 가 1분마다 손대지 않은 `의원실` 메일을 보고 깨우면(`OFFICE_WATCH_QUERY`), 클로드(구독만 — 제보·개인정보라 Gemini 로 안 넘긴다)가 갈래(동탄 현안·국감·상임위 질의거리·제보·공개질의·무시·기타)를 정해 **개인 대화방**으로 알린다. 본 메일은 반드시 `의원실/정리됨` 이나 `의원실/대기`(전송 실패)로 끝난다. **메일은 지우지 않는다**(광고·초청은 `의원실/무시` 라벨만, 사용자 결정). 출력·상태 파일에는 건수만. 갈래·지침은 `officemail_rules.py`, 설계 `docs/superpowers/specs/2026-12-01-의원실-메일-정리-design.md`.
- `automations/` 파이썬 자동화와 공통 모듈, `.github/workflows/` 실행 워크플로, `public/status/<사무실>/` 상태 파일. `history/<사무실>/<자동화>/<YYYY-MM>.jsonl` 실행 일지(영구 기록) — `report()` 가 실행마다 한 줄씩 더하고, 지난 기록 복원은 `python automations/common/history_log.py --backfill`(여러 번 돌려도 같은 결과). 화면의 실행 이력은 이 일지와 GitHub 날짜별 실행 목록을 합쳐 보여 준다(`/api/history`).
- `자동화_목록.md` 가진 자동화 전부와 서로의 연결(만드는 것은 `scripts/automation-list.mjs`, 손으로 고치지 않는다).
- `scripts/npm.sh` npm 명령을 드라이브 밖 로컬 작업 폴더에서 돌리는 도구. `scripts/npm.cmd` 는 명령 프롬프트·미리보기 도구(`.claude/launch.json`)용 — 그냥 `bash` 라고 부르면 WSL 이 잡히므로 Git Bash 를 찾아 npm.sh 를 부른다. `templates/automation/` 새 자동화 뼈대. `.claude/skills/new-automation/` 새 자동화 절차.
- `android/cardsms/` 카드문자 전달 안드로이드 앱(MacroDroid 대체, 2026-09-22). 문자를 지메일 `[카드SMS]` 로 넣고 Worker 가 1분마다 확인해 가계부를 깨운다. 빌드는 `scripts/gradle.sh`(드라이브 밖) 또는 `cardsms-app.yml`(서명 APK). 설치·재발급은 `android/cardsms/README.md`.
