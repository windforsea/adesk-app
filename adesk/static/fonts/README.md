# 동봉 글꼴

공식 저장소의 원본 WOFF2를 변경 없이 동봉합니다. 실행 중 외부 서버에서 글꼴을 받지 않습니다. `app.get_font_assets()`가 화면 연결 뒤 두 파일을 전달하며 초기 HTML에는 글꼴 데이터를 넣지 않습니다.

| 글꼴 | 공식 원본 | 커밋 | 원본 경로 | SHA-256 |
| --- | --- | --- | --- | --- |
| Wanted Sans Variable | [wanteddev/wanted-sans](https://github.com/wanteddev/wanted-sans) | `02c9b822349c188ada95f9e2d90c2ed18f853235` | `packages/wanted-sans/fonts/webfonts/variable/complete/woff2/WantedSansVariable.woff2` | `4259e7e9a172e634c2cb419d793b84148990316341e910443e5d10965b2c8f16` |
| JetBrains Mono | [JetBrains/JetBrainsMono](https://github.com/JetBrains/JetBrainsMono) | `19371302b95d218af43299bce79ddbddd0bc364d` | `fonts/webfonts/JetBrainsMono[wght].woff2` | `31ec365b93e4bad6f202ce23352a56d01ca4462b2afc782ed2cf6fa42ca9ac0e` |

두 글꼴 모두 SIL Open Font License 1.1이며, 각각 `wanted-sans-OFL.txt`와 `jetbrains-mono-OFL.txt`에 원본 저작권 고지와 라이선스를 보존합니다. JetBrains Mono 원본은 로컬 파일명 `JetBrainsMonoVariable.woff2`로 저장합니다. 한글 코드와 경로에는 Wanted Sans를 대체 글꼴로 사용하고, 동봉 파일을 읽을 수 없으면 OS 글꼴을 사용합니다.
