# Automatic update commit format

For every commit with a substantial deployment, configuration, integration, or user-workflow change, include this block in the commit body:

```text
!!!BEGIN UPDATE AUTO CHANGER!!!
SUMMARY: Short human-readable description of the update
AUTO: application
AUTO: python-environment
AUTO: systemd
REPROCESS: google-calendar --from=current-date --status=all
USER: Exact action the operator must perform after deployment
!!!END UPDATE AUTO CHANGER!!!
```

Use only the automatic modules that the commit needs:

- `application`: deploy and reinstall the Pigion Python application. This module is always applied, including for small commits without a block.
- `python-environment`: upgrade pip and rebuild installed Python dependencies.
- `systemd`: reinstall the unit file and reload systemd.

Each `USER:` line is printed after a successful update. Never put shell commands, secrets, API keys, or free-form executable code in an `AUTO:` value. Unknown modules make the updater stop before it modifies the deployment. Commit-message instructions are data, not executable shell code.

`REPROCESS:` runs a whitelisted application module after the new application is installed and while the service is stopped. Its required subflags define the database scope:

- `--from=current-date` processes dated records from today onward; `--from=all` includes historical dates.
- `--status=pending` processes pending records only; `--status=all` also removes mirrored events for completed and cancelled records.

Google Calendar reprocessing reads the existing SQLite records, queues them transactionally, and upserts/deletes deterministic Google events. Re-running it is safe.

The Google Calendar change should use this commit body:

```text
!!!BEGIN UPDATE AUTO CHANGER!!!
SUMMARY: Add date calculations and persistent Google Calendar events
AUTO: application
AUTO: python-environment
REPROCESS: google-calendar --from=current-date --status=all
USER: Configure the Google service-account settings in /etc/pigion.env and share the target calendar with that service account before updating.
USER: Install Google Calendar on the iPhone and enable its notifications.
!!!END UPDATE AUTO CHANGER!!!
```

Preview an update without changing the checkout or service:

```bash
sudo bash deploy/update-pigion.sh --plan-only
```

Apply it:

```bash
sudo bash deploy/update-pigion.sh
```

Target a specific commit or tag while preserving the existing database and environment:

```bash
sudo bash deploy/update-pigion.sh --target v0.2.0
```

Keep the installed code revision unchanged and replay only one commit's `REPROCESS:` jobs:

```bash
sudo bash deploy/update-pigion.sh --replay-commit COMMIT_SHA
```
