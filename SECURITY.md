# Security Policy

## Supported Versions

Only the latest release is supported. Please update to the latest version before reporting an issue.

## Reporting a Vulnerability

This integration only reads publicly published data from its official Swiss data source over HTTPS/HTTP — it does not handle credentials, personal data, or write access to any external system. If you still believe you have found a security issue (e.g. in how data is parsed or how entities are exposed), please report it privately via [GitHub Security Advisories](../../security/advisories/new) rather than opening a public issue.

For anything that is not security-sensitive (bugs, feature requests), please use the regular [Issues](../../issues) tab instead.

A voice assistant with a language model can use this integration, from Home Assistant 2026.10 on. What is asked, and the answer, then go to the model the user has chosen, which may run in a cloud. The name of an area that is set up is passed on only where one of its sensors is exposed to the assistant.
