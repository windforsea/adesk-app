# 위임 수임자 지시문

동봉 위임 스크립트가 수임자 지시문 머리에 붙인다. 첫 절 앞의 글은 앱이 읽지 않는다.

| 절 | 붙는 때 |
| --- | --- |
| `header` | 위임 항목마다 |
| `start_files` | 위임 항목마다 |
| `parallel_files` | 위임 항목마다 |
| `parallel_none` | 시작 영역 파일이 없을 때(`start_files` 안), 병렬로 도는 다른 항목이 없을 때(`parallel_files` 안) |
| `verify` | 위임 항목마다, 프로젝트 테스트 켬(`parallel_files` 뒤) |
| `rules` | 위임 항목마다. 뒤에 `work_guide.md`의 `delegate_context_cap`(지침 켬, 맥락 상한이 있을 때), 이어서 `common`·`windows`·`task`·`code`(지침 켬) |

## header
[위임] 위임자: {delegator} → 수임자: {executor}
작업 ID: {task_id} · 항목 ID: {item_id}

## start_files
시작 영역: {files} (아직 없는 파일은 새로 만든다)

## parallel_files
같은 묶음에서 병렬로 도는 다른 항목의 파일(수정 금지): {parallel_files}

## parallel_none
없음

## verify
검증 명령에 작업명을 넣으면 {task_name}를 쓰세요.

## rules
금지 사항: Git 상태 변경, 패키지 설치, 보호 경로 수정, 파일 삭제.
보호 경로: 프로젝트의 보호 경로 설정과 규칙을 따르세요(.git/, .env, 키 파일, adk/chat/, AGENTS.md·CLAUDE.md·GEMINI.md·.adesk/ 등).
시작 영역 밖에서도 계획 목적에 필요한 소스·테스트는 수정하세요.
다음 조건에서는 고치지 말고 충돌로 보고하세요.
1. 시작 영역 안 기존 테스트가 계약과 반대로 실패할 때
2. 검증 실패가 같은 묶음에서 병렬로 도는 다른 항목의 파일에서 날 때
검사가 문서·색인 파일 갱신을 요구할 때, 보호 경로가 아니면 고치세요. 보호 경로이면 고치지 말고 계속하세요(위임자가 넣습니다).
최종 답은 형식 없는 일반 글로 쓰고 다음을 적으세요.
- 바꾼 파일과 파일별 변경 내용·사유
- 실행한 검사와 결과
- 고치지 않은 충돌과 이유
- 보호 경로라 고치지 못한 것
충돌이 있으면 답의 첫 문단에 먼저 쓰세요.
