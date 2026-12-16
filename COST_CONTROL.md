# Cost control

## Provider and processing defaults

- Gemini is the only AI provider. AI is disabled by default (`AI_ENABLED=false`); Bedrock and automatic provider fallback are not configured.
- The operator must explicitly configure `GEMINI_API_KEY`, enable AI, and set a positive `AI_MONTHLY_TOKEN_LIMIT`. Each tender-analysis request also requires an explicit user confirmation that the selected document text may be sent to Gemini.
- The API reserves tokens against a per-company monthly limit before making a Gemini request and records actual token usage. A missing budget or exhausted budget blocks the request. Provider pricing is not embedded as a default; optional price settings only calculate an estimate when an operator supplies current values.
- OCR is local Tesseract processing and is disabled by default (`OCR_ENABLED=false`). It does not call a paid cloud OCR service. Operators must install Tesseract and the required language packs before enabling it.
- ClamAV scanning is optional in development and required by production configuration. The repository does not provision a scanner service.
- No paid cloud services, storage buckets, model subscriptions, or infrastructure are provisioned by this repository.
- Package-hash authorization and local Playwright execution use the configured BidPilot backend and the user's device; this workflow does not invoke Gemini or provision paid portal/browser infrastructure. Live GeM compatibility is not verified.

## Operator safeguards

- Do not enable Gemini or send confidential documents until the operator has reviewed provider terms, region, retention, privacy, and pricing, and has approved the integration.
- Keep the Gemini key server-side; never expose it through `NEXT_PUBLIC_*`, logs, or source control.
- Set a conservative positive monthly token budget before enabling AI. The provider may charge for actual requests; a token cap does not guarantee a monetary ceiling unless current pricing is also configured and monitored.
- Disable AI immediately by setting `AI_ENABLED=false` when it is not approved for use.
- Do not purchase subscriptions, provision paid infrastructure, or rely on promotional credits without explicit approval.

## Estimate limitations

Optional `AI_INPUT_PRICE_MICROUSD_PER_MILLION` and `AI_OUTPUT_PRICE_MICROUSD_PER_MILLION` values are operator-supplied estimates, not verified prices. They do not affect request enablement or guarantee billing accuracy. No model-catalog price or free-credit assumption is bundled in the code.
