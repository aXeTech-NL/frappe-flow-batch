# frappe-flow-batch
Run Frappe Flow agents on documents selected from Desk forms and lists.

## Try it on a test site

Requires Frappe v16 with native Flow (v16.60.2 or newer), a configured Flow agent, and a running default worker. No separate service or domain app is required.

```sh
bench get-app https://github.com/aXeTech-NL/frappe-flow-batch
bench --site YOUR_TEST_SITE install-app frappe_flow_batch
```

1. In Desk, open a trusted, enabled **Flow Trigger** and choose **DocType Event** plus the target DocType. Under **Doc events**, select **Manual** alone for a trigger that never starts from document events. Add lifecycle events only if it should also run automatically. Save and reload Desk. Existing single-event triggers and scheduled triggers keep their behavior. A manual invocation uses the live document; an automatic `on_trash` invocation uses Flow’s deletion snapshot. The standalone `/flow` settings editor requires frontend support for the multi-picker; on stock Frappe configure these combinations in Desk.
2. Open a saved form or check up to 25 rows in its List. Choose **Actions → Process with Flow**. The count is the explicit selection, never all filter results.
3. Review the trigger, agent, available skills and executing identity, then choose **Queue runs**. This queues one attempt per distinct name. Workers use the saved document at execution time, not a snapshot. A false condition, or a record deleted or no longer readable, skips the run. Open **View progress** for the receipt. Each submission creates its own **Flow Batch**, even when the selection is identical. In the source form or list, **… → View Flow batches** opens your history for that DocType without requiring a selection. The list shows the latest batch first. Open one to see each item's queue, skip, failure or native Flow Run status and a link to the run if you can read it. The detail refreshes while work is active. `Unknown` means delivery can no longer be verified, not that processing succeeded. Only submissions made after installing batch history have receipts.

On stock sites these links open Desk receipts. Hosts that build `frappe_flow_batch/integrations/flow/BatchPage.vue` into Flow and register its routes can enable `flow_batch_in_flow` in site config **after** building that integration. Then **Flow → Batches** (`/flow/batches`) shows the same user's history, and Desk shortcuts open that page or `/flow/batches/<batch>`. No data migration is needed. The configuration flag alone does not install a Flow route.

Desk marks **Process with Flow** with its native robot icon. In lists, the same icon beside an affected row shows the status of your newest active batch for that document (or your most recent batch if none is active). Click it to open the receipt. Unprocessed rows remain unmarked; the badge is independent of the checkbox selection and the document’s own status.

Only a Flow User or System Manager who can read the trigger, its agent, and every selected record can submit it. The trigger must run as that same user (`run_as`, or its owner if unset). Multi-record requests also require the user's Bulk Actions setting. Workers recheck authorization and reject changed triggers. **Native trigger sessions auto-approve tools**: use a read-only or proposal-only agent if writes or publication are not intended. The app does not change the agent's tool policy.

This first release has no filter-wide mode, resumable batches or cross-request deduplication: submitting the same selection twice can start new runs.

### Integration tests

On a disposable test site with tests enabled, run `bench --site YOUR_TEST_SITE run-tests --module frappe_flow_batch.flow_batch.test_selection`. Tests use real documents and native trigger evaluation, with no external model calls.

## Release and deployment policy

Changes to `main` go through a reviewed pull request. Production deployments from GitHub Actions must target the `production` environment and run from `main`. GitHub holds the job for approval; the person who starts the deployment cannot approve it. Keep deployment credentials in environment secrets (or scope cloud OIDC trust to this repository's `production` environment), never in repository-level secrets. This repository does not yet ship a deployment workflow.

## License

[Apache License 2.0](LICENSE).
