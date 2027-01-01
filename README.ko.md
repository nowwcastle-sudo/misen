# misen

misen(미장센)은 한국어 장편 소설, 대화형 스토리챗 패키지, 그에 딸린 장면 이미지를 만드는 스튜디오입니다. 코딩 에이전트 하네스(Claude Code, Codex, Antigravity, Hermes) 안에서 스킬 세 개와 파이썬 명령줄 하나로 돌아가며, 경량 로컬 프로젝트 상태(`.misen.json` 및 `state.json`)로 작품 승인과 빌드를 관리합니다.

버전 1.1.0. 로컬 우선입니다. 직접 허용하지 않으면 작품 내용이 이 PC를 떠나지 않습니다([PRIVACY.md](PRIVACY.md)).
정본 저장소: <https://github.com/nowwcastle-sudo/misen>. PyPI에는 올리지 않으며(`Private :: Do Not Upload`) 플러그인으로 설치합니다([설치](#설치), [AGENT_INSTALL.md](AGENT_INSTALL.md)).

## 하는 일

| 스킬 | 맡는 일 |
|---|---|
| `misen-prose` (진입점) | 장면 카드, 한국어 산문 AI-Slop·사실 누출 린트, 대사 화법, 4-Pass 퇴고, 소설·스토리챗 컴파일(`misen crack simulate`), 프로젝트 상태와 출시 |
| `misen-canon` | 8팩 정본 금고(기본 로컬 마크다운, 선택적 비공개 NotebookLM 미러), 연속성 질의, 정확 인용 대조, 선택적 3D 방 배치(`scene stage`) |
| `misen-scene` | Anima 프롬프트 정규화, 템플릿 프로필과 권리 점검, 7종 노드 충돌 가드(`scene guard`), 선택적 서명 3D 플레이트 합성, 상대 화질 QA, 로컬 라이트박스(`--embed` opt-in), 한글 조판, 무손실 WebP 납품, 선택적 유료 GPU(`scene colab`) |

"스토리챗 만들어줘"처럼 작품 전체를 요청하면 `misen-prose`가 Showrunner 절차(`misen protocol show showrunner`)를 읽고 필요할 때 나머지 둘을 부릅니다.

## 설치

정본 저장소: <https://github.com/nowwcastle-sudo/misen> (릴리스 태그 `v1.1.0`). `PATH`에 Python 3.10 이상이 필요합니다.

하네스마다 경로를 **하나만** 고르십시오. GitHub 마켓플레이스(Claude Code, Codex) **또는** 로컬 클론 후 `python -m misen install`(네 하네스 모두)입니다. 같은 하네스에 둘을 함께 쓰지 마십시오. GitHub에서 등록된 `misen` 마켓플레이스가 있으면 `misen install`이 설치를 거부합니다.

### A. GitHub 마켓플레이스 (Claude Code, Codex)

Claude Code:

```text
/plugin marketplace add nowwcastle-sudo/misen#v1.1.0
/plugin install misen@misen
```

Codex:

```text
codex plugin marketplace add nowwcastle-sudo/misen --ref v1.1.0
codex plugin add misen@misen
```

### B. 로컬 클론 (Claude Code, Codex, Antigravity, Hermes)

```text
git clone --branch v1.1.0 https://github.com/nowwcastle-sudo/misen.git
cd misen
python -m misen install --agents claude,codex,antigravity,hermes --dry-run
python -m misen install --agents claude,codex,antigravity,hermes
python -m misen doctor --agents claude,codex,antigravity,hermes
```

Antigravity와 Hermes는 이 경로(관리 폴더 복사)로만 설치합니다. `--agents`에는 쓰는 하네스만 적으십시오.

### C. 에이전트에게 맡기기

```text
misen을 설치해 줘. https://raw.githubusercontent.com/nowwcastle-sudo/misen/v1.1.0/AGENT_INSTALL.md 를 읽고 단계대로 따라 해. 어느 하네스에 어떤 경로로 설치할지 먼저 묻고, 끝나면 doctor 출력을 보여 줘.
```

설치 뒤 하네스 세션을 다시 시작하고 `misen-prose` 스킬로 작업을 시작합니다.

## 프로젝트 상태와 워크플로

`misen project init`은 원자적 쓰기와 SHA-256 해시를 사용하는 경량 `.misen.json`과 `state.json`을 생성합니다. 제작 에이전트가 초안을 쓰면 결정적 검사(`prose`, `crack`, `scene qa`, `scene guard`)가 문체·노드 안전성·컴파일 불변식을 검증하고, `misen project approve`로 승인된 비트를 `state.json`에 기록하며, `misen release`가 승인본에서 `novel` 또는 `crack` 패키지를 빌드합니다. 자세한 내용은 [docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md](docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md)를 참조하세요.

## 빠른 시작

Python 3.10 이상이 필요합니다. 정본·산문·프로젝트·크랙 경로는 표준 라이브러리만 씁니다. 픽셀 명령은 Pillow와 numpy가 필요합니다(`pip install ".[visual]"` 또는 시각용 인터프리터 설정).

```text
python -m misen --version
python -m misen install --agents claude,codex --dry-run
python -m misen install --agents claude,codex
python -m misen doctor
```

하네스 안에서는 스킬 런처로 어느 작업 폴더에서도 바로 실행할 수 있습니다.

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

명령 그룹은 `rig`, `protocol`, `project`, `release`, `canon`, `prose`, `novel`, `crack`, `scene`, `install`, `doctor`, `uninstall`입니다. 그룹마다 `--help`가 있습니다. 보고서는 JSON이고 종료 코드는 0 통과, 1 하드 실패, 2 입력 오류 또는 승인 필요, 3 증거 대기입니다.

## 두 개의 링

Ring 0(이 저장소)에는 코드, 스키마, 일반 프로필, 엄격한 기본 정책이 있습니다. Ring 1은 개인 화풍 구성, 권리 결정, 보호 페이지, 도구 위치를 담는 선택적 비공개 운영 장비이며 `MISEN_HOME`(또는 `~/.misen/rig.json`)으로 찾습니다. 조회 순서는 명령줄 옵션, 환경 변수, Ring 1, Ring 0입니다. [docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md](docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md)를 보세요.

## 문서

- [GLOSSARY.md](GLOSSARY.md): 공용 도메인 용어
- [docs/adr](docs/adr): 설계 결정
- [PRIVACY.md](PRIVACY.md), [TERMS.md](TERMS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- [README.md](README.md): 영문 개요

## 제휴 아님

`crack` 타깃 어댑터는 비공식입니다. misen은 Wrtn Technologies나 Crack 서비스와 아무 관계가 없습니다. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)를 보세요.

## 라이선스

MIT. [LICENSE](LICENSE)를 보세요.
