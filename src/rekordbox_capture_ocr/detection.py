import cv2
import numpy as np
import pytesseract
import pyautogui
import os
import sys

pyautogui.FAILSAFE = False

if __package__ in (None, ""):
    # Script mode: ensure parent src/ is importable.
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    from rekordbox_capture_ocr.state import RerkordboxAppState
else:
    from .state import RerkordboxAppState

MEMORY_CUES_CONTENT_REGION = (50, 365, 540, 90)  # x, y, w, h
NAME_OF_TRACK_REGION = (960, 100, 200, 20)  # x, y, w, h

WHOLE_MENU_REGION = (130, 44, 246, 28)
TOP_MENU_FX_ZONE = (195, 52, 5, 5)  # x, y, w,
TOP_MENU_MIXER_ZONE = (306, 52, 5, 5)  # x, y, w, h

BLUE_TOP_MENU_FEATURE_ACTIVE = [20, 115, 235]


rerkordbox_app_state = RerkordboxAppState()




def _is_median_color_close_to_BLUE_TOP_MENU_FEATURE_ACTIVE(img_np: np.ndarray) -> bool:
    median_color = np.median(img_np, axis=(0, 1)).astype(int)
    fixed_rgb = np.array(BLUE_TOP_MENU_FEATURE_ACTIVE)
    color_difference = np.abs(median_color - fixed_rgb)

    rgb_threshold = 5
    return np.sum(color_difference) < rgb_threshold


def is_fx_active() -> bool:
    screenshot = pyautogui.screenshot(region=TOP_MENU_FX_ZONE)
    img = np.array(screenshot)
    return _is_median_color_close_to_BLUE_TOP_MENU_FEATURE_ACTIVE(img)


def is_mixer_active() -> bool:
    screenshot = pyautogui.screenshot(region=TOP_MENU_MIXER_ZONE)
    img = np.array(screenshot)
    return _is_median_color_close_to_BLUE_TOP_MENU_FEATURE_ACTIVE(img)

def capture_whole_menu_region() -> np.ndarray:
    screenshot = pyautogui.screenshot(region=WHOLE_MENU_REGION)
    img = np.array(screenshot)
    return img

if __name__ == "__main__":

    if __package__ in (None, ""):
        # Running as a script: add src/ to sys.path so package imports resolve.
        sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
        from rekordbox_capture_ocr.utils import screenshot_and_show
        from rekordbox_capture_ocr.rekordbox_process import rekordbox_startup_sequence
    else:
        from .utils import screenshot_and_show
        from .rekordbox_process import rekordbox_startup_sequence

    rekordbox_startup_sequence()

    rerkordbox_app_state.update_rekordbox_panels_state()

    rerkordbox_app_state.detect_channel_count()

    rerkordbox_app_state.detect_all_loaded_track_names()