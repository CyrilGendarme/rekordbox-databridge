import cv2
import numpy as np
import pyautogui
import pytesseract

from .detection import is_mixer_active, is_fx_active, capture_whole_menu_region

X_START_TRACK_NAME_CHANNEL_1_3 = 60
X_START_TRACK_NAME_CHANNEL_2_4_MIXER_NOT_SHOWED = 1020
X_START_TRACK_NAME_CHANNEL_2_4_MIXER_SHOWED = 1080
Y_TWO_DECKS = 226
Y_CHANNEL_1_2_FOUR_DECKS = 276
Y_CHANNEL_3_4_FOUR_DECKS = 510

TRACK_NAME_REGION_WIDTH = 500
TRACK_NAME_REGION_HEIGHT = 20
DELTA_Y_FX_ACTIVE = 77

TOP_MENU_DECK_NB_ZONE = (130, 52, 30, 24)


class RerkordboxAppState:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)

            cls._instance.stored_captures = {
                "menu": {"img": None, "text": ""},
                "channel_1": {"img": None, "text": ""},
                "channel_2": {"img": None, "text": ""},
                "channel_3": {"img": None, "text": ""},
                "channel_4": {"img": None, "text": ""},
            }

            cls._instance.fx_active = False
            cls._instance.mixer_active = False
            cls._instance.four_decks = False

        return cls._instance

    # -------------------------------------------------
    # UI STATE UPDATE
    # -------------------------------------------------
    def update_rekordbox_panels_state(self):
        menu_region_capture = capture_whole_menu_region()

        prev_menu = self.stored_captures["menu"]["img"]

        # skip if unchanged
        if prev_menu is not None and np.array_equal(menu_region_capture, prev_menu):
            return

        self.stored_captures["menu"]["img"] = menu_region_capture

        self.mixer_active = is_mixer_active()
        self.fx_active = is_fx_active()

        self.detect_channel_count()

    # -------------------------------------------------
    # DECK DETECTION
    # -------------------------------------------------
    def detect_channel_count(self) -> int:
        screenshot = pyautogui.screenshot(region=TOP_MENU_DECK_NB_ZONE)
        img = np.array(screenshot)

        img_gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        avg_gray = np.mean(img_gray)

        self.four_decks = avg_gray >= 50

    # -------------------------------------------------
    # REGION CALCULATION
    # -------------------------------------------------
    def get_channel_region(self, channel_number: int) -> tuple[int, int, int, int]:

        x_channel_2_4 = (
            X_START_TRACK_NAME_CHANNEL_2_4_MIXER_SHOWED
            if self.mixer_active
            else X_START_TRACK_NAME_CHANNEL_2_4_MIXER_NOT_SHOWED
        )

        if self.four_decks:
            base_map = {
                1: (X_START_TRACK_NAME_CHANNEL_1_3, Y_CHANNEL_1_2_FOUR_DECKS),
                2: (x_channel_2_4, Y_CHANNEL_1_2_FOUR_DECKS),
                3: (X_START_TRACK_NAME_CHANNEL_1_3, Y_CHANNEL_3_4_FOUR_DECKS),
                4: (x_channel_2_4, Y_CHANNEL_3_4_FOUR_DECKS),
            }

            if channel_number not in base_map:
                raise ValueError("Channel must be 1–4")

            x, y = base_map[channel_number]

        else:
            base_map = {
                1: (X_START_TRACK_NAME_CHANNEL_1_3, Y_TWO_DECKS),
                2: (x_channel_2_4, Y_TWO_DECKS),
            }

            if channel_number not in base_map:
                raise ValueError("Channel must be 1–2")

            x, y = base_map[channel_number]

        region = (x, y, TRACK_NAME_REGION_WIDTH, TRACK_NAME_REGION_HEIGHT)

        if self.fx_active:
            region = (region[0], region[1] + DELTA_Y_FX_ACTIVE, region[2], region[3])

        return region

    # -------------------------------------------------
    # OCR PER CHANNEL
    # -------------------------------------------------
    def detect_track_name(self, capture_name: str, region) -> str:

        screenshot = pyautogui.screenshot(region=region)
        img_np = np.array(screenshot)

        cache = self.stored_captures[capture_name]

        # fast skip if unchanged
        if cache["img"] is not None and np.array_equal(img_np, cache["img"]):
            return cache["text"]

        img_gray = cv2.cvtColor(img_np, cv2.COLOR_BGR2GRAY)
        _, img_thresh = cv2.threshold(img_gray, 180, 255, cv2.THRESH_BINARY)

        text = pytesseract.image_to_string(
            img_thresh,
            lang="eng",
            config="--psm 7 --oem 1",
        ).strip()

        self.stored_captures[capture_name] = {
            "img": img_np,
            "text": text,
        }

        return text

    # -------------------------------------------------
    # FULL UPDATE
    # -------------------------------------------------
    def detect_all_loaded_track_names(self) -> dict[str, str]:

        self.detect_channel_count()
        channel_count = 4 if self.four_decks else 2

        results = {}

        for channel in range(1, channel_count + 1):
            region = self.get_channel_region(channel)

            name = self.detect_track_name(f"channel_{channel}", region)

            results[f"channel_{channel}"] = name

        return results

    # -------------------------------------------------
    # CACHE READ ONLY
    # -------------------------------------------------
    def get_all_stored_track_names(self) -> dict[str, str]:

        channel_count = 4 if self.four_decks else 2

        return {
            f"channel_{i}": self.stored_captures[f"channel_{i}"]["text"]
            for i in range(1, channel_count + 1)
        }
