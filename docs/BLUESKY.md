# Blue sky: reading beside writing

A longer-term direction for DataPoints and Composer. Not scheduled: the
small changes in [UI-LANGUAGE.md](UI-LANGUAGE.md) come first. This file
replaces the four-pane "one desk, two modes" plan, kept as
[BLUESKY_OLD.md](BLUESKY_OLD.md). The "Blue sky" tab of
[ui-language-mockups.html](ui-language-mockups.html) shows this plan.

## The problem

An article is read in DataPoints, sent to Composer, and quoted there. The
handoff is the friction: the quote loses its place in the article, and the
reader and the draft are never on screen together. Everything below serves
that, or stays out of its way.

## The idea

Stock Mac chrome, and character in three places only:

1. **The type.** SF for all chrome. One reading face, chosen by the user,
   for article and draft bodies, set at 60 to 70 characters a line.
2. **The publishers' own marks.** Favicons on feeds, list rows, story
   sources and citations. The colour in the window comes from the content.
3. **One signature interaction.** A quote travels from an article into a
   draft and keeps its citation.

The two apps stay two apps. They share tokens and components through
`DPUI`, not a shell. Nothing here should look like a generic AI app; the
test for any new surface is whether Mail, Notes, Xcode or NetNewsWire
already has it.

## Elements

- **Quote to Draft.** Select text in the reader, then drag it onto the
  draft, or choose Article > Quote to Draft (a chord, and the same item in
  the context menu). It lands as a blockquote with a citation that links
  back to the article and shows the publisher's favicon. Note and Ask on a
  selection are menu and context-menu items too. No floating selection
  toolbar.
- **The draft is a document.** It opens in its own window
  (`WindowGroup(for:)`, so reopening a draft surfaces its window), which
  macOS can tile beside the reader. A trailing Draft pane is the in-window
  option. Either one hides completely when closed.
- **Layout presets, not modes.** View > Reading Layout, Quoting Layout,
  Writing Layout. Quoting puts Reader and Draft at equal width. Chords are
  ⌥⌘1, ⌥⌘2, ⌥⌘3, because DataPoints already uses ⌘1 to ⌘3. Every pane also
  keeps its own toggle in the toolbar's `.navigation` group and the View
  menu, and its visibility is remembered per window (`@SceneStorage`).
- **Focus.** The active pane is always visible, and Tab moves between
  panes. The vim-style keys drive the pane that has focus.
- **An inspector for Summary, Related and Ask.** `.inspector` on the
  trailing edge, toggled with `sidebar.right` and a chord. It replaces
  neither the summary's full-width reading view nor per-article Ask
  history; it is a second place to see them beside the text. Narrow
  windows simply don't show it.
- **Story groups as threads.** One row with a source count and a
  disclosure chevron, as Mail shows a conversation. The row shows the lead
  article's real headline, not the generated `label`. Grouping is a View
  option and is off by default; the list stays chronological.
- **A toolbar of verbs.** Refresh, Next Unread, Summarize, Quote or Send,
  Share, and trailing `.searchable`. The window title is the feed or draft
  name; the subtitle is status. Backend health stays in the sidebar footer.
- **Search and Ask stay separate.** ⌘F searches through `.searchable`.
  Ask has its own field. ⌘K adds a link in the draft. Quick Open keeps its
  chord. There is no command bar; Help-menu search already finds every
  menu command.
- **Draft status bar.** Words, sources, saved state, and Style / Facts
  verdicts on `StatusTone`, each with a symbol and text.
- **Themes on the page and the list.** The seven palettes apply to the
  article, the draft and the article list. Window chrome (title bar,
  toolbar, sidebar, Settings) stays system and follows the user's accent
  colour, which also keeps both apps ready for Liquid Glass when their
  targets reach macOS 26.
- **No AI badge.** Each feature has the SF Symbol for what it does
  (the table is in UI-LANGUAGE.md, principle 6). Where a surface must say
  that text came from a model, it uses a quiet "Generated" text badge.
- **Dense by default.** Compact rows with favicon, unread mark and date
  aligned in columns. Rows, never cards.

## What this plan drops

From [BLUESKY_OLD.md](BLUESKY_OLD.md): spines, the flow breadcrumb, the ⌘K
search-or-ask bar, margin cards, story cards, Read and Write modes, themes
on window chrome, the sparkle as an AI mark, and the shared four-pane shell. Each broke a rule in
[MACUX.md](MACUX.md) or a principle in UI-LANGUAGE.md, or made the apps
look like every other AI tool.

## Open questions

- Where do the web apps stand? Drag between windows doesn't carry over;
  the menu command and the citation format do.
- Chords for Quote to Draft and the inspector, checked against each app's
  shortcut table.
- Which reading faces to offer, and whether the two apps share the choice.

## Path from the small changes

1. Quote to Draft as a menu command in DataPoints, appending a cited
   blockquote to Composer's current draft. No new pane. **Built**
   (Reader > Quote to Draft, ⇧⌘', and the article's context menu). The
   passage travels as a `composer://quote` link between the two Mac apps,
   not through Composer's API: drafts are written only by the Composer on
   the Mac, and its cloud copy, the one DataPoints' backend can reach,
   refuses draft writes. DataPoints only appends; it does not edit drafts.
2. Citations in Composer's draft: favicon, source, link back to the
   article. Drag and drop of a selection onto a draft. **Built**, with
   two limits. The favicon is in the draft's Sources list, not inline in
   the text: the draft body is Markdown and has nowhere to keep an image
   that isn't content. A dragged quote is cited in the text but not added
   to Sources; the menu command adds it.
3. The draft in its own window; then the trailing Draft pane and the three
   layout presets. **Built.** Composer: File > New Draft Window (⇧⌘N) and
   Open Draft in Window (⌥⌘O); a quote goes to the frontmost draft window,
   else the draft pane. View > Reading, Quoting, Writing Layout (⌥⌘1 to
   ⌥⌘3) in both apps. Limits: the presets show and hide panes but don't
   set equal widths yet (that needs a `DPUI` release), DataPoints has no
   draft pane of its own (Quoting and Writing ask Composer for its draft
   window), and one draft can still be open in the Drafts tab and a window
   at once.
4. The inspector for Summary, Related and Ask. **Built** in DataPoints
   (View > Show Inspector, ⌥⌘I, and a `sidebar.right` toolbar button).
5. Story groups as threads, behind the View option. **Built** in
   DataPoints (View > Group by Story, ⌃⌘G, off by default). Groups cover
   the last 48 hours, which is what the backend detects.
6. Toolbar verbs, favicons and the density pass, in both apps. **Built.**
   DataPoints: Refresh and Next Unread on the list toolbar, Summarize and
   Quote to Draft on the reader's; rows are unread mark, favicon, title
   with a trailing date. Composer: the same row in the Library, favicons
   on Ask citations, Share beside Summarize. Not done: the window title
   as draft name with status as subtitle in Composer's main window, and
   the web apps.

Every step ships on its own and follows the pre-flight checklist in
MACUX.md: menu bar item, chord, VoiceOver label, Tab order.
