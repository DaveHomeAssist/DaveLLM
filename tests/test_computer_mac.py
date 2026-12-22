"""The parts of the macOS driver that need no Mac. tests/desktop_driver_check.py drives a real one."""

import sys

import pytest

from davellm_computer_mac import MODIFIER_KEYS, NAMED_KEYS, US_KEYS, describe_role, key_codes
from davellm_computer_use import SAFE_CLICK_ROLES, ComputerUseError, normalize_combo, select_driver


def test_key_codes_split_modifiers_from_the_key():
    assert key_codes(normalize_combo("cmd+shift+f")) == (["win", "shift"], US_KEYS["f"])
    assert key_codes(normalize_combo("Enter")) == ([], NAMED_KEYS["enter"])
    assert key_codes(normalize_combo("cmd")) == ([], MODIFIER_KEYS["win"])
    for combo in ("a+b", "\u00a7", ""):
        with pytest.raises(ComputerUseError):
            key_codes(normalize_combo(combo))


def test_letter_hotkeys_need_a_us_layout_because_codes_are_positions():
    assert key_codes(("win", "a"), "com.apple.keylayout.US")[1] == US_KEYS["a"]
    with pytest.raises(ComputerUseError, match="US keyboard"):
        key_codes(("win", "a"), "com.apple.keylayout.French")
    assert key_codes(("tab",), "com.apple.keylayout.French")[1] == NAMED_KEYS["tab"]


def test_only_text_and_menus_are_safe_to_click():
    safe = {role for role in ("AXTextField", "AXTextArea", "AXButton", "AXLink", "AXCheckBox", "AXMenuItem",
                              "AXMenuBarItem", "AXPopUpButton", "AXCell")
            if describe_role(role, "") in SAFE_CLICK_ROLES}
    assert safe == {"AXTextField", "AXTextArea", "AXMenuBarItem", "AXPopUpButton"}
    assert describe_role("AXTextField", "AXSecureTextField") == "password field"


@pytest.mark.skipif(sys.platform == "darwin", reason="needs a host that is not a Mac")
def test_other_hosts_say_so_instead_of_failing():
    assert select_driver("mac").capability()["reason"] == "macOS desktop control is only available on a Mac"
