# 단계 중 구현 호출 지시문

단계 중 구현 호출이 호출마다 받는다. 첫 절 앞의 글은 앱이 읽지 않는다.

| 절 | 붙는 때 |
| --- | --- |
| `executor_direct` | 단계 시작, 실행자 자율 |
| `executor_separate` | 단계 시작, 실행자를 따로 고른 단계(`executor_direct` 대신) |
| `background` | 단계 시작 |
| `delegate` | 단계 시작, 실행자 자율 |
| `checks` | 단계 시작, 검사가 필요한 단계 |
| `git_absent` | 단계 시작, Git이 없는 프로젝트 |
| `report_context` | 단계 시작 |
| `direct_last` | 단계 시작, 실행자 자율이고 마지막 단계 |
| `direct_middle` | 단계 시작, 실행자 자율이고 마지막 단계가 아닐 때 |
| `plan` | 단계 시작 |
| `approval_note_priority` | 단계 시작, 승인 메모가 있을 때(`plan` 안) |
| `preexisting_files` | 단계 시작, 시작 전 커밋하지 않은 수정이 있던 파일이 있을 때 |
| `footer` | 단계 시작 |
| `call` | 단계 시작 |
| `start` | 단계 시작 |
| `resume` | 재개·질문 답변·재작업 내용이 있을 때 |
| `question` | 질문 답변 재개에서 AI용 보드가 바뀌었을 수 있을 때 |
| `retry` | 재작업·재검증 |
| `retry_todo` | 재작업 지시가 없는 재작업·재검증(`retry` 안) |
| `retry_priority` | 사용자 재작업 지시나 재개 지시가 있을 때 |

## executor_direct
실행자는 자율입니다. 승인 메모의 위임 대상을 따르고, 없으면 직접 구현하거나 병렬 작업이나 다른 모델이 필요할 때 동봉 위임 스크립트(`scripts/delegate/delegate_batch.py`)로 위임하세요. 대화용 `[위임]` 표시는 구현 중에 쓰지 않고, CLI 내장 하위 에이전트·스웜·팀워크도 쓰지 않습니다. 위임을 시작한 뒤에는 턴을 끝내지 말고 위임 결과를 확인한 뒤 보고하세요.
Git 상태 변경은 `git add`·`git apply --cached`·`git restore --staged`만 허용합니다. `git commit`·`git stash`·`git checkout`·작업 트리의 `git restore`·`git switch`·`git reset`과 브랜치 변경 명령은 실행하지 마세요.

## executor_separate
직접 구현하세요. CLI 내장 하위 에이전트·스웜·팀워크는 쓰지 않습니다.
Git 상태 변경은 `git add`·`git apply --cached`·`git restore --staged`만 허용합니다. `git commit`·`git stash`·`git checkout`·작업 트리의 `git restore`·`git switch`·`git reset`과 브랜치 변경 명령은 실행하지 마세요.

## background
도구 시간 제한 안에 끝나지 않을 수 있는 명령은 CLI가 백그라운드 실행과 출력 확인을 지원하면 직접 백그라운드로 실행하고, {value_0}초 이내 간격으로 출력을 확인해 진행 상황(통과·실패 수, 진행률)을 한 줄로 알리세요.

## delegate
위임: "{value_0}" "{value_1}" --help를 확인하세요.

## checks
이번 단계 보고에는 {value_0}를 필수로 넣으세요.

## git_absent
Git 저장소가 아닌 프로젝트입니다. 이번 단계 보고에는 `[변경설명]`에 이 단계에서 바꾼 파일을 모두 적으세요. 앱은 이 목록을 바뀐 파일 목록으로 씁니다. 줄마다 파일 하나를 `- 경로: 한 줄 설명`으로 적고, 검사 결과·합계처럼 파일이 아닌 내용은 `[요약]`에 쓰세요.

## report_context
마지막 단계 여부: {value_0}

## direct_last
직접 구현한 마지막 단계 보고에서 `[세션권고]`는 대화 세션 권고만 뜻합니다.

## direct_middle
이 단계 보고에는 `[세션권고]`를 쓰지 않습니다. 마지막 단계 보고에만 씁니다.

## plan
승인 계획 파일: {plan_path}
{value_0}{value_1}승인 메모: {value_2}
{value_3}{step_start}

## preexisting_files
아래 파일에는 단계 시작 전부터 커밋하지 않은 수정이 있습니다. 이 파일은 이번 단계에서 바꾼 줄만 올리세요.
{value_0}
`git diff -- <파일>` 출력에서 이번 단계 줄만 남긴 패치를 파일로 저장하고 `git apply --cached --recount <패치>`로 올리세요. 파일 전체를 `git add`하면 시작 전 수정이 커밋에 섞입니다. 색인에 그 파일의 줄이 있으면 앱은 `[스테이징]`에 적혀 있어도 그 파일을 다시 올리지 않습니다. 올린 뒤 더 고치면 직접 다시 올리세요.

## approval_note_priority
사용자 지시(승인 메모)는 이 안내의 어떤 지시보다 우선합니다. 충돌하면 진행하지 말고 `[작업결과]질문[/작업결과]`으로 질문하세요.

## footer
{value_0}
{value_1}
앱 지정 작업 임시 폴더: {value_2}
이 계획의 모든 단계와 재개가 같은 폴더를 쓰고 계획이 끝나도 보관 일수 동안 남고 그 뒤 앱이 지웁니다.

## call
이번 호출: 작업 계획 {plan_path} 단계 {step} — 그 단계만 구현·보고하고 종료
보드: {board_path}

## start
{step_start}

## resume
{step_resume}

## question
재개 전에 AI용 보드 파일 {board_path}이 바뀌었을 수 있으니 작업 전에 다시 읽으세요.

## retry
{value_3}재작업 단계 메모: {value_0}
마지막 보고 요약: {value_1}{value_2}
단계 정의를 바꿔야 하면 `[작업결과]질문[/작업결과]`으로 사유를 보고하고 멈추세요.

## retry_todo
아래 사유를 해결하고 이 단계를 다시 검증한 뒤 `[작업결과]`로 보고하세요.

## retry_priority
사용자 재작업 지시는 단계를 다시 구현·검증하라는 이 안내의 지시보다 우선합니다. 단계 범위·보호 경로·커밋 규칙과 충돌하거나 따를 수 없으면 진행하지 말고 `[작업결과]질문[/작업결과]`으로 질문하세요.
