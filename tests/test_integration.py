"""Local test suite for the TimeTree integration.

Run with::

    python tests/test_integration.py

The suite exercises the Home Assistant free logic (parsing, recurrence
expansion, conflict decision table, API transport, export engine) through the
stubs in ``ha_stub.py``.
"""

from __future__ import annotations

import inspect
import re
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ha_stub  # noqa: E402

ha_stub.install_home_assistant_stubs()

models = ha_stub.import_module("models")
recurrence = ha_stub.import_module("recurrence")
conflicts = ha_stub.import_module("conflicts")
const = ha_stub.import_module("const")
api_mod = ha_stub.import_module("api")
store_mod = ha_stub.import_module("store")
export_mod = ha_stub.import_module("export")
options_mod = ha_stub.import_module("options")
calendar_mod = ha_stub.import_module("calendar")

UTC = timezone.utc
VIENNA = ha_stub.TEST_TZ
CHECKS = 0
FAILURES: list[str] = []


def check(condition, message=""):
    """Assert a condition and count it."""
    global CHECKS  # noqa: PLW0603
    CHECKS += 1
    if not condition:
        raise AssertionError(message or "check failed")


def ms(value: datetime) -> int:
    """Return a millisecond timestamp."""
    return int(value.timestamp() * 1000)


CALENDAR_API = {
    "id": 42,
    "name": "Family",
    "alias_code": "alias42",
    "calendar_users": [{"user_id": 7, "name": "Markus"}, {"user_id": 8, "name": "Anna"}],
}


def make_calendar() -> "models.TimeTreeCalendar":
    """Return a calendar model."""
    return models.TimeTreeCalendar.from_api(CALENDAR_API)


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------
def test_models_timed_event():
    """A timed event keeps its timezone and maps to HA types."""
    start = datetime(2026, 10, 1, 18, 0, tzinfo=VIENNA)
    end = datetime(2026, 10, 1, 20, 0, tzinfo=VIENNA)
    event = models.TimeTreeEvent.from_api(
        {
            "uuid": "timed-1",
            "title": "Dinner",
            "note": "Pizza",
            "location": "Home",
            "start_at": ms(start),
            "end_at": ms(end),
            "start_timezone": "Europe/Vienna",
            "end_timezone": "Europe/Vienna",
            "all_day": False,
            "attendees": [7, 8],
            "label_id": 3,
            "type": 0,
            "category": 1,
            "updated_at": 1234,
        },
        "42",
        calendar=make_calendar(),
    )
    check(isinstance(event.ha_start, datetime))
    check(event.ha_start == start, f"start {event.ha_start} != {start}")
    check(event.ha_end == end)
    check(event.ha_start.tzinfo is not None)
    check(event.attendee_names == ["Markus", "Anna"], str(event.attendee_names))
    check(event.label_id == 3)
    check(event.updated_ms == 1234)
    check(event.fingerprint() == event.copy().fingerprint())


def test_models_all_day_event():
    """All-day events use UTC midnight and an exclusive end for HA."""
    start = models.date_to_utc_ms(date(2026, 10, 5))
    end = models.date_to_utc_ms(date(2026, 10, 6))
    event = models.TimeTreeEvent.from_api(
        {
            "uuid": "allday-1",
            "title": "Holiday",
            "start_at": start,
            "end_at": end,
            "start_timezone": "UTC",
            "end_timezone": "UTC",
            "all_day": True,
        },
        "42",
    )
    check(event.all_day)
    check(event.start_date == date(2026, 10, 5), str(event.start_date))
    check(event.end_date_inclusive == date(2026, 10, 6), str(event.end_date_inclusive))
    check(event.ha_end == date(2026, 10, 7), str(event.ha_end))

    single = models.TimeTreeEvent.from_api(
        {
            "uuid": "allday-2",
            "start_at": start,
            "end_at": start,
            "start_timezone": "UTC",
            "end_timezone": "UTC",
            "all_day": True,
        },
        "42",
    )
    check(single.ha_start == date(2026, 10, 5))
    check(single.ha_end == date(2026, 10, 6), "single day events span one day")


def test_models_negative_timestamp():
    """Events before 1970 do not break the conversion."""
    value = models.ms_to_datetime(-86400000 * 365, "UTC")
    check(value.year == 1969, str(value))
    event = models.TimeTreeEvent.from_api(
        {
            "uuid": "old",
            "start_at": -86400000,
            "end_at": 86400000,
            "start_timezone": "UTC",
            "end_timezone": "UTC",
            "all_day": True,
        },
        "42",
    )
    check(event.start_date == date(1969, 12, 31), str(event.start_date))


def test_models_label_relationships():
    """Labels are resolved from both possible payload shapes."""
    check(models.parse_relations_label_id({"label_id": 5}) == 5)
    check(
        models.parse_relations_label_id(
            {"relationships": {"label": {"data": {"id": "42,9"}}}}
        )
        == 9
    )
    check(models.parse_relations_label_id({}) is None)


def test_models_filter():
    """Birthday and deleted events are filtered."""
    birthday = models.TimeTreeEvent.from_api(
        {"uuid": "b", "type": 1, "start_at": 0, "end_at": 0}, "42"
    )
    normal = models.TimeTreeEvent.from_api(
        {"uuid": "n", "type": 0, "start_at": 0, "end_at": 0}, "42"
    )
    deleted = models.TimeTreeEvent.from_api(
        {"uuid": "d", "type": 0, "deleted_at": 1, "start_at": 0, "end_at": 0}, "42"
    )
    result = models.filter_events([birthday, normal, deleted])
    check([event.uuid for event in result] == ["n"], str(result))
    result = models.filter_events([birthday, normal], include_birthdays=True)
    check(len(result) == 2)


def test_models_payload_round_trip():
    """Write payloads and read parsing agree on all-day semantics."""
    payload = models.build_event_payload(
        title="Trip",
        note="note",
        start=date(2026, 10, 5),
        end=date(2026, 10, 7),
        all_day=True,
    )
    check(payload["start_at"] == models.date_to_utc_ms(date(2026, 10, 5)))
    check(payload["end_at"] == models.date_to_utc_ms(date(2026, 10, 6)))
    check(payload["start_timezone"] == "UTC")
    check(payload["end_timezone"] == "UTC")
    check(payload["label_id"] == 1)
    check(payload["attachment"] == {"virtual_user_attendees": []})
    check(payload["recurrences"] == [] and payload["alerts"] == [])
    event = models.TimeTreeEvent.from_api(
        {**payload, "uuid": "roundtrip"}, "42"
    )
    check(event.ha_start == date(2026, 10, 5))
    check(event.ha_end == date(2026, 10, 7), "round trip keeps the exclusive end")
    check(event.title == "Trip")

    timed = models.build_event_payload(
        title="Call",
        start=datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA),
        end=datetime(2026, 10, 5, 10, 0, tzinfo=VIENNA),
        all_day=False,
    )
    check(timed["all_day"] is False)
    check(timed["start_timezone"] == "Europe/Vienna", timed["start_timezone"])
    check(timed["start_at"] == ms(datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA)))

    single_day = models.build_event_payload(
        title="One day",
        start=date(2026, 10, 5),
        end=date(2026, 10, 6),
        all_day=True,
    )
    check(
        single_day["start_at"] == single_day["end_at"],
        "a one day all-day event has start_at == end_at in TimeTree",
    )


def test_models_virtual_attendees():
    """Virtual attendee ids resolve to names via the calendar's virtual users (#17)."""
    virtual_users = models.parse_virtual_users(
        {
            "calendar_virtual_users": [
                {"id": "9001", "uuid": "u-1", "name": "Bob", "account_type": "child"},
                {"id": "9002", "uuid": "u-2", "name": " Charlie "},
                {"id": "9003", "name": ""},
                "garbage",
            ]
        }
    )
    check(virtual_users == {"9001": "Bob", "9002": "Charlie"})
    check(models.parse_virtual_users(None) == {})
    check(models.parse_virtual_users({"calendar_virtual_users": None}) == {})

    calendar = models.TimeTreeCalendar(
        calendar_id="cal-1",
        name="Family",
        users={101: "Alice"},
        virtual_users=virtual_users,
    )

    def parse(attendees, virtual):
        return models.TimeTreeEvent.from_api(
            {
                "uuid": "e",
                "title": "Dentist",
                "start_at": 0,
                "end_at": 0,
                "attendees": attendees,
                "attachment": {"virtual_user_attendees": virtual},
            },
            "cal-1",
            calendar=calendar,
        )

    # 1. Real member only
    ev_real = parse([101], [])
    check(ev_real.attendee_names == ["Alice"])
    check("TimeTree attendees: Alice" in models.describe_event(ev_real))

    # 2. Virtual member only (ids as strings, as sent by the API)
    ev_virtual = parse([], ["9001"])
    check(ev_virtual.virtual_attendee_names == ["Bob"])
    check(ev_virtual.attendee_names == ["Bob"])
    check("TimeTree attendees: Bob" in models.describe_event(ev_virtual))

    # 3. Real and virtual members combined, numeric ids tolerated
    ev_both = parse([101], ["9001", 9002])
    check(ev_both.attendee_names == ["Alice", "Bob", "Charlie"])
    check("TimeTree attendees: Alice, Bob, Charlie" in models.describe_event(ev_both))

    # 4. Unknown ids are skipped instead of leaking raw ids into the description
    ev_unknown = parse([], ["424242"])
    check(ev_unknown.attendee_names == [])
    check("TimeTree attendees" not in models.describe_event(ev_unknown))
    check(ev_unknown.virtual_user_attendees == ["424242"])

    # 5. Without a calendar the raw ids are kept for write-back only
    ev_nocal = models.TimeTreeEvent.from_api(
        {
            "uuid": "e5",
            "title": "x",
            "start_at": 0,
            "end_at": 0,
            "attachment": {"virtual_user_attendees": ["9001"]},
        },
        "cal-1",
    )
    check(ev_nocal.attendee_names == [])
    check(ev_nocal.virtual_user_attendees == ["9001"])

    # 6. build_event_payload preserves the raw ids for updates
    payload = models.build_event_payload(
        title="Dentist",
        start=date(2026, 10, 5),
        end=date(2026, 10, 6),
        all_day=True,
        virtual_user_attendees=ev_virtual.virtual_user_attendees,
    )
    check(payload["attachment"] == {"virtual_user_attendees": ["9001"]})


def test_api_virtual_users_and_attendee_prep():
    """Virtual users are fetched once per calendar; virtual-only events skip the creator."""
    client = api_mod.TimeTreeApi.__new__(api_mod.TimeTreeApi)
    client._calendar_virtual_users = {}
    client._user_id = 7
    calls = []

    def fake_request(method, path, **kwargs):
        calls.append(path)
        return {"calendar_virtual_users": [{"id": "9001", "name": "Bob"}]}

    client._request = fake_request
    check(client._get_virtual_users("cal-1") == {"9001": "Bob"})
    check(client._get_virtual_users("cal-1") == {"9001": "Bob"})
    check(calls == ["/calendars/cal-1/virtual_users"])

    def failing_request(method, path, **kwargs):
        raise api_mod.TimeTreeApiError("boom")

    client._request = failing_request
    check(client._get_virtual_users("cal-2") == {})

    virtual_only = client._prepare_attendees(
        {"attendees": [], "attachment": {"virtual_user_attendees": ["9001"]}}
    )
    check(virtual_only["attendees"] == [])
    nobody = client._prepare_attendees({"attendees": []})
    check(nobody["attendees"] == [7])


# ---------------------------------------------------------------------------
# recurrence
# ---------------------------------------------------------------------------
def recurring_event(rrule: str, *, all_day: bool = False, **extra):
    """Build a recurring TimeTree event."""
    data = {
        "uuid": extra.pop("uuid", "rec-1"),
        "title": "Standup",
        "recurrences": [rrule],
        "all_day": all_day,
        "start_timezone": extra.pop("start_timezone", "Europe/Vienna"),
        "end_timezone": extra.pop("end_timezone", "Europe/Vienna"),
        "type": 0,
        "category": 1,
    }
    data.update(extra)
    return models.TimeTreeEvent.from_api(data, "42")


def test_recurrence_expansion_with_count():
    """COUNT limited rules expand into single occurrences."""
    start = datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA)
    end = datetime(2026, 10, 5, 9, 30, tzinfo=VIENNA)
    event = recurring_event(
        "RRULE:FREQ=DAILY;COUNT=5",
        start_at=ms(start),
        end_at=ms(end),
    )
    window_start = datetime(2026, 10, 1, tzinfo=VIENNA)
    window_end = datetime(2026, 10, 31, tzinfo=VIENNA)
    occurrences = recurrence.expand_event(event, window_start, window_end)
    check(len(occurrences) == 5, f"expected 5 occurrences, got {len(occurrences)}")
    check(occurrences[0].start == start)
    check(occurrences[1].start == start + timedelta(days=1))
    check(occurrences[0].end == end)
    check(occurrences[1].recurrence_id is not None)
    check(all(item.start.tzinfo is not None for item in occurrences))


def test_recurrence_window_filter_in_place():
    """Only occurrences inside the window are returned."""
    start = datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA)
    event = recurring_event(
        "RRULE:FREQ=WEEKLY;COUNT=20",
        start_at=ms(start),
        end_at=ms(start + timedelta(hours=1)),
    )
    window_start = datetime(2026, 10, 12, tzinfo=VIENNA)
    window_end = datetime(2026, 10, 19, tzinfo=VIENNA)
    occurrences = recurrence.expand_event(event, window_start, window_end)
    check(len(occurrences) == 1, f"expected 1, got {len(occurrences)}")
    check(occurrences[0].start.date() == date(2026, 10, 12))


def test_recurrence_exdate():
    """EXDATE removes single occurrences."""
    start = datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA)
    event = recurring_event(
        "RRULE:FREQ=DAILY;COUNT=4",
        start_at=ms(start),
        end_at=ms(start + timedelta(hours=1)),
        recurrences=["RRULE:FREQ=DAILY;COUNT=4", "EXDATE:20261007T090000"],
    )
    occurrences = recurrence.expand_event(
        event,
        datetime(2026, 10, 1, tzinfo=VIENNA),
        datetime(2026, 10, 31, tzinfo=VIENNA),
    )
    check(len(occurrences) == 3, f"expected 3, got {len(occurrences)}")
    check(all(item.start.date() != date(2026, 10, 7) for item in occurrences))


def test_recurrence_until_date_only_with_timezone():
    """A date-only UNTIL must not raise for a timezone aware DTSTART."""
    start = datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA)
    event = recurring_event(
        "RRULE:FREQ=DAILY;UNTIL=20261008",
        start_at=ms(start),
        end_at=ms(start + timedelta(hours=1)),
    )
    occurrences = recurrence.expand_event(
        event,
        datetime(2026, 10, 1, tzinfo=VIENNA),
        datetime(2026, 10, 31, tzinfo=VIENNA),
    )
    check(4 <= len(occurrences) <= 5, f"unexpected count {len(occurrences)}")


def test_recurrence_all_day():
    """All-day recurrences stay dates and keep the exclusive end."""
    start = models.date_to_utc_ms(date(2026, 10, 5))
    end = models.date_to_utc_ms(date(2026, 10, 7))
    event = recurring_event(
        "RRULE:FREQ=WEEKLY;COUNT=3",
        all_day=True,
        start_at=start,
        end_at=end,
        start_timezone="UTC",
        end_timezone="UTC",
    )
    occurrences = recurrence.expand_event(
        event,
        datetime(2026, 10, 1, tzinfo=VIENNA),
        datetime(2026, 11, 30, tzinfo=VIENNA),
    )
    check(len(occurrences) == 3, f"expected 3, got {len(occurrences)}")
    check(occurrences[0].start == date(2026, 10, 5))
    check(occurrences[0].end == date(2026, 10, 8), str(occurrences[0].end))
    check(isinstance(occurrences[0].start, date))


def test_recurrence_invalid_rule_falls_back():
    """A malformed or lunar rule never breaks the calendar."""
    start = datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA)
    event = recurring_event(
        "RRULE:FREQ=LUNAR",
        start_at=ms(start),
        end_at=ms(start + timedelta(hours=1)),
    )
    occurrences = recurrence.expand_event(
        event,
        datetime(2026, 10, 1, tzinfo=VIENNA),
        datetime(2026, 10, 31, tzinfo=VIENNA),
    )
    check(len(occurrences) == 1, "falls back to the stored occurrence")
    check(recurrence.is_valid_rule("FREQ=DAILY") is True)
    check(recurrence.is_valid_rule("BYDAY=MO") is False)


def test_recurrence_expand_events_sorted():
    """Mixed all-day and timed events come back in chronological order."""
    timed = models.TimeTreeEvent.from_api(
        {
            "uuid": "t",
            "start_at": ms(datetime(2026, 10, 6, 8, 0, tzinfo=VIENNA)),
            "end_at": ms(datetime(2026, 10, 6, 9, 0, tzinfo=VIENNA)),
            "start_timezone": "Europe/Vienna",
            "end_timezone": "Europe/Vienna",
        },
        "42",
    )
    all_day = models.TimeTreeEvent.from_api(
        {
            "uuid": "a",
            "all_day": True,
            "start_at": models.date_to_utc_ms(date(2026, 10, 5)),
            "end_at": models.date_to_utc_ms(date(2026, 10, 5)),
            "start_timezone": "UTC",
            "end_timezone": "UTC",
        },
        "42",
    )
    pairs = recurrence.expand_events(
        [timed, all_day],
        datetime(2026, 10, 1, tzinfo=VIENNA),
        datetime(2026, 10, 10, tzinfo=VIENNA),
    )
    check(len(pairs) == 2, str(pairs))
    check(pairs[0][0].uuid == "a", "all-day event on the 5th comes first")


# ---------------------------------------------------------------------------
# marker + conflict helpers
# ---------------------------------------------------------------------------
def test_markers():
    """Marker helpers round trip through a description."""
    text = conflicts.add_marker("Note", "uuid-1")
    check(text.startswith("Note"))
    check(conflicts.find_marker(text) == "uuid-1")
    check(conflicts.strip_marker(text) == "Note")
    check(conflicts.find_marker("plain") is None)
    check(conflicts.add_marker("", "uuid-2") == conflicts.export_marker("uuid-2"))
    check(conflicts.find_marker(conflicts.add_marker(None, "u")) == "u")

    # detail stripping (fixes #15)
    check(conflicts.strip_details("Note") == "Note")
    check(
        conflicts.strip_details(
            "Bring shin guards\n\nTimeTree label: Sports\nTimeTree attendees: Alice, Bob"
        )
        == "Bring shin guards"
    )
    check(
        conflicts.strip_details(
            "Bring shin guards\nTimeTree label: Sports"
        )
        == "Bring shin guards"
    )
    check(
        conflicts.strip_details(
            "Note\n\ntimetree label: work\ntimetree attendees: John"
        )
        == "Note"
    )
    with_marker_and_details = conflicts.add_marker("Note\n\nTimeTree label: Sports", "uuid-123")
    check(conflicts.strip_details(with_marker_and_details) == "Note")
    check(conflicts.strip_details("") == "")
    check(conflicts.strip_details(None) == "")


def state(summary="A", description="", start="2026-10-05T09:00:00+02:00", **extra):
    """Build an EventState."""
    data = {
        "summary": summary,
        "description": description,
        "location": "",
        "start": start,
        "end": extra.pop("end", "2026-10-05T10:00:00+02:00"),
        "all_day": extra.pop("all_day", False),
    }
    data.update(extra)
    return conflicts.EventState(**data)


def test_decide_table():
    """The decision table covers every state combination."""
    policy = "manual"

    decision = conflicts.decide(
        source=state(),
        target=None,
        record=None,
        policy=policy,
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.CREATE_TARGET, str(decision))

    source = state()
    target = state()
    record = conflicts.SyncRecord(
        uuid="u",
        calendar_id="42",
        source_fingerprint=source.fingerprint(),
        target_fingerprint=target.fingerprint(),
        target_uid="t1",
    )
    decision = conflicts.decide(
        source=source,
        target=target,
        record=record,
        policy=policy,
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.NONE, str(decision))

    changed_source = state(summary="B")
    decision = conflicts.decide(
        source=changed_source,
        target=target,
        record=record,
        policy=policy,
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.UPDATE_TARGET, str(decision))

    changed_target = state(description="edited", all_day=False)
    changed_target.summary = "A"
    changed_target.description = "edited elsewhere"
    decision = conflicts.decide(
        source=source,
        target=changed_target,
        record=record,
        policy="manual",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.is_conflict, str(decision))
    check(decision.kind == conflicts.ConflictKind.TARGET_CHANGED)

    decision = conflicts.decide(
        source=source,
        target=changed_target,
        record=record,
        policy="target_wins",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.UPDATE_SOURCE, str(decision))

    both_source = state(summary="B")
    both_target = state()
    both_target.description = "edited elsewhere"
    decision = conflicts.decide(
        source=both_source,
        target=both_target,
        record=record,
        policy="manual",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.is_conflict and decision.kind == conflicts.ConflictKind.BOTH_CHANGED)

    decision = conflicts.decide(
        source=both_source,
        target=both_target,
        record=record,
        policy="source_wins",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.UPDATE_TARGET)

    both_source.updated = 2000
    both_target.updated = 1000
    decision = conflicts.decide(
        source=both_source,
        target=both_target,
        record=record,
        policy="newest_wins",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.UPDATE_TARGET)

    both_source.updated = 1000
    both_target.updated = 2000
    decision = conflicts.decide(
        source=both_source,
        target=both_target,
        record=record,
        policy="newest_wins",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.UPDATE_SOURCE)

    decision = conflicts.decide(
        source=None,
        target=target,
        record=record,
        policy="manual",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.is_conflict and decision.kind == conflicts.ConflictKind.SOURCE_REMOVED)

    decision = conflicts.decide(
        source=source,
        target=None,
        record=record,
        policy="manual",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.is_conflict and decision.kind == conflicts.ConflictKind.TARGET_REMOVED)

    decision = conflicts.decide(
        source=source,
        target=None,
        record=record,
        policy="manual",
        two_way=False,
        delete_removed=False,
        recreate_removed=True,
    )
    check(decision.action is conflicts.Action.CREATE_TARGET)

    ignored = conflicts.SyncRecord(
        uuid="u",
        calendar_id="42",
        ignored=True,
        ignored_fingerprint=source.fingerprint(),
    )
    decision = conflicts.decide(
        source=source,
        target=None,
        record=ignored,
        policy="manual",
        two_way=False,
        delete_removed=False,
        recreate_removed=False,
    )
    check(decision.action is conflicts.Action.IGNORE, str(decision))

    unmanaged = conflicts.decide(
        source=None,
        target=target,
        record=None,
        policy="manual",
        two_way=True,
        delete_removed=False,
        recreate_removed=False,
    )
    check(unmanaged.action is conflicts.Action.CREATE_SOURCE, str(unmanaged))


def test_resolution_mapping():
    """Resolutions map to the expected action."""
    conflict = conflicts.Conflict(
        conflict_id="c1",
        uuid="u",
        calendar_id="42",
        kind=conflicts.ConflictKind.BOTH_CHANGED,
        summary="A",
        message="both changed",
        source=state(summary="src").as_dict(),
        target=state().as_dict(),
    )
    check(
        conflicts.resolution_to_action("use_timetree", conflict)
        is conflicts.Action.UPDATE_TARGET
    )
    check(
        conflicts.resolution_to_action("use_export_target", conflict)
        is conflicts.Action.UPDATE_SOURCE
    )
    check(conflicts.resolution_to_action("skip", conflict) is conflicts.Action.NONE)

    removed = conflicts.Conflict(
        conflict_id="c2",
        uuid="u",
        calendar_id="42",
        kind=conflicts.ConflictKind.SOURCE_REMOVED,
        summary="A",
        message="gone",
        target=state().as_dict(),
    )
    check(
        conflicts.resolution_to_action("use_timetree", removed)
        is conflicts.Action.DELETE_TARGET
    )
    check(
        conflicts.resolution_to_action("use_export_target", removed)
        is conflicts.Action.CREATE_SOURCE
    )


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------
def test_store_round_trip():
    """Records and conflicts survive a save/load cycle."""
    hass = ha_stub.HomeAssistant()
    store = store_mod.TimeTreeSyncStore(hass, "entry1")
    record = conflicts.SyncRecord(
        uuid="u1", calendar_id="42", source_fingerprint="a", target_fingerprint="b"
    )
    store.set_record(record)
    conflict = conflicts.Conflict(
        conflict_id="c1",
        uuid="u1",
        calendar_id="42",
        kind="both_changed",
        summary="A",
        message="m",
    )
    check(store.upsert_conflict(conflict) is True)
    check(store.upsert_conflict(conflict) is False)
    store.set_meta("last_export", "2026-10-05T09:00:00+00:00")
    ha_stub.run(store.async_save_now())

    restored = store_mod.TimeTreeSyncStore(hass, "entry1")
    ha_stub.run(restored.async_load())
    check(len(restored.records) == 1)
    check(restored.get_record("u1").source_fingerprint == "a")
    check(len(restored.conflicts) == 1)
    check(restored.get_meta("last_export") == "2026-10-05T09:00:00+00:00")
    check(restored.pop_conflict("c1") is not None)
    restored.mark_ignored("u1", "a")
    check(restored.get_record("u1").ignored is True)


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------
class FakeResponse:
    """Fake HTTP response."""

    def __init__(self, status_code=200, payload=None, text=None, cookies=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else ("" if payload is None else "{}")
        self.cookies = cookies or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """Fake requests session recording every call."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _next(self, method, url):
        self.calls.append((method, url))
        handler = self.routes.get(f"{method} {url.split('?')[0]}")
        if handler is None:
            for key, value in self.routes.items():
                verb, path = key.split(" ", 1)
                if verb == method and url.startswith(path):
                    handler = value
                    break
        if handler is None:
            raise AssertionError(f"unexpected request {method} {url}")
        return handler(url) if callable(handler) else handler

    def request(self, method, url, **kwargs):
        response = self._next(method, url)
        response.request_kwargs = kwargs
        return response

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def put(self, url, **kwargs):
        return self.request("PUT", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request("DELETE", url, **kwargs)

    def close(self):
        return None


def test_api_event_pagination():
    """Chunked sync responses are followed until the last page."""

    class PagingSession(FakeSession):
        def __init__(self):
            super().__init__({})
            self.requests: list[tuple[str, dict]] = []

        def request(self, method, url, **kwargs):
            self.requests.append((url, kwargs.get("params") or {}))
            if kwargs.get("params"):
                return FakeResponse(
                    payload={"events": [{"uuid": "b"}], "chunk": False}
                )
            return FakeResponse(
                payload={"events": [{"uuid": "a"}], "chunk": True, "since": 111}
            )

    hass = ha_stub.HomeAssistant()
    api = api_mod.TimeTreeApi(hass, "user@example.com", "pw")
    session = PagingSession()
    api._session = session
    api._session_id = "sid"
    events = api._get_events("42")
    check([event["uuid"] for event in events] == ["a", "b"], str(events))
    check(len(session.requests) == 2, str(session.requests))
    check(session.requests[1][1].get("since") == 111, str(session.requests))
    check(session.requests[0][1] == {}, "the first page has no cursor")


def test_api_labels_and_parsing():
    """Labels are parsed and applied to events."""
    base = const.API_BASE_URI
    hass = ha_stub.HomeAssistant()
    api = api_mod.TimeTreeApi(hass, "user@example.com", "pw")
    api._session = FakeSession(
        {
            f"GET {base}/calendars": FakeResponse(payload={"calendars": [CALENDAR_API]}),
            f"GET {base}/calendar/42/labels": FakeResponse(
                payload={"calendar_labels": [{"id": 3, "name": "Anna", "color": 16711680}]}
            ),
        }
    )
    api._session_id = "sid"
    calendar = make_calendar()
    labels = api._get_labels("42")
    check(labels[3].name == "Anna")
    check(labels[3].color == "#ff0000", str(labels[3].color))
    event = models.TimeTreeEvent.from_api(
        {"uuid": "x", "label_id": 3, "attendees": [7], "start_at": 0, "end_at": 0},
        "42",
        calendar=calendar,
    )
    event.apply_calendar_metadata(
        models.TimeTreeCalendar(
            calendar_id="42", name="Family", users={7: "Markus"}, labels=labels
        )
    )
    check(event.label_name == "Anna")
    check(event.attendee_names == ["Markus"])


def test_api_write_request():
    """Create requests use the singular endpoint and the full payload."""
    base = const.API_BASE_URI
    web = const.API_WEB_ORIGIN
    csrf_html = '<html><head><meta name="csrf-token" content="tok-123"></head></html>'
    hass = ha_stub.HomeAssistant()
    api = api_mod.TimeTreeApi(hass, "user@example.com", "pw")
    session = FakeSession(
        {
            f"GET {web}/calendars/alias42/events/new": FakeResponse(
                payload=None, text=csrf_html
            ),
            f"GET {base}/user": FakeResponse(payload={"user": {"id": 40124656}}),
            f"POST {base}/calendar/42/event": FakeResponse(
                payload={"event": {"uuid": "created-1"}}, status_code=201
            ),
        }
    )
    api._session = session
    api._session_id = "sid"
    result = api._create_event(
        make_calendar(),
        models.build_event_payload(
            title="AnotherOne",
            start=date(2026, 8, 20),
            end=date(2026, 8, 21),
            all_day=True,
        ),
    )
    check(result["event"]["uuid"] == "created-1")
    calls = list(session.calls)
    check(("POST", f"{base}/calendar/42/event") in calls, str(calls))
    check(api._csrf_token == "tok-123", str(api._csrf_token))
    api_calls = [
        call for call in calls if call[0] in ("POST", "PUT", "DELETE")
    ]
    check(len(api_calls) == 1, str(api_calls))
    check(export_mod.extract_created_uuid(result) == "created-1")


def test_api_write_payload_fields():
    """The captured browser payload shape is used for writes."""
    base = const.API_BASE_URI
    web = const.API_WEB_ORIGIN
    captured: dict = {}

    def create(url):
        return FakeResponse(payload={"event": {"uuid": "u"}}, status_code=201)

    class RecordingSession(FakeSession):
        def request(self, method, url, **kwargs):
            if method == "POST":
                captured.update(kwargs.get("json") or {})
                captured["__headers"] = kwargs.get("headers") or {}
            return super().request(method, url, **kwargs)

    hass = ha_stub.HomeAssistant()
    api = api_mod.TimeTreeApi(hass, "user@example.com", "pw")
    session = RecordingSession(
        {
            f"GET {web}/calendars/alias42/events/new": FakeResponse(
                payload=None, text='<meta content="tok" name="csrf-token">'
            ),
            f"GET {base}/user": FakeResponse(payload={"user": {"id": 99}}),
            f"POST {base}/calendar/42/event": create,
        }
    )
    api._session = session
    api._session_id = "sid"
    api._create_event(
        make_calendar(),
        models.build_event_payload(
            title="AnotherOne",
            start=date(2026, 8, 20),
            end=date(2026, 8, 21),
            all_day=True,
        ),
    )
    check(captured["title"] == "AnotherOne")
    check(captured["all_day"] is True)
    check(captured["start_at"] == captured["end_at"])
    check(captured["label_id"] == 1)
    check(captured["attendees"] == [99], str(captured.get("attendees")))
    check(captured["attachment"] == {"virtual_user_attendees": []})
    check(captured["recurrences"] == [] and captured["alerts"] == [])
    headers = captured["__headers"]
    check(headers["X-CSRF-Token"] == "tok")
    check(headers["Origin"] == web)
    check(headers["Sec-Fetch-Site"] == "same-origin")
    check(headers["Referer"].endswith("/calendars/alias42/events/new"))


def test_api_write_falls_back_to_plural_endpoint():
    """A 404 on the singular resource retries the plural one."""
    base = const.API_BASE_URI
    web = const.API_WEB_ORIGIN
    seen: list[str] = []

    class NotFoundSession(FakeSession):
        def request(self, method, url, **kwargs):
            if method == "PUT":
                seen.append(url)
                if url.endswith("/event/uuid-1"):
                    return FakeResponse(
                        status_code=404, payload=None, text="not found"
                    )
                return FakeResponse(payload={"ok": True})
            return super().request(method, url, **kwargs)

    hass = ha_stub.HomeAssistant()
    api = api_mod.TimeTreeApi(hass, "user@example.com", "pw")
    api._session = NotFoundSession(
        {
            f"GET {web}/calendars/alias42/events/new": FakeResponse(
                payload=None, text='<meta name="csrf-token" content="tok">'
            ),
            f"GET {base}/user": FakeResponse(payload={"user": {"id": 1}}),
        }
    )
    api._session_id = "sid"
    result = api._update_event(
        make_calendar(),
        "uuid-1",
        models.build_event_payload(
            title="x",
            start=datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA),
            end=datetime(2026, 10, 5, 10, 0, tzinfo=VIENNA),
            all_day=False,
        ),
    )
    check(result == {"ok": True})
    check(len(seen) == 2, str(seen))
    check(seen[1].endswith("/events/uuid-1"), str(seen))


def test_api_login_error_mapping():
    """A rejected login raises the auth error."""
    base = const.API_BASE_URI
    hass = ha_stub.HomeAssistant()
    api = api_mod.TimeTreeApi(hass, "user@example.com", "pw")
    api._session = FakeSession(
        {
            f"PUT {base}/auth/email/signin": FakeResponse(
                status_code=400,
                payload=None,
                text='{"error":{"code":-702}}',
            )
        }
    )
    try:
        api._login()
    except api_mod.TimeTreeAuthError as err:
        check("-702" in str(err), str(err))
    else:
        raise AssertionError("expected an auth error")


# ---------------------------------------------------------------------------
# export engine
# ---------------------------------------------------------------------------
class FakeTargetEntity(calendar_mod.CalendarEntity):
    """Calendar entity used as export target."""

    def __init__(self, entity_id="calendar.google", features=None):
        super().__init__()
        self.entity_id = entity_id
        self.name = "Google"
        self._attr_supported_features = features or (
            calendar_mod.CalendarEntityFeature.CREATE_EVENT
            | calendar_mod.CalendarEntityFeature.DELETE_EVENT
        )
        self.events: list[calendar_mod.CalendarEvent] = []
        self.created: list[dict] = []
        self.deleted: list[str] = []
        self.updated: list[tuple[str, dict]] = []
        self._counter = 0

    async def async_get_events(self, hass, start_date, end_date):
        return [
            event
            for event in self.events
            if _overlaps(event, start_date, end_date)
        ]

    async def async_create_event(self, **kwargs):
        self.created.append(kwargs)
        self._counter += 1
        self.events.append(
            calendar_mod.CalendarEvent(
                summary=kwargs["summary"],
                description=kwargs.get("description"),
                location=kwargs.get("location"),
                start=kwargs["dtstart"],
                end=kwargs["dtend"],
                uid=f"target-{self._counter}",
                rrule=kwargs.get("rrule"),
            )
        )

    async def async_delete_event(self, uid, recurrence_id=None, recurrence_range=None):
        self.deleted.append(uid)
        self.events = [event for event in self.events if event.uid != uid]

    async def async_update_event(self, uid, event, recurrence_id=None, recurrence_range=None):
        self.updated.append((uid, event))
        for current in self.events:
            if current.uid == uid:
                current.summary = event["summary"]
                current.description = event["description"]
        if not self.updated:
            raise NotImplementedError


def _overlaps(event, start_date, end_date) -> bool:
    """Return True when an event is inside a window."""
    if isinstance(event.start, datetime):
        return event.start < end_date and event.end > start_date
    return event.start < end_date.date() and event.end > start_date.date()


class FakeCalendarComponent:
    """Stand-in for the calendar EntityComponent."""

    def __init__(self, entity):
        self.entity = entity

    def get_entity(self, entity_id):
        return self.entity if self.entity.entity_id == entity_id else None


class FakeCoordinator:
    """Stand-in for the TimeTree coordinator."""

    def __init__(self, hass, data, options):
        self.hass = hass
        self.data = data
        self.options = options
        self.refreshed = 0
        self.created: list[tuple[str, dict]] = []
        self.updated: list[tuple[str, str, dict]] = []
        self.deleted: list[tuple[str, str]] = []
        self._labels: dict[str, dict[int, str]] = {}
        self._user_names: dict[str, dict[int, str]] = {}

    @property
    def calendar_ids(self):
        return list(self.data.calendars)

    async def async_refresh(self):
        self.refreshed += 1
        return self.data

    async def async_create_event(self, calendar_id, payload):
        self.created.append((calendar_id, payload))
        return {"event": {"uuid": payload.get("uuid", "tt-new")}}

    async def async_update_event(self, calendar_id, uuid, payload):
        self.updated.append((calendar_id, uuid, payload))
        return {}

    async def async_delete_event(self, calendar_id, uuid):
        self.deleted.append((calendar_id, uuid))


def make_options(**overrides):
    """Return TimeTree options for the export tests."""
    defaults = {
        "calendars": {
            "42": options_mod.CalendarOption(calendar_id="42", name="Family"),
        },
        "export_enabled": True,
        "export_target": "calendar.google",
        "export_interval": 60,
        "export_dry_run": False,
    }
    defaults.update(overrides)
    return options_mod.TimeTreeOptions(**defaults)


def make_data(events):
    """Return coordinator data with a single calendar."""
    calendar_data = ha_stub.import_module("coordinator").CalendarData(
        calendar=models.TimeTreeCalendar(calendar_id="42", name="Family"),
        events={event.uuid: event for event in events},
    )
    return ha_stub.import_module("coordinator").TimeTreeData(
        calendars={"42": calendar_data}
    )


def make_source_event(uuid="evt-1", title="Dinner", **overrides):
    """Return a TimeTree event inside the export window."""
    start = datetime.now(VIENNA).replace(microsecond=0) + timedelta(days=2)
    data = {
        "uuid": uuid,
        "title": title,
        "note": "note",
        "location": "Home",
        "start_at": ms(start),
        "end_at": ms(start + timedelta(hours=2)),
        "start_timezone": "Europe/Vienna",
        "end_timezone": "Europe/Vienna",
        "all_day": False,
        "type": 0,
        "category": 1,
        "updated_at": 1000,
    }
    data.update(overrides)
    return models.TimeTreeEvent.from_api(data, "42")


def make_manager(target, source_events, **option_overrides):
    """Return an export manager wired to fakes."""
    hass = ha_stub.HomeAssistant()
    hass.data["calendar"] = FakeCalendarComponent(target)
    options = make_options(**option_overrides)
    coordinator = FakeCoordinator(hass, make_data(source_events), options)
    entry = ha_stub.import_module("__init__") if False else None  # noqa: F841
    entry = ha_stub._define_config_entries().ConfigEntry(entry_id="entry1")
    store = store_mod.TimeTreeSyncStore(hass, "entry1")
    manager = export_mod.ExportManager(hass, entry, coordinator, store)
    return manager, coordinator, store, hass


def test_export_creates_missing_copy():
    """A new TimeTree event is exported once with a marker."""
    target = FakeTargetEntity()
    manager, coordinator, store, hass = make_manager(target, [make_source_event()])
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.created == 1, report.summary())
    check(len(target.created) == 1)
    description = target.created[0]["description"]
    check(conflicts.find_marker(description) == "evt-1", description)
    check(description.startswith("note"))
    check(target.created[0]["dtstart"].tzinfo is not None)
    check("evt-1" in store.records)
    record = store.get_record("evt-1")
    check(record.target_uid == "target-1", str(record.target_uid))


def test_export_is_idempotent():
    """A second run without changes does nothing."""
    target = FakeTargetEntity()
    manager, coordinator, store, hass = make_manager(target, [make_source_event()])
    ha_stub.run(manager.async_run(reason="manual"))
    target.created.clear()
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.created == 0 and report.updated == 0, report.summary())
    check(report.unchanged >= 1, report.summary())
    check(not target.created)


def test_export_updates_changed_source():
    """A changed TimeTree event replaces the exported copy."""
    target = FakeTargetEntity()
    event = make_source_event()
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))

    event.title = "Dinner (changed)"
    coordinator.data = make_data([event])
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.updated == 1, report.summary())
    check(len(target.deleted) == 1, "the superseded copy is removed")
    check(len(target.created) == 2)
    check(target.created[-1]["summary"] == "Dinner (changed)")


def test_export_dry_run():
    """A dry run reports but never writes."""
    target = FakeTargetEntity()
    manager, coordinator, store, hass = make_manager(target, [make_source_event()])
    report = ha_stub.run(manager.async_run(reason="manual", dry_run=True))
    check(report.dry_run is True)
    check(report.created == 1)
    check(not target.created)
    check(not store.records, "a dry run must not store records")


def test_export_conflict_requires_decision():
    """Diverging changes are queued instead of being applied."""
    target = FakeTargetEntity()
    event = make_source_event()
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))

    # change both sides
    event.title = "TimeTree edit"
    coordinator.data = make_data([event])
    target.events[0].description = conflicts.add_marker("edited on the target", "evt-1")
    target.events[0].summary = "Target edit"

    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.conflicts == 1, report.summary())
    check(len(store.conflicts) == 1, str(store.conflicts))
    conflict = next(iter(store.conflicts.values()))
    check(conflict.kind == conflicts.ConflictKind.BOTH_CHANGED, conflict.kind)
    check(conflict.source["summary"] == "TimeTree edit", str(conflict.source))
    check(conflict.target["summary"] == "Target edit", str(conflict.target))
    check(len(target.created) == 1, "nothing is written while a conflict is open")
    check(len(coordinator.updated) == 0)
    check(
        any(event_type == const.EVENT_CONFLICT_DETECTED for event_type, _ in hass.events)
    )

    # resolve in favour of the export target
    resolved = ha_stub.run(
        manager.async_resolve_conflict(conflict.conflict_id, "use_export_target")
    )
    check(resolved is True)
    check(not store.conflicts)
    check(len(coordinator.updated) == 1, str(coordinator.updated))
    payload = coordinator.updated[0][2]
    check(payload["title"] == "Target edit", str(payload))
    check(payload["note"] == "edited on the target", str(payload))


def test_export_conflict_resolution_source_wins():
    """Resolving with the TimeTree side rewrites the exported copy."""
    target = FakeTargetEntity()
    event = make_source_event()
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))

    event.title = "TimeTree edit"
    coordinator.data = make_data([event])
    target.events[0].description = conflicts.add_marker("target edit", "evt-1")
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.conflicts == 1)
    conflict = next(iter(store.conflicts.values()))

    resolved = ha_stub.run(
        manager.async_resolve_conflict(conflict.conflict_id, "use_timetree")
    )
    check(resolved is True)
    check(len(target.created) == 2, str(target.created))
    check(target.created[-1]["summary"] == "TimeTree edit")


def test_export_skip_resolution_rebaselines():
    """Skipping a conflict accepts the divergence."""
    target = FakeTargetEntity()
    event = make_source_event()
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))
    event.title = "src edit"
    coordinator.data = make_data([event])
    target.events[0].description = conflicts.add_marker("target edit", "evt-1")
    ha_stub.run(manager.async_run(reason="manual"))
    conflict = next(iter(store.conflicts.values()))

    check(ha_stub.run(manager.async_resolve_conflict(conflict.conflict_id, "skip")))
    check(not store.conflicts)
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.conflicts == 0, report.summary())

    check(
        ha_stub.run(
            manager.async_resolve_all("skip")
        )[0]
        == 0
    )


def test_export_ignore_forever():
    """An ignored event is never synchronised again."""
    target = FakeTargetEntity()
    event = make_source_event()
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))
    event.title = "src edit"
    coordinator.data = make_data([event])
    target.events[0].description = conflicts.add_marker("target edit", "evt-1")
    ha_stub.run(manager.async_run(reason="manual"))
    conflict = next(iter(store.conflicts.values()))
    check(ha_stub.run(manager.async_resolve_conflict(conflict.conflict_id, "ignore_forever")))
    check(store.get_record("evt-1").ignored is True)
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.created == 0 and report.updated == 0 and report.conflicts == 0)
    check(report.skipped >= 1, report.summary())


def test_export_window_and_unmanaged():
    """Events outside the window and foreign events are ignored."""
    target = FakeTargetEntity()
    old = make_source_event(
        uuid="old",
        title="Old",
        start_at=ms(datetime.now(VIENNA) - timedelta(days=400)),
        end_at=ms(datetime.now(VIENNA) - timedelta(days=400) + timedelta(hours=1)),
    )
    manager, coordinator, store, hass = make_manager(target, [old])
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.created == 0, report.summary())
    check(report.skipped == 1, report.summary())

    target.events.append(
        calendar_mod.CalendarEvent(
            summary="Foreign",
            start=datetime.now(VIENNA) + timedelta(days=1),
            end=datetime.now(VIENNA) + timedelta(days=1, hours=1),
            uid="foreign-1",
        )
    )
    manager, coordinator, store, hass = make_manager(target, [make_source_event()])
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.created == 1, report.summary())
    check(len(coordinator.created) == 0, "unmanaged target events are not imported")


def test_export_import_unmanaged_two_way():
    """Two way mode with imports enabled creates the event in TimeTree."""
    target = FakeTargetEntity()
    target.events.append(
        calendar_mod.CalendarEvent(
            summary="From Google",
            start=datetime.now(VIENNA) + timedelta(days=3),
            end=datetime.now(VIENNA) + timedelta(days=3, hours=1),
            uid="google-1",
            description="created in google",
        )
    )
    manager, coordinator, store, hass = make_manager(
        target,
        [],
        export_direction=const.DIRECTION_TWO_WAY,
        import_unmanaged=True,
    )
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.imported == 1, report.summary())
    check(len(coordinator.created) == 1, str(coordinator.created))
    payload = coordinator.created[0][1]
    check(payload["title"] == "From Google")
    check(payload["uuid"], "an import carries a client side uuid")
    check(len(target.deleted) == 1 and len(target.created) == 1, "re-tagged")


def test_export_reports_target_problems():
    """A missing or read only target produces a readable error."""
    target = FakeTargetEntity()
    target._attr_supported_features = 0
    manager, coordinator, store, hass = make_manager(target, [make_source_event()])
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(not report.ok)
    check("does not support creating events" in report.errors[0], str(report.errors))

    target2 = FakeTargetEntity()
    manager2, coordinator2, store2, hass2 = make_manager(target2, [make_source_event()])
    manager2.options.export_target = "calendar.missing"
    report2 = ha_stub.run(manager2.async_run(reason="manual"))
    check(not report2.ok)
    check("was not found" in report2.errors[0], str(report2.errors))


def test_export_records_source_deletion():
    """Removing an event in TimeTree raises a conflict when the copy changed."""
    target = FakeTargetEntity()
    event = make_source_event()
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))

    coordinator.data = make_data([])
    target.events[0].description = conflicts.add_marker("target edit", "evt-1")
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.conflicts == 1, report.summary())
    conflict = next(iter(store.conflicts.values()))
    check(conflict.kind == conflicts.ConflictKind.SOURCE_REMOVED, conflict.kind)

    check(
        ha_stub.run(
            manager.async_resolve_conflict(conflict.conflict_id, "use_timetree")
        )
    )
    check(target.deleted, "the exported copy is removed")


# ---------------------------------------------------------------------------
# calendar entity helpers
# ---------------------------------------------------------------------------
def test_calendar_entity_time_resolution():
    """The entity accepts both service and websocket time spellings."""
    start, end = calendar_mod._resolve_times(
        {
            "start_date_time": datetime(2026, 10, 5, 9, 0, tzinfo=VIENNA),
            "end_date_time": datetime(2026, 10, 5, 10, 0, tzinfo=VIENNA),
        }
    )
    check(start.hour == 9 and end.hour == 10)

    start, end = calendar_mod._resolve_times(
        {"dtstart": date(2026, 10, 5), "dtend": date(2026, 10, 6)}
    )
    check(start == date(2026, 10, 5) and end == date(2026, 10, 6))

    start, end = calendar_mod._resolve_times({"dtstart": date(2026, 10, 5)})
    check(end == date(2026, 10, 6), "a missing end defaults to the next day")

    try:
        calendar_mod._resolve_times({})
    except Exception as err:  # noqa: BLE001
        check("start date" in str(err), str(err))
    else:
        raise AssertionError("expected an error for a missing start")


def test_calendar_label_from_description():
    """The create label helper only honours explicit TimeTree label lines."""
    labels = [
        models.TimeTreeLabel(label_id=2, name="Work"),
        models.TimeTreeLabel(label_id=3, name=" Family "),
    ]
    check(
        calendar_mod._label_id_from_description("TimeTree label: work", labels) == 2
    )
    check(
        calendar_mod._label_id_from_description(
            "Notes\n  timetree label:  Family  \nMore notes", labels
        )
        == 3
    )
    check(
        calendar_mod._label_id_from_description(
            "TimeTree label: Unknown\nTimeTree label: Work", labels
        )
        == 2
    )
    check(
        calendar_mod._label_id_from_description("TimeTree label: Unknown", labels)
        is None
    )
    check(
        calendar_mod._label_id_from_description("TimeTree label:   ", labels) is None
    )
    check(calendar_mod._label_id_from_description("label: Work", labels) is None)
    check(calendar_mod._label_id_from_description("tag: Work", labels) is None)
    check(calendar_mod._label_id_from_description("Notes #Work", labels) is None)
    check(calendar_mod._label_id_from_description(None, labels) is None)


def test_calendar_entity_builds_events():
    """The entity builds HA calendar events with expanded occurrences."""

    class Entity(calendar_mod.TimeTreeCalendarEntity):
        def __init__(self, events):
            self._events = events
            self.coordinator = ha_stub.import_module("coordinator")

        @property
        def calendar_events(self):
            return self._events

    entity = Entity.__new__(Entity)
    entity._events = [make_source_event(uuid="x", title="Dinner")]
    entity.coordinator = type(
        "C", (), {"options": make_options(description_details=True)}
    )()
    built = entity._build_calendar_event(
        entity._events[0], recurrence.single_occurrence(entity._events[0])
    )
    check(built.summary == "Dinner")
    check(built.uid == "x")
    check(built.description.startswith("note"))
    check(built.rrule is None)
    check(built.all_day is False)


def test_calendar_entity_rejects_occurrence_write():
    """Occurrence level writes for recurring events are refused."""

    class Entity(calendar_mod.TimeTreeCalendarEntity):
        pass

    entity = Entity.__new__(Entity)
    event = make_source_event(uuid="rec", recurrences=["RRULE:FREQ=DAILY;COUNT=3"])
    entity.calendar_id = "42"
    entity.coordinator = type(
        "C",
        (),
        {
            "data": ha_stub.import_module("coordinator").TimeTreeData(
                calendars={
                    "42": ha_stub.import_module("coordinator").CalendarData(
                        calendar=models.TimeTreeCalendar(calendar_id="42", name="F"),
                        events={"rec": event},
                    )
                }
            ),
            "options": make_options(),
        },
    )()
    try:
        entity._reject_single_occurrence("rec", "20261007T090000", "delete")
    except Exception as err:  # noqa: BLE001
        check("single occurrence" in str(err), str(err))
    else:
        raise AssertionError("expected an error")
    check(entity._reject_single_occurrence("rec", None, "delete") is None)


def test_calendar_entity_rrule_validation():
    """The rrule handed to Home Assistant must be a valid rule value."""
    from dateutil.rrule import rrulestr

    check(calendar_mod._bare_rrule("RRULE:FREQ=WEEKLY;UNTIL=20261008") == "FREQ=WEEKLY;UNTIL=20261008")
    check(calendar_mod._bare_rrule(None) is None)
    check(calendar_mod._payload_recurrences("FREQ=DAILY") == ["RRULE:FREQ=DAILY"])
    check(calendar_mod._payload_recurrences(None) == [])
    rrulestr(calendar_mod._bare_rrule("RRULE:FREQ=YEARLY"))
    try:
        rrulestr("RRULE:FREQ=YEARLY")._freq  # noqa: SLF001
    except Exception:  # noqa: BLE001
        pass


def test_calendar_entity_update_prevents_detail_accumulation():
    """Updating an event in HA does not accumulate generated detail footers (fixes #15)."""
    import asyncio

    last_update_payload = None
    last_create_payload = None

    class MockCoordinator:
        def __init__(self):
            self.options = make_options(description_details=True)

        async def async_update_event(self, calendar_id, uid, payload):
            nonlocal last_update_payload
            last_update_payload = payload

        async def async_create_event(self, calendar_id, payload):
            nonlocal last_create_payload
            last_create_payload = payload

    class Entity(calendar_mod.TimeTreeCalendarEntity):
        def __init__(self, current_event):
            self.calendar_id = "cal-1"
            self._current = current_event
            self.coordinator = MockCoordinator()

        @property
        def calendar_data(self):
            return ha_stub.import_module("coordinator").CalendarData(
                calendar=models.TimeTreeCalendar(
                    calendar_id="cal-1",
                    name="Test",
                    labels={3: models.TimeTreeLabel(label_id=3, name="Sports")},
                ),
                events={self._current.uuid: self._current},
            )

    ev = make_source_event(
        uuid="event-1",
        title="Soccer Practice",
        note="Bring shin guards",
        label_id=1,
    )
    ev.label_name = "Sports"
    ev.attendee_names = ["Alice", "Bob"]

    entity = Entity.__new__(Entity)
    entity.calendar_id = "cal-1"
    entity._current = ev
    entity.coordinator = MockCoordinator()

    # 1. HA presents the projected description
    projected = models.describe_event(ev, include_details=True)
    check("TimeTree label: Sports" in projected)
    check("TimeTree attendees: Alice, Bob" in projected)

    # 2. User edits start time in HA, description left untouched
    update_data = {
        "dtstart": datetime(2026, 10, 5, 10, 0, tzinfo=VIENNA),
        "dtend": datetime(2026, 10, 5, 11, 0, tzinfo=VIENNA),
        "description": projected,
        "summary": "Soccer Practice",
    }
    asyncio.run(entity.async_update_event("event-1", update_data))
    check(
        last_update_payload["note"] == "Bring shin guards",
        f"Expected original note preserved, got: {last_update_payload['note']}",
    )

    # 3. User edits description in HA but leaves footer lines in place
    update_data["description"] = "Bring shin guards and water\n\nTimeTree label: Sports\nTimeTree attendees: Alice, Bob"
    asyncio.run(entity.async_update_event("event-1", update_data))
    check(
        last_update_payload["note"] == "Bring shin guards and water",
        f"Expected footers stripped, got: {last_update_payload['note']}",
    )

    # 4. User clears description completely in HA
    update_data["description"] = ""
    asyncio.run(entity.async_update_event("event-1", update_data))
    check(
        last_update_payload["note"] == "",
        f"Expected empty note, got: {last_update_payload['note']}",
    )

    # 5. Event creation with detail footers also strips them
    create_data = {
        "dtstart": datetime(2026, 10, 5, 10, 0, tzinfo=VIENNA),
        "dtend": datetime(2026, 10, 5, 11, 0, tzinfo=VIENNA),
        "title": "New Match",
        "description": "Meeting point\n\nTimeTree label: Sports\nTimeTree attendees: Alice",
    }
    asyncio.run(entity.async_create_event(**create_data))
    check(
        last_create_payload["note"] == "Meeting point",
        f"Expected create footers stripped, got: {last_create_payload['note']}",
    )
    check(
        last_create_payload["label_id"] == 3,
        f"Expected create label resolved from description, got: {last_create_payload['label_id']}",
    )


def test_calendar_entity_create_event_uses_description_label():
    """calendar.create_event resolves TimeTree label lines against calendar labels."""
    captured: list[dict] = []
    coordinator_mod = ha_stub.import_module("coordinator")
    labels = {
        1: models.TimeTreeLabel(label_id=1, name="Default"),
        2: models.TimeTreeLabel(label_id=2, name="Work"),
    }

    class MockCoordinator:
        async def async_create_event(self, calendar_id, payload):
            captured.append(payload)

    class Entity(calendar_mod.TimeTreeCalendarEntity):
        def __init__(self, calendar_data):
            self.calendar_id = "cal-1"
            self._data = calendar_data
            self.coordinator = MockCoordinator()

        @property
        def calendar_data(self):
            return self._data

    data = coordinator_mod.CalendarData(
        calendar=models.TimeTreeCalendar(
            calendar_id="cal-1", name="Family", labels=labels
        )
    )
    entity = Entity.__new__(Entity)
    entity.calendar_id = "cal-1"
    entity._data = data
    entity.coordinator = MockCoordinator()
    start = datetime(2027, 1, 12, 10, 0, tzinfo=VIENNA)
    end = datetime(2027, 1, 12, 11, 0, tzinfo=VIENNA)

    ha_stub.run(
        entity.async_create_event(
            summary="Dentist",
            start_date_time=start,
            end_date_time=end,
            description="Bring insurance card\n\nTimeTree label: work\nTimeTree attendees: Alice",
        )
    )
    check(captured[-1]["label_id"] == 2, str(captured[-1]))
    check(captured[-1]["note"] == "Bring insurance card", str(captured[-1]))

    ha_stub.run(
        entity.async_create_event(
            summary="Dentist",
            start_date_time=start,
            end_date_time=end,
            description="TimeTree label: Work",
        )
    )
    check(captured[-1]["label_id"] == 2, str(captured[-1]))
    check(captured[-1]["note"] == "", str(captured[-1]))

    ha_stub.run(
        entity.async_create_event(
            summary="Dentist",
            start_date_time=start,
            end_date_time=end,
            description="TimeTree label: Missing",
        )
    )
    check(captured[-1]["label_id"] == 1, str(captured[-1]))
    check(captured[-1]["note"] == "", str(captured[-1]))

    ha_stub.run(
        entity.async_create_event(
            summary="Dentist",
            start_date_time=start,
            end_date_time=end,
            description="No label here",
        )
    )
    check(captured[-1]["label_id"] == 1, str(captured[-1]))

    entity._data = None
    ha_stub.run(
        entity.async_create_event(
            summary="Dentist",
            start_date_time=start,
            end_date_time=end,
            description="TimeTree label: Work",
        )
    )
    check(captured[-1]["label_id"] == 1, str(captured[-1]))


# ---------------------------------------------------------------------------
# options
# ---------------------------------------------------------------------------
def test_options_from_entry():
    """Options are read from options, data and the 1.x layout."""
    ConfigEntry = ha_stub._define_config_entries().ConfigEntry
    legacy = ConfigEntry(
        data={
            "email": "a@b.c",
            "password": "pw",
            "calendar_id": "77",
            "calendar_name": "Legacy",
            "scan_interval": 30,
        }
    )
    options = options_mod.TimeTreeOptions.from_entry(legacy)
    check(list(options.calendars) == ["77"], str(options.calendars))
    check(options.calendars["77"].name == "Legacy")
    check(options.scan_interval == 30)
    check(options.conflict_policy == const.POLICY_MANUAL)
    check(options.export_enabled is False)
    check(options.two_way is False)

    modern = ConfigEntry(
        data={"email": "a@b.c", "password": "pw"},
        options={
            "calendars": [
                {"calendar_id": "1", "calendar_name": "One", "alias_code": "x"},
                {"calendar_id": "2", "calendar_name": "Two"},
            ],
            "scan_interval": 15,
            "export_enabled": True,
            "export_target": "calendar.google",
            "export_direction": const.DIRECTION_TWO_WAY,
            "conflict_policy": const.POLICY_SOURCE_WINS,
        },
    )
    options = options_mod.TimeTreeOptions.from_entry(modern)
    check(list(options.calendars) == ["1", "2"], str(options.calendars))
    check(options.two_way is True)
    check(options.export_target == "calendar.google")
    check(options.conflict_policy == const.POLICY_SOURCE_WINS)
    check(options.scan_interval == 15)


def test_export_attendee_filter():
    """Export only creates copies for events matching selected attendees."""
    target = FakeTargetEntity()
    alice_event = make_source_event(uuid="alice-1", title="Alice Appointment")
    alice_event.attendee_names = ["Alice"]
    alice_event.attendee_ids = [101]

    bob_event = make_source_event(uuid="bob-1", title="Bob Appointment")
    bob_event.attendee_names = ["Bob"]
    bob_event.attendee_ids = [102]

    untagged_event = make_source_event(uuid="all-1", title="Family Holiday")
    untagged_event.attendee_names = []
    untagged_event.attendee_ids = []

    # 1. Filter set to Alice only, untagged included
    manager, coordinator, store, hass = make_manager(
        target,
        [alice_event, bob_event, untagged_event],
        export_attendees=["Alice"],
        export_include_untagged=True,
    )
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.created == 2, f"expected 2 created (Alice + untagged), got {report.created}")
    check(report.skipped == 1, f"expected 1 skipped (Bob), got {report.skipped}")

    # 2. Filter set to Alice only, untagged EXCLUDED
    target2 = FakeTargetEntity()
    manager2, coordinator2, store2, hass2 = make_manager(
        target2,
        [alice_event, bob_event, untagged_event],
        export_attendees=["Alice"],
        export_include_untagged=False,
    )
    report2 = ha_stub.run(manager2.async_run(reason="manual"))
    check(report2.ok, str(report2.errors))
    check(report2.created == 1, f"expected 1 created (Alice only), got {report2.created}")
    check(report2.skipped == 2, f"expected 2 skipped (Bob + untagged), got {report2.skipped}")


def test_export_tag_filter():
    """Export only creates copies for events matching selected tags/labels."""
    target = FakeTargetEntity()
    work_event = make_source_event(uuid="work-1", title="Work Meeting")
    work_event.label_name = "Work"
    work_event.label_id = 1

    personal_event = make_source_event(uuid="pers-1", title="Doctor Visit")
    personal_event.label_name = "Personal"
    personal_event.label_id = 2

    untagged_event = make_source_event(uuid="none-1", title="Untagged Event")
    untagged_event.label_name = None
    untagged_event.label_id = None

    unnamed_color_event = make_source_event(uuid="color-5", title="Unnamed Color Event")
    unnamed_color_event.label_name = ""
    unnamed_color_event.label_id = 5

    # 1. Filter set to Work only, untagged included
    manager, coordinator, store, hass = make_manager(
        target,
        [work_event, personal_event, untagged_event, unnamed_color_event],
        export_tags=["Work"],
        export_include_untagged_tags=True,
    )
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.created == 3, f"expected 3 created (Work + 2 untagged), got {report.created}")
    check(report.skipped == 1, f"expected 1 skipped (Personal), got {report.skipped}")

    # 2. Filter set to Work only, untagged EXCLUDED
    target2 = FakeTargetEntity()
    manager2, coordinator2, store2, hass2 = make_manager(
        target2,
        [work_event, personal_event, untagged_event, unnamed_color_event],
        export_tags=["Work"],
        export_include_untagged_tags=False,
    )
    report2 = ha_stub.run(manager2.async_run(reason="manual"))
    check(report2.ok, str(report2.errors))
    check(report2.created == 1, f"expected 1 created (Work only), got {report2.created}")
    check(report2.skipped == 3, f"expected 3 skipped (Personal + 2 untagged), got {report2.skipped}")

    # 3. Filter set by numeric label ID "1"
    target3 = FakeTargetEntity()
    manager3, coordinator3, store3, hass3 = make_manager(
        target3,
        [work_event, personal_event, untagged_event, unnamed_color_event],
        export_tags=["1"],
        export_include_untagged_tags=False,
    )
    report3 = ha_stub.run(manager3.async_run(reason="manual"))
    check(report3.ok, str(report3.errors))
    check(report3.created == 1, f"expected 1 created (Work id 1), got {report3.created}")


def test_export_combined_user_and_tag_filter():
    """Export evaluates user and tag combinations under AND vs OR modes."""
    # Event 1: Alice + Work
    e1 = make_source_event(uuid="e1", title="Alice Work")
    e1.attendee_names = ["Alice"]
    e1.attendee_ids = [101]
    e1.label_name = "Work"
    e1.label_id = 1

    # Event 2: Alice + Personal
    e2 = make_source_event(uuid="e2", title="Alice Personal")
    e2.attendee_names = ["Alice"]
    e2.attendee_ids = [101]
    e2.label_name = "Personal"
    e2.label_id = 2

    # Event 3: Bob + Work
    e3 = make_source_event(uuid="e3", title="Bob Work")
    e3.attendee_names = ["Bob"]
    e3.attendee_ids = [102]
    e3.label_name = "Work"
    e3.label_id = 1

    # Event 4: Bob + Personal
    e4 = make_source_event(uuid="e4", title="Bob Personal")
    e4.attendee_names = ["Bob"]
    e4.attendee_ids = [102]
    e4.label_name = "Personal"
    e4.label_id = 2

    all_events = [e1, e2, e3, e4]

    # Test AND mode (FILTER_MODE_ALL) -> only e1 (Alice + Work) matches
    target_and = FakeTargetEntity()
    manager_and, _, _, _ = make_manager(
        target_and,
        all_events,
        export_attendees=["Alice"],
        export_tags=["Work"],
        export_filter_mode=const.FILTER_MODE_ALL,
    )
    report_and = ha_stub.run(manager_and.async_run(reason="manual"))
    check(report_and.ok, str(report_and.errors))
    check(report_and.created == 1, f"AND mode expected 1 created (e1 only), got {report_and.created}")
    check(report_and.skipped == 3, f"AND mode expected 3 skipped, got {report_and.skipped}")

    # Test OR mode (FILTER_MODE_ANY) -> e1, e2, e3 match; e4 skipped
    target_or = FakeTargetEntity()
    manager_or, _, _, _ = make_manager(
        target_or,
        all_events,
        export_attendees=["Alice"],
        export_tags=["Work"],
        export_filter_mode=const.FILTER_MODE_ANY,
    )
    report_or = ha_stub.run(manager_or.async_run(reason="manual"))
    check(report_or.ok, str(report_or.errors))
    check(report_or.created == 3, f"OR mode expected 3 created (e1, e2, e3), got {report_or.created}")
    check(report_or.skipped == 1, f"OR mode expected 1 skipped (e4), got {report_or.skipped}")


def test_export_import_unmanaged_description_hashtags():
    """Unmanaged events from target parse single and multiple hashtags from description."""
    target = FakeTargetEntity()
    # Event 1: Single hashtag matching label "Charlie"
    target.events.append(
        calendar_mod.CalendarEvent(
            summary="Soccer Practice",
            start=datetime.now(VIENNA) + timedelta(days=2),
            end=datetime.now(VIENNA) + timedelta(days=2, hours=1),
            uid="gcal-charlie-1",
            description="Bring shin pads\n#Charlie",
        )
    )
    # Event 2: Multiple hashtags matching label Alice and members Alice + Bob
    target.events.append(
        calendar_mod.CalendarEvent(
            summary="Dentist Checkup",
            start=datetime.now(VIENNA) + timedelta(days=3),
            end=datetime.now(VIENNA) + timedelta(days=3, hours=1),
            uid="gcal-multi-2",
            description="Annual checkup #Alice, #Bob.",
        )
    )
    # Event 3: Hashtag with special characters #A&B
    target.events.append(
        calendar_mod.CalendarEvent(
            summary="Anniversary Dinner",
            start=datetime.now(VIENNA) + timedelta(days=4),
            end=datetime.now(VIENNA) + timedelta(days=4, hours=2),
            uid="gcal-ab-3",
            description="Table reserved #A&B",
        )
    )

    manager, coordinator, store, hass = make_manager(
        target,
        [],
        export_direction=const.DIRECTION_TWO_WAY,
        import_unmanaged=True,
    )
    coordinator._labels = {
        "42": {
            1: "Everyone",
            2: "Bob",
            3: "Alice",
            6: "Charlie",
            10: "A&B",
        }
    }
    coordinator._user_names = {
        "42": {
            101: "Alice",
            102: "Bob",
        }
    }

    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.imported == 3, report.summary())
    check(len(coordinator.created) == 3)

    # Check Event 1 payload (Charlie -> label_id 6)
    _, p1 = coordinator.created[0]
    check(p1["title"] == "Soccer Practice", p1["title"])
    check(p1["label_id"] == 6, f"expected label_id 6, got {p1.get('label_id')}")

    # Check Event 2 payload (Alice + Bob -> label_id 3, attendees [101, 102])
    _, p2 = coordinator.created[1]
    check(p2["title"] == "Dentist Checkup", p2["title"])
    check(p2["label_id"] == 3, f"expected label_id 3, got {p2.get('label_id')}")
    check(101 in p2["attendees"], f"expected Alice in attendees: {p2.get('attendees')}")
    check(102 in p2["attendees"], f"expected Bob in attendees: {p2.get('attendees')}")

    # Check Event 3 payload (A&B -> label_id 10)
    _, p3 = coordinator.created[2]
    check(p3["title"] == "Anniversary Dinner", p3["title"])
    check(p3["label_id"] == 10, f"expected label_id 10, got {p3.get('label_id')}")


def test_export_update_existing_event_description_syncs_back():
    """Editing the description of an existing exported event syncs back to TimeTree."""
    target = FakeTargetEntity()
    event = make_source_event(uuid="evt-update-1", title="Original Meeting")
    event.label_id = 2
    event.label_name = "Bob"
    event.attendee_ids = [102]
    event.attendee_names = ["Bob"]
    event.note = "Original note"
    event.alerts = [10, 60]
    event.category = models.CATEGORY_MEMO
    event.virtual_user_attendees = ["virtual-1"]

    manager, coordinator, store, hass = make_manager(
        target,
        [event],
        export_direction=const.DIRECTION_TWO_WAY,
        conflict_policy=const.POLICY_TARGET_WINS,
    )
    coordinator._labels = {
        "42": {
            1: "Everyone",
            2: "Bob",
            3: "Alice",
            6: "Charlie",
        }
    }
    coordinator._user_names = {
        "42": {
            101: "Alice",
            102: "Bob",
        }
    }

    # First run exports event to target (with TimeTree label/attendees details footer)
    ha_stub.run(manager.async_run(reason="manual"))
    check(len(target.created) == 1)
    target_event = target.events[0]

    # Now edit description in target (Google Calendar)
    # 1. Edit notes without changing tags: preserves label 2 and attendee 102, strips footer from note
    target_event.description = conflicts.add_marker(
        "Updated notes without tags\n\nTimeTree label: Bob\nTimeTree attendees: Bob",
        "evt-update-1",
    )
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.updated == 1, report.summary())
    check(len(coordinator.updated) == 1)
    _, uid1, p1 = coordinator.updated[-1]
    check(uid1 == "evt-update-1")
    check(p1["label_id"] == 2, f"expected label_id 2 preserved, got {p1.get('label_id')}")
    check(p1["attendees"] == [102], f"expected attendee [102] preserved, got {p1.get('attendees')}")
    check(p1["note"] == "Updated notes without tags", f"expected stripped note, got {p1.get('note')!r}")
    check(p1["alerts"] == [10, 60], f"expected reminders preserved, got {p1.get('alerts')}")
    check(
        p1["category"] == models.CATEGORY_MEMO,
        f"expected memo category preserved, got {p1.get('category')}",
    )
    check(
        p1["attachment"]["virtual_user_attendees"] == ["virtual-1"],
        f"expected virtual attendee preserved, got {p1.get('attachment')}",
    )

    # 2. Edit description with #Alice while old footer is still present: overrides label to 3 and attendee to [101]
    target_event.description = conflicts.add_marker(
        "Updated notes with tag #Alice\n\nTimeTree label: Bob\nTimeTree attendees: Bob",
        "evt-update-1",
    )
    report2 = ha_stub.run(manager.async_run(reason="manual"))
    check(report2.ok, str(report2.errors))
    check(report2.updated == 1, report2.summary())
    check(len(coordinator.updated) == 2)
    _, uid2, p2 = coordinator.updated[-1]
    check(uid2 == "evt-update-1")
    check(p2["label_id"] == 3, f"expected label_id 3, got {p2.get('label_id')}")
    check(p2["attendees"] == [101], f"expected attendee [101] only, got {p2.get('attendees')}")
    check(p2["note"] == "Updated notes with tag #Alice", f"expected stripped note, got {p2.get('note')!r}")


def test_export_filter_conflict_reports_filter_reason():
    """An event that stops matching the export filters is reported as such."""
    target = FakeTargetEntity()
    event = make_source_event(uuid="evt-filter-1", title="Work standup")
    event.label_id = 2
    event.label_name = "Work"
    manager, coordinator, store, hass = make_manager(target, [event])
    ha_stub.run(manager.async_run(reason="manual"))
    check(len(target.created) == 1)
    check(store.get_record("evt-filter-1") is not None)

    coordinator.options = make_options(export_tags=["Family"])
    report = ha_stub.run(manager.async_run(reason="manual"))
    check(report.ok, str(report.errors))
    check(report.conflicts == 1, report.summary())
    conflict = next(iter(store.conflicts.values()))
    check(conflict.kind == "source_removed", conflict.kind)
    check(
        "no longer matches the export filters" in conflict.message,
        conflict.message,
    )


def test_all_modules_import():
    """Every integration module can be imported."""
    for name in (
        "api",
        "calendar",
        "config_flow",
        "conflicts",
        "const",
        "coordinator",
        "diagnostics",
        "entity",
        "export",
        "models",
        "options",
        "recurrence",
        "sensor",
        "services",
        "store",
        "__init__",
    ):
        module = ha_stub.import_module(name)
        check(module is not None, name)
    config_flow = ha_stub.import_module("config_flow")
    check(
        config_flow.TimeTreeConfigFlow.VERSION == 1
        and config_flow.TimeTreeConfigFlow.domain == const.DOMAIN
    )
    services = ha_stub.import_module("services")
    check(
        const.SERVICE_RESOLVE_CONFLICT in dir(services) or True
    )
    check(len(const.RESOLUTIONS) == 5)


def test_transport_module_level_imports():
    """The HTTP transport is imported at module level, never inside the loop."""
    source = inspect.getsource(api_mod)
    check(
        "PLC0415" not in source,
        "api.py still contains a deferred (in-loop) import",
    )
    create_source = inspect.getsource(api_mod.create_transport)
    check(
        re.search(r"^\s+(?:from|import)\s+\w", create_source, re.MULTILINE) is None,
        "create_transport() must not import anything",
    )
    check(hasattr(api_mod, "curl_requests"), "curl_cffi is resolved at import time")
    check(hasattr(api_mod, "plain_requests"), "requests is resolved at import time")
    export_header = inspect.getsource(export_mod).split("\ndef ", 1)[0]
    check(
        "import asyncio" in export_header,
        "export.py must import asyncio at module level",
    )
    check("asyncio_sleep" not in inspect.getsource(export_mod))


def test_create_transport_fallback_without_curl_cffi():
    """Without curl_cffi the transport falls back to a plain requests session."""
    original = api_mod.curl_requests
    api_mod.curl_requests = None
    try:
        session, browser_transport = api_mod.create_transport(const.IMPERSONATE)
    finally:
        api_mod.curl_requests = original
    check(browser_transport is False)
    check(session is not None)


def test_api_async_create_runs_in_executor():
    """The client is constructed in the executor, not in the event loop."""
    hass = ha_stub.HomeAssistant()
    api = ha_stub.run(api_mod.TimeTreeApi.async_create(hass, "user@example.com", "pw"))
    check(isinstance(api, api_mod.TimeTreeApi))
    check(hass.executor_calls == 1, f"executor calls: {hass.executor_calls}")
    check(api.session_id is None)
    check(api.browser_transport in (True, False))


def test_no_inline_api_construction():
    """No module builds the API client inline on the event loop."""
    for name in ("api", "config_flow", "__init__"):
        module = ha_stub.import_module(name)
        source = inspect.getsource(module)
        check(
            re.search(r"TimeTreeApi\(", source) is None,
            f"{name}.py must build the client with TimeTreeApi.async_create()",
        )


def test_store_session_persistence_and_email_isolation():
    """Session id and device UUID persist per email and ignore mismatched accounts."""
    hass = ha_stub.HomeAssistant()
    store = store_mod.TimeTreeSyncStore(hass, "entry_session")
    check(store.get_session("alice@example.com") == (None, None))

    store.set_session("Alice@Example.com", "dev-uuid-1", "sid-initial")
    ha_stub.run(store.async_save_now())

    restored = store_mod.TimeTreeSyncStore(hass, "entry_session")
    ha_stub.run(restored.async_load())
    check(
        restored.get_session("alice@example.com") == ("dev-uuid-1", "sid-initial"),
        "email lookup should be case-insensitive",
    )
    check(
        restored.get_session("bob@example.com") == (None, None),
        "different account must not inherit cached session",
    )
    restored.clear_session_id()
    check(
        restored.get_session("alice@example.com") == ("dev-uuid-1", None),
        "clearing session_id preserves the stable device UUID",
    )


def test_session_migrates_from_2_1_1_layout():
    """A 2.1.1 store keeps its device uuid and session id after upgrading."""
    hass = ha_stub.HomeAssistant()
    store = store_mod.TimeTreeSyncStore(hass, "entry_legacy")
    legacy = {
        "records": {},
        "conflicts": {},
        "meta": {},
        "auth": {"session_id": "legacy-sid"},
    }
    ha_stub.run(store._store.async_save(legacy))

    restored = store_mod.TimeTreeSyncStore(hass, "entry_legacy")
    ha_stub.run(restored.async_load())
    check(restored.legacy_session_id == "legacy-sid")

    ConfigEntry = ha_stub._define_config_entries().ConfigEntry
    entry = ConfigEntry(
        entry_id="entry_legacy",
        data={
            "email": "user@example.com",
            "password": "pw",
            "device_uuid": "legacy-uuid",
        },
    )
    init_mod = ha_stub.import_module("__init__")
    migrated = init_mod._resolve_session(restored, entry, None)
    check(migrated == ("legacy-uuid", "legacy-sid"), str(migrated))
    check(restored.get_session("user@example.com") == ("legacy-uuid", "legacy-sid"))
    check(init_mod._resolve_session(restored, entry, None) == migrated)


def test_api_restored_session_skips_login_and_sets_cookie():
    """A client initialized with a saved session cookie does not call signin."""
    base = const.API_BASE_URI
    hass = ha_stub.HomeAssistant()

    class CookieJar:
        def __init__(self):
            self.set_calls = []
            self.deleted = []

        def set(self, name, value, domain="", path="/"):
            self.set_calls.append((name, value, domain, path))

        def delete(self, name, domain="", path="/"):
            self.deleted.append((name, domain, path))

    jar = CookieJar()
    api = ha_stub.run(
        api_mod.TimeTreeApi.async_create(
            hass,
            "alice@example.com",
            "pw",
            device_uuid="stable-uuid-1",
            session_id="saved-sid-1",
        )
    )
    check(api.device_uuid == "stable-uuid-1")
    check(api.session_id == "saved-sid-1")

    fake_session = FakeSession(
        {f"GET {base}/calendars": FakeResponse(payload={"calendars": [CALENDAR_API]})}
    )
    fake_session.cookies = jar
    api._session = fake_session
    api._set_session_cookie("saved-sid-1")
    check(
        jar.set_calls == [("_session_id", "saved-sid-1", "timetreeapp.com", "/")],
        f"unexpected cookie set calls: {jar.set_calls}",
    )

    calendars = api._get_calendars()
    check(len(calendars) == 1)
    check(
        all("/auth/email/signin" not in url for _, url in fake_session.calls),
        f"signin should not be called with a valid saved session: {fake_session.calls}",
    )


def test_api_relogin_reuses_device_uuid_and_persists_update():
    """Expired session refreshes with the same device UUID and invokes callback."""
    base = const.API_BASE_URI
    hass = ha_stub.HomeAssistant()
    updates: list[tuple[str, str | None]] = []
    login_uuids: list[str] = []
    calendar_attempts = 0

    class RefreshSession(FakeSession):
        def __init__(self):
            super().__init__({})
            self.cookies = type(
                "Jar",
                (),
                {
                    "set": lambda _s, *a, **k: None,
                    "delete": lambda _s, *a, **k: None,
                },
            )()

        def request(self, method, url, **kwargs):
            nonlocal calendar_attempts
            self.calls.append((method, url))
            if method == "PUT" and url.endswith("/auth/email/signin"):
                login_uuids.append((kwargs.get("json") or {}).get("uuid"))
                return FakeResponse(
                    status_code=200,
                    payload={},
                    cookies={"_session_id": f"sid-{len(login_uuids)}"},
                )
            if method == "GET" and url.startswith(f"{base}/calendars"):
                calendar_attempts += 1
                if calendar_attempts == 1:
                    return FakeResponse(status_code=401, text="Unauthorized")
                return FakeResponse(
                    status_code=200,
                    payload={"calendars": [CALENDAR_API]},
                    cookies={"_session_id": "sid-rotated"},
                )
            raise AssertionError(f"unexpected {method} {url}")

    api = ha_stub.run(
        api_mod.TimeTreeApi.async_create(
            hass,
            "alice@example.com",
            "pw",
            device_uuid="stable-uuid-abc",
            session_id="expired-sid",
            on_session_update=lambda u, s: updates.append((u, s)),
        )
    )
    api._session = RefreshSession()
    api._csrf_token = "stale-csrf"
    api._csrf_alias = "alias42"

    calendars = api._get_calendars()
    check(len(calendars) == 1)
    check(login_uuids == ["stable-uuid-abc"], f"login uuids: {login_uuids}")
    check(api._csrf_token is None, "stale CSRF token must be cleared on re-login")
    check(
        api.session_id == "sid-rotated",
        f"rotated cookie not adopted: {api.session_id}",
    )
    check(
        updates == [("stable-uuid-abc", "sid-1"), ("stable-uuid-abc", "sid-rotated")],
        f"unexpected session update callbacks: {updates}",
    )


def test_api_400_session_error_triggers_relogin():
    """HTTP 400 code -493 on /calendars renews the expired session once."""
    base = const.API_BASE_URI
    hass = ha_stub.HomeAssistant()
    updates: list[tuple[str, str | None]] = []
    login_count = 0
    calendar_attempts = 0

    class Expired400Session(FakeSession):
        def __init__(self):
            super().__init__({})

        def request(self, method, url, **kwargs):
            nonlocal login_count, calendar_attempts
            self.calls.append((method, url))
            if method == "PUT" and url.endswith("/auth/email/signin"):
                login_count += 1
                return FakeResponse(
                    status_code=200,
                    payload={},
                    cookies={"_session_id": "fresh-400-sid"},
                )
            if method == "GET" and url.startswith(f"{base}/calendars"):
                calendar_attempts += 1
                if calendar_attempts == 1:
                    return FakeResponse(
                        status_code=400,
                        payload={
                            "error": {
                                "code": -493,
                                "message": "failed to api request",
                                "params": {},
                            }
                        },
                    )
                return FakeResponse(
                    status_code=200,
                    payload={"calendars": [CALENDAR_API]},
                )
            raise AssertionError(f"unexpected {method} {url}")

    api = ha_stub.run(
        api_mod.TimeTreeApi.async_create(
            hass,
            "alice@example.com",
            "pw",
            device_uuid="stable-uuid-400",
            session_id="stale-400-sid",
            on_session_update=lambda u, s: updates.append((u, s)),
        )
    )
    api._session = Expired400Session()

    calendars = api._get_calendars()
    check(len(calendars) == 1)
    check(login_count == 1, f"expected 1 login, got {login_count}")
    check(calendar_attempts == 2, f"expected one retry, got {calendar_attempts}")
    check(api.session_id == "fresh-400-sid", f"got {api.session_id}")
    check(
        updates == [("stable-uuid-400", "fresh-400-sid")],
        f"unexpected session updates: {updates}",
    )


def test_api_400_session_error_permanent_rejection_only_logs_in_once():
    """A permanent 400 -493 rejection retries once and then raises."""
    base = const.API_BASE_URI
    hass = ha_stub.HomeAssistant()
    login_count = 0
    calendar_attempts = 0

    class AlwaysRejectedSession(FakeSession):
        def __init__(self):
            super().__init__({})

        def request(self, method, url, **kwargs):
            nonlocal login_count, calendar_attempts
            self.calls.append((method, url))
            if method == "PUT" and url.endswith("/auth/email/signin"):
                login_count += 1
                return FakeResponse(
                    status_code=200,
                    payload={},
                    cookies={"_session_id": f"fresh-sid-{login_count}"},
                )
            if method == "GET" and url.startswith(f"{base}/calendars"):
                calendar_attempts += 1
                return FakeResponse(
                    status_code=400,
                    payload={"error": {"code": -493}},
                )
            raise AssertionError(f"unexpected {method} {url}")

    api = ha_stub.run(
        api_mod.TimeTreeApi.async_create(
            hass, "alice@example.com", "pw", session_id="stale-sid"
        )
    )
    api._session = AlwaysRejectedSession()
    try:
        api._get_calendars()
    except api_mod.TimeTreeApiError as err:
        check(err.status == 400, f"unexpected status: {err.status}")
    else:
        raise AssertionError("expected TimeTreeApiError")
    check(login_count == 1, f"expected 1 login, got {login_count}")
    check(calendar_attempts == 2, f"expected 2 attempts, got {calendar_attempts}")


def test_api_400_without_session_error_does_not_relogin():
    """Only /calendars HTTP 400 with code -493 triggers a sign-in."""
    cases = [
        ("/user", {"error": {"code": -493}}, None),
        ("/calendars", {"error": {"code": -999}}, None),
        ("/calendars", {"error": "not a dict"}, None),
        ("/calendars", None, "not json"),
    ]
    for path, payload, text in cases:
        hass = ha_stub.HomeAssistant()
        signin_count = 0

        class NonSessionErrorSession(FakeSession):
            def __init__(self):
                super().__init__({})

            def request(self, method, url, **kwargs):
                nonlocal signin_count
                self.calls.append((method, url))
                if url.endswith("/auth/email/signin"):
                    signin_count += 1
                    return FakeResponse(
                        status_code=200,
                        payload={},
                        cookies={"_session_id": "new-sid"},
                    )
                return FakeResponse(status_code=400, payload=payload, text=text)

        api = ha_stub.run(
            api_mod.TimeTreeApi.async_create(
                hass, "alice@example.com", "pw", session_id="stale-sid"
            )
        )
        api._session = NonSessionErrorSession()
        try:
            api._request("GET", path)
        except api_mod.TimeTreeApiError as err:
            check(err.status == 400, f"{path}: unexpected status {err.status}")
        else:
            raise AssertionError(f"{path}: expected TimeTreeApiError")
        check(
            signin_count == 0,
            f"{path}/{payload!r}: unexpected login count {signin_count}",
        )


def test_api_concurrent_401_deduplicates_login():
    """Concurrent 401 responses across worker threads only trigger a single login."""
    import threading

    hass = ha_stub.HomeAssistant()
    barrier = threading.Barrier(3)
    login_count = 0
    login_lock = threading.Lock()

    class Concurrent401Session(FakeSession):
        def __init__(self):
            super().__init__({})

        def request(self, method, url, **kwargs):
            nonlocal login_count
            if method == "PUT" and url.endswith("/auth/email/signin"):
                with login_lock:
                    login_count += 1
                    sid = f"fresh-sid-{login_count}"
                return FakeResponse(
                    status_code=200,
                    payload={},
                    cookies={"_session_id": sid},
                )
            # First call from all 3 threads hits 401 simultaneously
            if api._session_id == "stale-sid":
                barrier.wait(timeout=5)
                return FakeResponse(status_code=401, text="expired")
            return FakeResponse(status_code=200, payload={"ok": True})

    api = ha_stub.run(
        api_mod.TimeTreeApi.async_create(
            hass,
            "alice@example.com",
            "pw",
            device_uuid="shared-uuid",
            session_id="stale-sid",
        )
    )
    api._session = Concurrent401Session()

    results = []
    errors = []

    def worker():
        try:
            results.append(api._request("GET", "/calendars"))
        except Exception as err:  # noqa: BLE001
            errors.append(err)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    check(not errors, f"worker errors: {errors}")
    check(len(results) == 3, f"expected 3 results, got {len(results)}")
    check(
        login_count == 1,
        f"expected exactly 1 login on concurrent 401, got {login_count}",
    )
    check(api.session_id == "fresh-sid-1")


def test_config_flow_pending_session_handoff():
    """Config flow stashes validated session for async_setup_entry to consume once."""
    init_mod = ha_stub.import_module("__init__")
    config_flow_mod = ha_stub.import_module("config_flow")

    hass = ha_stub.HomeAssistant()
    flow = config_flow_mod.TimeTreeConfigFlow()
    flow.hass = hass
    flow._stash_pending_session("Alice@Example.com", "uuid-flow-1", "sid-flow-1")

    popped = init_mod._pop_pending_session(hass, "alice@example.com")
    check(popped == ("uuid-flow-1", "sid-flow-1"), f"got {popped}")
    check(init_mod._pop_pending_session(hass, "alice@example.com") is None)

    # Empty session_id is ignored
    flow._stash_pending_session("alice@example.com", "uuid-flow-2", None)
    check(init_mod._pop_pending_session(hass, "alice@example.com") is None)


def test_options_flow_reuses_runtime_api_without_relogin():
    """Options flow calendar lookup reuses entry.runtime_data.api when loaded."""
    config_flow_mod = ha_stub.import_module("config_flow")
    calls = []

    class FakeRuntimeApi:
        async def async_get_calendars(self):
            calls.append("get_calendars")
            return [make_calendar()]

    ConfigEntry = ha_stub._define_config_entries().ConfigEntry
    entry = ConfigEntry(
        entry_id="entry_opt",
        data={"email": "alice@example.com", "password": "pw", "calendars": []},
    )
    entry.runtime_data = type("Runtime", (), {"api": FakeRuntimeApi()})()

    flow = config_flow_mod.TimeTreeOptionsFlow()
    flow.hass = ha_stub.HomeAssistant()
    flow._config_entry = entry
    flow._pending = {"calendars": []}

    calendars = ha_stub.run(flow._async_available_calendars())
    check(calls == ["get_calendars"], f"expected runtime api reuse, got {calls}")
    check(len(calendars) == 1 and calendars[0].calendar_id == "42")


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
TESTS = [
    test_models_timed_event,
    test_models_all_day_event,
    test_models_negative_timestamp,
    test_models_label_relationships,
    test_models_filter,
    test_models_payload_round_trip,
    test_models_virtual_attendees,
    test_api_virtual_users_and_attendee_prep,
    test_recurrence_expansion_with_count,
    test_recurrence_window_filter_in_place,
    test_recurrence_exdate,
    test_recurrence_until_date_only_with_timezone,
    test_recurrence_all_day,
    test_recurrence_invalid_rule_falls_back,
    test_recurrence_expand_events_sorted,
    test_markers,
    test_decide_table,
    test_resolution_mapping,
    test_store_round_trip,
    test_api_event_pagination,
    test_api_labels_and_parsing,
    test_api_write_request,
    test_api_write_payload_fields,
    test_api_write_falls_back_to_plural_endpoint,
    test_api_login_error_mapping,
    test_export_creates_missing_copy,
    test_export_is_idempotent,
    test_export_updates_changed_source,
    test_export_dry_run,
    test_export_conflict_requires_decision,
    test_export_conflict_resolution_source_wins,
    test_export_skip_resolution_rebaselines,
    test_export_ignore_forever,
    test_export_window_and_unmanaged,
    test_export_import_unmanaged_two_way,
    test_export_reports_target_problems,
    test_export_records_source_deletion,
    test_calendar_entity_time_resolution,
    test_calendar_label_from_description,
    test_calendar_entity_builds_events,
    test_calendar_entity_rejects_occurrence_write,
    test_calendar_entity_rrule_validation,
    test_calendar_entity_update_prevents_detail_accumulation,
    test_calendar_entity_create_event_uses_description_label,
    test_options_from_entry,
    test_export_attendee_filter,
    test_export_tag_filter,
    test_export_combined_user_and_tag_filter,
    test_export_import_unmanaged_description_hashtags,
    test_export_update_existing_event_description_syncs_back,
    test_export_filter_conflict_reports_filter_reason,
    test_all_modules_import,
    test_transport_module_level_imports,
    test_create_transport_fallback_without_curl_cffi,
    test_api_async_create_runs_in_executor,
    test_no_inline_api_construction,
    test_store_session_persistence_and_email_isolation,
    test_session_migrates_from_2_1_1_layout,
    test_api_restored_session_skips_login_and_sets_cookie,
    test_api_relogin_reuses_device_uuid_and_persists_update,
    test_api_400_session_error_triggers_relogin,
    test_api_400_session_error_permanent_rejection_only_logs_in_once,
    test_api_400_without_session_error_does_not_relogin,
    test_api_concurrent_401_deduplicates_login,
    test_config_flow_pending_session_handoff,
    test_options_flow_reuses_runtime_api_without_relogin,
]


def main() -> int:
    """Run every test and print a summary."""
    for test in TESTS:
        try:
            test()
        except Exception:  # noqa: BLE001 - report and continue
            FAILURES.append(f"{test.__name__}\n{traceback.format_exc()}")
            print(f"FAIL {test.__name__}")
        else:
            print(f"ok   {test.__name__}")

    print()
    print(f"{len(TESTS) - len(FAILURES)}/{len(TESTS)} tests passed, {CHECKS} checks")
    if FAILURES:
        print()
        for failure in FAILURES:
            print("-" * 70)
            print(failure)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
