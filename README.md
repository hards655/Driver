# Driver finder by Filonenko v2 — 3.0.0-alpha.3

The maintained source is in `src/`. There is no patch folder or patch-application step. Previous releases and source are preserved in Git history.

## Search and installation

- Default: Windows Update and Microsoft Update Catalog. The latter requests search pages and individual metadata cards, checks AMD64, Windows product and exact Windows-reported Hardware/Compatible IDs, then compares installed and available versions and vendors. Only user-selected candidates are downloaded. No CAB/ZIP is downloaded during scan.
- Optional: DriverPack / local Drivers folder. Delorean API retains batches of up to 64 devices; an HTTP 403 or 429 stops new requests to that provider. It cannot be made available by changing the application alone. Saved ZIP metadata is explicitly labelled.
- Same-vendor equal/older versions are not selected. A generic Microsoft driver may be a vendor replacement candidate, not a proven numeric upgrade. Unknown/different vendor, risky and unsupported classes are not bulk-installed.
- Microsoft lookups are bounded and deduplicated (64 searches and 160 detail requests per scan), stop on 403/429, and show partial status if limited. Metadata is not a guarantee that Windows will install a driver. The existing INF/CAT, Windows ranking, restore point, PnPUtil and post-install device verification are retained.

Build on Windows x64 with Python 3.12, Go and WebView2 prerequisites: run `src/Build-Single-EXE.cmd` or `python src/build.py`. GitHub Actions builds and tests the tracked source, then publishes the EXE and SHA256 as a new prerelease. The old release is not overwritten. Live DriverPack access and physical-hardware installations are not certified.

## DriverPack SQLite alpha.2

See [the index guide](src/DRIVERPACK_INDEX.md). The new path turns local metadata into candidate HTTPS repack ZIPs, verifies the indexed INF/version and Windows ranking before quiet native installation, and optionally uses a local ZIP cache. The supplied archive contains metadata, not driver packages. CDN availability and real hardware are not certified.

## Alpha.3: GitHub index and BitTorrent

See [the index guide](src/DRIVERPACK_INDEX.md). Publish the supplied compact index in [index/](index/README.md) once; no end-user database installation. BitTorrent selects only the exact DP_*.7z archive, extracts the indexed driver directory and uses existing INF/CAT and Windows ranking guards before quiet installation. Live torrent availability and hardware installation are unverified.

## Alpha.4

DriverPack ZIP.torrent first, HTTPS ZIP fallback, exact 7z torrent as last resort when indexed. Same verification and quiet installation guards. Alpha 6 uses the full pinned SQLite ZIP from GitHub Releases. Upload `DriverFinder_3.0_index.zip` to release `v3.0.0-alpha.6` (204,378,103 bytes, SHA256 `775e86ddcd6fdc9565f7c2e228925b1acbc352fcadbe02bd5bf530078a2d6ada`). The database stays in RAM; allow over 1.5 GiB peak. A missing asset marks DriverPack lookup partial. Live peer availability and physical hardware remain unverified.

## Alpha.5

The desktop searches the GitHub index directly, without DriverPack Delorean API, public catalog or local driver folder lookup. Microsoft sources remain independent. DriverPack download servers are only contacted after user confirmation. The pinned index file must be present on `main`.
