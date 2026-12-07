# Manual screen-reader pass checklist (U17)

Status: **not run**. The sota-parity plan explicitly leaves the human
screen-reader row unrun, so no pass is claimed here. This checklist is the
exact protocol a tester follows; automation (axe plus ARIA prerequisites)
covers only the machine-checkable subset.

## Environment record

Tester name, date, OS version, browser version, screen reader and version,
and build commit must be recorded for each row.

| View | Steps | Expected announcement | SC | Result |
|---|---|---|---|---|
| Dashboard overview | NVDA+D browse mode, then F7 Elements List | Exactly one `main` landmark, one table with caption "Workflow overview, last 24 hours", column headers "Metric" and "Value" announced with row position | 1.3.1, 4.1.2 | pending |
| Instances list | Tab from skip link through topbar | Skip link is first focusable; Theme button announced before nav links; current page link announces "current" | 2.4.1, 4.1.2 | pending |
| Instance detail | VO+U Rotor, Landmarks | Main landmark, headings in h1 to h3 order, no heading skipped | 1.3.1, 2.4.6 | pending |
| Human tasks | Focus Status and Scope selects | Both controls announce their visible labels and current values; live region announces task count after load | 4.1.2 | pending |
| Audit log | Browse table with arrow keys | Caption "Audit events" and `scope="col"` headers announced for each row | 1.3.1 | pending |
| Designer canvas | Tab into node palette, press Enter on State | Button announces "State"; canvas nodes announce state name and kind; Delete removes selected node and announces confirmation | 2.1.1, 4.1.2 | pending |
| JTBD editor | Select a job, open metadata panel | Selected job announces its title; each form field announces label and required state; validation issues announce severity and text | 3.3.1, 4.1.2 | pending |
| Mobile inbox | VoiceOver swipe through task list | Each task announces title, state and assignee; Claim and Complete announce button roles; sync status announces in live region | 4.1.2 | pending |

## Signoff rule

A row becomes `pass` only after a named human fills the environment record
and observed announcement. `pending` rows are not results. Any failure
becomes an audit finding with a regression test before the row can pass.

Sources: [WCAG 2.2](../research/scaffolded-capabilities/sources/wcag-22.md).
