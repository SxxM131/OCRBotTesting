"""
bot.py — 숨은그림찾기 자동 클릭

게임은 scrcpy로 Mac에 미러링한 창에서 돈다.
기준 맵 픽셀 좌표를 비율로 바꿔 두고, calibrate.py가 저장한 MAP_REGION에
곱해 화면을 클릭한다. 학습 라운드는 없다.

mss 캡처만 픽셀/배율을 다루고, pyautogui 클릭은 포인트를 그대로 쓴다.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import queue
import random
import sys
import threading
import time
from dataclasses import dataclass

import easyocr
import mss
import numpy as np
import pyautogui
from PIL import Image
from pynput import keyboard, mouse

# ──────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────

CALIBRATION_FILE = "calibration.json"
OVERRIDE_FILE = "coord_overrides.json"
DEBUG_CAPTURE_FILE = "debug_capture.png"

# 기준 맵 이미지. 표의 (x, y)는 이 이미지 안의 픽셀이다.
REF_ORIGIN_X = 32
REF_ORIGIN_Y = 32
REF_WIDTH = 846
REF_HEIGHT = 1318

# 이름, 기준 맵 x, 기준 맵 y, 위치가 불확실하면 True
ITEM_TABLE: tuple[tuple[str, int, int, bool], ...] = (
    ("Archery target", 540, 678, False),
    ("Armor", 380, 685, False),
    ("Bedroll", 200, 660, False),
    ("Bird's nest", 735, 433, False),
    ("Boots", 216, 895, False),
    ("Bowknot", 551, 90, False),
    ("Broom", 765, 930, False),
    ("Crack", 739, 328, False),
    ("Crescent moon", 510, 348, True),
    ("Exhaust fan", 298, 349, False),
    ("Flag garland", 560, 517, False),
    ("Iron axe", 610, 1213, True),
    ("Key", 337, 1216, True),
    ("Ladder", 440, 390, False),
    ("Megaphone", 589, 440, False),
    ("Parcel", 244, 530, False),
    ("Poster", 164, 1200, True),
    ("Pouch", 480, 656, False),
    ("Pumpkin", 778, 1039, True),
    ("Sign post", 170, 750, False),
    ("Slingshot", 667, 815, False),
    ("Smile", 622, 1014, False),
    ("Snowboard", 460, 752, False),
    ("Spear", 725, 860, False),
    ("Spider web", 661, 671, False),
    ("Squirrel", 310, 926, False),
    ("Streetlight", 755, 584, False),
    ("Sword", 296, 816, False),
    ("Three leaf clover", 597, 228, False),
    ("Vines", 675, 95, False),
    ("Water stain", 171, 832, False),
    ("Watering can", 403, 836, True),
    ("Withered branch", 105, 665, False),
    ("Wood pile", 592, 762, False),
    ("Boomerang", 142, 1062, True),
    ("Shield", 595, 929, False),
    ("Banner", 406, 590, False),
    ("M", 504, 573, True),
)

# difflib 유사도. 이 값 이상일 때만 알려진 이름으로 인정한다.
MATCH_CUTOFF = 0.8

# 일반 OCR 신뢰도. 이 값 미만은 버린다.
OCR_CONFIDENCE_THRESHOLD = 0.4

# 한 글자 "M"은 이 값 미만이면 스킵한다.
M_MIN_CONFIDENCE = 0.6

# 화면 전체를 OCR에 넘기기 전에 줄이는 배율
OCR_SCALE = 0.5

# 같은 줄로 묶을 세로 간격(포인트)
LINE_Y_TOLERANCE = 36

# 라운드당 클릭 수
CLICKS_PER_ROUND = 26

# 클릭 후 단어가 사라졌는지 다시 읽기까지(초)
VERIFY_DELAY = 1.0

# 사라지지 않았을 때 다시 누르는 횟수
MAX_RETRY_CLICKS = 2

# 지터 기준 맵 높이(포인트). 실제 값은 MAP_REGION 높이에 비례한다.
REF_MAP_HEIGHT = 900
JITTER_MAX_PX_REF = 3.0
JITTER_SIGMA_PX_REF = 1.0

# 이동 곡선의 중간점을 비틀 거리(포인트, 높이 900 기준)
WAYPOINT_OFFSET_PX_REF = 4.0

# 마우스 이동 시간(초), 버튼을 누르고 있는 시간(초)
MOVE_DURATION_RANGE = (0.12, 0.35)
HOLD_RANGE = (0.04, 0.12)

# 클릭 간격(초). 가끔 긴 휴지를 넣는다.
CLICK_DELAY_MIN = 0.3
CLICK_DELAY_MAX = 0.8
LONG_PAUSE_PROB = 0.06
LONG_PAUSE_RANGE = (1.5, 3.0)

# 라운드가 끝난 뒤 다음 판까지(초)
ROUND_PAUSE_RANGE = (2.0, 4.0)

# --check에서 아이템 사이로 쉬는 시간(초)
CHECK_STEP_DELAY = 0.45

# 시작 전, 미러 창으로 전환할 시간(초)
STARTUP_DELAY = 3

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0


# ──────────────────────────────────────────
# 좌표
# ──────────────────────────────────────────

def table_ratio(px: int, py: int) -> tuple[float, float]:
    """기준 맵 픽셀을 MAP_REGION에 곱할 비율로 바꾼다."""
    return (
        (px - REF_ORIGIN_X) / REF_WIDTH,
        (py - REF_ORIGIN_Y) / REF_HEIGHT,
    )


BASE_RATIOS: dict[str, tuple[float, float]] = {
    name: table_ratio(px, py) for name, px, py, _uncertain in ITEM_TABLE
}
UNCERTAIN: set[str] = {name for name, _px, _py, uncertain in ITEM_TABLE if uncertain}
ITEM_NAMES: tuple[str, ...] = tuple(name for name, _px, _py, _uncertain in ITEM_TABLE)


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("JSON 객체가 아닙니다.")
    return data


def save_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_map_region(path: str) -> dict[str, float]:
    data = load_json(path)
    raw = data.get("map_region")
    if not isinstance(raw, dict):
        raise ValueError("map_region이 없습니다. calibrate.py를 다시 실행하세요.")
    region = {key: float(raw[key]) for key in ("left", "top", "width", "height")}
    if region["width"] < 20 or region["height"] < 20:
        raise ValueError("MAP_REGION이 너무 작습니다. calibrate.py를 다시 실행하세요.")
    return region


def load_overrides(path: str) -> dict[str, tuple[float, float]]:
    if not os.path.exists(path):
        return {}
    try:
        data = load_json(path)
    except (OSError, json.JSONDecodeError, ValueError):
        print(f"[!] {path}을 읽지 못했습니다. 표 좌표를 사용합니다.")
        return {}
    overrides: dict[str, tuple[float, float]] = {}
    for name, value in data.items():
        if name not in BASE_RATIOS or not isinstance(value, dict):
            continue
        if "nx" not in value or "ny" not in value:
            continue
        overrides[str(name)] = (float(value["nx"]), float(value["ny"]))
    return overrides


def save_overrides(path: str, overrides: dict[str, tuple[float, float]]) -> None:
    payload = {
        name: {"nx": round(nx, 6), "ny": round(ny, 6)}
        for name, (nx, ny) in overrides.items()
    }
    save_json(path, payload)


def word_ratio(name: str, overrides: dict[str, tuple[float, float]]) -> tuple[float, float]:
    if name in overrides:
        return overrides[name]
    return BASE_RATIOS[name]


def to_screen(nx: float, ny: float, region: dict[str, float]) -> tuple[float, float]:
    return (
        region["left"] + nx * region["width"],
        region["top"] + ny * region["height"],
    )


def to_ratio(x: float, y: float, region: dict[str, float]) -> tuple[float, float]:
    return (
        (x - region["left"]) / region["width"],
        (y - region["top"]) / region["height"],
    )


def in_map(x: float, y: float, region: dict[str, float]) -> bool:
    return (
        region["left"] <= x <= region["left"] + region["width"]
        and region["top"] <= y <= region["top"] + region["height"]
    )


def height_scale(region: dict[str, float]) -> float:
    return region["height"] / REF_MAP_HEIGHT


# ──────────────────────────────────────────
# 단어 매칭
# ──────────────────────────────────────────

_CONFUSABLES = str.maketrans({"l": "i", "1": "i", "|": "i"})


def normalize_text(text: str) -> str:
    """소문자, 공백 정리, 아포스트로피 통일. 하이픈은 공백으로 둔다."""
    text = text.strip().lower().replace("\n", " ")
    for src in ("’", "‘", "`", "´"):
        text = text.replace(src, "'")
    text = text.replace("-", " ")
    cleaned: list[str] = []
    for ch in text:
        if ch.isalnum() or ch in {"'", " "}:
            cleaned.append(ch)
    return " ".join("".join(cleaned).split())


def confusion_key(text: str) -> str:
    """I/l/1 혼동을 같은 키로 접는다. 화면 표기는 원형을 유지한다."""
    return normalize_text(text).translate(_CONFUSABLES)


def _build_word_index() -> dict[str, str]:
    return {confusion_key(name): name for name in ITEM_NAMES}


WORD_INDEX: dict[str, str] = _build_word_index()
FUZZY_KEYS: list[str] = [key for key, name in WORD_INDEX.items() if name != "M"]


def match_text(text: str, confidence: float) -> str | None:
    """
    OCR 문자열 하나를 알려진 이름으로 바꾼다.
    "M"은 글자가 정확히 m이고 신뢰도가 충분할 때만 인정한다.
    """
    key = confusion_key(text)
    if not key:
        return None
    if key == "m":
        if confidence < M_MIN_CONFIDENCE:
            print(f"  [skip] 'M' confidence={confidence:.2f} (low)")
            return None
        return "M"
    if confidence < OCR_CONFIDENCE_THRESHOLD:
        return None
    if key in WORD_INDEX and WORD_INDEX[key] != "M":
        return WORD_INDEX[key]
    found = difflib.get_close_matches(key, FUZZY_KEYS, n=1, cutoff=MATCH_CUTOFF)
    if not found:
        return None
    known = found[0]
    longer = max(len(known), len(key))
    shorter = min(len(known), len(key))
    # 옆 단어까지 한 줄로 붙으면 짧은 이름이 0.8을 넘길 수 있다.
    if longer == 0 or shorter / longer < MATCH_CUTOFF:
        return None
    return WORD_INDEX[known]


def visible_words(items: list[tuple[str, float, float, float]]) -> list[str]:
    """
    (text, confidence, x, y)에서 현재 보이는 이름을 왼쪽부터 만든다.
    한 박스에 여러 단어가 있거나, 이름이 여러 박스로 나뉜 경우를 함께 처리한다.
    """
    if not items:
        return []
    lines: list[list[tuple[str, float, float, float]]] = []
    for token in sorted(items, key=lambda item: item[3]):
        placed = False
        for line in lines:
            if abs(token[3] - line[0][3]) <= LINE_Y_TOLERANCE:
                line.append(token)
                placed = True
                break
        if not placed:
            lines.append([token])

    found: list[str] = []
    seen: set[str] = set()
    for line in lines:
        line.sort(key=lambda item: item[2])
        index = 0
        while index < len(line):
            chosen: str | None = None
            chosen_end = index + 1
            max_len = min(4, len(line) - index)
            for length in range(max_len, 0, -1):
                chunk = line[index : index + length]
                phrase = " ".join(text for text, _conf, _x, _y in chunk)
                conf = min(conf for _text, conf, _x, _y in chunk)
                word = match_text(phrase, conf)
                if word is None:
                    continue
                chosen = word
                chosen_end = index + length
                break
            if chosen is not None and chosen not in seen:
                seen.add(chosen)
                found.append(chosen)
            index = chosen_end if chosen is not None else index + 1
    return found


# ──────────────────────────────────────────
# 캡처 / OCR
# ──────────────────────────────────────────

def grab_multiplier() -> float:
    """
    mss 좌표가 픽셀이면 캡처 쪽에만 곱할 배율.
    클릭 좌표에는 쓰지 않는다. 모니터가 포인트 단위면 1이다.
    """
    _point_w, point_h = pyautogui.size()
    if point_h <= 0:
        return 1.0
    with mss.mss() as sct:
        heights = [monitor["height"] for monitor in sct.monitors[1:]]
    if not heights:
        return 1.0
    ratios = [height / float(point_h) for height in heights]
    if any(abs(ratio - 1.0) < 0.15 for ratio in ratios):
        return 1.0
    nearest_two = min(ratios, key=lambda ratio: abs(ratio - 2.0))
    if abs(nearest_two - 2.0) < 0.25:
        print("[!] mss 모니터 좌표가 픽셀 단위로 보여, 캡처 해석에만 배율을 적용합니다.")
        return nearest_two
    return 1.0


@dataclass
class ScreenGrab:
    image: np.ndarray
    mon_left: float
    mon_top: float
    mon_width: float
    mon_height: float
    grab_scale: float

    def pixel_to_point(self, px: float, py: float) -> tuple[float, float]:
        """캡처 이미지 픽셀을 화면 포인트로 바꾼다. Retina 배율은 여기서만 반영된다."""
        height, width = self.image.shape[:2]
        mss_x = self.mon_left + px * self.mon_width / max(1, width)
        mss_y = self.mon_top + py * self.mon_height / max(1, height)
        return mss_x / self.grab_scale, mss_y / self.grab_scale


def capture_screen(sct: mss.mss, grab_scale: float) -> ScreenGrab:
    """모든 모니터를 포함하는 화면을 캡처한다. monitors 값은 이미 mss 좌표다."""
    mon = sct.monitors[0]
    shot = sct.grab(mon)
    image = np.array(Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"))
    return ScreenGrab(
        image=image,
        mon_left=float(mon["left"]),
        mon_top=float(mon["top"]),
        mon_width=float(mon["width"]),
        mon_height=float(mon["height"]),
        grab_scale=grab_scale,
    )


def downscale(image: np.ndarray, scale: float) -> tuple[np.ndarray, float]:
    """OCR용으로 줄이고, 축소 좌표를 원본 픽셀로 되돌릴 배율을 함께 반환한다."""
    height, width = image.shape[:2]
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    small = np.array(Image.fromarray(image).resize((new_w, new_h), Image.Resampling.BILINEAR))
    return small, width / new_w


def bbox_center(bbox: list) -> tuple[float, float]:
    xs = [float(point[0]) for point in bbox]
    ys = [float(point[1]) for point in bbox]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def read_visible(
    reader: easyocr.Reader,
    sct: mss.mss,
    grab_scale: float,
    region: dict[str, float],
    debug: bool,
) -> list[str]:
    """
    화면 전체를 읽어, 글자 중심의 x가 MAP_REGION 가로 범위 안인 이름만 반환한다.
    """
    grab = capture_screen(sct, grab_scale)
    small, back_scale = downscale(grab.image, OCR_SCALE)
    if debug:
        Image.fromarray(small).save(DEBUG_CAPTURE_FILE)
    results = reader.readtext(small, detail=1)
    left = region["left"]
    right = region["left"] + region["width"]
    items: list[tuple[str, float, float, float]] = []
    for bbox, text, confidence in results:
        raw = str(text).strip()
        if not raw or not bbox:
            continue
        cx, cy = bbox_center(bbox)
        point_x, point_y = grab.pixel_to_point(cx * back_scale, cy * back_scale)
        if not (left <= point_x <= right):
            continue
        items.append((raw, float(confidence), point_x, point_y))
    return visible_words(items)


# ──────────────────────────────────────────
# 클릭
# ──────────────────────────────────────────

def sample_point(base_x: float, base_y: float, region: dict[str, float]) -> tuple[float, float]:
    """평균 좌표 주변 ±JITTER_MAX 안에서 정규분포로 한 점을 고른다."""
    scale = height_scale(region)
    jitter_max = JITTER_MAX_PX_REF * scale
    sigma = JITTER_SIGMA_PX_REF * scale
    ox = max(-jitter_max, min(jitter_max, random.gauss(0.0, sigma)))
    oy = max(-jitter_max, min(jitter_max, random.gauss(0.0, sigma)))
    x = min(max(base_x + ox, region["left"]), region["left"] + region["width"])
    y = min(max(base_y + oy, region["top"]), region["top"] + region["height"])
    return x, y


def inter_click_delay() -> float:
    if random.random() < LONG_PAUSE_PROB:
        return random.uniform(*LONG_PAUSE_RANGE)
    return random.uniform(CLICK_DELAY_MIN, CLICK_DELAY_MAX)


def human_click(x: float, y: float, region: dict[str, float], ignore_until: list[float]) -> bool:
    """중간점을 한 번 거쳐 곡선으로 이동한 뒤 mouseDown/hold/mouseUp으로 클릭한다."""
    if not in_map(x, y, region):
        print(f"  [warn] 클릭 좌표 ({x:.1f}, {y:.1f})가 맵 밖이라 클릭하지 않습니다.")
        return False

    scale = height_scale(region)
    bend = WAYPOINT_OFFSET_PX_REF * scale
    start_x, start_y = pyautogui.position()
    mid_x = (start_x + x) / 2 + random.uniform(-bend, bend)
    mid_y = (start_y + y) / 2 + random.uniform(-bend, bend)
    duration = random.uniform(*MOVE_DURATION_RANGE)

    ignore_until[0] = time.time() + 5.0
    try:
        pyautogui.moveTo(mid_x, mid_y, duration=duration * 0.45, tween=pyautogui.easeOutQuad)
        pyautogui.moveTo(x, y, duration=duration * 0.55, tween=pyautogui.easeOutQuad)
        pyautogui.mouseDown()
        time.sleep(random.uniform(*HOLD_RANGE))
        pyautogui.mouseUp()
    finally:
        ignore_until[0] = time.time() + 0.35
    return True


def sleep_until(stop: threading.Event, seconds: float) -> bool:
    """ESC로 끊기면 False."""
    end = time.time() + seconds
    while time.time() < end:
        if stop.is_set():
            return False
        time.sleep(min(0.05, end - time.time()))
    return True


# ──────────────────────────────────────────
# 런타임
# ──────────────────────────────────────────

@dataclass
class Runtime:
    region: dict[str, float]
    overrides: dict[str, tuple[float, float]]
    grab_scale: float
    reader: easyocr.Reader | None
    sct: mss.mss | None
    stop: threading.Event
    click_q: queue.Queue[tuple[float, float]]
    ignore_until: list[float]
    debug: bool

    def save_override(self, name: str, x: float, y: float) -> None:
        nx, ny = to_ratio(x, y, self.region)
        self.overrides[name] = (nx, ny)
        save_overrides(OVERRIDE_FILE, self.overrides)
        print(f"  [override] {name} → ({nx:.4f}, {ny:.4f})")

    def read_words(self) -> list[str]:
        assert self.reader is not None and self.sct is not None
        return read_visible(self.reader, self.sct, self.grab_scale, self.region, self.debug)

    def aim(self, name: str, jitter: bool) -> tuple[float, float]:
        nx, ny = word_ratio(name, self.overrides)
        x, y = to_screen(nx, ny, self.region)
        if jitter:
            return sample_point(x, y, self.region)
        return x, y


def on_click(rt: Runtime, x: float, y: float, button: mouse.Button, pressed: bool) -> None:
    if not pressed or button != mouse.Button.left:
        return
    if time.time() < rt.ignore_until[0]:
        return
    rt.click_q.put((float(x), float(y)))


def on_press(rt: Runtime, key: keyboard.Key | keyboard.KeyCode) -> None:
    if key == keyboard.Key.esc:
        print("\n[!] ESC — 종료합니다.")
        rt.stop.set()


def drain_clicks(rt: Runtime) -> None:
    while True:
        try:
            rt.click_q.get_nowait()
        except queue.Empty:
            return


def wait_user_click(rt: Runtime) -> tuple[float, float] | None:
    """맵 안 왼쪽 클릭을 기다린다. ESC면 None."""
    drain_clicks(rt)
    while not rt.stop.is_set():
        try:
            x, y = rt.click_q.get(timeout=0.2)
        except queue.Empty:
            continue
        if not in_map(x, y, rt.region):
            print("  맵 밖 클릭, 무시")
            continue
        return x, y
    return None


def word_gone(rt: Runtime, name: str) -> bool:
    """확인 대기 후 이름이 안 보이면 True. 빈 결과는 한 번 더 읽는다."""
    if not sleep_until(rt.stop, VERIFY_DELAY):
        return False
    visible = set(rt.read_words())
    if not visible and not rt.stop.is_set():
        time.sleep(0.3)
        visible = set(rt.read_words())
    return name not in visible


def ask_override(rt: Runtime, name: str) -> bool:
    print(f"이 단어는 직접 클릭해주세요: {name}")
    clicked = wait_user_click(rt)
    if clicked is None:
        return False
    x, y = clicked
    rt.save_override(name, x, y)
    return True


def click_word(rt: Runtime, name: str) -> bool:
    """좌표로 클릭하고 사라짐을 확인한다. 실패하면 직접 클릭으로 좌표를 덮어쓴다."""
    for attempt in range(1 + MAX_RETRY_CLICKS):
        if rt.stop.is_set():
            return False
        x, y = rt.aim(name, jitter=True)
        if not human_click(x, y, rt.region, rt.ignore_until):
            return False
        print(f"  [click] {name} → ({x:.1f}, {y:.1f})")
        if word_gone(rt, name):
            return True
        if rt.stop.is_set():
            return False
        if attempt < MAX_RETRY_CLICKS:
            print(f"  [retry] '{name}' 가 아직 보입니다. ({attempt + 1}/{MAX_RETRY_CLICKS})")
    if rt.stop.is_set():
        return False
    return ask_override(rt, name)


def run_auto(rt: Runtime) -> None:
    print("\n[자동 모드] 표 좌표로 클릭합니다. ESC로 종료.")
    if rt.overrides:
        print(f"  덮어쓴 좌표 {len(rt.overrides)}개")
    round_no = 0
    while not rt.stop.is_set():
        round_no += 1
        clicked: set[str] = set()
        count = 0
        print(f"\n[라운드 {round_no}] 목표 {CLICKS_PER_ROUND}클릭")
        while count < CLICKS_PER_ROUND and not rt.stop.is_set():
            words = rt.read_words()
            pending = [word for word in words if word not in clicked]
            if not pending:
                label = ", ".join(words) if words else "-"
                print(f"  [ocr] {label} — 누를 단어 없음")
                if not sleep_until(rt.stop, 0.5):
                    break
                continue
            print(f"  [ocr] {', '.join(words)}")
            name = pending[0]
            if rt.stop.is_set():
                break
            if click_word(rt, name):
                clicked.add(name)
                count += 1
                print(f"  [{count}/{CLICKS_PER_ROUND}] {name}")
            if rt.stop.is_set():
                break
            if not sleep_until(rt.stop, inter_click_delay()):
                break
        print(f"\n[✓] 라운드 {round_no} 종료 — {count}클릭")
        if rt.stop.is_set():
            break
        pause = random.uniform(*ROUND_PAUSE_RANGE)
        print(f"  다음 라운드까지 {pause:.1f}초")
        if not sleep_until(rt.stop, pause):
            break


def run_check(rt: Runtime) -> None:
    """클릭하지 않고 각 아이템 위로 마우스를 옮기며 이름을 출력한다."""
    print("\n[--check] 클릭하지 않습니다. 아이템 위를 순서대로 지나갑니다. ESC로 종료.")
    for index, name in enumerate(ITEM_NAMES, start=1):
        if rt.stop.is_set():
            break
        x, y = rt.aim(name, jitter=False)
        mark = ""
        if name in UNCERTAIN and name not in rt.overrides:
            mark = " *"
        if name in rt.overrides:
            mark = " (override)"
        print(f"  [{index}/{len(ITEM_NAMES)}] {name}{mark} → ({x:.0f}, {y:.0f})")
        pyautogui.moveTo(
            x,
            y,
            duration=random.uniform(*MOVE_DURATION_RANGE),
            tween=pyautogui.easeOutQuad,
        )
        if not sleep_until(rt.stop, CHECK_STEP_DELAY):
            break


# ──────────────────────────────────────────
# 시작
# ──────────────────────────────────────────

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="숨은그림찾기 봇 — 표 좌표로 자동 클릭")
    parser.add_argument("--check", action="store_true", help="클릭 없이 각 아이템 위로 마우스를 옮기며 이름 출력")
    parser.add_argument("--debug", action="store_true", help="OCR에 넘긴 캡처를 debug_capture.png로 저장")
    return parser.parse_args(argv)


def startup(debug: bool, need_ocr: bool) -> Runtime | None:
    if not os.path.exists(CALIBRATION_FILE):
        print("먼저 calibrate.py를 실행하세요")
        return None
    try:
        region = load_map_region(CALIBRATION_FILE)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(f"[!] calibration.json을 읽을 수 없습니다: {exc}")
        print("먼저 calibrate.py를 실행하세요")
        return None

    print(
        f"[+] MAP_REGION {region['width']:.0f}x{region['height']:.0f} "
        f"@ ({region['left']:.0f}, {region['top']:.0f})"
    )
    overrides = load_overrides(OVERRIDE_FILE)
    grab_scale = 1.0
    reader = None
    sct = None
    if need_ocr:
        grab_scale = grab_multiplier()
        print(f"[+] 캡처 좌표 배율 {grab_scale:.2f} (클릭에는 적용하지 않음)")
        print("[*] EasyOCR (영어) 초기화 중…")
        reader = easyocr.Reader(["en"], gpu=False)
        sct = mss.mss()
    return Runtime(
        region=region,
        overrides=overrides,
        grab_scale=grab_scale,
        reader=reader,
        sct=sct,
        stop=threading.Event(),
        click_q=queue.Queue(),
        ignore_until=[0.0],
        debug=debug,
    )


def run(args: argparse.Namespace) -> int:
    rt = startup(debug=args.debug, need_ocr=not args.check)
    if rt is None:
        return 1

    mouse_listener = mouse.Listener(
        on_click=lambda x, y, button, pressed: on_click(rt, x, y, button, pressed)
    )
    key_listener = keyboard.Listener(on_press=lambda key: on_press(rt, key))
    mouse_listener.start()
    key_listener.start()
    try:
        print(f"[*] {STARTUP_DELAY}초 안에 미러 창으로 전환하세요.")
        if not sleep_until(rt.stop, STARTUP_DELAY):
            return 0
        if args.check:
            run_check(rt)
            return 0
        run_auto(rt)
        return 0
    except pyautogui.FailSafeException:
        print("[!] 마우스가 화면 모서리로 이동해 안전 종료합니다.")
        rt.stop.set()
        return 0
    finally:
        mouse_listener.stop()
        key_listener.stop()
        if rt.sct is not None:
            rt.sct.close()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        code = run(args)
    except KeyboardInterrupt:
        print("\n[!] 중단합니다.")
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
