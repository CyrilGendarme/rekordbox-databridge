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

TOP_MENU_DECK_NB_ZONE = (130, 52, 30, 24)  # x, y, w, h


class RerkordboxAppState:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.stored_captures = {
                "menu": (None, ""),
                "channel_1": (None, ""),
                "channel_2": (None, ""),
                "channel_3": (None, ""),
                "channel_4": (None, ""),
            }
            cls._instance.fx_active = False
            cls._instance.mixer_active = False
            cls._instance.four_decks = False
        return cls._instance

    def update_rekordbox_panels_state(self):
        menu_region_capture = capture_whole_menu_region()

        # Check if the menu region has changed since the last capture
        if self.stored_captures["menu"][0] is not None:
            if np.array_equal(menu_region_capture, self.stored_captures["menu"][0]):
                return

        self.stored_captures["menu"][0] = menu_region_capture

        mixer_state = is_mixer_active()
        self.mixer_active = mixer_state
        fx_state = is_fx_active()
        self.fx_active = fx_state

        self.detect_channel_count()

    def detect_channel_count(self) -> int:
        screenshot = pyautogui.screenshot(region=TOP_MENU_DECK_NB_ZONE)
        img = np.array(screenshot)
        img_gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        avg_gray = np.mean(img_gray)
        if (
            avg_gray < 50
        ):  # Threshold to determine if it's likely 4 decks (darker) or 2 decks (lighter)
            self.four_decks = False
        else:
            self.four_decks = True

    def get_channel_region(self, channel_number: int) -> tuple[int, int, int, int]:

        x_channel_2_4 = X_START_TRACK_NAME_CHANNEL_2_4_MIXER_NOT_SHOWED
        if self.mixer_active:
            x_channel_2_4 = X_START_TRACK_NAME_CHANNEL_2_4_MIXER_SHOWED

        region = None
        if self.four_decks:
            if channel_number == 1:
                region = (
                    X_START_TRACK_NAME_CHANNEL_1_3,
                    Y_CHANNEL_1_2_FOUR_DECKS,
                    TRACK_NAME_REGION_WIDTH,
                    TRACK_NAME_REGION_HEIGHT,
                )
            elif channel_number == 2:
                region = (
                    x_channel_2_4,
                    Y_CHANNEL_1_2_FOUR_DECKS,
                    TRACK_NAME_REGION_WIDTH,
                    TRACK_NAME_REGION_HEIGHT,
                )
            elif channel_number == 3:
                region = (
                    X_START_TRACK_NAME_CHANNEL_1_3,
                    Y_CHANNEL_3_4_FOUR_DECKS,
                    TRACK_NAME_REGION_WIDTH,
                    TRACK_NAME_REGION_HEIGHT,
                )
            elif channel_number == 4:
                region = (
                    x_channel_2_4,
                    Y_CHANNEL_3_4_FOUR_DECKS,
                    TRACK_NAME_REGION_WIDTH,
                    TRACK_NAME_REGION_HEIGHT,
                )
            else:
                raise ValueError("Channel number must be between 1 and 4.")
        else:
            if channel_number == 1:
                region = (
                    X_START_TRACK_NAME_CHANNEL_1_3,
                    Y_TWO_DECKS,
                    TRACK_NAME_REGION_WIDTH,
                    TRACK_NAME_REGION_HEIGHT,
                )
            elif channel_number == 2:
                region = (
                    x_channel_2_4,
                    Y_TWO_DECKS,
                    TRACK_NAME_REGION_WIDTH,
                    TRACK_NAME_REGION_HEIGHT,
                )
            else:
                raise ValueError("Channel number must be between 1 and 2.")

        if self.fx_active:
            region = (
                region[0],
                region[1] + DELTA_Y_FX_ACTIVE,
                region[2],
                region[3],
            )

        return region

    def detect_track_name(self, capture_name, region) -> str:
        """
        Detect phrase changes by OCR on Rekordbox UI.
        Returns a list of (index, phrase_label) tuples.
        """
        screenshot = pyautogui.screenshot(region=region)

        img_np = np.array(screenshot)

        if self.stored_captures[capture_name][0] is not None:
            if np.array_equal(img_np, self.stored_captures[capture_name][0]):
                return self.stored_captures[capture_name][1]

        # Convert to help OCR run quicker
        img_gray = cv2.cvtColor(img_np, cv2.COLOR_BGR2GRAY)
        _, img_thresh = cv2.threshold(img_gray, 180, 255, cv2.THRESH_BINARY)

        text_img_thresh = pytesseract.image_to_string(
            img_thresh,
            lang="eng",
            config="--psm 7 --oem 1",
            # config="--psm 7 --oem 1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        ).strip()

        self.stored_captures[capture_name] = (img_np, text_img_thresh)

        return text_img_thresh

    def detect_all_loaded_track_names(self) -> dict[str, str]:
        """
        Detect all loaded track names by OCR on Rekordbox UI.
        Returns a dictionary with channel numbers as keys and detected track names as values.
        """
        self.detect_channel_count()

        channel_count = 4 if self.four_decks else 2
        track_names = {}
        for channel_number in range(1, channel_count + 1):
            region = self.get_channel_region(channel_number)
            track_name = self.detect_track_name(f"channel_{channel_number}", region)
            track_names[f"channel_{channel_number}"] = track_name
        return track_names

    def get_all_stored_track_names(self) -> dict[str, str]:
        """
        Returns a dictionary with channel numbers as keys and stored track names as values.
        """
        channel_count = 4 if self.four_decks else 2
        track_names = {}
        for channel_number in range(1, channel_count + 1):
            capture_name = f"channel_{channel_number}"
            track_names[capture_name] = self.stored_captures[capture_name][1]
        return track_names
