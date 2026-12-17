"""The gateway can load the guardrails the way config.yaml names them."""

import shutil
from pathlib import Path

import pytest
from litellm.proxy.guardrails.guardrail_registry import InMemoryGuardrailHandler
from litellm.types.guardrails import LitellmParams

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "src" / "nimbus_guardrails"


@pytest.fixture
def config_path(tmp_path: Path) -> str:
    """A config dir laid out like the container: config.yaml + nimbus_guardrails/ beside it."""
    shutil.copytree(PACKAGE_DIR, tmp_path / "nimbus_guardrails")
    config = tmp_path / "config.yaml"
    config.write_text("model_list: []\n")
    return str(config)


@pytest.mark.parametrize(
    ("path", "mode", "class_name"),
    [
        (
            "nimbus_guardrails.invisible_unicode.InvisibleUnicodeGuardrail",
            ["pre_call", "post_call", "pre_mcp_call", "post_mcp_call"],
            "InvisibleUnicodeGuardrail",
        ),
        ("nimbus_guardrails.canary_leak.CanaryLeakGuardrail", "post_call", "CanaryLeakGuardrail"),
    ],
)
def test_registry_loads_guardrail_by_dotted_path(
    config_path: str, path: str, mode: str | list[str], class_name: str
) -> None:
    handler = InMemoryGuardrailHandler()
    params = LitellmParams(guardrail=path, mode=mode, default_on=True)
    callback = handler.initialize_custom_guardrail(
        guardrail={"guardrail_name": "test", "litellm_params": params},
        guardrail_type=path,
        litellm_params=params,
        config_file_path=config_path,
    )
    assert type(callback).__name__ == class_name
    assert callback.event_hook == mode
    assert callback.default_on is True
