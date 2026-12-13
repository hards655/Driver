# Delorean API integration preview

Static analysis of the provided DriverPack 17 Online NSIS payload revealed a JSON POST to http://update.drp.su/api/select, API version 1.1, a devices/model/windows/limit payload, markers hooks/dependencies, and ranked response body.data[].drivers. The relative link is appended to /driverpacks/repack on dl.driverpack.io. Original transport used x-drp-* tracking headers. This implementation uses HTTPS only, no original client/computer IDs, no telemetry or installer hooks. Request-local device IDs and an empty model are intentional privacy-preserving deviations; live API compatibility is not established. The user-enabled DriverFinder online scan attempts this API first, then uses its existing catalog fallback when appropriate. Explicit 403/429 stops new remote catalog requests; cached packages and Windows Update remain available. Metadata never grants installation permission. Existing INF/CAT verification, safe extraction, and PnPUtil path remain unchanged.

The original ZIP and checksum are kept unchanged. CI copies drp_api.py and tests to the extracted tree and applies exact-anchor edits using apply.py. The v0.7.23 Windows build is published as a new prerelease with EXE and SHA256 only if tests and build succeed; v0.7.22 is not replaced. No live Windows test or successful remote API response has yet been established.

## v0.7.23 metadata-first scan

Scan compares reported and installed versions numerically using normalized vendor names, shows preliminary results before downloading, and does not automatically download ZIP/CAB packages during scan. Equal/older same-vendor packages are not selected. Newer and missing versions are candidates, not verified installable updates. Generic Microsoft replacements require Windows ranking. Unknown comparisons are excluded from the bulk candidate set; explicit checking is available where safe. A mismatch between advertised and actual INF version blocks automatic installation. The API batch limit remains 64.

## v0.7.24 branding

Public product name: Driver finder by Filonenko v2. The executable, UI, native splash and Windows version metadata use the new name. The v0.7.23 Delorean lookup and metadata-first behavior are unchanged. New release tag v0.7.24 preserves the previous published release.

## v0.7.25 regression fix

The built-in public ZIP index previously removed its URL from metadata without adding the `zip` key required by metadata comparison. That discarded Intel/Realtek versions. The cache now binds each entry to its exact ZIP. A denied Delorean request stops new DriverPack requests but does not stop cached results or the separate Windows Update / optional Microsoft Catalog scan. The latter has a 64-request cap for eligible devices, retains throttling and stops on denial. Regression tests cover the reported 109-device scan with two cached candidates and a simulated 403. This cannot grant access to the external Delorean API; live access remains unconfirmed.
