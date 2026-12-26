"""Read-only structural checks for optional mutation campaigns; no backend calls."""
import re

from forge_core import ForgeError, canonical, digest, load_yaml, within


BASE = "quality/mutation-testing"
STATES = {"planned", "running", "awaiting_analysis", "awaiting_decision",
          "waiting_for_fixes", "verifying", "paused", "blocked", "completed", "cancelled"}


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def mutation_plan(campaign, require_approval=False):
    """Project stable, user-visible plan fields; progress never changes the digest."""
    if campaign.get("schema_version") != 2:
        raise ForgeError("Use a schema-2 campaign plan before the next execution")
    if (not re.fullmatch(r"MTC-\d{4,}", str(campaign.get("id")))
            or campaign.get("objective") not in ("metrics_only", "audit", "hardening")
            or campaign.get("policy") not in ("audit_first", "batch_then_fix")):
        raise ForgeError("Plan requires a campaign identity, objective and policy")
    tool = campaign.get("tool")
    budget = campaign.get("budget")
    scope = campaign.get("scope")
    if not all(isinstance(value, dict) for value in (tool, budget, scope)):
        raise ForgeError("Plan requires tool, budget and scope mappings")
    for field in ("backend", "version", "baseline_command", "mutation_command"):
        if not isinstance(tool.get(field), str) or not tool[field].strip():
            raise ForgeError(f"Plan requires tool.{field}")
    def paths(record, field, required=True):
        value = record.get(field)
        if (not isinstance(value, list) or (required and not value)
                or any(not isinstance(p, str) or not p.strip() for p in value)):
            raise ForgeError(f"Invalid plan path list: {field}")
        return set(value)
    for field in ("production_paths", "test_paths", "dependency_inputs", "exclusions"):
        paths(scope, field, field in ("production_paths", "test_paths"))
    planned = []
    covered = set()
    batch_ids = set()
    selection_owners = {}
    batches = campaign.get("batches")
    if not isinstance(batches, list) or not batches:
        raise ForgeError("Plan requires ordered batch selections")
    # Older approved plans have neither field. Keep their projections unchanged.
    if "pilot_required" in scope:
        if type(scope["pilot_required"]) is not bool:
            raise ForgeError("Set scope.pilot_required before approval")
        if len(batches) > 1 and not scope["pilot_required"]:
            raise ForgeError("Multi-batch plans require a pilot")
        if scope["pilot_required"] and len(batches) == 1:
            raise ForgeError("Separate the bounded pilot from the remaining selection")
    for batch in batches:
        selection = batch.get("selection") if isinstance(batch, dict) else None
        if not isinstance(selection, dict) or not selection.get("backend_selector"):
            raise ForgeError("Plan requires a backend selector for each batch")
        identity = batch.get("id")
        if not isinstance(identity, str) or not re.fullmatch(r"B\d{3,}", identity) or identity in batch_ids:
            raise ForgeError("Plan requires unique batch identities")
        batch_ids.add(identity)
        production = paths(selection, "production_paths")
        exclusions = set(scope["exclusions"])
        if "exclusions" in selection:
            exclusions.update(paths(selection, "exclusions", required=False))
        key = (frozenset(production), canonical(selection["backend_selector"]), frozenset(exclusions))
        if key in selection_owners:
            raise ForgeError(f"Duplicate mutation selection in {selection_owners[key]} and {identity}")
        selection_owners[key] = identity
        covered.update(production)
        tests = paths(selection, "test_paths")
        if not tests <= set(scope["test_paths"]):
            raise ForgeError("Batch tests outside planned scope")
        if "pilot_required" in scope or "test_mapping" in selection:
            mapping = selection.get("test_mapping")
            if not isinstance(mapping, dict) or set(mapping) != production:
                raise ForgeError(f"{identity}: test_mapping must cover each production path")
            for path, entry in mapping.items():
                if (not isinstance(entry, dict) or not nonblank(entry.get("evidence"))
                        or not paths(entry, "test_paths") <= tests):
                    raise ForgeError(f"{identity}: invalid test_mapping for {path}")
        planned.append({"id": batch.get("id"), "selection": selection})
    if covered != set(scope["production_paths"]):
        raise ForgeError("Batch selections must cover the planned production scope")
    limits = {}
    for field in ("execution_seconds", "per_run_timeout_seconds", "workers",
                  "analysis_candidates", "maximum_verification_rounds"):
        value = budget.get(field)
        if type(value) is not int or value < (0 if field == "analysis_candidates" else 1):
            raise ForgeError(f"Invalid plan budget: {field}")
        limits[field] = value
    plan = {key: campaign.get(key) for key in ("id", "objective", "policy", "scope", "tool")}
    plan.update(batches=planned, budget=limits)
    fingerprint = digest(canonical(plan).encode("utf-8"))
    if require_approval:
        auth = campaign.get("authorization")
        if (not isinstance(auth, dict) or not isinstance(auth.get("execution_ref"), str)
                or not auth["execution_ref"].strip() or auth.get("plan_hash") != fingerprint):
            raise ForgeError("Execution needs a user decision matching the current plan")
    return {"plan": plan, "plan_hash": fingerprint}


def dispatch_plan(root, campaign, batch_id):
    approved = mutation_plan(campaign, require_approval=True)
    if "pilot_required" not in campaign["scope"]:
        raise ForgeError("Update the selection mapping and pilot requirement before dispatch")
    if campaign.get("status") not in ("planned", "running", "verifying"):
        raise ForgeError("Campaign is not ready for execution")
    budget = campaign["budget"]
    used = budget.get("consumed_execution_seconds")
    if type(used) is not int or not 0 <= used < budget["execution_seconds"]:
        raise ForgeError("Missing or exhausted execution budget")
    batches = campaign["batches"]
    if not any(b["id"] == batch_id for b in batches):
        raise ForgeError("Unknown mutation batch")
    if campaign["scope"]["pilot_required"] and batch_id != batches[0]["id"]:
        check_pilot(root, campaign)
    return approved


def check_pilot(root, campaign):
    review = campaign.get("pilot_review")
    first = campaign["batches"][0]
    attempts = first.get("run_ids")
    if (not isinstance(review, dict) or review.get("decision") != "proceed"
            or not nonblank(review.get("evidence")) or not re.fullmatch(r"MUT-\d{4,}", str(review.get("run_id")))
            or not isinstance(attempts, list) or review["run_id"] not in attempts):
        raise ForgeError("Pilot requires a proceed decision with first-batch evidence")
    run = load_yaml(root, f"{BASE}/runs/{review['run_id']}.yaml")
    link = run.get("campaign")
    if (run.get("id") != review["run_id"] or not isinstance(link, dict)
            or link.get("id") != campaign["id"] or link.get("batch_id") != first["id"]):
        raise ForgeError("Pilot evidence does not match the approved first batch")
    check_selection(run, campaign, first, split=False)
    error = closure_evidence_error(run, "metrics_only", require_quality=True)
    if error:
        raise ForgeError(f"Pilot: {error}")


COUNTS = ("generated", "killed", "survived", "timeout", "invalid_or_error")
CLASSIFICATIONS = ("actionable_test_gap", "likely_equivalent", "low_value", "unreachable_code",
                   "wrong_test_selection", "production_defect_suspected", "unresolved")


def check_selection(run, campaign, batch, split):
    tool = run.get("tool")
    planned = campaign.get("tool")
    if (not isinstance(tool, dict) or not isinstance(planned, dict)
            or any(tool.get(k) != planned.get(k)
                   for k in ("backend", "version", "baseline_command", "mutation_command"))):
        raise ForgeError("Run tool or commands differ from the approved plan")
    link = run.get("campaign")
    if not isinstance(link, dict):
        raise ForgeError("Missing campaign link")
    if split:
        if link.get("full_batch_selection") is not None or not nonblank(batch.get("split_evidence")):
            raise ForgeError("Multiple current runs require disjoint split evidence without a full-batch run")
    elif not link.get("full_batch_selection") or link["full_batch_selection"] != batch.get("selection"):
        raise ForgeError("Run must demonstrate the full approved batch selection")


def mutation_metrics(results):
    """Pool disjoint compatible results; unknown coverage propagates to dependent ratios."""
    totals = dict.fromkeys(COUNTS, 0)
    uncovered = 0
    unknown = False
    if not results:
        raise ForgeError("Expected at least one mutation result")
    for row in results:
        if not isinstance(row, dict) or any(type(row.get(k)) is not int or row[k] < 0 for k in COUNTS):
            raise ForgeError("closure requires normalized measurement counts")
        if "no_coverage" not in row:
            raise ForgeError("Missing no_coverage count or explicit null")
        value = row["no_coverage"]
        if value is None:
            if not nonblank(row.get("no_coverage_reason")):
                raise ForgeError("Unknown no_coverage requires no_coverage_reason")
            unknown = True
        elif type(value) is not int or value < 0 or row.get("no_coverage_reason") is not None:
            raise ForgeError("Invalid measured no_coverage or conflicting reason")
        else:
            uncovered += value
        if row["generated"] != sum(row[k] for k in COUNTS[1:]) + (value or 0):
            raise ForgeError("Outcome counts must account for every generated mutant exactly once")
        for key in COUNTS:
            totals[key] += row[key]

    def ratio(n, d):
        return n / d if d else None

    killed, survived = totals["killed"], totals["survived"]
    decided = killed + survived
    generated = totals["generated"]
    return dict(totals, no_coverage=None if unknown else uncovered,
                kill_rate=ratio(killed, decided), survival_rate=ratio(survived, decided),
                mutation_score=None if unknown else ratio(killed, decided + uncovered),
                no_coverage_rate=None if unknown else ratio(uncovered, generated),
                timeout_rate=ratio(totals["timeout"], generated),
                error_rate=ratio(totals["invalid_or_error"], generated))


def run_metrics(runs):
    seen = set()
    batches = set()
    tools = set()
    for run in runs:
        identity = run.get("id")
        if not nonblank(identity) or identity in seen:
            raise ForgeError("Missing or duplicate mutation run identity")
        seen.add(identity)
        error = closure_evidence_error(run, "metrics_only")
        if error:
            raise ForgeError(f"{identity}: {error}")
        if len(runs) > 1:
            tool, link = run.get("tool"), run.get("campaign")
            if not isinstance(tool, dict) or not isinstance(link, dict):
                raise ForgeError("Pooling requires backend and batch evidence")
            for record, keys in ((tool, ("backend", "version")), (link, ("id", "batch_id"))):
                if not all(nonblank(record.get(key)) for key in keys):
                    raise ForgeError("Pooling requires backend and batch evidence")
            tools.add(canonical([link["id"], tool["backend"], tool["version"], tool.get("result_adapter")]))
            if len(tools) > 1 or link["batch_id"] in batches:
                raise ForgeError("Pooling requires distinct batches of one campaign and compatible tools")
            batches.add(link["batch_id"])
    return mutation_metrics([run["results"] for run in runs])


def closure_evidence_error(run, objective, require_quality=False):
    """Validate the measurement and, for analyzed objectives, its candidate ledger."""
    baseline, result = run.get("baseline"), run.get("run")
    if (not isinstance(baseline, dict) or baseline.get("outcome") != "passed"
            or not isinstance(result, dict) or result.get("outcome") != "COMPLETED"):
        return "closure requires a passing baseline and a completed current run"
    metrics = run.get("results")
    try:
        mutation_metrics([metrics])
    except ForgeError as exc:
        return str(exc)
    if require_quality or "quality" in run:
        quality = run.get("quality")
        if (not isinstance(quality, dict) or quality.get("representative") is not True
                or not nonblank(quality.get("selection_evidence"))
                or not nonblank(quality.get("classification_evidence"))
                or metrics["generated"] == metrics["timeout"] + metrics["invalid_or_error"]):
            return "ordinary closure requires representative results and selection/classification evidence"
        if (metrics["timeout"] or metrics["invalid_or_error"]) and not nonblank(quality.get("limitations")):
            return "explain timeout and error limitations before closure"
    if objective == "metrics_only":
        return None

    analysis = run.get("analysis")
    if (not isinstance(analysis, dict) or analysis.get("authorized") is not True
            or analysis.get("status") not in ("completed", "skipped_no_candidates")
            or analysis.get("remaining_candidates", 0) != 0 or analysis.get("remaining_candidate_ids")):
        return "closure requires authorized, complete analysis of current candidates"
    candidates = metrics.get("candidates")
    if not isinstance(candidates, list):
        return "closure requires the normalized candidate list"
    known = metrics["survived"] + (metrics["no_coverage"] or 0)
    candidate_count = max(known, len(candidates))
    analyzed = analysis.get("analyzed_candidate_ids", [])
    if analysis["status"] == "skipped_no_candidates" and (candidate_count or analyzed):
        return "analysis skipped despite recorded candidates"
    if not isinstance(analyzed, list) or len(analyzed) < candidate_count:
        return "current candidates are missing from the completed analysis"
    # Compact records may carry plain IDs or structured backend evidence.
    analyzed_ids = {item for item in analyzed if isinstance(item, str)}
    recorded_ids = set()
    for candidate in candidates:
        identity = candidate.get("candidate_id", candidate.get("id")) if isinstance(candidate, dict) else candidate
        if not nonblank(identity) or identity in recorded_ids or identity not in analyzed_ids:
            return "current candidates are missing from the completed analysis"
        recorded_ids.add(identity)
    if len(recorded_ids) < known:
        return "normalized candidate list is incomplete"
    if len(analyzed) != len(recorded_ids) or analyzed_ids != recorded_ids:
        return "analysis contains duplicate or unrecorded candidates"
    if require_quality:
        findings = analysis.get("findings", [])
        if (not isinstance(findings, list) or len(findings) != len(recorded_ids)
                or any(not isinstance(item, dict) or not nonblank(item.get("candidate_id"))
                       or item.get("classification") not in CLASSIFICATIONS for item in findings)
                or {item["candidate_id"] for item in findings} != recorded_ids):
            return "each analyzed candidate requires a classified finding"
        if any(item["classification"] == "wrong_test_selection" for item in findings):
            return "wrong test selection requires a corrected measurement or explicit exception"
    return None


def verified_findings(root, campaign, batches):
    """Check repair claims against the current, successful full-batch attempt."""
    findings = campaign.get("findings")
    if not isinstance(findings, list):
        raise ForgeError("Hardening closure requires a findings ledger")
    by_id = {b["id"]: b for b in batches}
    recorded = {(str(f.get("run_id")), str(f.get("candidate_id"))) for f in findings
                if isinstance(f, dict) and f.get("classification") == "actionable_test_gap"}
    for batch in batches:
        attempts = batch.get("run_ids")
        if not isinstance(attempts, list) or not isinstance(batch.get("current_run_ids"), list):
            raise ForgeError("Invalid batch evidence lists")
        for ref in attempts:
            if not isinstance(ref, str) or not re.fullmatch(r"MUT-\d{4,}", ref):
                raise ForgeError("Invalid evidence reference")
            run = load_yaml(root, f"{BASE}/runs/{ref}.yaml")
            analysis = run.get("analysis", {})
            if not isinstance(analysis, dict) or not isinstance(analysis.get("findings", []), list):
                raise ForgeError("Invalid run analysis findings")
            for item in analysis.get("findings", []):
                if not isinstance(item, dict) or (item.get("classification") == "actionable_test_gap"
                        and (ref, str(item.get("candidate_id"))) not in recorded):
                    raise ForgeError("Missing campaign finding for analyzed test gap")
    for finding in findings:
        if not isinstance(finding, dict):
            raise ForgeError("Invalid finding record")
        if (finding.get("classification") != "actionable_test_gap" and not finding.get("work_refs")
                and finding.get("disposition") not in ("fix_requested", "verified")):
            continue
        batch = by_id.get(str(finding.get("batch_id")))
        refs = finding.get("verification_run_ids")
        if (not batch or finding.get("disposition") != "verified" or not finding.get("verification_mapping")
                or not isinstance(refs, list) or not refs or not finding.get("candidate_id")
                or finding.get("run_id") not in batch.get("run_ids", [])):
            raise ForgeError("Actionable finding lacks mapped verification evidence")
        for ref in refs:
            if not isinstance(ref, str) or not re.fullmatch(r"MUT-\d{4,}", ref) or ref not in batch.get("current_run_ids", []):
                raise ForgeError("Finding verification must reference current batch evidence")
            run = load_yaml(root, f"{BASE}/runs/{ref}.yaml")
            link = run.get("campaign")
            result, baseline = run.get("run"), run.get("baseline")
            if (not isinstance(link, dict) or link.get("purpose") not in ("verification", "refresh")
                    or link.get("id") != campaign["id"] or link.get("batch_id") != batch["id"]
                    or not isinstance(link.get("predecessor_run_ids"), list)
                    or finding["run_id"] not in link["predecessor_run_ids"]
                    or link.get("full_batch_selection") != batch.get("selection")
                    or not isinstance(result, dict) or result.get("outcome") != "COMPLETED"
                    or not isinstance(baseline, dict) or baseline.get("outcome") != "passed"):
                raise ForgeError("Finding requires successful full-batch verification")


def registry_run_ids(registry, errors):
    rows = registry.get("runs", [])
    if not isinstance(rows, list):
        errors.append("Mutation registry runs must be a list")
        return set()
    ids = set()
    for row in rows:
        ref = row.get("id") if isinstance(row, dict) else row
        if isinstance(ref, str) and re.fullmatch(r"MUT-\d{4,}", ref):
            ids.add(ref)
    if len(ids) != len(rows):
        errors.append("Mutation registry requires unique non-empty MUT identities (MUT-NNNN)")
    return ids


def campaign_errors(root, registry, run_ids=None):
    errors = []
    entries = registry.get("campaigns", [])
    if not isinstance(entries, list) or any(not isinstance(item, str) for item in entries):
        return ["Mutation campaigns must be a list of MTC identities"]
    valid = {item for item in entries if re.fullmatch(r"MTC-\d{4,}", item)}
    if len(valid) != len(entries):
        errors.append("Mutation campaigns require unique MTC identities")
    directory = within(root, f"{BASE}/campaigns")
    disk = {path.stem for path in directory.glob("MTC-*.yaml")} if directory.exists() else set()
    for identity in sorted(valid - disk):
        errors.append(f"Missing mutation campaign record: {identity}")
    for identity in sorted(disk - valid):
        errors.append(f"Unregistered mutation campaign record: {identity}")
    next_id = registry.get("next_campaign_id")
    if entries or next_id is not None:
        if not isinstance(next_id, str) or not re.fullmatch(r"MTC-\d{4,}", next_id):
            errors.append("Mutation next_campaign_id must be an MTC identity")
        elif valid and int(next_id[4:]) <= max(int(item[4:]) for item in valid):
            errors.append("Mutation next_campaign_id must exceed retained identities")
    if run_ids is None:
        run_ids = registry_run_ids(registry, errors)
    linked = {}
    closure_runs = {}
    for identity in sorted(valid & disk):
        try:
            campaign = load_yaml(root, f"{BASE}/campaigns/{identity}.yaml")
        except (OSError, ForgeError) as exc:
            errors.append(f"{identity}: {exc}")
            continue
        def fail(message):
            errors.append(f"{identity}: {message}")
        if campaign.get("schema_version") not in (1, 2) or campaign.get("id") != identity:
            fail("campaign schema or identity mismatch")
        if campaign.get("status") not in tuple(STATES):
            fail("invalid campaign status")
        if campaign.get("objective") not in ("metrics_only", "audit", "hardening"):
            fail("invalid campaign objective")
        if campaign.get("policy") not in ("audit_first", "batch_then_fix"):
            fail("invalid campaign policy")
        budget = campaign.get("budget") or {}
        if not isinstance(budget, dict):
            fail("budget must be a mapping")
            continue
        for limit, used in (("execution_seconds", "consumed_execution_seconds"),
                            ("analysis_candidates", "consumed_analysis_candidates")):
            cap, consumed = budget.get(limit), budget.get(used)
            if (type(cap) is not int or cap < 0 or type(consumed) is not int or consumed < 0):
                fail(f"finite nonnegative budget required: {limit}/{used}")
            elif consumed > cap and campaign.get("status") not in ("paused", "blocked", "cancelled"):
                fail(f"exhausted budget must pause: {limit}")
        for field in ("per_run_timeout_seconds", "workers", "maximum_verification_rounds"):
            value = budget.get(field)
            if type(value) is not int or value <= 0:
                fail(f"positive finite budget required: {field}")
        batches = campaign.get("batches")
        if not isinstance(batches, list) or not batches or any(not isinstance(b, dict) for b in batches):
            fail("nonempty ordered batch records required")
            continue
        batch_ids = [b.get("id") for b in batches]
        if any(not isinstance(b, str) or not re.fullmatch(r"B\d{3,}", b) for b in batch_ids):
            fail("invalid batch identity")
            continue
        if len(set(batch_ids)) != len(batch_ids):
            fail("duplicate batch identity")
        if campaign.get("schema_version") == 2:
            started = any(b.get("run_ids") for b in batches)
            if campaign.get("status") in ("running", "verifying", "completed") or started:
                # An incomplete setup can be recorded while the plan awaits a decision.
                if campaign.get("status") not in ("planned", "awaiting_decision", "blocked", "cancelled"):
                    try:
                        mutation_plan(campaign, require_approval=True)
                    except ForgeError as exc:
                        fail(str(exc))
        closure = campaign.get("closure")
        check_current = (campaign.get("schema_version") == 2 and campaign.get("status") == "completed"
                         and isinstance(closure, dict) and closure.get("outcome") != "accepted_exceptions")
        scope = campaign.get("scope")
        require_quality = isinstance(scope, dict) and "pilot_required" in scope
        if check_current and require_quality and scope["pilot_required"]:
            try:
                check_pilot(root, campaign)
            except (OSError, ForgeError) as exc:
                fail(str(exc))
        for batch in batches:
            attempts = batch.get("run_ids", [])
            current = batch.get("current_run_ids", [])
            if (not isinstance(attempts, list) or not isinstance(current, list)
                    or any(not isinstance(r, str) for r in attempts + current)):
                fail("batch run identities must be lists of strings")
                continue
            if len(set(attempts)) != len(attempts) or not set(current).issubset(attempts):
                fail("duplicate attempts or current evidence outside batch history")
            if check_current:
                if len(set(current)) != len(current):
                    fail("duplicate current run evidence")
                for ref in current:
                    if re.fullmatch(r"MUT-\d{4,}", ref):
                        closure_runs[ref] = (campaign, batch, require_quality)
                    else:
                        fail(f"invalid current run identity: {ref}")
            for run_id in attempts:
                if run_id in linked or run_id not in run_ids:
                    fail(f"duplicate or unregistered run link: {run_id}")
                linked[run_id] = (identity, batch["id"])
        checkpoint = campaign.get("checkpoint") or {}
        if not isinstance(checkpoint, dict):
            fail("checkpoint must be a mapping")
            continue
        if checkpoint.get("batch_id") is not None and checkpoint["batch_id"] not in batch_ids:
            fail("checkpoint references unknown batch")
        if campaign.get("status") == "completed":
            closure = campaign.get("closure") or {}
            if not isinstance(closure, dict):
                fail("closure must be a mapping")
                continue
            outcome = closure.get("outcome")
            expected = {"metrics_only": "metrics_collected", "audit": "analyzed", "hardening": "verified"}
            if not closure.get("completed_at") or not closure.get("evidence_refs"):
                fail("completed campaign requires timestamp and evidence")
            if outcome == "accepted_exceptions":
                if not closure.get("decision_ref") or not closure.get("exceptions"):
                    fail("accepted exceptions require explicit decision and residual exceptions")
            else:
                if outcome != expected.get(str(campaign.get("objective"))):
                    fail("closure outcome does not match objective")
                if outcome == "verified" and campaign.get("schema_version") == 2:
                    try:
                        verified_findings(root, campaign, batches)
                    except (OSError, ForgeError) as exc:
                        fail(str(exc))
                if closure.get("exceptions") or closure.get("remaining_work"):
                    fail("ordinary completion cannot hide remaining work or exceptions")
                if any(b.get("stale") is not False or b.get("status") != "closed"
                       or not b.get("current_run_ids") or b.get("remaining_selection") for b in batches):
                    fail("ordinary completion requires current closed batches with no remainder")
    for run_id in sorted(run_ids):
        path = within(root, f"{BASE}/runs/{run_id}.yaml")
        if not path.exists():
            if run_id in closure_runs:
                errors.append(f"{run_id}: missing current closure evidence")
            continue # Existing registry validator reports missing runs.
        try:
            run = load_yaml(root, f"{BASE}/runs/{run_id}.yaml")
        except (OSError, ForgeError) as exc:
            errors.append(f"{run_id}: {exc}")
            continue
        if run.get("id") != run_id:
            errors.append(f"{run_id}: run identity mismatch")
        if run_id in closure_runs:
            campaign, batch, require_quality = closure_runs[run_id]
            if require_quality:
                try:
                    check_selection(run, campaign, batch, split=len(batch["current_run_ids"]) > 1)
                except ForgeError as exc:
                    errors.append(f"{run_id}: {exc}")
            error = closure_evidence_error(run, campaign.get("objective"), require_quality)
            if error:
                errors.append(f"{run_id}: {error}")
        link = run.get("campaign") or {}
        if not isinstance(link, dict):
            errors.append(f"{run_id}: campaign link must be a mapping")
            continue
        if not link.get("id") and run_id not in linked:
            continue # Legacy standalone history.
        if linked.get(run_id) != (link.get("id"), link.get("batch_id")):
            errors.append(f"{run_id}: nonreciprocal campaign/batch link")
        if link.get("purpose") not in ("initial", "retry", "verification", "refresh"):
            errors.append(f"{run_id}: invalid campaign run purpose")
        predecessors = link.get("predecessor_run_ids", [])
        if (not isinstance(predecessors, list) or any(not isinstance(p, str) or p not in run_ids
                or linked.get(p) != linked.get(run_id) or not re.fullmatch(r"MUT-\d{4,}", p)
                or int(p[4:]) >= int(run_id[4:]) for p in predecessors)
                or len(predecessors) != len(set(predecessors))):
            errors.append(f"{run_id}: invalid predecessor run")
        analysis = run.get("analysis") or {}
        if not isinstance(analysis, dict):
            errors.append(f"{run_id}: analysis must be a mapping")
            continue
        done = analysis.get("analyzed_candidate_ids", [])
        remaining = analysis.get("remaining_candidate_ids", [])
        if not isinstance(done, list) or not isinstance(remaining, list) or any(not isinstance(c, str) for c in done + remaining):
            errors.append(f"{run_id}: candidate IDs must be string lists")
        elif (len(set(done + remaining)) != len(done + remaining)
              or analysis.get("analyzed_candidates", 0) != len(done)
              or analysis.get("remaining_candidates", 0) != len(remaining)):
            errors.append(f"{run_id}: inconsistent candidate continuation ledger")
    return errors
