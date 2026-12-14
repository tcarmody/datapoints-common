# Shared UI language: DataPoints and Composer

One UI/UX language for the DataPoints Mac app (`tcarmody/macreader`) and
Composer (`tcarmody/composer`, Mac and web). Read this with
[MACUX.md](MACUX.md), which holds the platform rules; this file holds the
patterns both apps share and the plan to get there.

Interactive mockups: [ui-language-mockups.html](ui-language-mockups.html)
(open it in a browser; each board has a Current / Proposed toggle). The
longer-term redesign is in [BLUESKY.md](BLUESKY.md).

## Where the apps differed (Dec 2026)

| Surface | DataPoints | Composer |
|---|---|---|
| Navigation | Source-list sidebar | Segmented mode picker in the toolbar, no sidebar |
| Panes | Sidebar → list → reader | List → detail per mode, optional Draft panel on the right |
| List row | Unread dot, title, source · time, glyphs, preview (`ReaderRow`) | Title with date on the right, author, summary |
| Detail | Segmented Content / Summary / Related / Chat, header, end-of-article Actions | Header, inline action row; draft tools are six toolbar buttons |
| Status | Bottom status bar; server status in sidebar footer | Health badge in toolbar; stale banner on `StatusTone` |
| AI words | Summarize, Find Related, Chat | Summarize, Assist, Ask |
| Text size | Reader size in Settings, separate Reader Mode size | Per-pane, ⌘= ⌘− ⌘0 |
| Themes | 7 palettes, reader surface only | Same 7 palettes, reading and list, and the whole app's light/dark appearance and accent |
| Tokens | Ad-hoc padding | `Spacing` scale and `StatusTone` |

## Principles

1. **The sidebar is the map.** Both apps navigate from a source list.
   Modes, folders and saved views live there, never in a toolbar picker.
2. **One row, everywhere.** Article, item, note and draft rows share one
   anatomy: state marker, title, meta line (origin · time), trailing
   glyphs, preview governed by `ListDensity`.
3. **One detail header.** Source label in accent, title in the reading
   typeface, one meta line.
4. **Actions live in three places only.** Toolbar, menu bar, end-of-item
   footer. Never an in-content button strip.
5. **Status is quiet and at the bottom.** A status bar per reading or
   writing pane; backend health in the sidebar footer; banners use
   `StatusTone`.
6. **One vocabulary.** Summarize (makes a summary), Assist (rewrites
   selected text), Ask (every conversation), Related, Send to Composer.
   There is no AI mark: no `sparkles`, no wand. Each feature has the
   SF Symbol for what it does, and the web apps use the nearest match:

   | Feature | SF Symbol |
   |---|---|
   | Summarize, summaries | `text.line.3.summary` (macOS 26 and later; `list.bullet.rectangle` before that) |
   | Fact-check | `checkmark.seal` |
   | Ask | `bubble.left.and.text.bubble.right` |
   | Related | `link` |
   | Style check | `textformat.abc` |

   Where a surface must say that text came from a model, it says so in
   words with a quiet "Generated" badge, not a glyph.
7. **Tokens come from one place.** `Spacing`, `StatusTone`, `AppTheme`
   and `ListDensity` are defined once; both apps use the same values.

## The small changes

### DataPoints
- D1. Reader tab "Chat" is renamed "Ask".
- D2. Articles already sent to Composer show a paperplane glyph in the row;
  sending shows a confirmation with "Open in Composer".
- D3. Per-pane text size (⌘= ⌘− ⌘0), Composer's model.
- D4. Offline and reconnecting banners use `StatusTone.caution`.
- D5. Quieter sidebar: monochrome glyphs, one badge style for counts;
  color only for state (unread).
- D6. Article themes reach the article list and the bars around the
  reader, as in Composer. They never change window chrome: the title bar,
  toolbar, sidebar and Settings keep the system appearance and the user's
  accent colour, in both apps.
- D7. Ad-hoc paddings move to the `Spacing` scale.

### Composer
- C1. A source-list sidebar replaces the toolbar mode picker: Library,
  Archived, Collections (by name), Notes, Drafts, Ask, with count badges.
- C2. Library rows use the shared row anatomy.
- C3. Item detail uses the shared header; the inline action row moves to
  the toolbar and an end-of-item Actions footer.
- C4. Backend health moves to the sidebar footer.
- C5. Draft tools: Assist stays; Ready, Fact-check and Style share one
  Check menu; History and Export move under the ⋯ menu. Results show in
  a status bar under the draft.
- C6. Composer web swaps its text-link header for the same sidebar.

### Shared
- S1. Lift `Spacing`, `StatusTone`, `AppTheme` and `ListDensity` into one
  shared Swift source (and a CSS token file for the web apps), so the two
  copies can't drift.
  The Swift half is the `DPUI` package in this repo (`swift/Sources/DPUI`);
  `AppTheme` became `ThemePalette`, which each app's theme type reads its
  colors from. The CSS token file for the web apps is still to do.
