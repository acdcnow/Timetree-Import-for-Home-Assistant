# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.2.0] - 2026-12-28

### Added

- `calendar.create_event` now reads a `TimeTree label: <name>` line from the
  description and uses the matching label of the calendar. Missing or unmatched
  names keep the default label, and the line is removed from the TimeTree note
  (#22).

### Changed

- Restored `info.md` as an updated store description; the Marketplace continues
  to show the README.

### Fixed

- An expired TimeTree session rejected with HTTP 400 and error code `-493` on
  `GET /api/v1/calendars?since=0` is now renewed like an HTTP 401. The
  integration signs in again once, shares that sign-in between concurrent
  requests and persists the new session, so polling recovers without removing
  and re-adding the integration (#21).

## [2.1.2] - 2026-12-14

Replaces the session handling of 2.1.1 with the implementation from pull
request #20. Sessions saved by 2.1.1 are carried over.

### Changed

- The minimum Home Assistant version is now 2026.12. The integration is only
  tested and supported on 2026.12 and later, and HACS installation is removed
  from the documentation because HACS is blocked from 2026.11 on.
- Repository files adjusted for the Marketplace: `hacs.json` is kept because
  the Marketplace reads it as the repository manifest, the HACS-only
  `render_readme` key was removed and the unused `info.md` was deleted. The
  Marketplace shows the README.
- The device uuid and the TimeTree session cookie are stored together in the
  sync store and tied to the account email, so a changed email never inherits
  the session of the old account.
- The session validated during setup or re-authentication is handed to the
  config entry, so those flows no longer sign in a second time.
- The options flow uses the calendar list of the running client instead of
  creating another one.
- A rotated `_session_id` cookie returned by TimeTree is persisted.

### Fixed

- The stored session cookie is set for the `timetreeapp.com` domain and cleared
  before a new sign-in, and the CSRF token is reset when the session changes.
- Concurrent requests that receive a 401 share one sign-in and the session it
  creates.
- Diagnostics redact the session id and the device uuid.

## [2.1.1] - 2026-12-14

### Fixed

- Restarting Home Assistant no longer makes TimeTree report a new device login.
  Every sign in used a freshly generated device uuid, so TimeTree treated each
  restart as a new device. The device uuid is now created once per config
  entry and reused for every sign in, and the TimeTree session cookie is kept
  in the sync store and tried first, so a restart does not sign in at all while
  the session is still valid.
- When several requests share an expired session, only one of them signs in
  again. Previously each request that received a 401 started its own login.
- The options flow reuses the client of the running entry instead of signing
  in again to load the calendar list.

## [2.1.0] - 2026-12-04

### Added

- Export filter by TimeTree label. The options flow lists the labels discovered
  on the account; `export_include_untagged_tags` controls events without a
  label.
- `export_filter_mode` (`all` or `any`) combines the attendee and label filters
  with AND or OR. Each filter still works on its own.
- Hashtags and key/value lines in the target description are resolved when an
  event is imported or when a two-way update writes a description back to
  TimeTree. `#label` and `#member` are matched against the calendar labels and
  members; `label:`, `tag:` and `attendees:` lines are accepted as well.
- Virtual members (people without a TimeTree account) are read from
  `GET /api/v1/calendars/{id}/virtual_users` and listed in the
  `TimeTree attendees:` line together with the regular members.
- Labels and members are exposed as attributes of the *Last updated* sensor and
  in the `timetree.refresh_now` response.

### Changed

- Two-way updates keep the reminders, the event category (memos) and the virtual
  members of the existing TimeTree event. Previously only the label and the
  regular attendees were preserved.

### Fixed

- Editing an event in Home Assistant no longer writes the generated
  `TimeTree label:` and `TimeTree attendees:` lines into the TimeTree note, so
  the lines no longer pile up on every poll and edit (#15).
- Description edits that only change the time, title or location keep the
  original note unchanged.
- Label refresh failed with an attribute error on the coordinator and left the
  label list empty. It now uses the coordinator's Home Assistant instance.
- An event that stops matching the export filters now produces a conflict that
  names the filter as the reason, instead of reporting a deleted TimeTree event.
- The `timetree.*` services are removed when the last config entry is unloaded.
- A pending initial export is cancelled when the entry is unloaded, so reloading
  the integration can no longer start two exports at once.

## [2.0.3] - 2026-10-10

Maintenance release that removes a blocking call from the event loop.

### Fixed

- Importing `curl_cffi` during `async_setup_entry` triggered Home Assistant's
  blocking call detector, because the import reads package metadata from
  `site-packages`. The transport libraries are imported at module level instead.
- Building the HTTP session loads a native TLS library and must not run in the
  event loop. The new `TimeTreeApi.async_create()` factory constructs the client
  in the executor; setup, config flow and options flow use it.
- Inline imports in `api.py` and `export.py` moved to module level.

### Changed

- Version bumped to 2.0.3.

### Tests

- Four regression tests cover the module level imports, the transport fallback,
  the executor based construction and the absence of inline `TimeTreeApi(...)`
  calls.

## [2.0.2] - 2026-10-10

### Added

- New brand images in `custom_components/timetree/brand/`, derived from the
  project banner, with the sizes Home Assistant expects (icons 256/512, logos
  256/512).
- Export attendee filter. The export can be limited to events that include one
  of the selected members; a switch controls events without attendees.
- Regression tests for the attendee filter.

### Fixed

- `newest_wins` is applied to `both_changed` conflicts instead of leaving them
  queued.
- Unmanaged imports no longer raise a false conflict on every poll after the
  first import.

### Changed

- Version bumped to 2.0.2.
- The stale `ha2026_09_dev` branch was removed.

## [2.0.1] - 2026-10-08

### Added

- Two-way deletion synchronisation: deleting an exported copy also removes the
  TimeTree event under the `newest_wins` and `target_wins` policies, and the
  other way round.

### Fixed

- Recurring events are exported once and no longer duplicated.
- Swapping the export target no longer reports every event as `target_removed`.
- Occurrences of a recurring series are recognised as in sync instead of being
  reported as modified.
- A sync record with a target fingerprint but without a target uid counts as
  exported, which removes the duplicate-copy errors logged for Google Calendar.

## [2.0.0] - 2026-10-03

First stable release of the 2.0 line. It contains no functional changes compared
to 2.0.0-beta.2.

### Changed

- License changed from MIT to GNU General Public License v3.0 only.
- Version bumped to 2.0.0.
- README, `info.md` and changelog updated for the release.

## [2.0.0-beta.2] - 2026-09-21

Documentation release. The integration code is unchanged from 2.0.0-beta.1.

### Added

- Restructured wiki: documentation home, Architecture Design Document, Software
  Design Document and Workflow Diagrams.
- The former developer reference is kept as archived 1.1.3 documentation,
  including the list of defects that led to 2.0.

### Changed

- README, `info.md` and the manifest `documentation` key point at the wiki.

## [2.0.0-beta.1] - 2026-09-19

Complete rework of the integration.

### Added

- Multiple calendars per account. Each selected calendar becomes its own
  calendar entity and device, and the options flow can add or remove calendars.
- Write support for `calendar.create_event`, `calendar.update_event` and
  `calendar.delete_event`.
- Export loop to any calendar entity, with interval, export window, one-way or
  two-way direction, dry run, deletion of removed copies, recreation of deleted
  copies and import of events that only exist in the target.
- Export marker `[timetree:<uuid>]` in the description of every exported copy,
  used to match source and copy on later runs. A new copy is created before the
  superseded one is removed, so a failed write does not lose data.
- Conflict management: persisted sync records, a decision table, the policies
  `manual`, `source_wins`, `target_wins` and `newest_wins`, pending conflicts in
  a sensor, persistent notifications, the `timetree_conflict_detected` event and
  the actions `timetree.list_conflicts`, `timetree.resolve_conflict` and
  `timetree.resolve_all_conflicts`.
- Actions `timetree.refresh_now`, `timetree.export_now` and
  `timetree.get_event`.
- Entities: one calendar entity per TimeTree calendar, plus the *Last updated*,
  *Sync conflicts*, *Last export* and *Export status* sensors.
- Recurrence expansion with `dateutil`, including `EXDATE`, `RDATE`, `COUNT`,
  `UNTIL` and all-day series. Unsupported rules fall back to the stored
  occurrence.
- Labels with colours, attendees, location coordinates, event URLs, optional
  comments and memos. Labels and attendees can be added to the description.
- Diagnostics with redacted credentials.
- Brand images inside `custom_components/timetree/brand/`.
- Events on the Home Assistant event bus: `timetree_export_completed` and
  `timetree_conflict_detected`.
- A local test suite that runs without a Home Assistant installation.

### Fixed

- Recurring events no longer break month and week views; the `RRULE:` prefix is
  stripped before the rule is passed to Home Assistant.
- `calendar.create_event` reads the `dtstart`/`dtend` keys that Home Assistant
  sends, and also accepts the WebSocket spelling.
- All-day events are no longer off by one in either direction. TimeTree's
  inclusive end date is converted to Home Assistant's exclusive end date on
  read, and back on write.
- Writes are accepted by TimeTree: singular `/event` resource, complete payload,
  fresh CSRF token, browser headers and a browser TLS fingerprint through
  `curl_cffi`.
- TimeTree error code `-702` produces a readable message, and expired sessions
  are re-authenticated automatically.
- Events before 1970 use integer timestamp arithmetic instead of
  `datetime.fromtimestamp`.
- The `events/sync` cursor is followed until the last page.
- Home Assistant 2026.9 compatibility: `entry.runtime_data`, `ConfigFlowResult`,
  `OptionsFlow` without a custom `__init__`, `via_device_id` and
  `async_get_or_create` through `DeviceInfo`.
- The unused `icalendar` requirement was removed and `curl_cffi` added.

### Changed

- The integration is a hub style integration: one config entry holds the account
  and the selected calendars.
- Options moved into a menu based options flow.
- Entities use a shared coordinator data model, per-calendar devices and stable
  unique IDs.
- Scan interval range extended to 5 to 1440 minutes.
- Old 1.x entries are migrated automatically.
- The minimum Home Assistant version is 2026.9.

### Removed

- The `icalendar` dependency and duplicated parsing helpers.
- `hass.data[DOMAIN]` storage.

### Upgrade notes

- Reading works without `curl_cffi`; writes may be rejected by TimeTree without
  it.
- The export loop is disabled by default and the conflict policy is `manual`, so
  nothing is written to a second calendar until it is configured.

## Earlier releases

- 1.1.3 - last release of the 1.x series: one calendar, read and create,
  polling interval slider.
- 1.0.1 - earlier 1.x release.