#requires -Version 5.1
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ForgeRoot = "C:\Projects\RelayForge"

$Directories = @(
    "core",
    "infra\litellm",
    "infra\n8n",
    "shared\templates",
    "shared\skills\diff-only-edit",
    "projects"
)

$Files = @{
    ".gitignore" = @"
# Python & environments
__pycache__/
*.py[cod]
.venv/
venv/
*.egg-info/
.pytest_cache/

# Secrets & local runtime state
.env
*.db
*.db-wal
*.db-shm

# OS / Editor
.DS_Store
Thumbs.db
"@

    "pyproject.toml" = @"
[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[project]
name = "relayforge"
version = "0.1.0"
description = "Local multi-model AI development & orchestration workspace"
requires-python = ">=3.11"
dependencies = []

[tool.pytest.ini_options]
testpaths = ["projects"]
"@

    "core\__init__.py" = "# RelayForge core package`n"
    "core\init_project.py" = "# TODO: project initializer with SQLite WAL + FTS5`n"
    "core\context_compiler.py" = "# TODO: context compiler (sandwich + progressive disclosure + full/compact)`n"
    "core\repo_map.py" = "# TODO: Python AST repository map`n"
    "core\diff_applier.py" = "# TODO: SEARCH/REPLACE and unified diff applier`n"

    "infra\litellm\config.yaml" = @"
model_list: []
litellm_settings:
  drop_params: true
"@

    "shared\templates\AGENTS.md.tmpl" = "# Project Rules: {{PROJECT_NAME}}`n"
    "shared\templates\STATE.md.tmpl" = "# State: {{PROJECT_NAME}}`n"
    "shared\templates\HANDOFF.md.tmpl" = "# Handoff: {{PROJECT_NAME}}`n"
    "shared\templates\DECISIONS.md.tmpl" = "# Architectural Decisions: {{PROJECT_NAME}}`n"
    "shared\templates\project.yaml.tmpl" = "project:`n  name: `"{{PROJECT_NAME}}`"`n"
    "shared\templates\roomodes.json.tmpl" = "{`n  `"customModes`": []`n}`n"

    "shared\skills\diff-only-edit\SKILL.md" = @"
---
name: diff-only-edit
description: Apply minimal SEARCH/REPLACE blocks or unified diffs instead of full-file rewrites.
---
Use SEARCH/REPLACE or unified diff format for edits.
"@
}

New-Item -ItemType Directory -Path $ForgeRoot -Force | Out-Null

foreach ($dir in $Directories) {
    New-Item -ItemType Directory -Path (Join-Path $ForgeRoot $dir) -Force | Out-Null
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

foreach ($entry in $Files.GetEnumerator()) {
    $fullFile = Join-Path $ForgeRoot $entry.Key
    $parent = Split-Path -Path $fullFile -Parent
    if (-not (Test-Path -Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    if (-not (Test-Path -Path $fullFile)) {
        [System.IO.File]::WriteAllText($fullFile, $entry.Value, $utf8NoBom)
    }
}

Write-Host "RelayForge tree ready at: $ForgeRoot" -ForegroundColor Green
