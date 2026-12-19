# TabZ project workflow

Track each user-reported issue in `issue-history.json`. Use the same ID when the symptom returns. Put new reports in `pending_reports` immediately, including repeats of resolved issues. Never include chat transcripts, credentials or character identifiers.

At every versioned update, follow [Reported issues](DEVELOPMENT.md#reported-issues). Review reports in the conversation and repository, record them in that update, then run `python -B issues.py refresh`. Only count distinct later version entries in CHANGELOG.md. A fix requires both recorded verification and at least ten later updates without another report before it can be called resolved.

Review the changes, test them and commit the scoped update. On the reviewed local main branch run `python -B issues.py sync` after each update and any reopening. When a resolution or reopening is due, complete and verify the private GitHub push before reporting success. If blocked, report the exact blocker. Preserve unrelated local changes and never force-push. Give the user the verified GitHub link after updating. A separate request to update the repo can also be fulfilled while fixes are under observation.
