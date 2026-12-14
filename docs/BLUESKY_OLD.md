# Blue sky (superseded): one desk, two modes

> Superseded by [BLUESKY.md](BLUESKY.md) on 14 December 2026. Kept for its
> reasoning. The "Blue sky" tab of the mockups now shows the new plan; the
> mockup this file describes is in the git history of
> `ui-language-mockups.html`. Don't build from this file.

A longer-term redesign for DataPoints and Composer. Not scheduled: the
small changes in [UI-LANGUAGE.md](UI-LANGUAGE.md) come first and move both
apps toward it. See the "Blue sky" tab of
[ui-language-mockups.html](ui-language-mockups.html), which has a Read /
Write mode switch and a theme switch.

## The idea

Both apps become the same four-pane shell, always in this order, left to
right:

**Sources › Stream › Reader › Draft**

- **DataPoints opens it in Read mode**: Sources, Stream and Reader are
  wide; Draft is folded.
- **Composer opens it in Write mode**: Sources is folded; Stream shows the
  clips for the current collection; Reader is narrow; Draft is wide.
- The mode only decides which panes are wide. Toolbar, panes, rows,
  headers and tokens are identical.

## Elements

- **Spines.** A pane you aren't using folds to a 44pt labelled strip with
  its count (for example "Draft · Agents week · 412 words") instead of
  disappearing. Click to unfold. The left-to-right order never changes.
- **Flow breadcrumb.** The toolbar shows Sources › Stream › Read › Write,
  with the panes in use emphasized.
- **One command bar.** ⌘K searches, or asks about whatever is open. It
  replaces DataPoints' Chat tab and Composer's Ask mode as entry points.
- **Stories first.** The stream leads with story groups (`story_groups`
  already exists in the backend), each a card listing its sources, then
  single articles.
- **Margin, not tabs.** In Read mode the reader shows Summary and Related
  in a right margin beside the text instead of behind segmented tabs.
- **Quotes carry their source.** Select text in the reader, choose Quote
  to draft (or Note, or Ask). The quote lands in the draft with a citation
  chip that links back to the article.
- **Draft status bar.** Words, sources, saved state, and Style / Facts
  verdicts on `StatusTone`.
- **Themes everywhere.** All seven palettes (Auto, Manuscript, Noir,
  Ember, Forest, Ocean, Midnight) apply to every pane.

## Open questions

- Two binaries on a shared shell, or one app with two front doors?
  The shell can be built as a shared Swift package first and the question
  answered later.
- Where does Composer's Collections management live when Sources is
  folded in Write mode?
- Spines and the 10-item `@CommandsBuilder` cap: each spine needs a menu
  bar command (View > Show Draft, etc.), per MACUX.md.

## Path from the small changes

1. Composer gets a sidebar and the shared row/header (UI-LANGUAGE.md C1–C3).
   After that both apps have the same Sources and Stream panes.
2. DataPoints gets a Draft panel on the right that talks to Composer's
   API (quote to draft). That is the first cross-app pane.
3. Shared shell package in datapoints-common: the four panes, spines,
   toolbar and tokens. Each app adopts it behind a setting.
4. Read / Write modes and the ⌘K bar.
