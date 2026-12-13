# dpcommon

Code shared by [DataPoints](https://github.com/tcarmody/macreader) and
[Composer](https://github.com/tcarmody/composer). The apps stay separate
products in separate repos; this package holds only the code they would
otherwise each keep a copy of.

| Module | What it is | Used by |
|---|---|---|
| `dpcommon.llm` | LLM provider layer: Anthropic (sync + async + streaming), OpenAI, Google | both |
| `dpcommon.ingest` | The ingest contract: what DataPoints sends to Composer's `/v1/ingest/*` | both |
| `dpcommon.macbuild` | `dpcommon-macapp`: build, sign and run a SwiftPM Mac app without Xcode | both |

Domain code (feeds, articles, drafts, schemas) stays in each app. If something
here ends up used by only one app, move it back.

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

## `dpcommon.ingest`

DataPoints builds an `IngestItem`; Composer's routes take `IngestItem` as the
request model. `load_fixtures()` returns example payloads that each app's
tests run through its own side, and `load_schema()` the committed JSON Schema.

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
# in each app: update the tag in [tool.uv.sources], then `uv lock`
```

## Development

```bash
uv sync
uv run pytest
```
