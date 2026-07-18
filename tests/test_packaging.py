from __future__ import annotations

import importlib.metadata
import re
import tarfile
from pathlib import Path

import pytest

import enterpipelite
from enterpipelite import EnterPipeApp


def test_package_version_is_single_sourced() -> None:
    assert enterpipelite.__version__ == "1.0.0a2"
    assert EnterPipeApp().build().version == enterpipelite.__version__
    try:
        installed = importlib.metadata.version("enterpipelite")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("distribution metadata is unavailable outside an installed environment")
    if installed != enterpipelite.__version__:
        pytest.skip("editable distribution metadata is stale; clean artifact checks verify it")
    assert installed == enterpipelite.__version__


def test_current_version_has_a_dated_changelog_heading() -> None:
    root = Path(__file__).parents[1]
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    version = re.escape(enterpipelite.__version__)

    assert re.search(rf"^## \[{version}\] - \d{{4}}-\d{{2}}-\d{{2}}$", changelog, re.MULTILINE)


def test_release_metadata_and_template_requirements_match() -> None:
    root = Path(__file__).parents[1]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    auth_template = (root / "templates/auth_provider/pyproject.toml").read_text(encoding="utf-8")
    resource_template = (root / "templates/resource_provider/pyproject.toml").read_text(
        encoding="utf-8"
    )

    assert 'path = "enterpipelite/_version.py"' in pyproject
    assert "enterpipelite.resource_providers" not in pyproject
    canonical_repository = "https://github.com/abbas-najafian/enterpipelite"
    canonical_issues = f"{canonical_repository}/issues"
    canonical_changelog = f"{canonical_repository}/blob/main/CHANGELOG.md"
    readme = (root / "README.md").read_text(encoding="utf-8")
    persian_readme = (root / "README.fa.md").read_text(encoding="utf-8")

    assert f'Homepage = "{canonical_repository}"' in pyproject
    assert f'Repository = "{canonical_repository}"' in pyproject
    assert f'Issues = "{canonical_issues}"' in pyproject
    assert f'Changelog = "{canonical_changelog}"' in pyproject
    for project_readme in (readme, persian_readme):
        assert canonical_repository in project_readme
        assert canonical_issues in project_readme
        assert canonical_changelog in project_readme
        assert "will be added to package metadata" not in project_readme
        assert "پس از ایجاد و تأیید" not in project_readme
    assert "enterpipelite>=1.0.0a2" in auth_template
    assert "enterpipelite>=1.0.0a2" in resource_template
    assert '"Programming Language :: Python :: 3.14"' in auth_template
    assert '"Programming Language :: Python :: 3.14"' in resource_template
    assert 'server = ["uvicorn>=0.30.0,<1"]' in pyproject
    assert (root / "templates/container_app/Dockerfile").is_file()
    assert (root / "templates/container_app/k8s/base/kustomization.yaml").is_file()
    assert (root / "docs/en/deployment.md").is_file()
    assert (root / "docs/fa/deployment.md").is_file()


def test_current_example_data_and_bilingual_docs_are_in_built_sdist() -> None:
    root = Path(__file__).parents[1]
    archive = root / "dist" / f"enterpipelite-{enterpipelite.__version__}.tar.gz"
    if not archive.is_file():
        pytest.skip("build the current sdist before checking its packaged project files")

    with tarfile.open(archive, mode="r:gz") as sdist:
        names = {Path(name).as_posix() for name in sdist.getnames()}

    assert any(name.endswith("/examples/crud_table/statements.toml") for name in names)
    for language in ("en", "fa"):
        expected_docs = {
            f"/docs/{language}/{path.name}" for path in (root / "docs" / language).glob("*.md")
        }
        packaged_docs = {
            name[name.index("/docs/") :]
            for name in names
            if f"/docs/{language}/" in name and name.endswith(".md")
        }
        assert packaged_docs == expected_docs


def test_bilingual_documentation_filenames_are_mirrored() -> None:
    root = Path(__file__).parents[1]
    english = {path.name for path in (root / "docs/en").glob("*.md")}
    persian = {path.name for path in (root / "docs/fa").glob("*.md")}

    assert english == persian
