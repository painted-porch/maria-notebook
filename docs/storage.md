# Storage: a copy of your data off your machine

An entry records each raw data file by its path, size and SHA-256 hash, and the file stays where it was written.
That proves the data has not changed only for as long as the original disk survives.
Storage gives every data file a second home, and lets anyone with access check the data without your machine.

Each file is stored under the key `sha256/<its hash>`.
Because every entry already records that hash, the storage covers every entry, including entries written before the storage was set up, without changing any of them.

## Setting it up

Name the storage in `hosting.json` in the notebook's folder.
That file stays on your machine: keep it out of git.

```bash
maria store             # copy every recorded data file the storage lacks
maria verify --bucket   # read every copy back and check it against the record
```

After that, `maria publish` copies new data each time it pushes.
`maria store` is safe to run again at any time: it lists what the storage holds and sends only what is missing, so a run that failed part way resumes where it stopped.

Before a file is sent, Maria hashes it again.
A file that has changed since it was recorded is refused, never stored under the old hash; `maria verify` will name it.

## A folder

A network drive, an external disk, or a folder that a sync service (Dropbox, OneDrive, Google Drive, Nextcloud) copies elsewhere:

```json
{"storage": {"type": "folder", "path": "/Volumes/LabShare/catalase-data"}}
```

The folder must already exist.
A missing folder is usually a drive that is not mounted, and Maria refuses rather than quietly writing the copies to your own disk.
Each file is written whole, under a temporary name first, so an interrupted copy never leaves a partial file under a real key.

## An S3-compatible bucket

Any service that speaks the Amazon S3 protocol works: AWS S3, Cloudflare R2, Backblaze B2, Wasabi, MinIO, and many institutional object stores.

```json
{"storage": {"type": "s3",
             "endpoint": "https://s3.eu-west-1.amazonaws.com",
             "bucket": "example-lab-notebook-data",
             "region": "eu-west-1"}}
```

| Service | `endpoint` | `region` |
| --- | --- | --- |
| AWS S3 | `https://s3.<region>.amazonaws.com` | the bucket's region, such as `eu-west-1` |
| Cloudflare R2 | `https://<account id>.r2.cloudflarestorage.com` | `auto` |
| Backblaze B2 | `https://s3.<region>.backblazeb2.com` | such as `us-west-004` |
| MinIO | your server, such as `https://minio.example.edu` | as configured, often `us-east-1` |

The bucket is addressed as `<endpoint>/<bucket>` (path style), which every service above accepts.
Set `"virtual_host": true` to address it as `<bucket>.<endpoint host>` instead.

**Credentials** are never written in `hosting.json`.
Maria reads them, in this order, from:

1. the environment variables `MARIA_S3_ACCESS_KEY_ID` and `MARIA_S3_SECRET_ACCESS_KEY`;
2. the environment variables `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`;
3. a JSON file named by `"credentials_file"` in the storage settings, holding `{"access_key_id": "...", "secret_access_key": "..."}`.
   Keep that file readable only by you (`chmod 600`).

Give the credentials only what Maria needs on that one bucket: list, read and write objects.
Keep the bucket private; Maria never needs public access.

## Cloudflare R2 through the Cloudflare API

If you already upload the viewer to Cloudflare, the same API token can reach an R2 bucket without separate S3 credentials:

```json
{"account_id": "<your Cloudflare account id>",
 "token_file": "~/.config/maria/cloudflare-token",
 "storage": {"type": "cloudflare-r2", "bucket": "example-lab-notebook-data"}}
```

The token needs the permission Account, Workers R2 Storage: Edit.
The older setting `"data_bucket": "<bucket>"` means the same thing and still works.

## Data that must stay on your machine

Some data must never leave the machine it was collected on, such as patient records or data under a restrictive licence.
List those files or folders under `keep_local`, and they are neither sent nor expected in the storage:

```json
{"storage": {"type": "folder", "path": "/Volumes/LabShare/notebook-data"},
 "keep_local": ["~/restricted", "~/data/licensed-feed.csv"]}
```

## Getting a file back

If a data file is lost, or was changed after it was recorded, the stored copy brings back exactly what the entry sealed:

```bash
maria restore M-0042                       # that entry's data files
maria restore M-0042 --aside ~/kept-edits  # first move any changed file into ~/kept-edits
maria restore                              # every entry's missing files, on a new machine
```

Every copy is checked against its fingerprint before anything is written.
A changed file is never overwritten silently: without `--aside` the restore is refused and says which files changed.
A file that appears at a missing file's path, or in the `--aside` folder, while the copies are fetched is kept, and the restore is refused rather than writing over it.
Files listed under `keep_local` are never in storage, so restore skips them; if one of them is missing or changed, restore says so and exits with status 1, because the record still does not verify.

## Checking the copies

```bash
maria verify --bucket                  # on your machine
maria verify --without-data --bucket   # on any machine with a copy of the notebook and access to the storage
```

Every copy is read back and its hash compared with the record.
A copy that is missing or does not match is named with the entry that records it, and the command exits with status 1.
Reading everything back takes time for large notebooks (roughly as long as the first copy took), so run it when you want proof, not after every entry.
