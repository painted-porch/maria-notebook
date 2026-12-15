# Security policy

Maria is used to keep research records whose value depends on their integrity, so problems that weaken it are treated as security problems.

## What counts

- A way to change a notebook so that `maria verify` still passes.
- A way for `maria publish`, `maria store` or `maria deploy` to send something other than intended, or to send it somewhere else.
- A way for an entry, figure or file name to run code in the viewer.
- A secret (a token or key) appearing in a message, a file, or the record.

## Reporting

Please do not open a public issue.
Report it privately through GitHub: on the repository page, open the **Security** tab and choose **Report a vulnerability**.
If you cannot use GitHub, email [maria@marcus-ai.dev](mailto:maria@marcus-ai.dev) instead.
Include what you did, what happened, and, if you can, a minimal notebook that shows it.

You will get a reply within a week.
Fixes are released as soon as they are ready, and the report is credited in the changelog unless you prefer otherwise.

## Supported versions

Security fixes are made for the latest release.
