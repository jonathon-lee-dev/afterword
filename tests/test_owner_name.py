import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog  # noqa: E402

from app import windows_name as windows_module  # noqa: E402
from app.capture import Device  # noqa: E402
from app.ui import main_window as main_module  # noqa: E402
from app.ui import record_view as record_module  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


class _FakeSource:
    def __init__(self, device_name=None):
        self.device_name, self.sample_rate = device_name or "Default device", 48_000

    def start(self, on_audio):
        pass

    def stop(self):
        pass


class _FakeSystem:
    SystemSource = _FakeSource

    @staticmethod
    def output_devices():
        return [Device("Speakers", True)]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("AFTERWORD_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(record_module, "input_devices", lambda: [Device("Laptop mic", True)])
    monkeypatch.setattr(record_module, "system_capture", _FakeSystem)
    monkeypatch.setattr(record_module, "MicSource", _FakeSource)
    monkeypatch.setattr(record_module, "rescan_microphones", lambda: True)
    monkeypatch.setattr(record_module, "live_standby", lambda db: None)
    monkeypatch.setattr(main_module, "windows_name", lambda: "Jo Windows")
    monkeypatch.setattr(main_module, "windows_email", lambda: "Jo@Example.org")
    main = MainWindow()
    yield main
    main.db.close()


def _answer(monkeypatch, name, ok):
    asked = {}

    def get_text(parent, title, label, **kwargs):
        asked.update(kwargs)
        return name, ok

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(get_text))
    return asked


def test_the_box_starts_with_the_windows_name(window, monkeypatch):
    asked = _answer(monkeypatch, "Jonathon", True)
    window.ensure_owner()
    assert asked["text"] == "Jo Windows"
    assert window.db.owner().name == "Jonathon"


@pytest.mark.parametrize("name, ok", [("", False), ("Typed then cancelled", False), ("   ", True)])
def test_cancelled_or_empty_uses_the_windows_name(window, monkeypatch, name, ok):
    _answer(monkeypatch, name, ok)
    window.ensure_owner()
    assert window.db.owner().name == "Jo Windows"


def test_no_windows_name_and_cancelled_leaves_no_owner(window, monkeypatch):
    monkeypatch.setattr(main_module, "windows_name", lambda: "")
    _answer(monkeypatch, "", False)
    window.ensure_owner()
    assert window.db.owner() is None


def test_an_owner_already_is_not_asked(window, monkeypatch):
    window.db.set_owner("Alex")
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: pytest.fail("asked")))
    window.ensure_owner()
    assert window.db.owner().name == "Alex"


def test_windows_name_falls_back_to_the_user_name_without_domain(monkeypatch):
    monkeypatch.setattr(windows_module, "_display_name", lambda: "")
    monkeypatch.setattr(windows_module.getpass, "getuser", lambda: "OFFICE\\jlee")
    assert windows_module.windows_name() == "jlee"


def test_windows_name_never_raises(monkeypatch):
    monkeypatch.setattr(windows_module, "_display_name", lambda: "")

    def broken():
        raise OSError("no user")

    monkeypatch.setattr(windows_module.getpass, "getuser", broken)
    assert windows_module.windows_name() == ""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_real_windows_name_is_text():
    assert isinstance(windows_module.windows_name(), str)
    assert isinstance(windows_module.windows_email(), str)


# The owner's work address, from Windows


def test_a_new_owner_is_given_the_windows_address(window, monkeypatch):
    _answer(monkeypatch, "Jonathon", True)
    window.ensure_owner()
    assert window.db.owner().email == "jo@example.org"


def test_an_owner_from_before_is_given_it_once(window, monkeypatch):
    owner = window.db.set_owner("Alex")
    window.ensure_owner()
    assert window.db.owner().email == "jo@example.org"
    window.db.set_email(owner.id, None)  # cleared by hand on the People page
    window.ensure_owner()
    assert window.db.owner().email is None


def test_an_owner_who_has_an_email_keeps_it(window):
    owner = window.db.set_owner("Alex")
    window.db.set_email(owner.id, "alex@example.org")
    window.ensure_owner()
    assert window.db.owner().email == "alex@example.org"


def test_no_windows_address_leaves_no_email(window, monkeypatch):
    monkeypatch.setattr(main_module, "windows_email", lambda: "")
    _answer(monkeypatch, "Jonathon", True)
    window.ensure_owner()
    assert window.db.owner().email is None


def test_the_address_someone_else_has_is_left_with_them(window, monkeypatch):
    other = window.db.get_or_add_person("Jo Other", "jo@example.org")
    _answer(monkeypatch, "Jonathon", True)
    window.ensure_owner()
    assert window.db.owner().email is None
    assert window.db.person(other.id).email == "jo@example.org"


@pytest.mark.parametrize(
    "address, expected",
    [("alex@organisation.org", "alex@organisation.org"), ("", ""), ("alex", ""), ("alex@local", ""), ("@x.org", "")],
)
def test_windows_email_takes_only_an_address(monkeypatch, address, expected):
    monkeypatch.setattr(windows_module, "_user_name_ex", lambda form: address)
    assert windows_module.windows_email() == expected


# Made "Alex (2)" by the shared library: said on the People page and once by the clock


def test_the_people_page_says_the_owner_was_renamed(window):
    from app import library_sync
    from app.ui.people_view import owner_renamed

    owner = window.db.set_owner("Alex (2)")
    assert owner_renamed(window.db, owner) == ""
    window.db.set_setting(library_sync.OWNER_RENAMED_SETTING, "Alex (2)")
    assert owner_renamed(window.db, window.db.owner()) == "Alex (2)"
    card = window.people_view._profile
    card.show_person(window.db.owner(), [], "Alex (2)")
    assert not card.renamed.isHidden() and "also called Alex," in card.renamed.text()
    card.show_person(window.db.owner(), [])
    assert card.renamed.isHidden()
    window.db.set_owner("Alex Brown")  # a name of their own: nothing more said
    assert owner_renamed(window.db, window.db.owner()) == ""


def test_the_note_by_the_clock_comes_once(window):
    from app import library_sync

    notes = []

    class _Tray:
        def notify(self, title, text):
            notes.append(text)

    window._tray = _Tray()
    window.db.set_owner("Alex (2)")
    window.db.set_setting(library_sync.OWNER_RENAMED_SETTING, "Alex (2)")
    window._note_owner_renamed()
    window._note_owner_renamed()
    assert len(notes) == 1 and "“Alex (2)”" in notes[0]
