# Web2API: restore upstream DOM response collection (2026-12-01 KST)

Base: 4072e260a42d34050af2e3de40c2c1f582f4fd7d
Pinned upstream: Octo-Lex/ChatGPT-Web2API @ 497527dceabfa3f95961e23c291e618c5570f1ac

## Change
Remove the patch that replaced upstream send_and_stream completion/reconciliation
with NetworkTurn.wait(). Restore the original CompletionDetector and driver tail.
Remove the _hitel_last_message_id response-ID override; restore upstream chatcmpl
IDs. These are API response IDs, not proof of the real assistant message ID.

Preserve composer readiness/selector fixes, non-streaming terminal/nonempty
response validation, and the existing non-streaming no-auto-resend behavior.

The historical hitel_stream_capture module remains installed solely because
old diagnostic scripts import it. The production driver no longer imports,
attaches, waits on, or depends on it. The previous guest NDJSON probe workflows
remain historical diagnostics, not acceptance tests for this restored path.

## Original behavior, accurately scoped
This is a restoration of upstream, NOT a newly implemented DOM-only adapter.
CompletionDetector polls assistant DOM nodes and .markdown text.
Upstream still uses backend end_turn checks for completion and turn-anchored
backend text reconciliation after DOM streaming. These original backend reads
remain. The custom SSE/NDJSON response-body extraction has been removed from
the production send path.

Original assistant selectors may still require adjustment for the actual
logged-in page. No claim is made that guest mobile layouts work.

## Verification
- Applied the revised patch to the exact upstream source, then compileall: pass.
- Restored driver block from A2 Step 7 through the terminal stop chunk matches
  upstream exactly; completion_detector.py is unchanged.
- Upstream test_completion_detector.py and test_end_turn_primary.py: 15 passed.
  The latter's driver fixture was adapted locally to return composer-ready,
  because this project preserves a readiness check absent from upstream.
- Added test_dom_response_restore.py: 3 passed. It exercises the actual patched
  driver and APIServer._full_response with simulated browser/backend collaborators.
  The custom stream-capture import is disabled during the successful test.
  Empty and nonterminal responses remain errors; incomplete response is sent once.
- These are offline regression tests, NOT a live browser/account E2E.
- No Fly deployment, production mutation, or scheduled workflow was performed.

## Next acceptance check
Build this branch with the existing Dockerfile and use a normally authenticated
test browser. Send a unique prompt through /v1/chat/completions and verify the
returned content, finish_reason and conversation_id against that same turn.
Then check a second turn and room isolation. Do not use old guest NDJSON probes
as evidence of success for the restored driver.

Unchanged limitations: startup failure still needs stderr diagnosis; worker
still starts independent requests; file download/receipt integration is not
implemented by this response-path restoration.

