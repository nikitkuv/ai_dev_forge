---
description: {{ agent.description | tojson }}
mode: subagent
model: {{ resolved.opencode[agent.id].model | tojson }}
{% if platforms.opencode.get('format', 'v1') == 'v2' -%}
permissions:
  - {action: "*", resource: "*", effect: deny}
  - {action: read, resource: "*", effect: allow}
  - {action: glob, resource: "*", effect: allow}
  - {action: grep, resource: "*", effect: allow}
  - {action: edit, resource: "*", effect: {{ 'allow' if agent.write_policy.mode == 'assigned_scope' else 'deny' }}}
  - {action: shell, resource: "*", effect: {{ 'ask' if 'Bash' in agent.claude_tools and agent.write_policy.mode != 'read_only' else 'deny' }}}
  - {action: webfetch, resource: "*", effect: {{ 'ask' if 'WebFetch' in agent.claude_tools else 'deny' }}}
  - {action: websearch, resource: "*", effect: {{ 'ask' if 'WebSearch' in agent.claude_tools else 'deny' }}}
  - {action: external_directory, resource: "*", effect: deny}
  - {action: subagent, resource: "*", effect: deny}
{% else -%}
permission:
  read: allow
  glob: allow
  grep: allow
  list: allow
  edit: "{{ 'allow' if agent.write_policy.mode == 'assigned_scope' else 'deny' }}"
  bash: "{{ 'ask' if 'Bash' in agent.claude_tools and agent.write_policy.mode != 'read_only' else 'deny' }}"
  webfetch: "{{ 'allow' if 'WebFetch' in agent.claude_tools else 'deny' }}"
  websearch: "{{ 'allow' if 'WebSearch' in agent.claude_tools else 'deny' }}"
  external_directory: deny
  task: deny
  skill: deny
  todowrite: deny
{% endif -%}
---

{{ agent.instructions }}
