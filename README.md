# frappe-flow-batch
Run Frappe Flow agents on documents selected from Desk forms and lists.

## Try it on a test site

Requires Frappe v16 with native Flow (v16.60.2 or newer), a configured Flow agent, and a running default worker. No separate service or domain app is required.

```sh
bench get-app https://github.com/aXeTech-NL/frappe-flow-batch
bench --site YOUR_TEST_SITE install-app frappe_flow_batch
```

1. In Desk, open a trusted, enabled **Flow Trigger** and choose **DocType Event** plus the target DocType. Under **Doc events**, select **Manual** alone for a trigger that never starts from document events. Add lifecycle events only if it should also run automatically. Save and reload Desk. Existing single-event triggers and scheduled triggers keep their behavior. A manual invocation uses the live document; an automatic `on_trash` invocation uses Flow’s deletion snapshot. The full-page `/flow` settings editor offers the same event choices.
2. Open a saved form or check rows in its List (25 by default). Choose **Actions → Process with Flow**. The count is the explicit selection, never all filter results.
3. Review the trigger, agent, available skills and executing identity, then choose **Queue runs**. This queues one attempt per distinct name. Workers use the saved document at execution time, not a snapshot. A false condition, or a record deleted or no longer readable, skips the run. Open **View progress** for the receipt. Each submission creates its own **Flow Batch**, even when the selection is identical. In the source form or list, **… → View Flow batches** opens your history for that DocType without requiring a selection. The list shows the latest batch first. Open one to see each item's queue, skip, failure or native Flow Run status and a link to the run if you can read it. The detail refreshes while work is active. `Unknown` means delivery can no longer be verified, not that processing succeeded. Only submissions made after installing batch history have receipts.

### Batch limits

A System Manager can open **Flow → Batches → Batch settings** (Desk: **Flow Batch Settings**). Set **Maximum documents per batch** (default 25) and **Maximum concurrent batch runs** (default 2). Both are positive whole numbers, per site. For example, use 1000 documents and 2 concurrent runs for a local model, or raise concurrency for a cloud provider. Saving applies to new admissions without changing code, rebuilding, or restarting. Lowering a limit does not cancel runs already admitted.

Each selection creates a durable backlog, not one Redis job per selected document. A default worker starts eligible documents as the original requester. A site-wide database lock serializes slot reservations across users, triggers and workers. A reservation is held while starting and until the native run completes, fails or is denied (paused runs retain their slot). When Flow saves a tracked run as Completed, Failed or Denied, a post-commit hook queues the dispatcher. It can start the next waiting document as soon as a default worker is available, even if another run is still active. The dispatcher alone reclaims slots and enforces the limit. Keep the scheduler enabled as a fallback for missed notifications or direct database updates: its cron is due every minute, but actual pickup depends on the Bench scheduler tick. No browser needs to be open. Chats, lifecycle triggers, other sites and agent sub-agents are not governed by this site's batch setting.

**Cancel a batch:** open your batch in **Flow → Batches** or its **Flow Batch** Desk form. Choose **Cancel batch** and confirm. Items still waiting for admission become `Cancelled` and will not launch, even if a dispatcher is already scheduled. Items already starting, running or paused continue under Flow; cancellation does not interrupt a chat, undo completed work, or release an uncertain slot. The receipt keeps each item's actual outcome.

**Retry failed items:** once every item has a known terminal outcome, open the batch and choose **Retry failed**. Review the current trigger, agent and revision; if they changed, review the trigger configuration before confirming. Failed native runs may have already performed some work. Confirmation creates a linked batch for the `Failed` documents only, subject to the same selection limits, permissions and trigger checks as a fresh submission. It never reruns successful, cancelled or uncertain items. Repeating the request opens the same retry batch; if that attempt also fails, retry from its own receipt. A failure before launch with “The trigger changed” means the saved revision no longer matched, not that the run timed out.

**Recovery:** an ambiguous daemon start or a killed worker with a reserved slot is intentionally not replayed. Before releasing an unlinked `Starting`/`Unknown` item, stop the dispatcher workers and confirm that the daemon has no live run for it. Only then run `bench --site YOUR_SITE execute frappe_flow_batch.dispatch.release_uncertain --kwargs '{"item_name":"ITEM_ID"}'` and restart workers. The item becomes Failed; the next dispatch can use the slot. On upgrade, stop old workers and run the normal `bench migrate` to install settings, adopt active runs and schedule refill.

### Batches in Flow, by default

The normal Bench asset build includes **Flow → Batches**, the **Manual** picker in Flow settings, and row status badges in Desk. There is no separate activation command or site setting. If rebuilding manually, run `bench build --app frappe_flow_batch`, then clear site cache and restart as usual. In the Chats sidebar, expand **Batches → DocType → Trigger → Batch** to pick a document and continue its original chat. The tree loads your newest batches first; expand a batch to see current document titles/codes (or IDs) and **Batch details**. **View all batches** opens the full history. On narrow desktop layouts without a sidebar the header retains the history link. `/flow/batches` lists your own submissions; `/flow/batches/<batch>` shows live per-document progress. Select a run in the batch detail to open its original Flow chat with the transcript and agent context intact; **Run log** opens the Desk record. Follow-up messages use the trigger session’s automatic tool approval and do not start a new batch. No receipt migration is needed.

The build uses the installed Frappe Flow frontend and its Node/Yarn toolchain, extends a temporary copy, and registers a separate island under this app's asset keys. No framework source edits, framework asset overrides or runtime compiler are needed. A site with this app selects the extended island via a website context hook; sites without it keep stock Flow. Build in your normal image/asset pipeline and rebuild on framework upgrades: if Flow's frontend is incompatible, the build fails rather than modifying the framework. For upgrades from an earlier PR preview that used the in-place adapter, restore the original framework sources and rebuild stock Flow once; `flow_batch_in_flow` is no longer used.

**Frappe 16.68:** use Flow Batch v0.4.2 or newer and rebuild the assets. The trigger editor moved into `@framework/ui/FlowSettings`. The build detects the layout and extends a private copy for the batch island, so the same release also works with the earlier Flow-local editor.

Desk marks **Process with Flow** with its native robot icon. In lists, the same icon beside an affected row shows the status of your newest active batch for that document (or your most recent batch if none is active). Click it to open the receipt. Unprocessed rows remain unmarked; the badge is independent of the checkbox selection and the document’s own status.

Only a Flow User or System Manager who can read the trigger, its agent, and every selected record can submit it. The trigger must run as that same user (`run_as`, or its owner if unset). Multi-record requests also require the user's Bulk Actions setting. Workers recheck authorization and reject changed triggers. **Native trigger sessions auto-approve tools**: use a read-only or proposal-only agent if writes or publication are not intended. The app does not change the agent's tool policy.

This first release has no filter-wide mode, resumable batches or cross-request deduplication: submitting the same selection twice can start new runs.

### Integration tests

On a disposable test site with tests enabled, run `bench --site YOUR_TEST_SITE run-tests --module frappe_flow_batch.flow_batch.test_selection`. Tests use real documents and native trigger evaluation, with no external model calls.

`tests/smoke-desk-flow.cjs` checks the integrated Desk and Flow UI with Playwright/Chromium. Set `UI_TEST_URL`, `UI_TEST_DOCTYPE` (default `ToDo`), `UI_TEST_FLOW_USER` and `DEV_TEST_FLOW_PASSWORD` to a test site/account with a manual trigger and at least two readable rows. Run `node tests/smoke-desk-flow.cjs` with Playwright on Node's module path. It checks navigation, the selection dialog, row alignment and live status, blocks enqueue requests, and mocks progress for a synthetic receipt. Use `UI_TEST_VIEW=split` for sites providing Split View, or leave it unset for stock List View. `UI_TEST_OTHER_DOCTYPE` optionally exercises history on another list without requiring a trigger there.

## Release and deployment policy

Changes to `main` go through a reviewed pull request. Production deployments from GitHub Actions must target the `production` environment and run from `main`. GitHub holds the job for approval; the person who starts the deployment cannot approve it. Keep deployment credentials in environment secrets (or scope cloud OIDC trust to this repository's `production` environment), never in repository-level secrets. This repository does not yet ship a deployment workflow.

## License

[Apache License 2.0](LICENSE).
