# 동봉 글꼴

공식 저장소의 원본 WOFF2를 변경 없이 동봉합니다. 실행 중 외부 서버에서 글꼴을 받지 않습니다. `app.get_font_assets()`는 화면 연결 뒤 기본 글꼴 두 개를 전달합니다. 일본어 화면에는 Pretendard JP도 전달합니다. 초기 HTML에는 글꼴 데이터를 넣지 않습니다.

| 글꼴 | 공식 원본 | 커밋 또는 버전 | 원본 경로 | SHA-256 |
| --- | --- | --- | --- | --- |
| Wanted Sans Variable | [wanteddev/wanted-sans](https://github.com/wanteddev/wanted-sans) | `02c9b822349c188ada95f9e2d90c2ed18f853235` | `packages/wanted-sans/fonts/webfonts/variable/complete/woff2/WantedSansVariable.woff2` | `4259e7e9a172e634c2cb419d793b84148990316341e910443e5d10965b2c8f16` |
| JetBrains Mono | [JetBrains/JetBrainsMono](https://github.com/JetBrains/JetBrainsMono) | `19371302b95d218af43299bce79ddbddd0bc364d` | `fonts/webfonts/JetBrainsMono[wght].woff2` | `31ec365b93e4bad6f202ce23352a56d01ca4462b2afc782ed2cf6fa42ca9ac0e` |
| Pretendard JP Variable | [orioncactus/pretendard](https://github.com/orioncactus/pretendard) | [v1.3.9](https://github.com/orioncactus/pretendard/releases/download/v1.3.9/PretendardJP-1.3.9.zip) | `web/variable/woff2/PretendardJPVariable.woff2` | `bc47e34e10121f5464c701a5bf463e4f5ab0981bdf2dfaf6459a23059f979ff1` |

세 글꼴 모두 SIL Open Font License 1.1을 따릅니다. 원본 저작권 고지와 라이선스는 각각 `wanted-sans-OFL.txt`, `jetbrains-mono-OFL.txt`, `pretendard-jp-OFL.txt`에 보존합니다. Pretendard JP는 배포본의 `LICENSE.txt`를 사용합니다. JetBrains Mono 원본은 로컬 파일명 `JetBrainsMonoVariable.woff2`로 저장합니다. 한글 코드와 경로에는 Wanted Sans를 대체 글꼴로 사용하고, 동봉 파일을 읽을 수 없으면 OS 글꼴을 사용합니다.
