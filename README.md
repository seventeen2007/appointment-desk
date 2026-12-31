# Appointment Desk

A dependency-free, local appointment planner for a one-person business or a single shared resource (consulting desk, workshop room, personal service calendar). Independent portfolio project, not client work. All screenshots and demo records are synthetic.

Genuine desktop and mobile dashboard screenshots are included in the complete portfolio ZIP supplied separately, not in this text-source repository.

## Features

- Create services with duration, archive without losing historical bookings.
- Check available times in five-minute increments, then book a slot. Overlap checks run in the same SQLite write transaction as the insert or update.
- Reschedule without losing duration, reject conflicting or stale updates, record completion, cancellation or no-show. Cancellation releases the slot; completed/no-show records preserve its history.
- Daily summary, occupancy, client/service search, status filter and CSV export. Export excludes contact and notes and guards spreadsheet formula prefixes.
- Appointment audit history; responsive server-rendered interface; no scripts or external assets.
- Local-only HTTP binding, host/origin checks, random form CSRF token, input bounds, parameterized SQL, escaped HTML and restrictive response headers.

## Run

Requirements: Python 3.10+ (standard library only). From the cloned or extracted repository:

```sh
python -m appointment_desk init
python -m appointment_desk serve
```

Open **http://127.0.0.1:8766** on the same device. Add a service in the **Services** tab, select **New appointment**, check availability and save. Stop the server with Ctrl+C.

For an independent synthetic demo, use a new database path:

```sh
python -m appointment_desk --db sample.db demo
python -m appointment_desk --db sample.db serve
```

Demo creates three services and five appointments across today and tomorrow. Four appointments appear on the current day; the remaining one is tomorrow. The demo refuses an existing path rather than overwriting it. No personal data, accounts, fees or tokens.

## Walkthrough

1. Select a date and service. Click **Check availability**, choose an available time, and click **Book appointment**. Availability is rechecked transactionally when you save.
2. Select **Open** from the schedule. Reschedule to a valid unoccupied time or close the booking as completed, no-show or cancelled. Outcomes are final in this version.
3. Inspect activity history or use **Export CSV** to export appointments matching the filters (up to 1,000 rows). Leave the date filter blank to search all days.

Booking, appointment history and mobile schedule screenshots are available in the complete portfolio ZIP.

## Architecture

```text
Browser (server-rendered HTML + CSS)
  -> loopback HTTP server / CSRF form validation
  -> typed Store methods
  -> BEGIN IMMEDIATE transaction / overlap check
  -> SQLite: services, appointments, audit
```

Time is represented as integer minutes since midnight and a local ISO date, not a UTC schedule. Slots are half-open intervals: 09:00–09:30 may be followed immediately by 09:30–10:00. An interval overlaps if its start is before a stored end and its end is after a stored start. SQLite serializes writer transactions; optimistic versions reject stale edit forms.

The data file is local and unencrypted. Stop the server before backing it up or copying it. Do not share production databases.

## Tests

```sh
python -m unittest discover -s tests -v
```

17 automated tests exercise the real CLI, slot boundaries, 12 concurrent competing bookings, transactional rescheduling, stale versions, cancellations, archive behavior, input validation, persistence, HTTP flows, CSRF/Origin/Host checks, HTML escaping, and CSV safety. Actual browser smoke testing on Chromium: 1440px desktop and 390px mobile, booking → rescheduling → cancellation → CSV download. All passed on Linux/Python 3.12.

## Scope and limits

One local calendar; fixed operating hours 09:00–18:00 every day; local wall-clock times; no time-zone conversion, recurring appointments, customer self-booking portal, payments, or message reminders. No user accounts or network deployment: the server refuses non-loopback Host and binds 127.0.0.1. Anyone with access to the local device and process can access its data; the CSRF token is not a login. Do not expose this server with a tunnel, public host, or reverse proxy. Public/multi-user operation needs a separate security architecture. Physical Android, Windows and macOS testing not performed. This is a working local portfolio demo, not a production SLA or independently audited product.

Developed as an independent portfolio project with tool assistance and fictional data; no client work or measured business outcomes are claimed.
