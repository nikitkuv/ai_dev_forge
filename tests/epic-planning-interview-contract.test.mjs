import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

const read = (path) => readFile(new URL(`../${path}`, import.meta.url), "utf8");

test("the interview opens in chat and waits before drafting a decision", async () => {
  const skill = await read(".ai/framework/skills/forge-prepare-epic/SKILL.md");
  const interview = skill.split("## Conduct the staged interview")[1].split("## Fill details")[0];
  assert.match(interview, /first planning turn[\s\S]*?in chat/i);
  assert.match(interview, /one focused question[\s\S]*?wait for the user's answer[\s\S]*?before drafting/i);
  assert.match(interview, /already settled[\s\S]*?confirm/i);
  assert.match(interview, /routine implementation choices/i);
});

test("a material Task question can interrupt detail filling and resume with the answer", async () => {
  const [skill, planner, step] = await Promise.all([
    read(".ai/framework/skills/forge-prepare-epic/SKILL.md"),
    read(".ai/framework/agents/epic-planner.yaml"),
    read(".ai/05-prepare-workspace.md")
  ]);
  assert.match(planner, /decision needed[\s\S]*?affected TASK[\s\S]*?question[\s\S]*?consequences/i);
  assert.match(planner, /leave the dependent details open/i);
  const details = skill.split("## Fill details after skeleton confirmation")[1];
  assert.match(details, /decision needed[\s\S]*?ask[\s\S]*?wait[\s\S]*?resume[\s\S]*?updated assignment/i);
  assert.match(details, /reconfirm the affected stage/i);
  assert.match(step, /decision needed[\s\S]*?forge-prepare-epic/i);
});

test("both bootstrap entry points route through the interview before planner detail filling", async () => {
  for (const mode of ["new", "existing"]) {
    const skill = await read(`.ai/framework/skills/forge-bootstrap-${mode}/SKILL.md`);
    assert.match(skill, /forge-prepare-epic/);
    assert.match(skill, /interview/);
  }
  const step = await read(".ai/05-prepare-workspace.md");
  const route = step.indexOf("forge-prepare-epic");
  const invocation = step.indexOf("Invoke the strong read-only");
  assert.ok(route >= 0 && route < invocation, "Step 05 must route through the interview before invoking the planner");
  assert.match(step, /confirmed decomposition skeleton and confirmed Interface Delta/);
  assert.match(step, /Before Plan Approval, verify.*confirmed interview/);
  assert.match(step, /separate.*Epic Start gate/i);
  assert.match(step, /separate Task Start gate/i);
});

test("epic preparation is a four-stage interview with per-stage confirmation gates", async () => {
  const [skill, contracts] = await Promise.all([
    read(".ai/framework/skills/forge-prepare-epic/SKILL.md"),
    read(".ai/framework/contracts.yaml")
  ]);

  const stages = [
    /\*\*Objective and expected outcome\*\*/,
    /\*\*Interface design\*\*/,
    /\*\*Risks and critical paths\*\*/,
    /\*\*Decomposition skeleton\*\*/
  ];
  let cursor = -1;
  for (const stage of stages) {
    const match = skill.slice(cursor + 1).search(stage);
    assert.ok(match >= 0, `missing interview stage ${stage}`);
    cursor = cursor + 1 + match;
  }

  assert.match(skill, /staged interview with confirmation gates/i);
  assert.match(skill, /presented for explicit user confirmation before the next stage begins/i);
  assert.match(skill, /rejected by the user is revised and re-confirmed before later stages proceed/i);
  assert.match(skill, /later stages remain untouched/i);
  assert.match(skill, /Never produce a later stage's artifact before the preceding stage is confirmed/i);
  assert.match(contracts, /epic_planning_interview:/);
  assert.match(contracts, /stages: \[objective_and_expected_outcome, interface_design, risks_and_critical_paths, decomposition_skeleton\]/);
  assert.match(contracts, /per_stage_confirmation: required_before_next_stage/);
});

test("interface stage enumerates intended changes and flags ADR candidates", async () => {
  const [skill, plan] = await Promise.all([
    read(".ai/framework/skills/forge-prepare-epic/SKILL.md"),
    read(".ai/templates/plan.md")
  ]);

  for (const source of [skill, plan]) {
    assert.match(source, /Interface Delta/);
    assert.match(source, /contract/i);
    assert.match(source, /schema/i);
  }
  assert.match(skill, /data formats, and component boundaries/i);
  assert.match(skill, /intended shape/i);
  assert.match(skill, /ADR candidates with their decision drivers/i);
  assert.match(skill, /contract shapes only/i);
  assert.match(plan, /### Interface Delta/);
});

test("skeleton confirmation precedes all detail filling", async () => {
  const [skill, planner, contracts] = await Promise.all([
    read(".ai/framework/skills/forge-prepare-epic/SKILL.md"),
    read(".ai/framework/agents/epic-planner.yaml"),
    read(".ai/framework/contracts.yaml")
  ]);

  assert.match(skill, /The skeleton carries no test cases, change maps, fuzz detail/i);
  assert.match(skill, /Detail filling begins only after the user confirms the skeleton/i);
  assert.match(skill, /confirmed skeleton plus the confirmed `Interface Delta` as its fixed input/i);
  assert.match(skill, /never produced before skeleton confirmation/i);
  assert.match(skill, /all detail filling proceeds from the revised skeleton/i);
  assert.match(planner, /confirmed skeleton/i);
  assert.match(planner, /Interface Delta/);
  assert.match(planner, /before (?:the )?skeleton (?:is )?confirm/i);
  assert.match(contracts, /detail_before_confirmation: forbidden/);
});

test("Plan Approval returns unconfirmed interface changes to the interview", async () => {
  const [skill, contracts] = await Promise.all([
    read(".ai/framework/skills/forge-prepare-epic/SKILL.md"),
    read(".ai/framework/contracts.yaml")
  ]);

  assert.match(skill, /interface or scope change absent from the confirmed interview returns the plan to the interview stages/i);
  assert.match(skill, /design already agreed plus its details/i);
  assert.match(contracts, /plan_approval_consistency:/);
  assert.match(contracts, /unconfirmed_interface_or_scope_change: return_to_interview_stages/);
  assert.match(contracts, /consistent_plan: confirmed_design_plus_details/);
  assert.match(contracts, /epic_plan_approval:[\s\S]*?requires: \[[^\]]*interview_consistency_verified/);
});

test("stage collapse is proportional with recorded rationale and legacy plans stay valid", async () => {
  const [skill, contracts] = await Promise.all([
    read(".ai/framework/skills/forge-prepare-epic/SKILL.md"),
    read(".ai/framework/contracts.yaml")
  ]);

  assert.match(skill, /collapsed or merged only for bounded epics/i);
  assert.match(skill, /name the merged stages and the recorded rationale/i);
  assert.match(skill, /No stage collapses silently/i);
  assert.match(skill, /missing rationale keeps all four stages/i);
  assert.match(skill, /continue their lifecycle without any re-interview/i);
  assert.match(contracts, /stage_collapse:[\s\S]*?silent_collapse: forbidden/);
  assert.match(contracts, /legacy_approved_plans: continue_without_reinterview/);
});

test("planning authority is delegated across intake, design and task revisions", async () => {
  const skill = (name) => read(`.ai/framework/skills/forge-${name}/SKILL.md`);
  const contract = await read(".ai/framework/contracts.yaml");
  assert.match(contract, /orchestrator_design_or_planning: forbidden/);
  for (const id of ["investigator", "solution-architect", "epic-planner"]) {
    const role = await read(`.ai/framework/agents/${id}.yaml`);
    assert.match(role, /model_tier: strong/);
    assert.match(role, /mode: read_only/);
    assert.match(role, /spawn_policy: forbidden/);
  }
  assert.match(await skill("intake-feature"), /solution-architect/);
  assert.match(await skill("intake-bug"), /investigator/);
  assert.match(await skill("prepare-epic"), /solution-architect.*epic-planner in decompose mode.*detail mode/);
  assert.match(await skill("run-task"), /epic-planner in replan mode/);
});
