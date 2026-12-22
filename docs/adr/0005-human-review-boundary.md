# ADR 0005: Human-reviewed recommendations and read-only agent tools

- **Status:** Accepted
- **Context:** A diagnosis can be wrong or under-supported, and automatically changing infrastructure would make model errors costly.
- **Decision:** Give the investigation workflow typed bounded read-only tools. Persist a cited report and expose authenticated reviewer decisions with optimistic version checks and append-only audit events. Human approval records intent and does not perform production remediation.
- **Consequences:** Operators retain control and can inspect evidence. Review adds latency and requires human availability. The current testbed recovery controls remain a separate local-only capability.
