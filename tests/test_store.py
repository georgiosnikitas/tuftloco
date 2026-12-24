import io
import json

import pytest
from conftest import MemFS

from loco import store as st
from loco.fnv import fnv1a32

PATH = st.PATH
TEMP = PATH + ".tmp"
SECRET_A = "AQA-secrets-token"
SECRET_B = "AQB-new-secrets-token"
ROTATED = "AQR-rotated-token"


def make(fs, path=PATH):
    return st.Store(fs, path, opener=fs.open)


def stored(fs, path=PATH):
    return json.loads(fs.files[path])


def record(theme=st.MACCHIATO, token="", secret=""):
    return json.dumps({"theme": theme, "token": token, "secret": secret})


@pytest.fixture
def fs():
    return MemFS(dirs={"/state"})


# -- fingerprint


@pytest.mark.parametrize("text", ["", "a", SECRET_A, "caf\u00e9 \U0001f3b5"])
def test_fingerprint_is_the_fnv1a_of_the_utf8_text_as_8_hex_digits(text):
    fp = st.fingerprint(text)
    assert len(fp) == 8
    assert int(fp, 16) == fnv1a32(text.encode("utf-8"))


def test_fingerprint_keeps_leading_zeros():
    # FNV-1a("akd") is 0x0d368b73.
    assert st.fingerprint("akd") == "0d368b73"


# -- save


def test_save_writes_the_state_as_json_and_leaves_no_temp_file(fs):
    store = make(fs)
    assert store.save_theme(st.LATTE)
    assert stored(fs) == {"theme": st.LATTE, "leds": True, "token": "", "secret": ""}
    assert TEMP not in fs.files


def test_save_creates_the_state_folder(memfs):
    store = make(memfs)
    assert store.save()
    assert "/state" in memfs.dirs
    assert PATH in memfs.files


class FlatFS(MemFS):
    """Also writes bare relative names, which MemFS only accepts under a folder."""

    def open(self, path, mode="r"):
        if "w" not in mode or "/" in path:
            return super().open(path, mode)
        files = self.files

        class Writer(io.StringIO):
            def close(self):
                if not self.closed:
                    files[path] = self.getvalue()
                super().close()

        return Writer()


@pytest.mark.parametrize("path", ["tuftloco.json", "/tuftloco.json"])
def test_save_needs_no_folder_for_a_file_at_the_root(path):
    fs = FlatFS()
    fs.fail.add("mkdir")
    assert make(fs, path).save()
    assert json.loads(fs.files[path])["theme"] == st.MACCHIATO
    assert fs.dirs == set()


@pytest.mark.parametrize("fat", [False, True])
def test_save_replaces_the_previous_file(fat):
    fs = MemFS({PATH: record(st.LATTE)}, dirs={"/state"}, fat=fat)
    store = make(fs)
    store.load()
    assert store.save_theme(st.MACCHIATO)
    assert stored(fs)["theme"] == st.MACCHIATO
    assert set(fs.files) == {PATH}


def test_save_overwrites_a_stale_temp_file(fs):
    fs.files[TEMP] = "garbage"
    assert make(fs).save_refresh_token(ROTATED)
    assert stored(fs)["token"] == ROTATED
    assert TEMP not in fs.files


@pytest.mark.parametrize("op", ["open_w", "mkdir"])
def test_save_reports_failure_when_the_file_cannot_be_written(memfs, op):
    memfs.fail.add(op)
    assert not make(memfs).save_refresh_token(ROTATED)
    assert PATH not in memfs.files


def test_save_reports_failure_when_rename_fails_but_the_new_state_survives_in_the_temp_file():
    fs = MemFS({PATH: record(st.LATTE)}, dirs={"/state"})
    fs.fail.add("rename")
    assert not make(fs).save_refresh_token(ROTATED)
    recovered = make(fs)
    assert recovered.load()
    assert recovered.data["token"] == ROTATED


def test_fat_save_that_cannot_remove_the_old_file_keeps_it():
    fs = MemFS({PATH: record(st.LATTE)}, dirs={"/state"}, fat=True)
    fs.fail.add("remove")
    store = make(fs)
    store.load()
    assert not store.save_theme(st.MACCHIATO)
    assert stored(fs)["theme"] == st.LATTE


def test_save_reports_a_value_error_from_the_file_as_failure(fs):
    class Broken:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def write(self, text):
            raise ValueError("I/O operation on closed file")

    assert not st.Store(fs, opener=lambda path, mode="r": Broken()).save()


def test_an_unknown_theme_is_refused_without_writing(fs):
    store = make(fs)
    assert not store.save_theme("solarized")
    assert store.theme == st.MACCHIATO
    assert fs.files == {}


# -- load


def test_load_without_a_file_keeps_the_defaults(fs):
    store = make(fs)
    assert not store.load()
    assert store.theme == st.MACCHIATO
    assert store.refresh_token(SECRET_A) == SECRET_A


def test_a_saved_state_survives_a_reboot(fs):
    store = make(fs)
    store.bind(SECRET_A)
    store.save_theme(st.LATTE)
    store.save_refresh_token(ROTATED)
    again = make(fs)
    assert again.load()
    assert again.theme == st.LATTE
    assert again.refresh_token(SECRET_A) == ROTATED


def test_load_recovers_a_finished_temp_file_a_crash_left_behind(fs):
    fs.files[TEMP] = record(st.LATTE, ROTATED, st.fingerprint(SECRET_A))
    store = make(fs)
    assert store.load()
    assert store.theme == st.LATTE
    assert store.refresh_token(SECRET_A) == ROTATED


def test_load_prefers_the_file_over_a_leftover_temp_file(fs):
    fs.files[PATH] = record(st.LATTE)
    fs.files[TEMP] = record(st.MACCHIATO)
    store = make(fs)
    assert store.load()
    assert store.theme == st.LATTE


@pytest.mark.parametrize("bad", ["{not json", "", '["latte"]', '"latte"', "42", "null"])
def test_load_ignores_a_corrupt_or_non_object_file(fs, bad):
    fs.files[PATH] = bad
    store = make(fs)
    assert not store.load()
    assert store.data == {"theme": st.MACCHIATO, "leds": True, "token": "", "secret": ""}


def test_load_falls_back_to_the_temp_file_when_the_file_is_corrupt(fs):
    fs.files[PATH] = "{truncated"
    fs.files[TEMP] = record(st.LATTE)
    store = make(fs)
    assert store.load()
    assert store.theme == st.LATTE


def test_load_treats_an_unreadable_file_as_missing(fs):
    fs.files[PATH] = record(st.LATTE)
    fs.fail.add("open_r")
    assert not make(fs).load()


def test_load_treats_undecodable_bytes_as_missing(fs):
    class Undecodable:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"\xff\xfe".decode("utf-8")

    store = st.Store(fs, opener=lambda path, mode="r": Undecodable())
    assert not store.load()


@pytest.mark.parametrize(
    ("data", "theme", "token", "secret"),
    [
        ({"theme": "solarized", "token": "t", "secret": "s"}, st.MACCHIATO, "t", "s"),
        ({"theme": ["latte"], "token": "t", "secret": "s"}, st.MACCHIATO, "t", "s"),
        ({"theme": st.LATTE, "token": 5, "secret": "s"}, st.LATTE, "", ""),
        ({"theme": st.LATTE, "token": "t"}, st.LATTE, "", ""),
        ({"theme": st.LATTE, "token": "t", "secret": None}, st.LATTE, "", ""),
        ({}, st.MACCHIATO, "", ""),
    ],
)
def test_load_adopts_only_well_formed_fields(fs, data, theme, token, secret):
    fs.files[PATH] = json.dumps(data)
    store = make(fs)
    assert store.load()
    assert (store.theme, store.data["token"], store.data["secret"]) == (theme, token, secret)


@pytest.mark.parametrize(
    ("data", "leds"),
    [
        pytest.param({"theme": st.LATTE}, True, id="file-from-before-the-setting"),
        pytest.param({"leds": False}, False, id="off"),
        pytest.param({"leds": True}, True, id="on"),
        pytest.param({"leds": 0}, True, id="number"),
        pytest.param({"leds": "off"}, True, id="string"),
        pytest.param({"leds": None}, True, id="null"),
    ],
)
def test_load_adopts_only_a_true_or_false_leds_setting(fs, data, leds):
    fs.files[PATH] = json.dumps(data)
    store = make(fs)
    assert store.load()
    assert store.leds is leds


def test_leds_setting_is_saved_and_read_back(fs):
    store = make(fs)
    assert store.leds is True
    assert store.save_leds(False)
    assert stored(fs)["leds"] is False
    again = make(fs)
    again.load()
    assert again.leds is False


@pytest.mark.parametrize("bad", [0, 1, "on", None])
def test_save_leds_refuses_anything_but_true_or_false(fs, bad):
    store = make(fs)
    assert not store.save_leds(bad)
    assert store.leds is True
    assert PATH not in fs.files


# -- refresh token binding


def test_stored_token_wins_when_it_descends_from_the_secrets_token(fs):
    fs.files[PATH] = record(token=ROTATED, secret=st.fingerprint(SECRET_A))
    store = make(fs)
    store.load()
    store.bind(SECRET_A)
    assert store.refresh_token(SECRET_A) == ROTATED


def test_a_new_secrets_token_wins_over_the_stored_one(fs):
    fs.files[PATH] = record(token=ROTATED, secret=st.fingerprint(SECRET_A))
    store = make(fs)
    store.load()
    assert store.refresh_token(SECRET_B) == SECRET_B
    store.bind(SECRET_B)
    assert store.data == {"theme": st.MACCHIATO, "leds": True, "token": "", "secret": st.fingerprint(SECRET_B)}
    assert store.refresh_token(SECRET_B) == SECRET_B


def test_without_a_secrets_token_the_stored_one_is_not_used(fs):
    fs.files[PATH] = record(token=ROTATED, secret=st.fingerprint(SECRET_A))
    store = make(fs)
    store.load()
    assert store.refresh_token("") == ""
    store.bind("")
    assert (store.data["token"], store.data["secret"]) == ("", "")


def test_an_empty_stored_token_falls_back_to_the_secrets_token(fs):
    fs.files[PATH] = record(token="", secret=st.fingerprint(SECRET_A))
    store = make(fs)
    store.load()
    assert store.refresh_token(SECRET_A) == SECRET_A


def test_a_token_stored_before_any_binding_is_not_trusted(fs):
    store = make(fs)
    store.save_refresh_token(ROTATED)
    again = make(fs)
    again.load()
    assert again.refresh_token(SECRET_A) == SECRET_A


def test_rebinding_the_same_secrets_token_keeps_the_stored_token(fs):
    store = make(fs)
    store.bind(SECRET_A)
    store.save_refresh_token(ROTATED)
    store.bind(SECRET_A)
    assert store.data["token"] == ROTATED


def test_boot_sequence_across_a_rotation_and_a_reauthorization(fs):
    # First boot: the secrets token, which Spotify then rotates.
    store = make(fs)
    store.load()
    store.bind(SECRET_A)
    assert store.refresh_token(SECRET_A) == SECRET_A
    assert store.save_refresh_token(ROTATED)
    # Reboot: the rotated token carries on.
    store = make(fs)
    store.load()
    store.bind(SECRET_A)
    assert store.refresh_token(SECRET_A) == ROTATED
    # The user re-authorizes and redeploys secrets.py: its token wins.
    store = make(fs)
    store.load()
    store.bind(SECRET_B)
    assert store.refresh_token(SECRET_B) == SECRET_B
    assert store.save_theme(st.LATTE)
    assert stored(fs) == {"theme": st.LATTE, "leds": True, "token": "", "secret": st.fingerprint(SECRET_B)}
