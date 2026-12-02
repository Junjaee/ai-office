// 워크스페이스(사무실) 하나의 설정. 화면·엔진은 company.config.ts 를 통해 현재 사무실 값을 읽는다.
export type CompanyInfo = {
  name: string;
  logoLetter: string;
  /** 헤더 로고 이미지 (public/ 기준 경로). 비우면 logoLetter 사용 */
  logoImage: string;
  titlePrefix: string;
  titleAccent: string;
  pageTitle: string;
  description: string;
  windowLabel: string;
  reportName: string;
};

export type Department = {
  id: string;
  name: string;
  short: string;
  icon: string;
  task: string;
  report: string;
};

/** 자동화의 하위 작업 = 화면의 직원 한 명 (이름은 업무명) */
export type TaskDef = {
  /** 상태 파일 tasks[].id 와 일치 */
  id: string;
  /** 업무명 (사무실 안에서 유일). 화면에서는 직업 이름(title) 아래 설명으로 쓴다 */
  name: string;
  /** 직원 이름 = 직업 이름("속기사", "사서" — 사무실 안에서 유일, 사용자 결정 2026-11-24).
   *  사람 이름이 아니라 이름만 봐도 하는 일을 알 수 있는 직업 이름으로 짓는다. 실제로 도는 자동화의 직원은 반드시 적는다 */
  title?: string;
  /** 카드·툴팁 한 줄 */
  role: string;
  /** [머리색, 옷색, 포인트색]. 없으면 순환 팔레트 */
  colors?: [string, string, string];
  /** 아직 자동화되지 않은 업무 → "준비 중", 집계 제외 */
  planned?: boolean;
};

/**
 * 자동화가 받거나 내놓는 것의 이름. 두 자동화가 **같은 이름**을 쓰면 이어진 것으로 본다
 * (상임위 메일이 "드라이브 · 위원회 수신함"을 내놓고 수신함 정리가 그것을 받는다).
 * 자동화_목록.md 의 "이어져 있는 것" 표가 여기서 나온다. 새 이름이 필요하면 이 목록에 먼저 더한다.
 */
export type Resource =
  // 우리 자동화끼리 주고받는 것
  | "지메일 · 상임위 메일" | "지메일 · 의원실 메일" | "지메일 · 카드 문자"
  | "드라이브 · 위원회 수신함" | "드라이브 · 회의 폴더" | "드라이브 · 회의록" | "드라이브 · 지방의회 회의록"
  | "드라이브 · 기사 묶음" | "드라이브 · 화성시 공고" | "드라이브 · 방송 기록"
  | "캘린더 · 530호 일정" | "구글 시트 · 가계부"
  | "텔레그램 · 530 알림" | "텔레그램 · 개인 대화방" | "텔레그램 · 동탄 알림"
  | "R2 · 주식 자료" | "R2 · 실시간 호가" | "R2 · 인스타 카드" | "이 PC 파일"
  // 바깥에서 오거나 바깥으로 나가는 것
  | "국회 회의록 사이트" | "국회 생중계 자막" | "지방의회 사이트" | "구글 뉴스" | "유튜브" | "화성시청 게시판"
  | "아이사랑 사이트" | "아이사랑 예약" | "토스 웹소켓" | "야후 파이낸스" | "소재 RSS" | "인스타그램";

/** 자동화 하나 = 부서 카드 하나 = 시작 버튼 단위 */
export type AutomationDef = {
  /** = public/status/<ws>/<id>.json 의 id */
  id: string;
  /** 12개 부서 id 중 하나 */
  dept: string;
  /** 카드 제목 */
  name: string;
  /** .github/workflows 파일명. 없으면 준비 중(시작 버튼 없음) */
  workflow?: string;
  /** workflow_dispatch 기본 입력 (request_id 는 Worker 가 덧붙임) */
  inputs?: Record<string, string>;
  /** "매일 09:00" 같은 예약 설명. 있으면 예약 밀림 배너 대상 */
  schedule?: string;
  /** 시각이 아니라 '일이 생겼을 때' 깨어나는 자동화만 적는다 — 흐름 화면의 묶음·문구가 된다
   *  (예: "새 상임위 메일이 오면"). 깨우는 쪽은 Worker(worker/gmail.ts·webcast.ts) */
  wake?: string;
  /** 검토 칸: 자동화가 public/review/<ws>/<id>.json 에 후보를 올리고, 사용자가 사이트에서 골라 만들게 한다 */
  review?: { kind: "topics"; title?: string };
  /** 이 PC 에서 도는 자동화(GitHub 워크플로 없음, 시작 단추 없음). 상태는 자동화가 `/api/live` 로 보내는 살아있음 신호(작업별)로 정한다 */
  local?: true;
  /** 실시간 화면: 카드에 "실시간 보기" 단추가 붙고 `/<ws>/live/<id>` 가 열린다(자료는 `/api/live`) */
  live?: { kind: "orderbook"; title?: string };
  /** 따로 볼 화면이 있으면 카드에 그 화면으로 가는 단추를 붙인다 (예: 주식 분석 → /home/stock) */
  page?: { href: string; label: string };
  /** 받는 것 · 내놓는 것 — 실제로 도는 자동화는 둘 다 적는다(tests/automation-list.test.mjs 가 검사) */
  takes?: Resource[];
  gives?: Resource[];
  /** 코드 폴더(`automations/<여기>`)가 워크플로 이름·id 와 다를 때만 적는다 (호가 녹음 → toss_record) */
  code?: string;
  /** 1개 이상, 부서 합계 6개 이하 */
  tasks: TaskDef[];
};

export type WorkspaceConfig = {
  /** URL 경로 (/assembly, /home, /stock …) 이자 public/status/<id>/ 폴더 이름 */
  id: string;
  /** 상단 사무실 선택 탭에 보이는 이름 */
  label: string;
  icon: string;
  company: CompanyInfo;
  departments: readonly Department[];
  hidden: string[];
  /** 자동화 목록 (직원·카드·실행 허용 목록의 원천) */
  automations: AutomationDef[];
  /** true 면 자동화 없는 부서도 회색으로 그림 (기본 false) */
  showPlanned?: boolean;
};
