# Linux output-readability follow-up

The initial workbench and actual browser capture/restore ran successfully on Windows Docker Desktop under method `41179e6c4568a2c3f835e0d247cbb3b1a929620af0af361f03d778a28c372ab6`. Their original packages in `evidence/native/`, initial lifecycle record, browser downloads and screenshots remain unchanged. The exact analytical and UI source snapshot is retained under [evidence/methods](../evidence/methods/41179e6c4568a2c3f835e0d247cbb3b1a929620af0af361f03d778a28c372ab6/snapshot.json).

Pre-publication inspection found that PostgreSQL's physical backup manifest is mode `0600`, owned by native UID 999. A normal copy preserves that mode. Windows bind sharing permitted the host worker to read it, but a Linux runner with host UID 1001 would be denied.

An [actual Linux UID probe](../evidence/linux-permissions/probe.json) reproduced the mismatch in a small no-network container. UID 1001 failed to read a UID 999 mode-0600 authored text fixture. The completion step changed only regular files' read bits to make that file mode `0644`; the bytes were identical and a symlink target's permissions remained unchanged. This probe tests the Linux permission boundary, not a second PostgreSQL recovery run.

The only analytical source change is the completion step in `native/guardian.sh`: `find -P /output -mindepth 1 -maxdepth 1 -type f -exec chmod a+r -- {} +`. It is limited to the owned container's flat public-data output directory, does not recurse or follow symlinks, and does not change host-directory permissions. Normal completion fails if that step fails.

The SQL, archive protocol, restore points and numerical/source comparisons did not change. Nevertheless, the method identity changes, so all seven native cases were rerun and retained separately in [native-portable](../evidence/native-portable/index.json), along with fresh lifecycle checks. Existing browser receipts are not relabelled. Replay an original package against its exact archived source:

```sh
python scripts/verify_recovery.py --artifact evidence/browser/restore.zip --capture evidence/browser/capture.zip --receipt evidence/browser/restore-receipt.json --method-root evidence/methods/41179e6c4568a2c3f835e0d247cbb3b1a929620af0af361f03d778a28c372ab6
```

Hosted Linux native execution is the final portability check; its success is reported only after an actual completed run is retained.
