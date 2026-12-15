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

    def acquire_token_interactive(self, scopes, prompt, timeout=None):
        self.timeout = timeout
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
    assert app.timeout == 5 * 60  # a browser window left unfinished does not keep it waiting for ever
    calendar.sign_out()
    assert app.removed == [{"username": "me@example.org"}]


def test_a_sign_in_not_finished_in_time_is_given_up_in_words(tmp_path):
    from msal.oauth2cli.oauth2 import BrowserInteractionTimeoutError

    class SlowApp(FakeApp):
        def acquire_token_interactive(self, scopes, prompt, timeout=None):
            raise BrowserInteractionTimeoutError("User did not complete the flow in time")

    calendar = Calendar("client-id", tmp_path / "t.bin", app=SlowApp(signed_in=False))
    with pytest.raises(CalendarError, match="not finished within 5 minutes"):
        calendar.sign_in()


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


# The invited people's emails, and the Teams link


def test_the_invited_peoples_emails_and_the_teams_link_are_kept_for_the_meeting():
    from app.graph_calendar import email_for, invited_people

    link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%40thread.v2/0?context=%7b%7d"
    events = [
        event(
            "Budget",
            -5,
            55,
            attendees=[
                ("Me Myself", "Me@example.org", "required", "accepted"),
                ("Sam Wu", "Sam.Wu@Example.org", "required", "accepted"),
                ("Board Room 2", "room2@example.org", "resource", "accepted"),
                ("Sam Wu", "sam.wu@partner.example", "optional", "none"),
            ],
            onlineMeeting={"joinUrl": link},
        )
    ]
    kept = pick_meeting(events, NOW).to_json("me@example.org")
    assert kept["join_url"] == link
    assert kept["people"] == [
        {"name": "Pat Lee", "email": "pat@example.org"},
        {"name": "Sam Wu", "email": "sam.wu@example.org"},
        {"name": "Sam Wu", "email": "sam.wu@partner.example"},
    ]
    meeting = {"calendar": kept}
    assert email_for(meeting, " pat  lee ") == "pat@example.org"
    assert email_for(meeting, "Sam Wu") is None  # two invited people of that name: the name alone cannot say which
    assert email_for({}, "Pat Lee") is None and invited_people({"calendar": {"invitees": ["Pat Lee"]}}) == []
    assert "join_url" not in pick_meeting([event("In the room", -5, 55, online=False)], NOW).to_json()


# Teams transcripts


class TranscriptApp(FakeApp):
    """A sign-in that was given the transcript permissions, or was not."""

    def __init__(self, transcripts=True):
        super().__init__()
        self.transcripts = transcripts
        self.asked = []

    def acquire_token_silent(self, scopes, account):
        self.asked.append(list(scopes))
        if "OnlineMeetingTranscript.Read.All" in scopes and not self.transcripts:
            return None
        return {"access_token": "t"}

    def acquire_token_interactive(self, scopes, prompt, timeout=None):
        self.asked.append(list(scopes))
        return super().acquire_token_interactive(scopes, prompt, timeout)


def _transcript_calendar(tmp_path, transcripts, texts=None, app=None):
    asked = []
    link = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%40thread.v2/0?context=%7b%27x%27%7d"

    def get(url, token):
        asked.append(url)
        if "/transcripts" in url:
            return {"value": transcripts}
        return {"value": [{"id": "MSo1/meeting=="}]}

    def get_text(url, token):
        asked.append(url)
        return (texts or {}).get(url.split("/transcripts/")[1].split("/")[0], "WEBVTT")

    calendar = Calendar("client-id", tmp_path / "t.bin", app=app or TranscriptApp(), get=get, get_text=get_text)
    return calendar, asked, link


def test_the_teams_transcript_made_while_the_meeting_was_recorded_is_fetched(tmp_path):
    started, ended = NOW, NOW + timedelta(minutes=30)
    listed = [
        {"id": "last-week", "createdDateTime": "2026-12-03T01:00:10.1234567Z", "endDateTime": "2026-12-03T01:31:00Z"},
        {"id": "this/one", "createdDateTime": "2026-12-10T01:02:10.1234567Z", "endDateTime": "2026-12-10T01:29:00.5Z"},
        {"id": "no-dates"},
    ]
    calendar, asked, link = _transcript_calendar(tmp_path, listed, {"this%2Fone": "WEBVTT\n\nthis one"})
    assert calendar.teams_transcripts(link, started, ended) == ["WEBVTT\n\nthis one"]
    find, listing, content = asked
    assert find.startswith("https://graph.microsoft.com/v1.0/me/onlineMeetings?%24filter=JoinWebUrl%20eq%20%27https%3A%2F%2Fteams")
    assert "%2527x%2527" in find  # the link's own escapes are escaped again, as Graph asks
    assert listing == "https://graph.microsoft.com/v1.0/me/onlineMeetings/MSo1%2Fmeeting%3D%3D/transcripts"
    assert content == listing + "/this%2Fone/content?$format=text/vtt"


def test_no_teams_meeting_or_no_transcript_is_an_empty_answer_not_an_error(tmp_path):
    from app.graph_calendar import NotThere

    calendar, _, link = _transcript_calendar(tmp_path, [])
    assert calendar.teams_transcripts(link, NOW, NOW + timedelta(minutes=30)) == []

    def missing(url, token):
        raise NotThere()

    calendar = Calendar("client-id", tmp_path / "t.bin", app=TranscriptApp(), get=missing)
    assert calendar.teams_transcripts(link, NOW, NOW) == []


def test_a_sign_in_without_the_transcript_permissions_says_so_and_the_calendar_still_works(tmp_path):
    app = TranscriptApp(transcripts=False)
    calendar, _, link = _transcript_calendar(tmp_path, [], app=app)
    with pytest.raises(CalendarError, match="does not allow reading Teams transcripts"):
        calendar.teams_transcripts(link, NOW, NOW)
    assert calendar.meeting_now(NOW) is None  # the calendar needs only Calendars.Read
    assert app.asked == [["OnlineMeetings.Read", "OnlineMeetingTranscript.Read.All"], ["Calendars.Read"]]


def test_signing_in_asks_for_the_transcript_permissions_only_when_chosen(tmp_path):
    plain, chosen = TranscriptApp(), TranscriptApp()
    Calendar("client-id", tmp_path / "t.bin", app=plain).sign_in()
    Calendar("client-id", tmp_path / "t.bin", app=chosen, transcripts=True).sign_in()
    assert plain.asked == [["Calendars.Read"]]
    assert chosen.asked == [["Calendars.Read", "OnlineMeetings.Read", "OnlineMeetingTranscript.Read.All"]]
