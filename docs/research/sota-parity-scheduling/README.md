# Scheduling

## Question
Which cron parsing library and misfire semantics should FlowForge use for M1 scheduling?

## Sources (archived paths)
- docs/research/sota-parity/sources/ (see INDEX.md)

## Decisions (link decisions.md IDs)
- S-03: croniter for cron parsing
- S-08, S-02: misfire semantics
- S-09: DST handling

## Rejected options
- APScheduler: heavier dependency, less control over misfire policy.
