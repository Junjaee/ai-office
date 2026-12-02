// 국회 사무실 설정. 부서 id 12개는 엔진이 참조하므로 바꾸지 말 것 (이름·아이콘·업무는 자유).
import type { AutomationDef, CompanyInfo, Department, WorkspaceConfig } from "./types";

/** 회사 기본 정보 */
export const COMPANY: CompanyInfo = {
  name: "의원실 AI 오피스",
  logoLetter: "국",
  /** 헤더 로고 이미지 (public/ 기준 경로). 비우면 logoLetter 사용 */
  logoImage: "/na-mark.png",
  titlePrefix: "의원실",
  titleAccent: "AI Office",
  pageTitle: "의원실 AI 오피스 — 자동화 현황",
  description: "국회회의록 수집부터 기사·SNS 모니터링, 질의서 초안까지 의원실 자동화의 실행 현황",
  windowLabel: "assembly_office.exe — 대표실",
  reportName: "의원실 AI 오피스",
};

/**
 * 부서 12개.
 * id = 고정(엔진용) / name·short·icon = 자유롭게 변경
 * task = 오늘 하는 일 / report = 팀장 한줄보고
 */
export const DEPARTMENTS: readonly Department[] = [
  {
    id: "research",
    name: "국회회의록 수집팀",
    short: "minutes.lab",
    icon: "📜",
    task: "회의록 신규분 수집·확정본 교체",
    report: "21·22대 회의록 전부 받아 두었고, 매일 새 것만 더합니다.",
  },
  {
    id: "brand",
    name: "뉴스 모니터링팀",
    short: "news.watch",
    icon: "📰",
    task: "의원 관련 기사 수집",
    report: "자동화가 붙으면 아침마다 기사 목록을 정리합니다.",
  },
  {
    id: "strategy1",
    name: "SNS 모니터링팀",
    short: "sns.watch",
    icon: "📱",
    task: "페이스북·인스타 게시글 확인",
    report: "로그인 브라우저가 준비되면 새 글을 확인합니다.",
  },
  {
    id: "qa",
    name: "상임위 메일팀",
    short: "mail.desk",
    icon: "✉️",
    task: "상임위 메일 확인·텔레그램 알림",
    report: "재경위·예결위 새 메일을 5분마다 보고 알린 뒤 라벨로 정리합니다.",
  },
  {
    id: "strategy2",
    name: "질의서 작성팀",
    short: "brief.write",
    icon: "✍️",
    task: "회의 자료 요약·질의서 초안",
    report: "수신함 자료를 회의별로 정리하고 초안을 씁니다.",
  },
  {
    id: "reels",
    name: "영상 제작팀",
    short: "video.edit",
    icon: "🎬",
    task: "쇼츠 영상 제작",
    report: "영상 API가 연결되면 초안을 만듭니다.",
  },
  {
    id: "carousel",
    name: "보도자료팀",
    short: "press.room",
    icon: "🗞️",
    task: "보도자료 초안 작성",
    report: "질의 결과를 보도자료 형식으로 옮깁니다.",
  },
  {
    id: "partner",
    name: "일정·의사일정팀",
    short: "schedule.hq",
    icon: "📅",
    task: "의사일정 정리",
    report: "상임위 일정을 캘린더에 맞춥니다.",
  },
  {
    id: "finance",
    name: "지출·정산팀",
    short: "ledger.xls",
    icon: "🧾",
    task: "지출 내역 시트 갱신",
    report: "내역이 오면 시트에 한 줄씩 쌓습니다.",
  },
  {
    id: "review",
    name: "자료실 정리팀",
    short: "archive.box",
    icon: "🗂️",
    task: "드라이브 자료 분류",
    report: "수신함 자료를 읽고 회의 폴더로 나눠 넣습니다. 애매하면 그대로 둡니다.",
  },
  {
    id: "ops",
    name: "자동화 운영팀",
    short: "automation.ops",
    icon: "⚙️",
    task: "실행 성공률·오류 재시도",
    report: "실패한 자동화는 다음 실행에서 재시도합니다.",
  },
  {
    id: "secretary",
    name: "비서실",
    short: "secretary.hq",
    icon: "📋",
    task: "전 팀 상태 브리핑",
    report: "실제로 돌아간 팀과 오류만 추려 보고합니다.",
  },
];

/**
 * 화면에서 숨길 부서. 엔진은 12개 부서를 전제로 움직이므로 지우지 않고 숨긴다.
 */
export const HIDDEN_DEPARTMENTS: string[] = ["finance", "ops", "secretary"];

/**
 * 자동화 목록. 부서 하나에 자동화 하나(이상). tasks = 직원(업무명).
 * workflow 가 있는 것만 실제로 돌릴 수 있고, 나머지는 "준비 중".
 * 하위 작업 id 는 Python 설정(automations/<id>/config.actions.yaml 의 tasks:)과 같아야 한다(테스트로 강제).
 */
export const AUTOMATIONS: AutomationDef[] = [
  {
    id: "minutes", dept: "research", name: "국회회의록 수집",
    workflow: "minutes.yml", // 예약 없음 — 수동으로만 (2026-09-11)
    takes: ["국회 회의록 사이트"], gives: ["드라이브 · 회의록"],
    tasks: [
      { id: "collect", name: "회의록 수집", title: "회의록 기록관", role: "본회의·상임위·특위·예결위·국정감사·국정조사 회의록을 찾아 PDF 저장", colors: ["#6b3d34", "#d9efee", "#006bce"] },
      { id: "replace", name: "확정본 교체", title: "확정본 교정원", role: "임시회의록이 확정본으로 바뀌면 다시 저장", colors: ["#2f2a3d", "#cfd6dc", "#b9cbdc"] },
    ],
  },
  {
    id: "lcouncil", dept: "research", name: "지방의회 회의록",
    workflow: "lcouncil.yml", schedule: "매일 02:00",
    takes: ["지방의회 사이트"], gives: ["드라이브 · 지방의회 회의록"],
    tasks: [
      { id: "scan", name: "회의 목록 확인", title: "지방의회 조사원", role: "광역의회 사이트의 회기별 목록에서 새 회의록 찾기", colors: ["#3d4a6b", "#d9e4ef", "#2563eb"] },
      { id: "fetch", name: "본문 저장", title: "지방의회 기록관", role: "회의록 본문을 글자로 받아 드라이브에 저장", colors: ["#4a3d2f", "#efe6d9", "#b45309"] },
    ],
  },
  { id: "news", dept: "brand", name: "기사 수집",
    workflow: "news.yml", schedule: "3시간마다",
    takes: ["구글 뉴스"], gives: ["드라이브 · 기사 묶음"],
    tasks: [
      { id: "collect", name: "기사 모으기", title: "스크랩 기자", role: "구글 뉴스에서 의원·위원회 기사 검색", colors: ["#2f4858", "#e8eef2", "#0f766e"] },
      { id: "digest", name: "요약 정리", title: "뉴스 편집자", role: "중복 기사를 합치고 묶음별로 정리해 드라이브에 저장", colors: ["#4a3b2f", "#f0e6d8", "#b45309"] },
    ] },
  // 캘린더의 방송·라디오·유튜브 출연을 글로 남긴다. 설계 docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md
  { id: "broadcast", dept: "brand", name: "방송 출연 기록",
    workflow: "broadcast.yml", schedule: "하루 4번 (10·13·18·22시)",
    takes: ["캘린더 · 530호 일정", "유튜브", "구글 뉴스"], gives: ["드라이브 · 방송 기록", "텔레그램 · 개인 대화방"],
    tasks: [
      { id: "find", name: "방송 일정 찾기", title: "편성 조사원", role: "캘린더에서 끝난 방송·라디오·유튜브 출연을 골라내기" },
      { id: "caption", name: "영상 찾기·자막 받기", title: "방송 녹취 담당", role: "그 방송의 유튜브 영상을 찾아 자막 받기" },
      { id: "polish", name: "화자 나누기", title: "녹취 교정원", role: "말은 그대로 두고 진행자와 의원 발언으로 나누기" },
      { id: "file", name: "저장·알림", title: "방송 기록 연락관", role: "드라이브 방송 폴더에 저장하고 텔레그램으로 알리기" },
      { id: "article", name: "지면 인터뷰 기사 저장", title: "지면 기사 스크랩 담당", role: "신문·잡지 인터뷰가 기사로 나오면 본문을 같은 폴더에 저장하기" },
    ] },
  { id: "sns", dept: "strategy1", name: "SNS 확인",
    tasks: [
      { id: "facebook", name: "페이스북 확인", role: "페이스북 새 게시글 확인·알림" },
      { id: "instagram", name: "인스타 확인", role: "인스타그램 새 게시글 확인·알림" },
    ] },
  // 5분마다 돌지만 schedule 은 비워 둔다 — 새 메일이 없는 실행은 상태 파일을 쓰지 않아
  // "예약 놓침" 으로 잘못 보일 수 있다(다음 실행 문구는 config.actions.yaml 의 next_run).
  { id: "mail", dept: "qa", name: "상임위 메일", workflow: "mail.yml", wake: "새 상임위 메일이 오면",
    takes: ["지메일 · 상임위 메일"], gives: ["텔레그램 · 530 알림", "드라이브 · 위원회 수신함"],
    tasks: [
      { id: "check", name: "새 메일 확인", title: "우편 담당", role: "재경위·예결위에서 온 새 메일 찾기" },
      { id: "notify", name: "알림·정리", title: "메일 연락관", role: "텔레그램으로 알리고, 첨부는 드라이브 수신함에 저장한 뒤 지메일 라벨로 정리" },
      { id: "order", name: "질의순서 이미지", title: "질의순서 디자이너", role: "질의순서 한글 파일을 원본 양식 그대로 이미지로 바꿔 전송(이준석 위원이 있는 날만)" },
    ] },
  // 의원실 공용 메일함에서 전달돼 온 메일(지메일 `의원실` 라벨)이 있을 때만 돈다(Worker 가 1분마다 확인) — 예약 없음.
  // 제목·보낸 사람·내용은 개인 텔레그램으로만 가고, 상태 파일에는 건수만 남는다.
  { id: "officemail", dept: "qa", name: "의원실 메일", workflow: "officemail.yml", wake: "새 의원실 메일이 오면",
    takes: ["지메일 · 의원실 메일"], gives: ["텔레그램 · 개인 대화방"],
    tasks: [
      { id: "sort", name: "메일 분류", title: "우편 분류원", role: "의원실 공용 메일의 본문과 첨부를 읽고 갈래 정하기" },
      { id: "brief", name: "정리·알림", title: "의원실 메일 연락관", role: "동탄 현안·국감·상임위·제보·공개질의를 요점으로 정리해 텔레그램으로 알리기" },
      { id: "file", name: "메일함 정리", title: "우편함 정리원", role: "갈래 라벨을 붙이고 광고·초청은 무시 라벨로 빼 두기(지우지 않음)" },
    ] },
  // 회의 생중계 동안만 돈다(Worker 가 캘린더를 보고 깨움) — 예약 없음. 카드 "다음 실행"은 캘린더의 다음 회의(app/status.ts)
  { id: "speech", dept: "qa", name: "회의 발언 요약", workflow: "speech.yml", wake: "530호 회의 일정이 있으면",
    takes: ["캘린더 · 530호 일정", "국회 생중계 자막", "지메일 · 상임위 메일"], gives: ["텔레그램 · 개인 대화방"],
    tasks: [
      { id: "listen", name: "자막 수신", title: "속기사", role: "생중계 자막을 받아 위원별로 나누기" },
      { id: "summarize", name: "발언 요약", title: "회의 서기", role: "위원별 질의·답변을 주제별로 요약" },
      { id: "notify", name: "알림 전송", title: "회의 연락관", role: "10명 묶음·이준석 단독으로 텔레그램 전송" },
    ] },
  // 새 자료가 수신함에 들어왔을 때만 돈다(상임위 메일 실행이 이어서 깨운다) — 예약 없음
  { id: "sort", dept: "review", name: "수신함 정리", workflow: "sort.yml", wake: "수신함에 새 자료가 들어오면",
    takes: ["드라이브 · 위원회 수신함"], gives: ["드라이브 · 회의 폴더"],
    tasks: [
      { id: "plan", name: "자료 분류", title: "사서", role: "파일 내용을 읽고 어느 회의 폴더인지 정하기" },
      { id: "move", name: "폴더 정리", title: "서고 정리원", role: "정한 폴더로 옮기고 기록 남기기" },
    ] },
  { id: "question", dept: "strategy2", name: "질의서",
    tasks: [
      { id: "draft", name: "질의서 초안", role: "회의 자료 기반 질의서 초안 작성" },
      { id: "digest", name: "자료 요약", role: "회의 자료에서 안건·쟁점 요약" },
      { id: "evidence", name: "근거 조사", role: "수치·출처 확인과 최신 뉴스 검색" },
    ] },
  { id: "shorts", dept: "reels", name: "쇼츠",
    tasks: [
      { id: "video", name: "영상 생성", role: "쇼츠 영상 초안 생성" },
      { id: "edit", name: "자막·편집", role: "자막 입히기와 컷 편집" },
    ] },
  { id: "press", dept: "carousel", name: "보도자료",
    tasks: [{ id: "draft", name: "보도자료 초안", role: "질의 결과를 보도자료 형식으로 작성" }] },
  // 수신함 정리가 끝나면 같은 실행(mail.yml)이 이어서 돌린다 — 예약 없음. 폴더 이름이 파이썬 표준 모듈과 겹치지 않게 id 는 agenda
  { id: "agenda", dept: "partner", name: "의사일정", workflow: "agenda.yml", wake: "회의 폴더에 의사일정이 들어오면",
    takes: ["드라이브 · 회의 폴더"], gives: ["캘린더 · 530호 일정"],
    tasks: [
      { id: "read", name: "의사일정 읽기", title: "의사일정 서기", role: "회의 폴더의 의사일정 첫 줄에서 차수·날짜·시각 읽기" },
      { id: "sync", name: "캘린더 반영", title: "달력 관리인", role: "530호 캘린더에 회의 일정 넣기(같은 회의는 한 번만)" },
    ] },
  // 매주 목 17:00 예약이지만 schedule 은 비워 둔다 — 주 1회라 36시간 기준 "예약 놓침" 경고가 잘못 뜬다(문구는 next_run).
  { id: "weekend", dept: "partner", name: "주말 일정 알림", workflow: "weekend.yml",
    takes: ["캘린더 · 530호 일정"], gives: ["텔레그램 · 개인 대화방"],
    tasks: [
      { id: "fetch", name: "주말 일정 모으기", title: "일정 비서", role: "530호 비공개 캘린더에서 이번 주 토·일 일정 읽기", colors: ["#2e3a4f", "#e6eef7", "#2563eb"] },
      { id: "send", name: "텔레그램 보내기", title: "일정 연락관", role: "정리한 주말 일정을 받는 분 텔레그램으로 전송", colors: ["#3b2f4a", "#efe7f7", "#229ed9"] },
    ] },
  { id: "hscity", dept: "review", name: "화성시 공고 수집",
    workflow: "hscity.yml", schedule: "매일 09:00",
    takes: ["화성시청 게시판"], gives: ["드라이브 · 화성시 공고", "텔레그램 · 동탄 알림"],
    tasks: [
      { id: "collect", name: "공고 수집", title: "화성시 조사원", role: "화성시청 8개 게시판에서 동탄(화성시을) 공고 수집·드라이브 저장", colors: ["#2f4858", "#e8eef2", "#0f766e"] },
      { id: "notify", name: "알림 발송", title: "동탄 연락관", role: "새 공고를 동탄 전용 텔레그램으로 알림(공시송달 등 행정 루틴 제외)", colors: ["#3b2f4a", "#efe7f7", "#229ed9"] },
    ] },
];

export const workspace: WorkspaceConfig = {
  id: "assembly",
  label: "국회",
  icon: "🏛️",
  company: COMPANY,
  departments: DEPARTMENTS,
  hidden: HIDDEN_DEPARTMENTS,
  automations: AUTOMATIONS,
  showPlanned: false,
};
