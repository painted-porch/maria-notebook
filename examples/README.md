# Examples

- `entries/plan.md` and `entries/result.md`: two entries in the standard format, a plan and the result read against it.
- `hosting/folder.json`, `hosting/s3.json` and `hosting/cloudflare.json`: `hosting.json` for copying data to a shared drive, to an S3 bucket, and for uploading the viewer and data to Cloudflare.

To try them in a scratch notebook:

```bash
maria init /tmp/catalase --owner "Jane Doe" --lab "Example Lab" --project "Catalase kinetics"
cd /tmp/catalase
maria add path/to/examples/entries/plan.md --kind plan --new-topic kinetics
maria add path/to/examples/entries/result.md --kind experiment --ref M-0001
maria serve
```
