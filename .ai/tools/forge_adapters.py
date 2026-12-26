"""Deterministic rendering and compare-before-write adapter transactions."""
from __future__ import annotations

import difflib
import json
from pathlib import Path
import re
import tomllib

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from forge_core import (ForgeError, RULES_DECLARATION, Transaction, atomic_replace, canonical, digest, frontmatter,
                        load_rules, load_yaml, rules_statement_block, text, within, yaml_value)

_replace = atomic_replace

_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def _check_model(platform, label, model):
    if not isinstance(model, str) or not model.strip() or any(c in model for c in "<>\n\r"):
        raise ForgeError(f"Unresolved model: {label}")
    if platform == "opencode" and not re.fullmatch(r"[^/\s]+/[^\s]+", model):
        raise ForgeError(f"OpenCode model must be provider-qualified: {label}")


PLANNING_ROLES = ("investigator", "solution-architect", "epic-planner")
ROUTED_ROLES = (*PLANNING_ROLES, "reviewer")


def project_role_model(root, config, provider, role):
    manifest = load_yaml(root, ".ai/framework/manifest.yaml")
    tiers = {name: load_yaml(root, f".ai/framework/agents/{name}.yaml")["model_tier"]
             for name in manifest["subagents"]}
    resolved = resolve_models(config, tiers)
    if role not in resolved.get(provider, {}):
        raise ForgeError(f"Unavailable role: {provider}.{role}")
    return resolved[provider][role]


def resolve_models(config, tiers):
    """Effective models per enabled platform: {platform: {agent_id: {model, effort, override}}}.

    tiers maps every manifest subagent ID to its neutral model_tier. Optional
    project-owned models.<platform>.agents.<id> overrides merge over the tier
    mapping per field (Codex: model/reasoning_effort; OpenCode: model only).
    Claude overrides are rejected; native Claude defaults to high effort.
    Disabled platforms are shape-validated but absent from the result.
    """
    platforms = config.get("platforms", {})
    mode = config.get("role_execution", {}).get("mode")
    models = config.get("models")
    if models is None:
        models = {}
    if not isinstance(models, dict):
        raise ForgeError("Model mappings must be a mapping: models")
    platform_models = {}
    for platform in ("codex", "claude", "opencode"):
        mapping = models.get(platform)
        if mapping is None:
            mapping = {}
        if not isinstance(mapping, dict):
            raise ForgeError(f"Model mapping must be a mapping: models.{platform}")
        platform_models[platform] = mapping
    if "agents" in platform_models["claude"]:
        raise ForgeError("Per-agent model overrides are not supported for claude")
    resolved = {}
    for platform in ("codex", "claude", "opencode"):
        if "agents" in platform_models[platform]:
            overrides = platform_models[platform]["agents"]
            if not isinstance(overrides, dict):
                raise ForgeError(f"Override mapping must be a mapping: {platform}.agents")
        else:
            overrides = {}
        groups = platform_models[platform].get("groups", {})
        if not isinstance(groups, dict) or set(groups) - {"planning"}:
            raise ForgeError(f"Unsupported model groups: {platform}")
        for agent_id, override in overrides.items():
            if agent_id not in tiers:
                raise ForgeError(f"Unknown subagent override: {platform}.{agent_id}")
            if not isinstance(override, dict) or not override:
                raise ForgeError(f"Override must be a non-empty mapping: {platform}.{agent_id}")
            allowed = {"model", "reasoning_effort"} if platform == "codex" else {"model"}
            for field in override:
                if field not in allowed:
                    raise ForgeError(f"Unsupported override field: {platform}.{agent_id}.{field}")
            if "model" in override:
                _check_model(platform, f"{platform}.agents.{agent_id}", override["model"])
            if "reasoning_effort" in override and override["reasoning_effort"] not in _EFFORTS:
                raise ForgeError(f"Unresolved effort: {platform}.agents.{agent_id}")
        planning = groups.get("planning", {})
        if "planning" in groups:
            key = "reasoning_effort" if platform == "codex" else "effort"
            fields = {"model"} if platform == "opencode" else {"model", key}
            if not isinstance(planning, dict) or not planning or set(planning) - fields:
                raise ForgeError(f"Invalid planning group: {platform}")
            if "model" in planning:
                _check_model(platform, f"{platform}.groups.planning", planning["model"])
            if platform == "claude" and mode == "native_subagents" and planning.get(key, "high") != "high":
                raise ForgeError("Native Claude planning requires high effort")
            if key in planning and planning[key] not in _EFFORTS:
                raise ForgeError(f"Invalid planning effort: {platform}")
        else:
            # Previously configured projects inherit their planner's overrides.
            planning = overrides.get("epic-planner", {})
        if not platforms.get(platform, {}).get("enabled"):
            continue
        tier_maps = {}
        for tier in ("strong", "balanced", "fast"):
            mapping = platform_models[platform].get(tier)
            if mapping is None:
                mapping = {}
            if not isinstance(mapping, dict):
                raise ForgeError(f"Tier mapping must be a mapping: {platform}.{tier}")
            _check_model(platform, f"{platform}.{tier}", mapping.get("model"))
            effort = None
            if platform in ("codex", "claude"):
                effort = mapping.get("reasoning_effort" if platform == "codex" else "effort")
                if effort not in _EFFORTS:
                    raise ForgeError(f"Unresolved effort: {platform}.{tier}")
            tier_maps[tier] = {"model": mapping["model"], "effort": effort}
        entries = {}
        for agent_id, tier in tiers.items():
            entry = dict(tier_maps[tier])
            override = dict(planning) if agent_id in PLANNING_ROLES else {}
            override.update(overrides.get(agent_id, {}))
            if override:
                entry["model"] = override.get("model", entry["model"])
                if platform == "codex" and "reasoning_effort" in override:
                    entry["effort"] = override["reasoning_effort"]
            if platform == "claude" and mode == "native_subagents":
                entry["effort"] = "high"
            elif platform == "claude":
                entry["effort"] = override.get("effort", entry["effort"])
            entry["override"] = bool(override)
            entries[agent_id] = entry
        resolved[platform] = entries
    return resolved


def render_matrix(resolved, platforms, tiers):
    """Deterministic MODELS.md: one row per subagent, one column per platform."""
    lines = [
        "# Subagent model matrix",
        "",
        "Generated from `.ai/project.yaml` by adapter sync — do not edit.",
        "`*` marks a planning group or per-agent override; unmarked values come from the agent's tier default.",
        "",
    ]
    rows = [["Agent", "Tier", "Codex", "Claude", "OpenCode"]]
    for agent_id, tier in tiers.items():
        cells = [agent_id, tier]
        for platform in ("codex", "claude", "opencode"):
            if not platforms.get(platform, {}).get("enabled"):
                cells.append("disabled")
                continue
            entry = resolved[platform][agent_id]
            value = entry["model"] if platform == "opencode" else f"{entry['model']} / {entry['effort']}"
            cells.append((value + ("*" if entry["override"] else "")).replace("|", "\\|"))
        rows.append(cells)
    widths = [max(3, max(map(len, column))) for column in zip(*rows)]
    rows.insert(1, ["-" * width for width in widths])
    for row in rows:
        lines.append("| " + " | ".join(cell.ljust(width) for cell, width in zip(row, widths)) + " |")
    return "\n".join(lines) + "\n"


def render(bundle_root, root, config=None, overlay=None):
    """Render adapter outputs from one bundle directory against project state.

    Framework sources (manifest, templates, neutral agents, skills, launchers)
    are read from bundle_root (.ai or a staged .ai-next); project configuration
    and the router overlay come from root. Migration callers may pass the
    reconciled config dict and overlay content directly; the adapters command
    passes neither and keeps reading them from disk.
    """
    sources = []  # (label, absolute path) of every render input actually read

    def bundle_source(relative):
        label = f"{Path(bundle_root).name}/{relative}"
        sources.append((label, within(bundle_root, relative)))
        return text(bundle_root, relative)

    def project_source(name):
        sources.append((name, within(root, name)))
        return text(root, name)

    manifest = load_yaml(bundle_root, "framework/manifest.yaml")
    if config is None:
        config = yaml_value(project_source(".ai/project.yaml"))
    if config.get("version") != manifest["framework"]["version"]:
        raise ForgeError("Project/framework versions differ; reconcile migration first")
    mode = config.get("role_execution", {}).get("mode")
    if mode not in manifest["role_execution"]["supported_modes"]:
        raise ForgeError("An approved role_execution.mode is required")
    platforms = config.get("platforms", {})
    for name in ("codex", "claude", "opencode"):
        if type(platforms.get(name, {}).get("enabled")) is not bool:
            raise ForgeError(f"Explicit platform enabled flag required: {name}")
        if name != "opencode" and not platforms[name]["enabled"]:
            raise ForgeError("Codex and Claude must remain enabled")
    if platforms["opencode"].get("format", "v1") not in ("v1", "v2"):
        raise ForgeError("platforms.opencode.format must be v1 or v2")
    for legacy in ("codex-router", "claude-router"):
        if within(root, f".ai/custom/{legacy}.md").exists():
            raise ForgeError("Reconcile legacy overlays into router-shared.md first")
    env = SandboxedEnvironment(undefined=StrictUndefined, keep_trailing_newline=True)
    env.filters["tojson"] = lambda value: json.dumps(value, ensure_ascii=False)
    for name in ("tools/forge_adapters.py", "tools/forge_core.py", "tools/requirements.txt"):
        bundle_source(name)
    outputs = {}

    overlay_path = ".ai/custom/router-shared.md"
    if overlay is None:
        overlay = project_source(overlay_path) if within(root, overlay_path).exists() else ""
    if within(root, RULES_DECLARATION).exists():
        project_source(RULES_DECLARATION)
    rule_contract = yaml_value(bundle_source("framework/contracts.yaml"))
    rules_block = rules_statement_block(load_rules(root, contracts=rule_contract))
    router = env.from_string(bundle_source("templates/adapters/codex/AGENTS.md")).render(
        custom={"router_shared": overlay, "rules_block": rules_block})
    if len(router.splitlines()) > 150 or "{{" in router:
        raise ForgeError("Router exceeds 150 lines or contains unresolved placeholders")
    outputs["AGENTS.md"] = router.encode()
    claude = bundle_source("templates/adapters/claude/CLAUDE.md")
    if claude.strip() != "@AGENTS.md":
        raise ForgeError("CLAUDE.md must import AGENTS.md exactly")
    outputs["CLAUDE.md"] = b"@AGENTS.md\n"
    agents = {}
    for identity in manifest["subagents"]:
        if not re.fullmatch(r"[a-z0-9-]+", identity):
            raise ForgeError("Unsafe agent ID")
        relative = f"framework/agents/{identity}.yaml"
        agent = yaml_value(bundle_source(relative))
        if not isinstance(agent, dict):
            raise ForgeError(f"Expected mapping: {relative}")
        if agent["id"] != identity:
            raise ForgeError(f"Agent ID mismatch: {relative}")
        agents[identity] = agent
    tiers = {identity: agent["model_tier"] for identity, agent in agents.items()}
    resolved = resolve_models(config, tiers)
    for identity, agent in agents.items():
        for platform in ("codex", "claude", "opencode"):
            if not platforms[platform]["enabled"]:
                continue
            extension = "toml" if platform == "codex" else "md"
            template = bundle_source(f"templates/adapters/{platform}/agent.{extension}")
            rendered = env.from_string(template).render(agent=agent, resolved=resolved, **config)
            if platform == "codex":
                parsed = tomllib.loads(rendered)
                if parsed["developer_instructions"] != agent["instructions"]:
                    raise ForgeError("Rendered role instructions changed")
            else:
                frontmatter(rendered)
                if not rendered.startswith("---\n") or agent["instructions"] not in rendered:
                    raise ForgeError("Invalid role frontmatter/instruction parity")
            outputs[f".{platform}/agents/{identity}.{extension}"] = rendered.encode()
    outputs["MODELS.md"] = render_matrix(resolved, platforms, tiers).encode()
    for identity in manifest["skills"]:
        if not re.fullmatch(r"[a-z0-9-]+", identity):
            raise ForgeError("Unsafe skill ID")
        # Copy supporting resources too: skills may disclose detail progressively.
        base = within(bundle_root, f"framework/skills/{identity}")
        for path in sorted(base.rglob("*")):
            within(bundle_root, path)
            if not path.is_file():
                continue
            relative = path.relative_to(base).as_posix()
            label = f"{Path(bundle_root).name}/framework/skills/{identity}/{relative}"
            sources.append((label, path))
            data = path.read_bytes()
            for directory in (".agents", ".claude"):
                outputs[f"{directory}/skills/{identity}/{relative}"] = data
    for platform, launcher in (("claude", "codex-role-runner.mjs"), ("codex", "claude-role-runner.mjs")):
        provider = "codex" if platform == "claude" else "claude"
        settings = {name: resolved[provider][name] for name in ROUTED_ROLES}
        source = bundle_source(f"templates/adapters/{platform}/{launcher}")
        outputs[f".{platform}/forge/{launcher}"] = source.replace(
            "const ROLE_MODELS = null;", f"const ROLE_MODELS = {json.dumps(settings, sort_keys=True)};").encode()
    return outputs, _input_state(sources)


def _input_state(sources):
    """Fingerprint every actually-read render input across bundle and project roots."""
    files = []
    for label, path in sources:
        data = path.read_bytes() if path.exists() else None
        files.append({"path": label, "sha256": digest(data) if data is not None else None,
                      "bytes": len(data) if data is not None else 0})
    files.sort(key=lambda item: item["path"])
    return {"algorithm": "forge-render-inputs-v1", "fingerprint": digest(canonical(files).encode()), "files": files}


def bundle_state(bundle_root, root):
    """Hash every file under the bundle manifest's declared framework-owned paths.

    Labels are project-relative `.ai/...` paths regardless of which bundle
    directory is read, so a staged bundle describes the state it will occupy
    after installation and an active bundle describes what is installed.
    """
    manifest = load_yaml(bundle_root, "framework/manifest.yaml")
    files = {}
    for declared in manifest["ownership"]["framework_owned_paths"]:
        relative = declared[len(".ai/"):] if declared.startswith(".ai/") else declared
        relative = relative.rstrip("/")
        base = within(bundle_root, relative)
        if not base.exists():
            continue
        if base.is_file():
            files[f".ai/{relative}"] = digest(base.read_bytes())
            continue
        for path in sorted(base.rglob("*")):
            within(bundle_root, path)
            if path.is_file() and "__pycache__" not in path.parts:
                files[f".ai/{relative}/{path.relative_to(base).as_posix()}"] = digest(path.read_bytes())
    return {"schema_version": 1, "files": files}


def preview(root, include_diff=False):
    outputs, inputs = render(within(root, ".ai"), root)
    lock_path = within(root, ".ai/framework.lock")
    old_lock = load_yaml(root, ".ai/framework.lock") if lock_path.exists() else {}
    known = old_lock.get("python_adapter_state", {}).get("outputs", {})
    changes, collisions, observed = [], [], {}
    for name, data in sorted(outputs.items()):
        path = within(root, name)
        before = path.read_bytes() if path.exists() else None
        current_hash = digest(before) if before is not None else None
        observed[name] = current_hash
        if before == data:
            continue
        if before is not None and current_hash != known.get(name):
            collisions.append(name)
        item = {"path": name, "before": current_hash, "after": digest(data), "bytes": len(data)}
        if include_diff:
            item["diff"] = "".join(difflib.unified_diff((before or b"").decode("utf-8").splitlines(True),
                                                        data.decode().splitlines(True), fromfile=name, tofile=name))
        changes.append(item)
    # Retired/disabled outputs are preserved; removal is a separate reviewed migration.
    retired = sorted(set(known) - set(outputs))
    state = {"inputs": inputs, "observed": observed, "candidate": {p: digest(v) for p, v in outputs.items()},
             "lock": digest(lock_path.read_bytes()) if lock_path.exists() else None}
    token = digest(canonical(state).encode())
    return {"preview_token": token, "changes": changes, "collisions": collisions, "preserved_retired": retired,
            "input_fingerprint": inputs["fingerprint"]}, outputs, inputs, old_lock


def _replace(path, data):
    return atomic_replace(path, data)


def apply(root, expected_token, approved_collisions=()):
    transaction = Transaction(root, "adapter").claim()
    success = False
    try:
        result, outputs, inputs, old_lock = preview(root)
        if result["preview_token"] != expected_token:
            raise ForgeError("Stale preview: inputs or outputs changed")
        if set(result["collisions"]) - set(approved_collisions):
            raise ForgeError("Unapproved collisions: " + ", ".join(result["collisions"]))
        lock = dict(old_lock)
        lock["python_adapter_state"] = {"schema_version": 1, "input_fingerprint": inputs["fingerprint"],
                                         "outputs": {p: digest(v) for p, v in outputs.items()}}
        lock["bundle_state"] = bundle_state(within(root, ".ai"), root)
        updates = {c["path"]: outputs[c["path"]] for c in result["changes"]}
        lock_bytes = (canonical(lock) + "\n").encode()
        lock_path = within(root, ".ai/framework.lock")
        if not lock_path.exists() or lock_path.read_bytes() != lock_bytes:
            updates[".ai/framework.lock"] = lock_bytes

        def recheck():
            if preview(root)[0]["preview_token"] != expected_token:
                raise ForgeError("Repository changed while preparing transaction")

        transaction.write(updates, recheck=recheck, replace=_replace)
        success = True
        return {"applied": list(updates), "preserved_retired": result["preserved_retired"]}
    finally:
        # Keep journals on failure for explicit recovery; never recursively remove user paths.
        transaction.finish(success)


def recover(root):
    allowed = set(render(within(root, ".ai"), root)[0]) | {".ai/framework.lock"}
    return Transaction(root, "adapter").restore(allowed)
