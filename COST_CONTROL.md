# Cost control

## Current implementation

No AI provider is configured or called. Tender analysis uses a local keyword scan and has no provider cost. There are no provider credentials, paid services, model requests, or model-specific costs. The AI provider, model-profile, and usage tables are foundation schema only.

## Future requirements

- Treat user-supplied catalog prices as editable estimates, not evidence that an API/model is available.
- Keep provider adapters separate and do not silently fail over to another provider.
- Record provider, model, task, company, tender, request ID, input/output token usage, pricing basis, estimated cost, and timestamp.
- Enforce daily, monthly, per-company, per-task, and per-model budgets before a paid request; stop when a limit is reached.
- Do not send confidential company documents to another provider without explicit authorization and acceptable data-use terms.
- Verify provider endpoint, model ID, authentication, region, pricing, credit eligibility, and retention terms before enabling an integration.
- Do not provision chargeable resources or purchase subscriptions without explicit approval.

No model catalog prices or promotional credits have been copied into executable defaults.
