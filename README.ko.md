[English](README.md) · [한국어](README.ko.md) · [에이전트 설치](AGENT_INSTALL.md) · [용어집](GLOSSARY.md) · [개인정보](PRIVACY.md) · [이용약관](TERMS.md)

# misen

**한국어 장편 소설 집필, 대화형 스토리챗 다중 턴 시뮬레이션, 장면 원화·한글 조판까지 로컬 스튜디오 하나로 완성합니다.**

misen(미장센)은 한국어 산문 공예, 다중 턴 스토리챗 패키지, 장면 일러스트를 함께 제작하는 AI 네이티브 창작 스튜디오입니다. 코딩 에이전트 하네스(Claude Code, Codex, Antigravity, Hermes) 안에서 스킬 세 개와 순수 파이썬 명령줄 하나로 동작하며, 원자적 로컬 상태(`.misen.json` 및 `state.json`)로 기획·퇴고·승인·출시를 관리합니다.

현재 버전 `v1.1.2` · MIT-NC 라이선스 · Python 3.11+ · 로컬 우선: 사용자가 명시적으로 허용하지 않으면 작품 내용은 이 PC 밖으로 나가지 않습니다([PRIVACY.md](PRIVACY.md))

정본 저장소: <https://github.com/nowwcastle-sudo/misen>. PyPI에는 배포하지 않으며(`Private :: Do Not Upload`), 에이전트 플러그인으로 바로 설치해 사용합니다([설치](#설치) 또는 [AGENT_INSTALL.md](AGENT_INSTALL.md)).

## 왜 misen인가

- **번역투·AI 티 없는 한국어 산문 공예.** 문장 리듬, 상투적 반복, 대사 표지 단조로움, 미공개 설정 조기 누출을 결정적 규칙으로 먼저 잡아내고, 반복 교정 이력을 `.misen/prose-lessons.jsonl`에 축적해 다음 화 집필 품질을 스스로 높입니다.
- **출시 전 다중 턴 스토리챗 시뮬레이션.** `misen crack simulate`가 대화형 스토리챗의 상태 전이, 턴별 토큰 예산, 로어북 발화 조건, 프롬프트 인젝션 방어 경계를 오프라인에서 미리 검증합니다.
- **흔들리지 않는 8팩 정본 금고(Canon Vault).** 인물 화법, 연표, 공간 배치, 원문 인용을 로컬 마크다운 8팩으로 고정하며, 선택적으로 비공개 NotebookLM 미러와 3D 공간 배치(`scene stage`)를 연결할 수 있습니다.
- **충돌 없는 장면 원화와 한글 조판.** Anima 프롬프트 정규화, 모델 가중치·출력물 2축 권리 점검, 7종 ComfyUI 커스텀 노드 충돌 가드(`scene guard`), 상대 화질 QA, 한글 타이포그래피 조판, 무손실 WebP 납품까지 한 파이프라인으로 이어집니다.
- **관료제 없는 3호스트 생명주기 훅 가드.** Claude Code, Codex(Windows PowerShell 포함), Antigravity 공통 `PreToolUse`·`PostToolUse`·`Stop` 훅이 `.misen.json`·`state.json`·정본 금고·엔진 파일 훼손을 막고, 초안 편집이 끝나면 누락된 검증을 안내합니다.

## 세 개의 스킬과 하나의 Showrunner

| 스킬 | 맡는 일 |
|---|---|
| `misen-prose` (진입점) | 장면 카드, 한국어 산문 AI-Slop·설정 누출 린트, 대사 화법, 4-Pass 퇴고, 소설·스토리챗 시뮬레이션 및 컴파일(`misen crack simulate`), 프로젝트 상태와 출시 |
| `misen-canon` | 8팩 정본 금고(기본 로컬 마크다운, 선택적 비공개 NotebookLM 미러), 연속성 질의, 정확 인용 대조, 선택적 3D 방 배치(`scene stage`) |
| `misen-scene` | Anima 프롬프트 정규화, 템플릿 프로필과 2축 권리 점검, 7종 노드 충돌 가드(`scene guard`), 선택적 서명 3D 플레이트 합성, 상대 화질 QA, 로컬 라이트박스(`--embed` opt-in), 한글 조판, 무손실 WebP 납품, 선택적 유료 GPU(`scene colab`) |

"스토리챗 하나 기획해 줘"나 "10화 분량 미스터리 소설 시작하자"처럼 작품 단위로 요청하면 `misen-prose`가 Showrunner 절차(`misen protocol show showrunner`)를 불러와 필요한 시점에만 나머지 두 스킬을 호출합니다.

## 설치

`PATH`에 **Python 3.11 이상**이 필요합니다(릴리스 태그 `v1.1.2`).

하네스마다 경로를 **하나만** 선택하세요. GitHub 마켓플레이스(Claude Code, Codex) **또는** 로컬 클론 후 `python -m misen install`(4개 하네스 전체 지원) 중 하나를 씁니다. 같은 하네스에 두 방식을 중복 적용하지 마세요(GitHub 마켓플레이스가 등록되어 있으면 `misen install`이 충돌을 막기 위해 중단합니다).

### 1. GitHub 마켓플레이스 (Claude Code · Codex)

Claude Code:

```text
/plugin marketplace add nowwcastle-sudo/misen#v1.1.2
/plugin install misen@misen
```

Codex:

```text
codex plugin marketplace add nowwcastle-sudo/misen --ref v1.1.2
codex plugin add misen@misen
```

### 2. 로컬 클론 (Claude Code · Codex · Antigravity · Hermes)

```text
git clone --branch v1.1.2 https://github.com/nowwcastle-sudo/misen.git
cd misen
python -m misen install --agents claude,codex,antigravity,hermes --dry-run
python -m misen install --agents claude,codex,antigravity,hermes
python -m misen doctor --agents claude,codex,antigravity,hermes
```

Antigravity와 Hermes는 이 관리 폴더 복사 경로로 설치합니다. `--agents`에는 실제 사용하는 하네스만 적으세요.

### 3. AI 에이전트에게 설치 맡기기

```text
misen을 설치해 줘. https://raw.githubusercontent.com/nowwcastle-sudo/misen/v1.1.2/AGENT_INSTALL.md 를 읽고 단계대로 따라 해. 어느 하네스에 어떤 경로로 설치할지 먼저 묻고, 끝나면 doctor 출력을 보여 줘.
```

설치 후 하네스 세션을 다시 시작하고 `misen-prose` 스킬로 작품을 시작합니다.

## 프로젝트 상태와 제작 흐름

1. **초기화.** `misen project init`이 원자적 쓰기와 SHA-256 해시로 `.misen.json`과 `state.json`을 만듭니다.
2. **집필·검증.** 장면 카드·산문 초안·원화 플레이트를 작성하면 결정적 검사(`prose`, `crack simulate`, `scene qa`, `scene guard`)가 문체·노드 안전성·컴파일 불변식을 검증합니다.
3. **승인.** `misen project approve`가 검토를 마친 비트를 `state.json`에 승인 상태로 기록합니다.
4. **출시 컴파일.** `misen release`가 승인된 산출물만 묶어 최종 `novel` 또는 `crack` 패키지를 생성합니다. 상세 결정 배경은 [docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md](docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md)에 있습니다.

## 빠른 시작

정본·산문·프로젝트·스토리챗 핵심 명령은 파이썬 표준 라이브러리만 사용합니다. 픽셀 처리 명령은 Pillow와 NumPy가 필요합니다(`pip install ".[visual]"` 또는 별도 시각용 인터프리터 지정).

하네스 안에서는 스킬의 휴대용 런처로 어느 작업 폴더에서든 바로 실행할 수 있습니다.

```text
python "<skill_dir>/scripts/misen.py" protocol show showrunner
python "<skill_dir>/scripts/misen.py" project init --project . --slug my-story --mode dual
python "<skill_dir>/scripts/misen.py" prose explain-thresholds --genre-profile literary
python "<skill_dir>/scripts/misen.py" prose cards scene_cards.json --stage outline
python "<skill_dir>/scripts/misen.py" prose prose drafts/S01.md --cards scene_cards.json
python "<skill_dir>/scripts/misen.py" project approve --project . --beat S01 --kind prose --file drafts/S01.md
python "<skill_dir>/scripts/misen.py" crack simulate --spec work_spec.json --turns 8
python "<skill_dir>/scripts/misen.py" release --project . --target novel
```

명령 그룹: `rig`, `protocol`, `project`, `release`, `canon`, `prose`, `novel`, `crack`, `scene`, `install`, `doctor`, `uninstall`. 모든 그룹은 `--help`를 지원하며 JSON 보고서를 반환합니다(`종료 0` 통과, `1` 하드 실패, `2` 입력 오류 또는 승인 필요, `3` 증거 대기).

## 두 개의 링 (Ring 0 · Ring 1)

Ring 0(이 저장소)은 엔진 코드, 스키마, 범용 프로필, 엄격한 기본 정책을 담습니다. Ring 1은 개인 화풍 스택, 권리 판정, 보호 페이지, 로컬 도구 위치를 담는 선택적 비공개 운영 장비이며 `MISEN_HOME`(또는 `~/.misen/rig.json`)으로 연결합니다. 조회 우선순위는 명령줄 옵션 → 환경 변수 → Ring 1 → Ring 0입니다. 자세한 구조는 [docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md](docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md)를 보세요.

## 문서

- [GLOSSARY.md](GLOSSARY.md): 공용 도메인 용어
- [docs/adr](docs/adr): 아키텍처 설계 결정 기록
- [PRIVACY.md](PRIVACY.md), [TERMS.md](TERMS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- 이슈 및 보안 제보: <https://github.com/nowwcastle-sudo/misen/issues>

## 제휴 아님

`crack` 타깃 어댑터는 비공식 호환 도구이며, misen은 Wrtn Technologies 및 Crack 서비스와 제휴하거나 보증받은 관계가 아닙니다([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

## 라이선스

MIT 비상업 라이선스(`MIT-NC`). 개인·교육·연구 및 비상업적 목적으로 무료로 사용할 수 있으며, 상업적 이용·유료 서비스 제공·유상 재배포에는 저작권자의 사전 서면 허가가 필요합니다. 자세한 내용은 [LICENSE](LICENSE)를 참조하세요.
