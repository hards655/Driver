# Full DriverPack index – Alpha 6

Preferred input: upload **DriverFinder_index_parts.zip** as a single asset to the existing release **v3.0.0-alpha.6**. Do not unpack it locally or rename it. It contains exactly nine root-level parts. Then open Actions → Assemble full DriverPack index and publish release asset → Run workflow (main). Release edits/publication can also trigger the workflow, but asset uploads alone are not guaranteed to emit a release event.

GitHub Actions downloads the outer ZIP, validates entry names and sizes, extracts only the nine expected files, verifies the SHA256 of each part and of the reconstructed original ZIP (204,378,103 bytes), and publishes DriverFinder_3.0_index.zip alongside the executable. A valid existing final asset is verified and left unchanged. Neither the input ZIP nor existing EXE assets are deleted. No EXE rebuild is necessary.

Alternative: upload all nine separate parts to index/parts/ as before, or directly upload the original full DriverFinder_3.0_index.zip. Missing inputs skip publication on push or release events, and fail a manual run with instructions.

Workflow: .github/workflows/assemble-index.yml
