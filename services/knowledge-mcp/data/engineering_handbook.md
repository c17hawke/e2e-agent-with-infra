# Nimbus Robotics — Engineering Handbook

## Tech stack
- Flight controller firmware: Rust on an STM32H7 microcontroller.
- Onboard autonomy: C++17 with ROS 2 (Jazzy) on an NVIDIA Jetson Orin NX.
- Nimbus Cloud backend: Python 3.13 (FastAPI) and Go for the telemetry ingest service.
- Data: PostgreSQL 17 for transactional data, ClickHouse for telemetry, S3-compatible object storage for scan images.
- Frontend: TypeScript + React.

## Development workflow
- Trunk-based development on the `main` branch; feature flags for unfinished work.
- Every pull request needs one approving review; firmware PRs need two.
- CI must pass (unit tests, lint, hardware-in-the-loop smoke test) before merge.

## Release process
- Cloud releases ship daily during the "release train" at 11:00 IST.
- Firmware releases ship monthly, on the first Wednesday, after a 7-day canary on 5% of the fleet.
- Rollback for firmware is automatic if the crash rate exceeds 0.5% in the canary group.

## On-call
- Each team runs a weekly on-call rotation (Monday 10:00 to Monday 10:00).
- Pager: Sev-1 incidents must be acknowledged within 10 minutes.
- On-call engineers receive an allowance of INR 6,000 / EUR 90 per week.

## Incident severity
- Sev-1: drones grounded fleet-wide or customer data at risk.
- Sev-2: a single customer site impacted.
- Sev-3: degraded functionality with a workaround.
