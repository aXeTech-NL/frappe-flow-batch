# frappe-flow-batch
Run Frappe Flow agents on documents selected from Desk forms and lists.

## Release and deployment policy

Changes to `main` go through a reviewed pull request. Production deployments from GitHub Actions must target the `production` environment and run from `main`. GitHub holds the job for approval; the person who starts the deployment cannot approve it. Keep deployment credentials in environment secrets (or scope cloud OIDC trust to this repository's `production` environment), never in repository-level secrets. This repository does not yet ship a deployment workflow.

## License

[Apache License 2.0](LICENSE).
