"""The Microsoft 365 calendar lookup, with msal and the web request replaced by stand-ins."""

from datetime import datetime, timedelta, timezone

import pytest

from app.graph_calendar import Calendar, CalendarError, calendar_settings, forget_sign_in, pick_meeting

NOW = datetime(2026, 12, 10, 1, 0, tzinfo=timezone.utc)


def event(subject, start_minutes, end_minutes, online=True, attendees=(), organizer=("Pat Lee", "pat@example.org"), **extra):
    def stamp(minutes):
        return {"dateTime": (NOW + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.0000000"), "timeZone": "UTC"}

    return {
        "subject": subject,
        "start": stamp(start_minutes),
        "end": stamp(end_minutes),
        "isOnlineMeeting": online,
        "organizer": {"emailAddress": {"name": organizer[0], "address": organizer[1]}},
        "attendees": [
            {
                "emailAddress": {"name": name, "address": address},
                "type": kind,
                "status": {"response": response},
            }
            for name, address, kind, response in attendees
        ],
        **extra,
    }


def test_the_meeting_under_way_is_found_and_its_people_named():
    events = [
        event("Earlier", -120, -60),
        event(
            "Budget",
            -5,
            55,
            attendees=[
                ("Me Myself", "me@example.org", "required", "accepted"),
                ("Sam Wu", "sam@example.org", "required", "accepted"),
                ("Board Room 2", "room2@example.org", "resource", "accepted"),
                ("Kim Ito", "kim@example.org", "optional", "declined"),
                ("", "lee.c@example.org", "optional", "none"),
            ],
        ),
        event("Later", 60, 90),
    ]
    meeting = pick_meeting(events, NOW)
    assert meeting.subject == "Budget"
    # The organiser is added; the room, the person who declined and the user are left out.
    assert meeting.names(me="ME@example.org") == ["Pat Lee", "Sam Wu", "lee.c"]


def test_a_meeting_about_to_start_counts_and_cancelled_free_and_all_day_ones_do_not():
    assert pick_meeting([event("Soon", 8, 38)], NOW).subject == "Soon"
    assert pick_meeting([event("Too far", 15, 45)], NOW) is None
    for extra in ({"isCancelled": True}, {"showAs": "free"}, {"isAllDay": True}):
        assert pick_meeting([event("Skip", -5, 30, **extra)], NOW) is None


def test_an_online_meeting_is_preferred_for_a_call_and_an_in_person_one_for_the_board_room():
    events = [event("In the room", -2, 60, online=False), event("Teams call", -30, 30, online=True)]
    assert pick_meeting(events, NOW, online=True).subject == "Teams call"
    assert pick_meeting(events, NOW, online=False).subject == "In the room"
    assert pick_meeting(events, NOW).subject == "In the room"  # started closest to now


class FakeApp:
    def __init__(self, signed_in=True, token=True):
        self.accounts = [{"username": "me@example.org"}] if signed_in else []
        self.token = token
        self.removed = []

    def get_accounts(self):
        return self.accounts

    def acquire_token_silent(self, scopes, account):
        return {"access_token": "t"} if self.token else None

    def acquire_token_interactive(self, scopes, prompt):
        self.accounts = [{"username": "me@example.org"}]
        return {"access_token": "t", "id_token_claims": {"preferred_username": "me@example.org"}}

    def remove_account(self, account):
        self.removed.append(account)


def test_the_calendar_asks_graph_for_events_around_now(tmp_path):
    asked = []

    def get(url, token):
        asked.append((url, token))
        return {"value": [event("Budget", -5, 55, attendees=[("Sam Wu", "sam@example.org", "required", "accepted")])]}

    calendar = Calendar("client-id", tmp_path / "t.bin", app=FakeApp(), get=get)
    meeting = calendar.meeting_now(NOW, online=True)
    assert meeting.names("me@example.org") == ["Pat Lee", "Sam Wu"]
    url, token = asked[0]
    assert token == "t"
    assert url.startswith("https://graph.microsoft.com/v1.0/me/calendarView?")
    assert "startDateTime=2026-12-09T13%3A00%3A00Z" in url and "endDateTime=2026-12-10T01%3A10%3A00Z" in url
    assert meeting.to_json("me@example.org")["invitees"] == ["Pat Lee", "Sam Wu"]


def test_an_expired_sign_in_is_reported_in_words(tmp_path):
    calendar = Calendar("client-id", tmp_path / "t.bin", app=FakeApp(token=False), get=lambda url, token: {})
    with pytest.raises(CalendarError, match="Sign in again"):
        calendar.meeting_now(NOW)


def test_signing_in_and_out(tmp_path):
    app = FakeApp(signed_in=False)
    calendar = Calendar("client-id", tmp_path / "t.bin", app=app, get=lambda url, token: {})
    assert calendar.account() is None
    assert calendar.sign_in() == "me@example.org"
    calendar.sign_out()
    assert app.removed == [{"username": "me@example.org"}]


class Settings:
    def __init__(self, **values):
        self.values = values

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


def test_the_calendar_is_used_only_once_set_up_and_signed_in(tmp_path):
    assert calendar_settings(Settings()) is None
    assert calendar_settings(Settings(graph_client_id="abc")) is None  # not signed in
    signed_in = Settings(graph_client_id="abc", graph_account="me@example.org")
    assert calendar_settings(signed_in) == ("abc", "organizations")
    signed_in.values["graph_tenant"] = "example.org"
    assert calendar_settings(signed_in) == ("abc", "example.org")
    with pytest.raises(CalendarError):
        Calendar("  ", tmp_path / "t.bin", app=FakeApp())


def test_signing_out_deletes_the_saved_sign_in_without_going_online(tmp_path):
    (tmp_path / "graph-token.bin").write_bytes(b"secret")
    settings = Settings(graph_client_id="abc", graph_account="me@example.org")
    forget_sign_in(settings, tmp_path)
    assert not (tmp_path / "graph-token.bin").exists()
    assert calendar_settings(settings) is None


def test_the_saved_sign_in_is_encrypted_and_read_back(tmp_path):
    from app.graph_calendar import _TokenFile

    tokens = _TokenFile(tmp_path / "t.bin")
    tokens.cache.add({"client_id": "abc", "scope": ["Calendars.Read"], "token_endpoint": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                      "response": {"access_token": "an-access-token", "expires_in": 3600, "token_type": "Bearer"}})
    tokens.save()
    import sys

    if sys.platform == "win32":
        assert b"an-access-token" not in (tmp_path / "t.bin").read_bytes()
    again = _TokenFile(tmp_path / "t.bin")
    assert "an-access-token" in again.cache.serialize()
