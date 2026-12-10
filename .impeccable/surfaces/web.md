---
version: 1
slug: "web"
primary_target: "web"
related_targets: []
---

# Surface brief: Countersign app (countersign/web)

Scope: the treasury app — inbox, verdict, batch approval, payout timeline, payment passport. Mode: Operate.
Audience: treasurer and second approver of a small company paying suppliers in VN/PH from a USDC treasury; judges via the read-only demo.
Task: approve and send supplier payouts without paying a fraudster. Proof/content: verification engine outcomes, Stellar hashes, Gaian order status, Reflector rate.
Constraints: desktop 1440 first, intact at 390; data only from the API or recorded real runs; status as text + icon.
Memorable moment: the Blocked verdict on a swapped account (DESIGN.md, Signature moment).

## Direction contract

THESIS: The bank's word beats the invoice's word, shown as a decision in an identity-manual voice; refuses the indigo fintech dashboard with KPI tiles and toast alerts.
OWN-WORLD: White ground, ink black type and black rail, one signal yellow (#ffd21f) for the single primary action, state colours only for meaning; Archivo expanded for decisions, Public Sans for reading, JetBrains Mono for codes; 4px radii, 1px rules, no shadows at rest.
STORY: The treasurer sees which invoices are safe, sees at once that one is blocked because the bank names someone else, approves the rest with the right number of approvers, watches the payout pass each stage, and hands the bookkeeper a passport.
FIRST VIEWPORT: Black rail left (Inbox current, in yellow); work area: page title and the invoice table with check badges; the selected blocked invoice opens a right panel whose top is the full-width red Blocked field and the two names; Approve batch (yellow) sits top-right of the table.
FORM: Identity manual (International Typographic Style identity program), candidate 6 of 7 in Claude's grounded list; seed:50dd94772db38197 (degraded roll: telemetry off, no challengers).
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
