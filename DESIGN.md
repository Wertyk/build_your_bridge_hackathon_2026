---
name: Countersign
description: Verification of Payee for stablecoin-to-bank supplier payouts
colors:
  ground: "#ffffff"
  surface-muted: "#f4f4f1"
  surface-secondary: "#f1f1ee"
  ink: "#121417"
  ink-muted: "#565a61"
  rule: "#e2e2dc"
  input-stroke: "#cfcfc8"
  signal-yellow: "#ffd21f"
  signal-yellow-wash: "#fff3bf"
  shell: "#121417"
  shell-text: "#f5f5f2"
  success: "#0c7a51"
  warning: "#965800"
  danger: "#c4221a"
  info: "#1d4ed8"
typography:
  display:
    fontFamily: "Archivo Variable, Archivo, sans-serif"
    fontSize: "2.5rem"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.03em"
    fontVariation: "'wdth' 125"
  headline:
    fontFamily: "Archivo Variable, Archivo, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
    fontVariation: "'wdth' 112"
  title:
    fontFamily: "Archivo Variable, Archivo, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Public Sans Variable, Public Sans, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
    fontFeature: "'tnum' 1"
  label:
    fontFamily: "Public Sans Variable, Public Sans, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.33
    fontFeature: "'tnum' 1"
  code:
    fontFamily: "JetBrains Mono Variable, JetBrains Mono, monospace"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: 1.4
rounded:
  sm: "2px"
  md: "4px"
spacing:
  "1": "4px"
  "2": "8px"
  "3": "12px"
  "4": "16px"
  "6": "24px"
  "8": "32px"
  "12": "48px"
components:
  button-primary:
    backgroundColor: "{colors.signal-yellow}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    height: "32px"
    padding: "0 10px"
  button-secondary:
    backgroundColor: "{colors.ground}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    height: "32px"
  verdict-blocked:
    backgroundColor: "{colors.danger}"
    textColor: "{colors.ground}"
    typography: "{typography.display}"
    padding: "12px 16px"
  shell-rail:
    backgroundColor: "{colors.shell}"
    textColor: "{colors.shell-text}"
---

# Design System: Countersign

## Context (participant answers, 2026-12-09)

| Question | Answer |
|---|---|
| Visual reference | **Ramp Bill Pay** — sets the craft bar, not the world |
| Brand of the case giver | **Own brand, Countersign**; Fystack and Gaian brands are not used as a base |
| Tone | **Businesslike** — a treasury tool; trust over spectacle |
| Target device | **Desktop, 1440 px**; at 390 px layouts must stay intact and readable |
| Landing | **Needed** — standalone HTML/CSS by hallmark, built from this file |

## Direction choice

Three directions were built side by side on `/preview` from real shadcn components: **A · Identity manual**
(International Typographic Style identity program), **B · Company seal** (the Vietnamese company seal, con dấu),
**C · Passport page** (passport data page with a machine-readable zone). The impeccable roll ran degraded
(telemetry off, no catalog challengers) and assigned A; Claude's own top candidate was B.

**Chosen: A · Identity manual — выбрано Claude.**
1. Closest to Ramp Bill Pay: a black-and-white working surface, dense table, one signal colour on the action.
2. The main screen reads best: the full-width red *Blocked* field and the two names land in under five seconds,
   and state colours keep their usual meaning (in B the brand red competes with danger and *blocked* turns black).
3. No ban-list violations; the impeccable detector is clean at 1440 and 390 px.

Raises taken from the directions that lost (discipline, not costume):
- **From C, the record line:** every payment passport closes with one copyable reference line (order id, hashes,
  amount) set in the code face — the bookkeeper's machine-readable zone, without passport styling.
- **From B, the mark of a person:** each approval shows *who* countersigned and *when* as a signed mark next to the
  batch, never as an anonymous counter.

## Overview

**Creative North Star: "The identity manual of a careful bank."**

Countersign looks like a well-run corporate identity program applied to a payments desk: flush-left grotesk type
on a strict grid, a white working ground, a black navigation rail, and one signal yellow reserved for the action
a treasurer takes. Density is high and calm, like Ramp Bill Pay: tables first, chrome last. Colour does jobs —
the rail, the primary action, selection, and state — and nowhere else.

Light theme only. Physical scene: a treasurer at a desk in a daylit office in Ho Chi Minh City or Manila, reviewing
supplier payouts on a laptop between meetings.

**Key Characteristics:**
- Black rail, white ground, signal yellow for the one primary action per view.
- Archivo (expanded widths) for the voice of decisions; Public Sans for everything read.
- Tabular figures everywhere money or time appears; amounts read `18,450,000 VND`.
- The verdict is a colour field, not a toast.

## Colors

One dominant system: ink black and white, with a single signal yellow; state colours sit on top only where they
carry meaning.

### Primary
- **Signal Yellow** (#ffd21f): the primary action of a view (Approve batch, Start payout) and the current
  navigation item. Text on it is always Ink. Never used for state.
- **Signal Yellow Wash** (#fff3bf): text selection and the selected table row.

### Neutral
- **Ground** (#ffffff): working surface.
- **Surface Muted** (#f4f4f1) / **Surface Secondary** (#f1f1ee): table header band, secondary buttons, quiet panels.
- **Ink** (#121417): text, icons, focus ring.
- **Ink Muted** (#565a61): secondary text (6.4:1 on Ground).
- **Rule** (#e2e2dc): dividers and table lines. **Input Stroke** (#cfcfc8): field borders.
- **Shell** (#121417) with **Shell Text** (#f5f5f2): the navigation rail.

### State
- **Success** (#0c7a51): Match, Stellar confirmed, Gaian completed.
- **Warning** (#965800): Close match, quote about to expire, waiting for approval.
- **Danger** (#c4221a): No match, Details changed, Duplicate, failed steps, the Blocked verdict field.
- **Info** (#1d4ed8): New payee, informational notes, links in running text.

### Named Rules
**The One Signal Rule.** Signal Yellow marks at most one action per view. If two things look primary, one is wrong.
**The Meaning-Only Rule.** State colours never decorate; a red or green element always answers "what happened?".

## Typography

**Display Font:** Archivo Variable (fallback: sans-serif), OFL — width axis 112–125 for headlines and the verdict.
**Body Font:** Public Sans Variable (fallback: sans-serif), OFL.
**Label/Mono Font:** JetBrains Mono Variable, OFL — only for codes: hashes, memos, order ids, invoice numbers.
All three carry Vietnamese glyphs (Ầ, Ị, Đ): supplier and bank names render without fallbacks.

**Character:** a confident expanded grotesk that sounds like a decision, over a neutral reading grotesk.

### Hierarchy
- **Display** (800, 2.5rem, lh 1, wdth 125): the verdict word (*Blocked*, *Paid*) and nothing else.
- **Headline** (700, 1.5rem, lh 1.15, wdth 112): page titles.
- **Title** (600, 1.125rem, lh 1.3): section and panel titles, names in the verdict comparison (1.25rem).
- **Body** (400, 0.875rem, lh 1.5, max 70ch): running text, table cells.
- **Label** (500, 0.75rem): field labels, column heads, meta rows. Floor: 11px for any functional text.

### Named Rules
**The Code-Is-Code Rule.** Monospace only for strings a machine produced or will read back.
**The Money Rule.** Amounts: tabular figures, thousands separators, ISO code after the number
(`18,450,000 VND`, `42,800.00 PHP`, `1,234.5600000 USDC` only where 7 decimals matter); right-aligned in tables.

## Layout

Desktop grid at 1440 px: a 232 px black rail on the left, a work area with 24 px gutters and a 12-column grid.
Lists are tables; detail opens in a right panel (~480 px) beside the list, not in a modal. Spacing scale
4/8/12/16/24/32/48; more space above a heading than below it. Table rows 40 px. At 390 px the rail collapses to a
top bar, tables reflow into stacked rows (supplier, amount, check on one block) — never a horizontally clipped table.

## Elevation & Depth

Flat by default. Depth comes from the black rail, rules, and tinted bands. A single shadow exists for floating
layers (menus, the approval dialog): `0 8px 24px -8px rgb(18 20 23 / 0.25)`.

## Shapes

Small radii (2–4 px), full 1 px borders. No pill buttons, no one-sided accent bars on boxes.

## Components

### Buttons
- **Shape:** 4px radius, 32px high.
- **Primary:** Signal Yellow with Ink text — one per view.
- **Secondary:** Ground with Input Stroke border and Ink text. **Ghost:** text only, for Reject/Cancel.
- **Focus:** 2px Ink ring with 2px offset. Disabled at 50% with no hover.

### Check badges (the outcome of verification)
- Text + icon, always both (never colour alone): Match (CircleCheck, Success), Close match (CircleDot, Warning),
  No match (CircleX, Danger), New payee (UserPlus, Info), Details changed (ShieldAlert, Danger),
  Duplicate (Copy, Danger). 24px high, 4px radius, 9% tint fill and 35% tint border of the state colour.

### Tables
- Header in Label style on Surface Muted; 40px rows; Rule dividers; numeric columns right-aligned; selected row in
  Signal Yellow Wash. Long names truncate with a title; the check column never truncates.

### Inputs / Fields
- 1px Input Stroke, 4px radius, Ground fill; focus = Ink ring; error = Danger border plus a message that names the
  problem and the fix.

### Navigation
- Black rail with Shell Text; current item filled with Signal Yellow and Ink text; icons from lucide at 16px.

### Signature moment — the Blocked verdict
The one WOW of the product, on the main step of the demo: a full-width Danger field with **Blocked** in Display,
and one sentence in plain words: *The bank says this account belongs to TRAN THI BICH.* Below it the two names on a
shared baseline — *On the invoice* / *At the bank* — then the facts (registered account vs the account in this QR,
amount). Text injected into the PDF is shown and marked *ignored*. Character-level highlighting is used only when
the names are close (similarity ≥ 80); unrelated names are marked whole, so a fraud never reads like a typo.
The field appears with one short reveal (≤ 240 ms ease-out) and none at all under `prefers-reduced-motion`.

### Payment passport record line
The passport ends with one copyable line in the code face: order id, both transaction hashes, amount and status.

## Do's and Don'ts

### Do:
- **Do** keep Signal Yellow on one action per view.
- **Do** show every state as text + icon, with the state colour as reinforcement.
- **Do** show steps that take longer than ~2 s as named stages (treasury → vault → quote → XDR check → Horizon →
  Gaian), never as a bare spinner.
- **Do** put raw API answers, XDR and JSON behind a *Details* disclosure.
- **Do** label replayed or sandbox data as such on screen.

### Don't (ban list):
- **Don't** use gradient text.
- **Don't** use purple-to-blue gradients.
- **Don't** use neon or glow on dark backgrounds.
- **Don't** nest cards inside cards.
- **Don't** lay a page out as a grid of identical cards.
- **Don't** put an icon in a coloured square above every heading.
- **Don't** use emoji in place of icons.
- **Don't** use Inter or Space Grotesk as the display face.
- **Don't** place a row of identical KPI cards above the table.
- **Don't** show an endless spinner without stages on the payout.
- **Don't** show API answers, XDR or JSON raw on the user's screen.
- **Don't** convey a status by colour alone.
- **Don't** use a dropzone with a cloud for invoice upload.
- **Don't** put a kicker or eyebrow label above a heading.
