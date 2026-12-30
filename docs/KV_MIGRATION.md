# MyTV Cloud: phased KV migration

The original private routes remain on the existing GitHub backend until a
separate production KV namespace is populated and explicitly selected.

## Synthetic end-to-end preview

- `/kv-demo-status.json` publicly reports only the fixed synthetic fixture counts
  and verified output formats. It never reads the private KV namespace.
- `/kv-preview/` uses the existing device password and session. The preview's
  directory, M3U, TXT, TVBox and download links remain under `/kv-preview/`.
- The fixture contains only deliberately non-playable example.invalid URLs.
  It is not the production catalog, and no media requests are made.

## Production storage contract (not activated by default)

Create a separate Workers KV namespace (`mytv-cloud-private-catalog`) within the same account
and bind it to the production Worker as `PRIVATE_CATALOG_KV`. Do not reuse the demo namespace.
The authenticated `/kv-private-status.json` validates the dedicated store and reports only aggregate counts,
plus whether KV is active as the default backend. This allows verification before cutover.
Store a single UTF-8 JSON value under the fixed key `catalog-v1`. The complete
value is bounded to 128 KiB and 600 entries. Empty entries are valid; only
include resources for which use is explicitly authorized.

```json
{"schema":1,"synthetic":false,"entries":[]}
```

Each live record uses exactly the fields `kind` (= `live`), `name`, `group`,
`url`, `priority` (integer 0–10000), and `authorization_note` (nonempty).
Each authorized website record uses exactly `kind` (= `web`), `name`, `url`,
and `authorization_note`. Websites do not enter the M3U/TXT playlists.
Do not import candidates or unverified links; a note is a record of permission,
not an automated determination of rights. Demo values and invalid addresses
are rejected by the production reader. Store the catalog only in private KV,
not in public Git, logs, or URLs.

Once an actual authorized catalog is present, add the binding to the existing
deployment configuration and explicitly set `CATALOG_BACKEND=kv` in the Worker.
Keep existing configuration and device password. The existing URLs and auth
continue to work; the KV reader does not need GitHub or its token.
Authenticated `/status.json` reports the selected KV backend and aggregate
counts. Verify nonempty authorized entries and the original subscription
routes with the device password before declaring migration complete.
Malformed, absent or unavailable KV fails closed; no automatic GitHub fallback.

Rollback: unset `CATALOG_BACKEND` or set it to `github`. This preserves the
original GitHub reading path and does not delete any old or new data. The
legacy GitHub connection may require independent credential repair.

Only use the existing free plan; no broader deployment credentials or
automatic paid upgrade. KV visibility and consistency are subject to the
provider's behavior. Actual production data size and device compatibility
require verification after importing authorized records.
