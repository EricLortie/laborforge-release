"""Tests for skill TemplateEngine validation and packaged skill prompt templates."""

from pathlib import Path

import pytest
import yaml

from modules.utils.template_engine import TemplateEngine


class TestTemplateEngineValidate:
    def test_accepts_simple_if(self) -> None:
        t = "{{#if x}}a{{else}}b{{/if}}"
        assert TemplateEngine().validate_template(t) == []

    def test_rejects_each(self) -> None:
        err = TemplateEngine().validate_template(
            "{{#each items}}{{this}}{{/each}}"
        )
        assert any("each" in e.lower() for e in err)
        assert any("/each" in e.lower() for e in err)

    def test_rejects_eq(self) -> None:
        err = TemplateEngine().validate_template('{{#eq a "b"}}x{{/eq}}')
        assert any("eq" in e.lower() for e in err)

    def test_rejects_with_helper(self) -> None:
        err = TemplateEngine().validate_template("{{#with ctx}}x{{/with}}")
        assert any("with" in e.lower() for e in err)

    def test_rejects_this(self) -> None:
        err = TemplateEngine().validate_template("- {{this}}")
        assert any("this" in e.lower() for e in err)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _iter_packaged_skill_yaml() -> list[Path]:
    root = _repo_root()
    system = root / "imports" / "packages" / "platform" / "system" / "skills"
    eco = root / "imports" / "packages" / "platform" / "ecosystems"
    paths: list[Path] = []
    if system.is_dir():
        paths.extend(sorted(system.rglob("*.yaml")))
    if eco.is_dir():
        paths.extend(sorted(eco.glob("**/skills/**/*.yaml")))
    return paths


@pytest.mark.parametrize("yaml_path", _iter_packaged_skill_yaml(), ids=str)
def test_packaged_skill_prompt_templates_validate(yaml_path: Path) -> None:
    """Packaged skill YAML must use only TemplateEngine-supported syntax."""
    raw = yaml_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert data is not None, f"Invalid YAML: {yaml_path}"
    if not isinstance(data, dict):
        return
    template = data.get("prompt_template")
    if not template or not isinstance(template, str):
        return
    errors = TemplateEngine().validate_template(template)
    assert not errors, f"{yaml_path}: " + "; ".join(errors)
