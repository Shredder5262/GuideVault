# Experimental direct image comprehension (v46)

This is a distinct, opt-in engine. It does not train Florence-2, reuse benchmark answers, or load a per-publication profile. The existing scanner is unchanged when disabled. No model, provider or billing account is bundled. No claim of extraction accuracy is made by these integration tests.

The configured provider must support the OpenAI-compatible `/chat/completions` endpoint, inline JPEG image inputs, JSON-object responses and `max_completion_tokens`. Local compatible endpoints are also possible; not all local models support these features. The configuration is server-side, not included in the client or report. Set the following environment variables on the `guidevault` service (not in committed source):

```yaml
services:
  guidevault:
    environment:
      GUIDEVAULT_VISUAL_COMPREHENSION: "1"
      GUIDEVAULT_VISUAL_ENDPOINT: "https://api.openai.com/v1/chat/completions"
      GUIDEVAULT_VISUAL_MODEL: "gpt-5.4-mini"
      GUIDEVAULT_VISUAL_API_KEY: "${GUIDEVAULT_VISUAL_API_KEY:?Set in the local environment}"
      GUIDEVAULT_VISUAL_MAX_PAGES: "12"
```

Use an existing authorized provider API key, kept in a local `.env`/secret store, not pasted into chat or committed. The example is a candidate, not an evaluated model. A hosted endpoint transmits selected original magazine images (resized JPEGs) and incurs the provider's API charges. No catalog, library paths, file names, reference JSON, or existing publication metadata are sent. Local HTTP endpoints without keys may be used; keys require HTTPS. Redirects are refused. Enabling the service setting AND choosing the optional vision scan option activates this mode; otherwise the existing scanner runs without API requests.

The workflow selects likely front-matter pages from the existing index, then inspects actual page images and bounded article destinations. Short issues use direct sequential reading. It records printed locators separately from digital positions; an inspected title can correct a wrong printed locator, but shared section locators are never claimed to be individual article evidence. Exact catalog titles and explicit catalog aliases are resolved only after the model returns observations. Unknown titles remain proposed metadata. A game relationship proposal requires substantive coverage on an actually inspected editorial image; all proposals require review. The separate model-transcribed cover fields are displayed as observations, not automatically applied. The existing metadata editor continues to expose game/section suggestions.

Default budget: at most 12 images, two per request; configurable 4–32. Requests are capped at 35 seconds and 6500 output tokens, subject to the existing overall scan watchdog. Complete OCR indexing is still required for page order and navigation. A completed *bounded* inspection is not exhaustive unless all pages were read. Unknown pages are not proof of absent coverage. Failed requests preserve the prior published review; successful batches are retained in the run directory. The configured mode does not silently fall back to older matching logic after a provider failure.

The report includes `visual_comprehension.observations`, `inspected_pages`, `uninspected_pages`, `attempts` (including token usage when provided), and `visual_publication`. No source files, database, tags or confirmed links are modified by the scan. Before bulk use, evaluate a small diverse development/holdout sample and measure actual precision, recall, latency and cost. The screenshot reference dataset is evaluation material only, never needed at scan time.
