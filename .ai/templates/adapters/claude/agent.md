---
name: {{ agent.id | tojson }}
description: {{ agent.description | tojson }}
model: {{ resolved.claude[agent.id].model | tojson }}
effort: {{ resolved.claude[agent.id].effort | tojson }}
tools: {{ agent.claude_tools | join(", ") | tojson }}
---

{{ agent.instructions }}
