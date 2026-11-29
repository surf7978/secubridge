// Synthetic, read-only public preview. No user/project records or credentials.
export const project = {
  id: "public-showcase",
  name: "조치 흐름 미리보기 · 합성 예시",
  version: 1,
  policy: "OWNER_ONLY",
  content_hash: "DEMO_PREVIEW",
  approval_current: false,
  model_status: "NOT_CONFIGURED",
  questions: [
    "실제 프로젝트 버전·제약·적용 기준은 업무 서버 연결 후 확인합니다.",
    "이 화면의 버전·코드는 기능 설명용 예시이며 호환성 검증을 의미하지 않습니다.",
  ],
  history: [],
  state: {
    environment: {
      technologies: {
        Java: "17 (예시)",
        Spring: "5.3 (예시)",
        eGovFrame: "4.2 (예시)",
        MyBatis: "3.5 (예시)",
      },
      security_requirements: "[화면 예시] 입력값과 SQL 구문 분리 검토",
      constraints: "[화면 예시] 새 라이브러리 추가 금지",
      standard_document: "실제 적용 문서 미등록",
      standard_edition: "미확인",
    },
    finding: {
      title: "[예시] MyBatis SQL 삽입",
      description:
        "값 매개변수 위치의 문자열 치환을 검토하는 합성 예시입니다. 실제 프로젝트 코드가 아닙니다.",
      code_version: "sample-before",
      before_code:
        '<!-- 합성 예시 · 실행하지 않음 -->\n<select id="findUser">\n  SELECT * FROM users WHERE name = ${name}\n</select>',
      binding_context: "VALUE",
      parameter_type: "String (예시)",
      identifier_policy: "",
    },
    proposal: {
      version: 1,
      origin: "DEMO_FIXTURE",
      created_at: "화면 예시",
      reason:
        "[예시] 값 매개변수 위치에서 입력값과 SQL 구조를 분리하는 방향을 검토합니다.",
      conditions:
        "실제 타입·버전·쿼리 문맥과 요구사항 확인 전입니다. 적용 가능성을 확정하지 않습니다.",
      after_code:
        '<!-- 검토 방향 예시 · 실제 적용/검사 아님 -->\n<select id="findUser">\n  SELECT * FROM users WHERE name = #{name}\n</select>',
      citation_ids: [],
      application_reason:
        "공식 근거 미연결. 아래 카드는 표시 형식의 예시입니다.",
      retest_items:
        "정상 조회·구문 입력·예외 처리를 실제 프로젝트 환경에서 확인해야 합니다.",
      unknowns: "실제 버전 호환성·공식 문서 판본·적용 여부·재검사 결과 미확인",
    },
    retrieval: {
      id: "DEMO_PREVIEW",
      sources: [
        {
          id: "DEMO-NOT-A-CITATION",
          title: "공식 근거 카드 · 화면 예시",
          edition: null,
          section: null,
          format: "md",
          quote:
            "이 위치에 실제로 검색된 원문 발췌와 적용 이유가 표시됩니다. 본 미리보기에서는 공식 문서를 인용하거나 원문 지지 여부를 검증하지 않았습니다.",
          source_url: null,
          pdf_available: false,
        },
      ],
    },
    actual: null,
    retests: [],
    approvals: [],
    citation_reviews: [],
    reports: [],
    inspections: [
      {
        ruleset: "DEMO_PREVIEW",
        target_version: 1,
        target_content_hash: "DEMO_PREVIEW",
        performed_at: "미실시 · 화면 예시",
        method: "DEMO_PREVIEW",
        ready: false,
        disclaimer:
          "화면 예시이며 실제 서버 검사·보안 안전성·법적 적합 판정이 아닙니다.",
        items: [
          {
            id: "environment",
            label: "프로젝트 환경·적용 기준",
            screen: "environment",
            fix: "기술 버전·요구사항·제약·적용 기준을 확인하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "finding",
            label: "최초 지적사항",
            screen: "finding",
            fix: "지적사항과 원본 코드·버전을 입력하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "proposal",
            label: "수정 이유·적용 조건·수정안",
            screen: "proposal",
            fix: "근거·적용 조건과 재검사 항목을 포함한 수정안을 등록하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "proposal_current",
            label: "현재 환경·지적사항에 대한 수정안",
            screen: "proposal",
            fix: "바뀐 환경 또는 지적사항을 반영해 수정안을 다시 등록하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "sources",
            label: "공식 근거·원문 위치",
            screen: "sources",
            fix: "검색한 근거의 문서명·판본·항목과 PDF 페이지 또는 절·출처를 확인하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "semantic",
            label: "원문과 수정 주장 사이의 근거 적합성",
            screen: "sources",
            fix: "해당 원문이 적용 이유를 뒷받침하는지 담당자가 별도로 검토하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "actual",
            label: "실제 수정 코드·버전·해시",
            screen: "actual",
            fix: "실제 적용한 코드와 버전·변경 내용을 등록하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "actual_current",
            label: "현재 수정안에 대한 실제 수정",
            screen: "actual",
            fix: "환경·지적사항·수정안 변경을 실제 코드에 반영하고 새 버전으로 등록하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "retest",
            label: "재검사 수행 기록·증빙",
            screen: "retest",
            fix: "재검사 주체·도구·규칙 버전·시각·결과와 증빙을 등록하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "retest_target",
            label: "재검사 대상 버전·해시 일치",
            screen: "retest",
            fix: "현재 코드 버전·해시를 대상으로 다시 검사하고 증빙을 등록하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "provenance",
            label: "재검사 증빙의 수행 구분",
            screen: "retest",
            fix: "사용자 제공 증빙은 미검증으로 유지됩니다. 현재 자동 재검사 도구는 연결 전입니다.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "completed",
            label: "조치 완료 기재의 일관성",
            screen: "actual",
            fix: "재검사 미실시·실패·미검증 상태에서 조치 완료로 확정하지 마세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "approval",
            label: "검토자·현재 내용에 대한 승인",
            screen: "approval",
            fix: "현재 버전을 승인 정책에 맞는 담당자가 검토·승인해야 합니다.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
          {
            id: "unknowns",
            label: "수정안의 미확인 사항",
            screen: "proposal",
            fix: "남은 미확인 사항을 확인하거나 미완료로 명시하세요.",
            status: "미확인",
            reason:
              "화면 표시 예시입니다. 실제 업무 데이터에 대한 검사는 수행하지 않았습니다.",
          },
        ],
      },
    ],
  },
};
