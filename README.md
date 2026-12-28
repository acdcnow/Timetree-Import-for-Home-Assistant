# TimeTree Calendar for Home Assistant

[![Latest release](https://img.shields.io/github/v/release/acdcnow/Timetree-Import-for-Home-Assistant)](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/releases)
[![License](https://img.shields.io/badge/license-GPL--3.0--only-blue.svg)](LICENSE)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-41BDF5.svg)](https://www.home-assistant.io)

TimeTree Calendar is a custom integration for Home Assistant that connects to
TimeTree through the web API used by the TimeTree web app. Every calendar of a
TimeTree account can be added to Home Assistant and appears there as a regular
calendar entity, so events can be shown on dashboards, used in automations and
scripts, and created, edited or deleted from Home Assistant.

The integration can also mirror TimeTree events into another calendar entity,
for example a Google Calendar. Synchronisation can run in one direction or both,
and changes that would otherwise overwrite data are queued as conflicts instead
of being applied silently.

## Requirements

- Home Assistant 2026.12 or newer.
- A TimeTree account that signs in with email address and password.
- Internet access. TimeTree is a cloud service.

`curl_cffi` and `python-dateutil` are installed automatically as integration
requirements. Reading works without `curl_cffi`; writing may be rejected by
TimeTree's anti-bot layer when it is missing.

## Installation

<!-- ha-marketplace:exclude-start -->

### Home Assistant Marketplace

1. Go to **Settings > Marketplace**.
2. Select **Add from link** in the upper right corner.
3. Enter `https://github.com/acdcnow/Timetree-Import-for-Home-Assistant` and
   select **Add**.
4. Open the repository entry and install **TimeTree Calendar**.
5. Restart Home Assistant.

### Manual installation

1. Download the latest release.
2. Copy the `custom_components/timetree` folder into your configuration
   directory, so that it ends up in `config/custom_components/timetree`.
3. Restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

## Updating

Update the integration the same way it was installed: through the Marketplace or
by replacing the `custom_components/timetree` folder. Restart Home Assistant
afterwards. Config entries, options and the synchronisation store survive the
update; no entry has to be recreated.

Release notes for every version are in [CHANGELOG.md](CHANGELOG.md).

## Configuration

1. Go to **Settings > Devices & services**.
2. Select **Add integration** and search for **TimeTree Calendar**.
3. Enter the email address and password of your TimeTree account.
4. Select the calendars that should be added to Home Assistant.

Each selected calendar becomes a device with a calendar entity. The account is
added as a separate service device, and the calendar devices are linked to it.

### Options

Open **Settings > Devices & services**, select **Configure** on the TimeTree
Calendar entry. The options are grouped in a menu:

| Menu | Options |
| --- | --- |
| Calendars | Add or remove calendars. Entities of removed calendars are deleted. |
| Polling and events | Poll interval (5 to 1440 minutes, default 60), include birthdays, include event comments, add labels and attendees to the description |
| Export to another calendar | Enable the export loop, target entity, interval (default 60 minutes), direction, export window (default 7 days in the past and 90 days ahead), attendee filter, label filter, filter combination, dry run, delete removed copies, recreate deleted copies, import unmanaged events |
| Conflict handling | Conflict policy and conflict notifications |

The attendee and label filters are only shown when the corresponding data has
been discovered on the account. Both filters default to including events
without attendees or labels.

## Entities

| Entity | Description |
| --- | --- |
| Calendar | One `calendar` entity per selected TimeTree calendar. Supports `calendar.create_event`, `calendar.update_event` and `calendar.delete_event`. |
| Last updated | Diagnostic timestamp sensor per calendar. Attributes: `members` and `labels` discovered on that calendar. |
| Sync conflicts | Number of pending conflicts. The `conflicts` attribute lists them. |
| Last export | Timestamp and counters of the last export run. |
| Export status | `ok`, `error` or `not_run`, with the details of the last run. |

Entity IDs are derived from the device and entity names, so they depend on the
account title and on your naming settings.

## Actions

The integration registers the following actions in the `timetree` domain. All of
them accept an optional `config_entry_id` to address a single TimeTree account.

| Action | Response | Description |
| --- | --- | --- |
| `timetree.refresh_now` | Optional | Poll TimeTree immediately instead of waiting for the next interval. |
| `timetree.export_now` | Optional | Run the export loop now. Accepts `dry_run`. |
| `timetree.list_conflicts` | Required | Return every pending conflict with both versions. |
| `timetree.resolve_conflict` | Optional | Resolve one conflict by `conflict_id` and `action`. |
| `timetree.resolve_all_conflicts` | Optional | Apply one `action` to every pending conflict. |
| `timetree.get_event` | Required | Return the stored TimeTree details of one event by `uuid`. |

### Examples

Create an event:

```yaml
action: calendar.create_event
target:
  entity_id: calendar.family
data:
  summary: Family dinner
  description: Pizza night
  location: Home
  start_date_time: "2026-12-31 18:00:00"
  end_date_time: "2026-12-31 20:00:00"
```

To assign a TimeTree label, add a `TimeTree label: <name>` line to the
description. The name is matched case-insensitively against the labels of the
calendar and the line is removed from the TimeTree note. If the line is missing
or the name does not match a label, the event gets the default label.

All-day events use `start_date` and `end_date`. Home Assistant treats the end
date as exclusive, TimeTree stores an inclusive end date, and the integration
converts between the two.

Run the export as a dry run and inspect the report:

```yaml
action: timetree.export_now
data:
  dry_run: true
response_variable: report
```

List pending conflicts and resolve the first one:

```yaml
actions:
  - action: timetree.list_conflicts
    response_variable: pending
  - action: timetree.resolve_conflict
    data:
      conflict_id: "{{ pending.conflicts[0].conflict_id }}"
      action: use_timetree
```

## Events

The integration fires the following events on the Home Assistant event bus.

| Event | Payload |
| --- | --- |
| `timetree_export_completed` | `reason`, `target`, `dry_run`, `started`, `finished`, `created`, `updated`, `deleted`, `imported`, `unchanged`, `conflicts`, `skipped`, `errors`, `ok` |
| `timetree_conflict_detected` | `conflict_id`, `kind`, `summary`, `calendar_id`, `timetree_uuid`, `message` |

## Export and synchronisation

The export loop copies TimeTree events into another calendar entity, for example
a Google Calendar. In one-way mode TimeTree remains the source of truth. In
two-way mode, changes made in the target are written back to TimeTree as well.

- **Matching.** Every exported copy carries a marker at the end of its
  description (`[timetree:<uuid>]`). Source and copy are matched through this
  marker, so renaming or moving an event does not break the link.
- **Export window.** Only events that overlap the configured window are
  exported. Copies outside the window are left untouched.
- **Recurring events.** Recurring series are exported with their `RRULE`, so the
  target calendar expands the occurrences itself.
- **Attendee filter.** Only events with at least one of the selected members are
  exported. A separate switch controls whether events without attendees are
  exported too.
- **Label filter.** Only events with one of the selected TimeTree labels are
  exported. A separate switch controls events without a label.
- **Filter combination.** When both filters are active, `Match all filters (AND)`
  requires both to match, `Match any filter (OR)` requires one of them.
- **Dry run.** `timetree.export_now` with `dry_run: true` reports what would
  change without writing to either calendar. The same behaviour can be enabled
  permanently in the options.
- **Import from the target.** With two-way mode and *Import events that only
  exist in the target*, events that exist only in the target are created in the
  first selected TimeTree calendar.
- **Hashtags.** On import and on two-way updates the target description is
  scanned for `#label` and `#member` hashtags and for `label:`, `tag:` and
  `attendees:` lines. Matches are resolved against the labels and members of the
  calendar and written to the TimeTree event. Auto-generated
  `TimeTree label:` and `TimeTree attendees:` lines are removed before the note
  is stored.

When an event stops matching the filters after it was exported, the copy is
deleted if *Delete exported copies of removed TimeTree events* is enabled.
Otherwise a conflict is queued so that nothing is removed without confirmation.

## Conflicts

A conflict is raised when a change cannot be applied without losing data.

| Kind | Meaning |
| --- | --- |
| `both_changed` | The TimeTree event and its exported copy both changed |
| `target_changed` | Only the exported copy changed, and the policy does not allow an automatic decision |
| `target_removed` | The exported copy was deleted or moved out of the export window |
| `source_removed` | The TimeTree event was deleted or no longer matches the filters, but the copy still exists |

The conflict policy decides what happens automatically:

| Policy | Behaviour |
| --- | --- |
| `manual` | Queue the conflict and wait for a decision. This is the default. |
| `source_wins` | Apply the TimeTree version to the target. |
| `target_wins` | Apply the target version to TimeTree. |
| `newest_wins` | Apply the side with the newer modification timestamp. TimeTree provides one; most calendar targets do not, so ambiguous cases can still end up as conflicts. |

With the `manual` policy, a new conflict creates a persistent notification, the
*Sync conflicts* sensor lists it, and the `timetree_conflict_detected` event
fires.

| Resolution | Effect |
| --- | --- |
| `use_timetree` | Write the TimeTree version to the target, or delete the copy |
| `use_export_target` | Write the target version to TimeTree, or delete the TimeTree event |
| `use_newest` | Pick the side with the newer modification timestamp |
| `skip` | Keep both versions and accept the difference as the new baseline |
| `ignore_forever` | Exclude the event from synchronisation permanently |

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `invalid_auth`, error code `-702` | TimeTree temporarily blocked the sign-in after too many attempts. Wait a few minutes and use **Re-authenticate**. |
| Writes fail with `422` or `failed to api request` | TimeTree's firewall rejected the request. Check that `curl_cffi` is installed (**Settings > Devices & services > TimeTree Calendar > Download diagnostics**, `export.browser_transport`), and that the calendar has an `alias_code` (reload the integration). |
| Events are missing in a month view | Recurrence rules are expanded by the integration. If an event is still missing, enable debug logging and check the log for `Could not expand TimeTree events`. |
| All-day events are one day too long or too short | TimeTree stores an inclusive end date, Home Assistant expects an exclusive one. Report a case where the conversion is wrong, with the event dates from both sides. |
| `Could not reach the TimeTree API` | Check the internet connection and whether TimeTree is reachable. |
| Conflicts keep appearing | Choose a policy that matches your workflow (`source_wins` is the usual choice for a one-way mirror) or resolve them in bulk with `timetree.resolve_all_conflicts`. |

Enable debug logging for the integration:

```yaml
logger:
  default: info
  logs:
    custom_components.timetree: debug
```

Diagnostics (**Settings > Devices & services > TimeTree Calendar > Download
diagnostics**) contain the parsed options, the per-calendar statistics, the sync
store state and the pending conflicts. Credentials, email address and password
are redacted.

## Limitations

- TimeTree is a cloud service. Reading and writing require internet access and
  are subject to TimeTree's rate limits.
- A single occurrence of a recurring event cannot be edited or deleted through
  the API, because TimeTree only stores whole series. Home Assistant returns an
  error in that case instead of changing the series.
- The integration uses an internal API of the TimeTree web app. Changes on the
  TimeTree side can break it.
- The old 1.x series is not supported anymore; existing config entries are
  migrated, but the 1.x code is not part of the 2.x releases.

## Technical notes

The integration uses the following endpoints of the TimeTree web API.

| Purpose | Endpoint |
| --- | --- |
| Sign in | `PUT /api/v1/auth/email/signin` |
| Own user | `GET /api/v1/user` |
| Calendars and members | `GET /api/v1/calendars?since=0` |
| Labels | `GET /api/v1/calendar/{id}/labels` |
| Virtual members | `GET /api/v1/calendars/{id}/virtual_users` |
| Events | `GET /api/v1/calendar/{id}/events/sync` (chunked) |
| Comments | `GET /api/v1/calendar/{id}/event/{uuid}/activities` |
| Create event | `POST /api/v1/calendar/{id}/event` |
| Update event | `PUT /api/v1/calendar/{id}/event/{uuid}` |
| Delete event | `DELETE /api/v1/calendar/{id}/event/{uuid}` |

Write requests need a CSRF token from the event editor page
(`/calendars/{alias_code}/events/new`) and browser-shaped headers. TimeTree's
firewall also fingerprints the TLS client, which is why writes use `curl_cffi`.

The sign in request carries a device uuid, which TimeTree uses to recognise the
client. The uuid and the session cookie are stored together in the sync store
for the account email. On startup the stored session is restored, so restarts
and reloads do not sign in again while TimeTree still accepts it. A new sign in
happens only when there is no stored session or TimeTree rejects it, and it
reuses the same device uuid. TimeTree rejects an expired session either with
HTTP 401 or with HTTP 400 and error code `-493` on the calendar list request;
both trigger the same single re-authentication. The setup and re-authenticate
flows hand their validated session to the config entry, so creating or
re-authenticating an account does not sign in a second time either.

The wiki contains the deeper design documentation:
[documentation home](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki),
[architecture](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Architecture-Design-Document),
[software design](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Software-Design-Document) and
[workflow diagrams](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Workflow-Diagrams).

## Credits

The reverse-engineered TimeTree API handling in
[eoleedi/TimeTree-Exporter](https://github.com/eoleedi/TimeTree-Exporter) is the
foundation of this integration.

Thanks to everyone who reported issues against the 1.x series and to
[ratzepumml](https://github.com/ratzepumml) for the recurring event analysis in
issue #7.

## License

GNU General Public License v3.0 only. See [LICENSE](LICENSE).
