# dpcommon

Code shared by [DataPoints](https://github.com/tcarmody/macreader),
[Composer](https://github.com/tcarmody/composer), and the style tool (which Composer embeds). The apps stay separate
products in separate repos; this package holds only the code they would
otherwise each keep a copy of.

| Module | What it is | Used by |
|---|---|---|
| `dpcommon.llm` | LLM provider layer: Anthropic (sync + async + streaming), OpenAI, Google, a local Ollama model; structured output | all three |
| `dpcommon.ingest` | The ingest contract: what DataPoints sends to Composer's `/v1/ingest/*` | both apps |
| `dpcommon.fetch` | The SSRF guard: refuse to fetch from private networks, redirects included | both apps |
| `dpcommon.summarize` | The summary prompts, request, and parser | both apps |
| `dpcommon.macbuild` | `dpcommon-macapp`: build, sign and run a SwiftPM Mac app without Xcode | both apps |

Domain code (feeds, articles, drafts, schemas) stays in each app. If something
here ends up used by only one app, move it back.

Shared guidance lives here too: [docs/MACUX.md](docs/MACUX.md) is the Mac UI,
UX, and accessibility guide both Mac apps follow. Each app keeps only its own
decisions. [docs/UI-LANGUAGE.md](docs/UI-LANGUAGE.md) is the shared UI language
the two apps are converging on, with clickable mockups in
[docs/ui-language-mockups.html](docs/ui-language-mockups.html);
[docs/BLUESKY.md](docs/BLUESKY.md) is the longer-term redesign.

## Using it from an app

Both apps pin a tagged release by its GitHub tarball, so installing needs
neither `git` nor credentials (the Docker images have neither):

```toml
[project]
dependencies = ["dpcommon"]          # or "dpcommon[openai,google]"

[tool.uv.sources]
dpcommon = { url = "https://github.com/tcarmody/datapoints-common/archive/refs/tags/v0.1.1.tar.gz" }
```

`uv.lock` records the tarball's hash, so builds are reproducible.

To work on dpcommon and an app together, point the app at your checkout for
the session, without committing it:

```bash
uv add --editable ../datapoints-common   # in the app repo
# ...when done:
git checkout pyproject.toml uv.lock && uv sync
```

## `dpcommon.llm`

```python
from dpcommon.llm import AnthropicProvider, ModelTier, RefusalError, StreamEnd

provider = AnthropicProvider(api_key=key)        # workspace from ANTHROPIC_WORKSPACE_ID
provider.complete(user_prompt="...", model=provider.get_model_for_tier(ModelTier.FAST))
await provider.complete_async(user_prompt="...", system=[...])   # own cache breakpoints
await provider.create_message_async(messages=[...], tools=[...]) # returns the SDK Message
async for item in provider.stream_chat_async(messages=[...]):
    ...  # str deltas, then one StreamEnd
```

Every request goes through `AnthropicProvider.prepare_request`, which applies
what the current models require: thinking off where the model allows it
(`between_tools` on Sonnet 5.5, `disabled` on Haiku 5.5), low effort plus
`max_tokens` headroom on Opus 5.5 (whose thinking can't be turned off),
server-side refusal fallback on Sonnet/Opus 5.5, and no `temperature` /
`top_p` / `top_k` (API version `2026-10-21` rejects them). A refusal that
survives the fallback raises `RefusalError` (a `RuntimeError`).

`OpenAIProvider` and `GoogleProvider` import lazily; install the `openai` /
`google` extras to use them.

### Structured output

`complete_structured` returns one JSON object matching a schema, on Anthropic, Google and Ollama
alike. It's the style tool's model layer, moved here so every app shares one request shape:

```python
from dpcommon.llm import AnthropicProvider, OllamaProvider, StructuredOutputError
from dpcommon.llm.google import GoogleProvider

claude = AnthropicProvider(api_key=key)
data = claude.complete_structured(system=..., user=..., schema=schema, model="opus", effort="high")

gemini = GoogleProvider(api_key=gkey, retries=4)
data = gemini.complete_structured(system=..., user=..., schema=schema, model="carbon")

local = OllamaProvider(model="qwen4:14b", num_ctx=32768)
data = local.complete_structured(system=..., user=..., schema=schema)
```

- Every schema goes out cleaned (`clean_schema`: no length limits, closed objects, which Claude
  requires), and list caps come back applied (`apply_caps`).
- `effort` (Claude) asks the model to think at that effort, in place of the per-model rules that
  turn thinking off; leave it out for cheap single-pass calls. `thinking` (Gemini) does the same.
- `on_usage(model, tokens)` reports each call's tokens, cache reads included.
- A bad answer (out of room, no text, not a JSON object) raises `StructuredOutputError`, with a
  message written for the user. Ollama raises it for network failures too; for Claude and Gemini
  those stay the SDK's own errors.
- `OllamaProvider` needs only the standard library. It sets the context size on every call and
  refuses an answer when the model reports reading far less of the prompt than was sent.

## `dpcommon.summarize`

The article summary DataPoints and Composer both write: the prompts, the request, and the
parser, so the two apps summarize in the same voice.

```python
from dpcommon.summarize import summarize, summarize_async

result = summarize(provider, content, title=title, url=url)   # one request, STANDARD tier
result.headline, result.summary, result.key_points, result.content_type
```

- **Prompts** live in `summarize/prompts.py`: `SYSTEM_PROMPT` (voice and standards),
  `INSTRUCTION_PROMPT` (the task and the JSON it returns), and `CRITIC_PROMPT` (DataPoints'
  second pass on long articles and newsletters). Edit them there; each app picks up a change
  when it bumps dpcommon.
- **House style**: `HOUSE_STYLE` is the sentence-level rules of the Data Points style guide
  (the `style` repository, `guides/`), and sits in both the instructions and the critic prompt.
  A change to one of those rules in the guide is a change here too. Both apps also run the
  style tool's automatic fixes (`batchstyle.autofix`) over each summary, which catches what the
  model misses.
- **On Anthropic** the system prompt and the instructions are separate cache breakpoints, so
  after the first call only the article is billed in full. Other providers get both prompts and
  JSON mode where they support it.
- **`parse_summary`** reads the JSON reply (a code fence around it is fine), then the older
  "Headline: / Summary:" prose, then falls back to the first sentence; `from_json` says which,
  so a caller can refuse a reply that wasn't JSON.
- Content is sent as given, cut at 30,000 characters: strip HTML first.
- DataPoints adds its critic pass, cache, and model choice on top with `request_summary` and
  `parse_summary`.

## `dpcommon.fetch`

The SSRF guard, for any URL a user or a feed supplies:

```python
from dpcommon.fetch import SSRFError, aiohttp_guard, httpx_guard, validate_url

validate_url(url)  # a clear error up front, before anything is fetched

async with aiohttp.ClientSession(**aiohttp_guard()) as session:  # call inside a coroutine
    ...  # every connection and redirect is checked

httpx.AsyncClient(event_hooks={"request": [httpx_guard]}, follow_redirects=True)
```

It blocks private, loopback, link-local, carrier-grade NAT, multicast and reserved addresses,
IPv4 addresses carried inside IPv6 ones, and names like `localhost` and `*.internal`. Checking
only the URL a caller passes in isn't enough, because a public URL can redirect to a private
one: the client guards check every hop. The aiohttp guard checks addresses at connect time, so
DNS rebinding can't slip between the check and the fetch; httpx has no resolver hook, so its
guard resolves the name itself first.

Article extraction (trafilatura and the fallbacks) stays in each app for now: Composer returns
readable HTML and DataPoints feeds its site extractors, so one shared extractor would change
what one of them stores.

## `dpcommon.ingest`

DataPoints builds an `IngestItem`; Composer's routes take `IngestItem` as the
request model. `load_fixtures()` returns example payloads that each app's
tests run through its own side, and `load_schema()` the committed JSON Schema.

Optional fields added within v1, newest last: `briefs` (0.4.0), the newsletter
briefs DataPoints has for the article, each a `length`, `tone`, and `content`.

### Changing the contract

The two services deploy separately, so for a while one runs the old version
and the other the new. Keep both directions working:

1. **Add, don't change.** A new optional field is fine within v1: older
   receivers ignore unknown fields (`extra="ignore"`), and older senders just
   don't send it. Renaming, removing or retyping a field, or making one
   required, needs a new version.
2. **A new version is a new model.** Add `IngestItemV2` with
   `schema_version: Literal[2]`, point `IngestItem` at it, and have the
   receiver accept both: a union discriminated on `schema_version`, treating
   a missing value as 1.
3. **Deploy the receiver first.** Composer (accepting both versions), then
   DataPoints (sending the new one).
4. Regenerate the schema with `python -m dpcommon.ingest`, add a fixture for
   the new shape, and release.

`test_committed_schema_matches_models` fails until the schema is regenerated,
so a contract change can't ship by accident.

## `DPUI` (Swift)

The UI tokens both Mac apps share (docs/UI-LANGUAGE.md, S1), which Reader on iOS uses too
(the package builds for macOS 14 and iOS 17): `Spacing`,
`StatusTone`, `ListDensity`, `ThemePalette` (the seven reading palettes) and
the per-pane text scale (`FontScaleSteps`, `\.paneFontScale`,
`Font.TextStyle.macPointSize`), and `rememberSplitLayout(_:)`, which saves the
pane widths of the split view a pane sits in when you drag a divider and puts
them back at launch (on iOS, where split views size their own columns, it does nothing). The
Auto palette follows the system's colors on each platform. `TypeTheme` names the pairings of a headline face and an article-text face that Reader offers (Front Page, the default, then Bulletin, Wire, Standard, Metro and Paperback). It also bundles six faces macOS and iOS don't ship,
EB Garamond, Courier Prime, Libre Franklin, Newsreader, Schibsted Grotesk and Literata (SIL Open Font License, licences beside them in
`swift/Sources/DPUI/Fonts`): call `BundledFont.registerAll()` once at launch,
then use them by family name; a WKWebView, which can't see fonts registered in
the app, gets them from `BundledFont.fontFaceCSS(for:)`. `dpcommon-macapp`
copies SwiftPM resource bundles such as DPUI's into `Contents/Resources`. It
is a SwiftPM package at the repo root
(`Package.swift`, sources in `swift/`); the Python package ignores it. Each app
adds it to its `Package.swift`:

```swift
.package(url: "https://github.com/tcarmody/datapoints-common", from: "0.7.0"),
// target dependency:
.product(name: "DPUI", package: "datapoints-common"),
```

and `import DPUI` in each file that uses a token. Each app keeps its own theme
type (reader CSS in DataPoints, surface roles in Composer) and takes the colors
from `ThemePalette`. Test with `swift test` (needs a Mac). To check the iOS build, which needs
Xcode: `xcodebuild -scheme DPUI -destination 'generic/platform=iOS Simulator' build`.

## `dpcommon-macapp`

```bash
uv run dpcommon-macapp app            # build + sign
uv run dpcommon-macapp app --run      # ...and launch
uv run dpcommon-macapp build --universal
uv run dpcommon-macapp sign --sign "Developer ID Application"
uv run dpcommon-macapp verify
uv run dpcommon-macapp run
```

Configured per app in `[tool.dpcommon.macapp]` (see
`src/dpcommon/macbuild/config.py` for every key). It uses the Command Line
Tools toolchain unless `DEVELOPER_DIR` says otherwise, with one exception:
since CLT 27.2, the SDK's SwiftUI implements `@State` and other macros in a
compiler plugin (`libSwiftUIMacros`) that ships only in Xcode.app, so when the
CLT lack the plugin their SDK needs, it uses an installed Xcode that has it and
says so. Setting `DEVELOPER_DIR` or `SDKROOT` turns that off. It builds one SwiftPM
invocation per architecture and merges them with `lipo` (two `--arch` flags
need Xcode's build system), finds the binary with `--show-bin-path`, and
resolves signing identities to a SHA-1 hash so duplicate certificate names
can't make `codesign` fail. Without `--sign` / `CODESIGN_IDENTITY` it signs
with a Developer ID identity, then Apple Development, then ad-hoc.

## Releasing

CI (`.github/workflows/test.yml`) runs these tests and then each app's backend tests against
the pull request's dpcommon, so wait for it to pass before tagging. Composer's job needs the
`STYLE_REPO_TOKEN` secret for its private style submodule, and is skipped without it.

```bash
uv run pytest
# bump version in pyproject.toml and src/dpcommon/__init__.py
git tag vX.Y.Z && git push origin main vX.Y.Z
# in each app: update the tag in [tool.uv.sources], then `uv lock`;
# for a DPUI change, also bump the version in each app's Package.swift, then
# `swift package update` in its app folder and commit the new Package.resolved
```

## Development

```bash
uv sync
uv run pytest
```
