# Sources, interpretation and licences

## USGS catalog

Source: **U.S. Geological Survey, ComCat/FDSN Event Web Service**. The exact [query](https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&orderby=time-asc&starttime=2026-10-01T00:00:00Z&endtime=2026-11-01T00:00:00Z), retrieval times, HTTP response hashes, count calls and original bytes are recorded in [sources/manifest.json](../sources/manifest.json).

The original CSV is 2,283,524 bytes, SHA256 `257ee51ad8bd296c4d8961dae5078adcfa96f711b5e0c453c10d1fb536e89f01`. Its 11,489 unique records contain 11,212 earthquakes, 131 quarry blasts, 91 explosions, 50 ice quakes, three other events and two landslides. There are 440 negative magnitudes and 337 negative depths; those values are preserved, not silently discarded. Empty uncertainty values remain empty strings, not zeros.

The [FDSN API](https://earthquake.usgs.gov/fdsnws/event/1/) defines both start and end parameters as inclusive. This project independently checks the half-open October UTC interval; no row at exactly November 1 midnight was present, so no record was excluded. One response fits the service's 20,000-event cap. Separate matching before/after count responses are useful acquisition checks but do not establish a transactional publisher snapshot.

[CSV documentation](https://earthquake.usgs.gov/earthquakes/feed/v1.0/csv.php) and [ComCat field definitions](https://earthquake.usgs.gov/data/comcat/data-eventterms.php) distinguish occurrence time from `updated`, preferred contributor values from permanent facts, and automatic/reviewed status from certainty. Original `net`, `locationSource` and `magSource` values remain visible in the record inspector. Local notes/deletion are separate authored working-copy transactions, never described as USGS corrections.

The [USGS copyrights and credits policy](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) places USGS-authored or produced data in the U.S. public domain and requests credit. Marked third-party material can have separate terms. This repository preserves attribution and contributor fields; its MIT application licence does not relicense all source contributors. No USGS logo or endorsement is used.

## PostgreSQL runtime

The native runtime is the maintained Docker Official Image `postgres:18.7-bookworm`, pinned to Linux amd64 digest:

```text
postgres@sha256:e7213419f07ddec4185ba84d357ab644cf19c52e7ef95ac59ff37cb6c8e1c763
```

Actual binaries identify as PostgreSQL 18.7, Debian package `18.7-1.pgdg12+5`. The Docker packaging definition records commit `31f4af9d429410ba4ad1f6e394daecd9ae7edfa7`, directory `18/bookworm`; the authoritative executable identity is the immutable image digest and actual binary version. See [toolchain.json](../sources/toolchain.json) for the checked packaging revision and licence hashes.

PostgreSQL 18 remains supported according to the [upstream version policy](https://www.postgresql.org/support/versioning/). The retained [PostgreSQL copyright notice](../sources/POSTGRESQL-COPYRIGHT.txt) applies to PostgreSQL; the image contains other packages with their own notices. The image is maintained by the PostgreSQL Docker community, not represented as an upstream PostgreSQL binary-distribution guarantee.

Primary implementation references: [continuous archiving](https://www.postgresql.org/docs/18/continuous-archiving.html), [pg_basebackup](https://www.postgresql.org/docs/18/app-pgbasebackup.html), [pg_verifybackup](https://www.postgresql.org/docs/18/app-pgverifybackup.html), and [basic_archive](https://www.postgresql.org/docs/18/basic-archive.html). The project uses named restore points and a deliberately small 1 MiB WAL segment size to keep the real local experiment bounded.

## Frontend and preserved work

Albert Sans and Space Mono are bundled locally under their exact SIL Open Font Licence notices. The [font manifest](../web/fonts/manifest.json) records source URLs, Google Fonts revision and hashes. React, TypeScript and Vite versions are pinned in package-lock.json; their upstream licences remain applicable. No runtime font CDN is used.

The original file-snapshot engine is preserved under `legacy/`, including its source and tests. Its screenshot history, if referenced from the preserved README, documents that earlier implementation rather than the PostgreSQL workbench.
