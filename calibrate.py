"""
calibrate.py — 게임 맵 영역 캘리브레이션

scrcpy 미러 창 안에서 게임 맵의 왼쪽 위, 오른쪽 아래를 클릭해
MAP_REGION을 calibration.json에 저장한다. 좌표는 pynput 포인트 기준이다.
"""

from __future__ import annotations

import json
import threading
import time

from pynput import keyboard, mouse

OUTPUT_FILE = "calibration.json"
COUNTDOWN_SEC = 3

STEP_PROMPTS = [
    "1/2  게임 맵 영역의 왼쪽 위를 클릭하세요",
    "2/2  게임 맵 영역의 오른쪽 아래를 클릭하세요",
]

clicks: list[tuple[float, float]] = []
done = threading.Event()
aborted = threading.Event()


def save_calibration(path: str, payload: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def build_payload(points: list[tuple[float, float]]) -> dict:
    """두 점으로 MAP_REGION(포인트)을 만든다."""
    (x1, y1), (x2, y2) = points
    width, height = x2 - x1, y2 - y1
    if width <= 10 or height <= 10:
        raise ValueError(
            "맵 영역이 너무 작거나 모서리 순서가 반대입니다. "
            "왼쪽 위 → 오른쪽 아래 순서로 다시 실행하세요."
        )
    return {
        "map_region": {
            "left": x1,
            "top": y1,
            "width": width,
            "height": height,
        }
    }


def on_click(x: float, y: float, button: mouse.Button, pressed: bool) -> None:
    if not pressed or button != mouse.Button.left:
        return
    if done.is_set() or aborted.is_set():
        return
    clicks.append((float(x), float(y)))
    print(f"    기록 ({x:.1f}, {y:.1f})")
    if len(clicks) >= len(STEP_PROMPTS):
        done.set()
        return
    print(STEP_PROMPTS[len(clicks)])


def on_press(key: keyboard.Key | keyboard.KeyCode) -> None:
    if key == keyboard.Key.esc:
        print("\n[!] ESC — 저장하지 않고 종료합니다.")
        aborted.set()
        done.set()


def main() -> None:
    clicks.clear()
    done.clear()
    aborted.clear()
    print("=" * 55)
    print("  게임 맵 영역 캘리브레이션")
    print("=" * 55)
    print("맵이 보이는 모서리를 찍으세요. 제목 표시줄은 빼는 편이 좋습니다.")
    print("ESC를 누르면 저장하지 않고 끝냅니다.")
    print(f"{COUNTDOWN_SEC}초 후 시작합니다. 미러 창이 보이게 두세요.")
    for sec in range(COUNTDOWN_SEC, 0, -1):
        print(f"  {sec}...")
        time.sleep(1)

    print(STEP_PROMPTS[0])
    mouse_listener = mouse.Listener(on_click=on_click)
    key_listener = keyboard.Listener(on_press=on_press)
    mouse_listener.start()
    key_listener.start()
    done.wait()
    mouse_listener.stop()
    key_listener.stop()

    if aborted.is_set():
        return

    try:
        payload = build_payload(clicks)
    except ValueError as exc:
        print(f"[!] {exc}")
        return

    save_calibration(OUTPUT_FILE, payload)
    region = payload["map_region"]
    print(f"\n[+] 저장: {OUTPUT_FILE}")
    print(
        f"    MAP_REGION  left={region['left']:.1f} top={region['top']:.1f} "
        f"width={region['width']:.1f} height={region['height']:.1f}"
    )


if __name__ == "__main__":
    main()
