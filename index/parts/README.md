# Full DriverPack index – Alpha 6

Upload all nine binary files named in manifest.json to this directory (index/parts/). Extract the supplied DriverFinder_index_parts.zip on your computer first; do not upload the outer archive.

Each of parts 01–08 is 24 MiB; part 09 is 3,051,511 bytes. GitHub Actions verifies each part and the complete original ZIP (204,378,103 bytes), then publishes DriverFinder_3.0_index.zip to the existing v3.0.0-alpha.6 release. No EXE rebuild is necessary. Upload all parts in one commit if possible. Missing parts cause the push-triggered workflow to skip publication; a manual run reports failure until they are present. The workflow never overwrites a published asset. The Alpha 6 executable already expects the resulting ZIP at this release URL.

Workflow: .github/workflows/assemble-index.yml
