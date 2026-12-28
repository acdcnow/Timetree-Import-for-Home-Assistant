# TimeTree Calendar for Home Assistant

Imports TimeTree calendars into Home Assistant. Every calendar of an account can
be added as its own calendar entity, events can be read, created, edited and
deleted, and an optional export loop mirrors them into another calendar entity
such as Google Calendar.

## Features

- One calendar entity per TimeTree calendar, with support for
  `calendar.create_event`, `calendar.update_event` and `calendar.delete_event`.
- Create events with a TimeTree label by adding a `TimeTree label: <name>` line
  to the description.
- Complete event import: recurring events and their exceptions, all-day events,
  labels, members, location, optional comments and virtual members.
- Stored session cookie and stable device uuid across restarts, with automatic
  renewal when TimeTree rejects the session.
- Export loop to any calendar entity, one-way or two-way, with attendee and
  label filters, dry run, conflict policies and manual conflict resolution.
- Diagnostic sensors for the last update, pending conflicts and the last export.

## Requirements

- Home Assistant 2026.12 or newer.
- A TimeTree account that signs in with email address and password.
- Internet access. TimeTree is a cloud service.

## Installation

1. Go to **Settings > Marketplace**.
2. Select **Add from link** in the upper right corner.
3. Enter `https://github.com/acdcnow/Timetree-Import-for-Home-Assistant` and
   select **Add**.
4. Open the repository entry and install **TimeTree Calendar**.
5. Restart Home Assistant.

Manual installation, configuration, actions, export options and troubleshooting
are described in the [README](README.md).

## Documentation

- [Documentation home](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki)
- [Architecture Design Document](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Architecture-Design-Document)
- [Software Design Document](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Software-Design-Document)
- [Workflow Diagrams](https://github.com/acdcnow/Timetree-Import-for-Home-Assistant/wiki/Workflow-Diagrams)

## License

GNU General Public License v3.0 only. See [LICENSE](LICENSE).
