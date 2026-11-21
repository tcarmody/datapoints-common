import subprocess
import sys

import pytest

from dpcommon.llm import AnthropicProvider, ProviderType, create_provider, get_provider_from_env


def test_importing_llm_does_not_import_other_sdks():
    # Composer installs only the Anthropic SDK; importing the package must not need the others
    code = (
        "import sys, dpcommon.llm; "
        "print(any(m == 'openai' or m.startswith(('openai.', 'google.genai')) for m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_lazy_provider_exports():
    from dpcommon.llm import GoogleProvider, OpenAIProvider

    assert OpenAIProvider.__name__ == "OpenAIProvider"
    assert GoogleProvider.__name__ == "GoogleProvider"


def test_create_anthropic_passes_workspace_id():
    p = create_provider("anthropic", "k", workspace_id="wrkspc_f")
    assert isinstance(p, AnthropicProvider)
    assert p.client.default_headers["anthropic-workspace-id"] == "wrkspc_f"


def test_unknown_provider():
    with pytest.raises(ValueError, match="Unknown provider"):
        create_provider("mistral", "k")


def test_preferred_provider_wins_when_keyed():
    p = get_provider_from_env(anthropic_key="a", openai_key="o", preferred_provider="openai")
    assert p.name == "openai"


def test_default_order_and_none():
    assert get_provider_from_env(openai_key="o", google_key="g").name == "openai"
    assert get_provider_from_env() is None
    assert get_provider_from_env(anthropic_key="a", preferred_provider="bogus").name == "anthropic"


def test_provider_type_values():
    assert {p.value for p in ProviderType} == {"anthropic", "openai", "google"}
