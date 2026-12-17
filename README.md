# OCRBotTesting

![Status](https://img.shields.io/badge/status-completed-blue)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-macOS-000000?logo=apple&logoColor=white)
![OCR](https://img.shields.io/badge/OCR-EasyOCR-orange)
![License](https://img.shields.io/badge/license-MIT-blue)

폰에서 돌아가는 숨은그림찾기를 scrcpy로 Mac에 띄우고, 영문 단어를 읽어 기준 맵 좌표로 클릭하는 봇입니다.

| 항목 | 내용 |
|------|------|
| **상태** | 개발 완료 (로컬) |
| **유형** | 개인 프로젝트 (학습·테스트 목적) |
| **플랫폼** | macOS 전용 |

---

## 목차

- [소개](#소개)
- [주요 기능](#주요-기능)
- [기술 스택](#기술-스택)
- [시스템 구조](#시스템-구조)
- [데이터 저장](#데이터-저장)
- [외부 API 키 및 필수 기능](#외부-api-키-및-필수-기능)
- [프로젝트 구조](#프로젝트-구조)
- [시작하기](#시작하기)
- [설정값](#설정값-botpy)
- [보안 · API 키 관리](#보안--api-키-관리)
- [문제 해결](#문제-해결)
- [참고](#참고)

---

## 소개

scrcpy 미러 창을 EasyOCR로 읽고, 기준 맵에 적힌 비율 좌표로 클릭하는 Python 봇입니다. OCR + 화면 캡처 + 마우스 제어를 결합한 자동화 실험 프로젝트입니다.

---

## 주요 기능

| 기능 | 설명 |
|------|------|
| **캘리브레이션** | `calibrate.py`로 게임 맵의 왼쪽 위·오른쪽 아래를 저장 |
| **영문 OCR** | 화면 전체를 읽어 맵 가로 범위 안의 단어만 매칭 |
| **자동 클릭** | 기준 좌표로 바로 클릭. 위치·간격은 미세하게 랜덤 |
| **좌표 수정** | 실패하면 직접 클릭한 위치를 `coord_overrides.json`에 저장 |

---

## 기술 스택

| 영역 | 기술 |
|------|------|
| **Language** | Python 3.10+ |
| **OCR** | EasyOCR (영어, 로컬 모델) |
| **미러링** | scrcpy |
| **화면 캡처** | mss |
| **입력 제어** | pyautogui, pynput |
| **이미지** | Pillow, numpy |

---

## 시스템 구조

```mermaid
flowchart LR
    PHONE[폰 게임] --> MIRROR[scrcpy 미러 창]
    MIRROR --> CAP[mss 캡처]
    CAP --> OCR[EasyOCR 영어]
    OCR --> MAP[coord_map.json]
    MAP --> CLICK[pyautogui 클릭]
    CLICK --> MIRROR
```

---

## 데이터 저장

외부 DB 없이 **로컬 파일**만 사용합니다. 아래 파일은 실행할 때 생기며 git에는 올리지 않습니다.

| 파일 | 내용 | 생성 방법 |
|------|------|-----------|
| `calibration.json` | 게임 맵 영역 `MAP_REGION` | `calibrate.py` |
| `coord_overrides.json` | 직접 클릭으로 덮어쓴 단어 좌표 | 자동 클릭이 실패했을 때 |

---

## 외부 API 키 및 필수 기능

| 항목 | 필수 | 용도 | 없을 때 |
|------|------|------|---------|
| 외부 API 키 | 해당 없음 | — | — |
| EasyOCR 모델 | ✅ | 영어 OCR (로컬 다운로드) | 첫 실행 시 자동 다운로드 |
| macOS Accessibility | ✅ | 마우스 클릭 제어 | `PermissionError` |
| macOS Screen Recording | ✅ | 화면 캡처 | 캡처 실패 |

> 네트워크 API 키가 필요 없는 **완전 로컬** 프로젝트입니다. EasyOCR 모델만 최초 1회 인터넷에서 다운로드합니다.

---

## 프로젝트 구조

```
OCRBotTesting/
├── bot.py            # 표 좌표로 자동 클릭
├── calibrate.py      # 게임 맵 모서리 2번
├── map_coords.py     # 예전 수동 좌표 매핑
├── requirements.txt
└── docs/
```

---

## 시작하기

실행 중에 미러 창을 옮기거나 다른 창으로 가리면 안 됩니다. 캡처 위치와 클릭 좌표가 어긋납니다. 창을 움직였으면 `calibrate.py`를 다시 실행하세요.

### 사전 요구사항

- Python 3.10+
- macOS
- **손쉬운 사용(Accessibility)** 권한 — Terminal 또는 IDE
- **화면 기록(Screen Recording)** 권한 — Terminal
- USB 디버깅이 켜진 Android 폰

> `시스템 설정 → 개인 정보 보호 및 보안 → 손쉬운 사용 / 화면 기록`에서 허용

### 1. Python 패키지

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. scrcpy

```bash
brew install scrcpy
brew install --cask android-platform-tools
```

폰을 USB로 연결한 뒤, 창 위치와 높이를 고정해서 띄웁니다.

```bash
scrcpy --window-x 100 --window-y 50 --window-height 900 --always-on-top --no-audio
```

### 3. 캘리브레이션

게임 맵이 보이게 두고 맵 영역의 왼쪽 위, 오른쪽 아래를 클릭합니다.

```bash
python3 calibrate.py
```

### 4. 봇

```bash
python3 bot.py
```

화면에서 읽힌 단어를 기준 좌표로 바로 클릭합니다. 26개가 되면 그 라운드가 끝나고, ESC로 중단합니다. 클릭이 안 먹으면 `이 단어는 직접 클릭해주세요` 뒤에 그 아이템을 누르면 `coord_overrides.json`에 저장됩니다.

위치를 눈으로 확인만 하려면:

```bash
python3 bot.py --check
```

| 옵션 | 동작 |
|------|------|
| `--check` | 클릭 없이 각 아이템 위로 마우스를 옮기며 이름 출력 |
| `--debug` | OCR에 넘긴 캡처를 `debug_capture.png`로 저장 |

---

## 설정값 (`bot.py`)

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `CLICKS_PER_ROUND` | `26` | 라운드당 클릭 수 |
| `MATCH_CUTOFF` | `0.8` | 알려진 이름과 이 유사도 이상만 인정 |
| `OCR_CONFIDENCE_THRESHOLD` | `0.4` | 이 값 미만 OCR 결과는 버림 |
| `M_MIN_CONFIDENCE` | `0.6` | 한 글자 M을 인정하는 최소 신뢰도 |
| `MAX_RETRY_CLICKS` | `2` | 단어가 안 사라지면 다시 누르는 횟수 |
| `VERIFY_DELAY` | `1` s | 클릭 후 사라짐 확인까지 |
| `JITTER_MAX_PX_REF` | `3` | 맵 높이 900 기준 클릭 오프셋 상한 |
| `CLICK_DELAY_MIN` / `MAX` | `0.3` / `0.8` s | 클릭 간격 |
| `MOVE_DURATION_RANGE` | `0.12` / `0.35` s | 마우스 이동 시간 |
| `HOLD_RANGE` | `0.04` / `0.12` s | 버튼을 누르고 있는 시간 |

---

## 보안 · API 키 관리

| 항목 | 상태 |
|------|------|
| 외부 API 키 | 해당 없음 |
| `.env` 파일 | 사용하지 않음 |
| 하드코딩 시크릿 | 없음 |
| Chrome Web Store | 해당 없음 (macOS 로컬 스크립트) |

---

## 문제 해결

| 증상 | 해결책 |
|------|--------|
| `PermissionError` / 클릭 안 됨 | 손쉬운 사용 권한 확인 |
| 화면 캡처 실패 | 화면 기록 권한 확인 |
| 미러 창이 검거나 단어가 안 읽힘 | 창이 가려졌는지 확인하고 `calibrate.py`를 다시 실행. `--debug`로 캡처 확인 |
| 단어는 읽히나 클릭이 빗나감 | 미러 창을 움직이지 않았는지 확인. 어긋났으면 캘리브레이션부터 |
| EasyOCR 첫 실행 느림 | 모델 다운로드 중 (정상, 1회) |

---

## 참고

- 개인 학습 및 테스트 목적으로 제작되었습니다.
- 게임 서비스 약관을 확인하고 사용하세요.
