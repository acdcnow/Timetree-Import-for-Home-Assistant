# TimeTree Calendar for Home Assistant

Imports TimeTree calendars into Home Assistant. Every calendar of an account can
be added as its own calendar entity, events can be read and written, and an
optional export loop mirrors them into another calendar entity such as Google
Calendar.

## Features

- One calendar entity per TimeTree calendar, with support for
  `calendar.create_event`, `calendar.update_event` and `calendar.delete_event`.
- Complete event import: recurring events and their exceptions, all-day events,
  labels, members, location and optional comments.
- Optional label and member lines in the event description, and virtual members
  without a TimeTree account.
- Export loop to any calendar entity, one-way or two-way, with attendee and
  label filters, dry run, conflict policies and manual conflict resolution.
- Diagnostic sensors for the last update, pending conflicts and the last export.

## Installation

Home Assistant 2026.11 and later: go to **Settings > Marketplace**, select
**Add from link**, add
`https://github.com/acdcnow/Timetree-Import-for-Home-Assistant`, install
**TimeTree Calendar** and restart Home Assistant.

Home Assistant 2026.9 and 2026.10: add the repository to HACS as an integration,
install **TimeTree Calendar** and restart Home Assistant.

The integration requires Home Assistant 2026.9 or newer. Configuration, actions,
export options and troubleshooting are described in the [README](README.md).

## Documentation

- [Documentation home](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki)
- [Architecture Design Document](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Architecture-Design-Document)
- [Software Design Document](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Software-Design-Document)
- [Workflow Diagrams](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Workflow-Diagrams)

## License

GNU General Public License v3.0 only. See [LICENSE](LICENSE).