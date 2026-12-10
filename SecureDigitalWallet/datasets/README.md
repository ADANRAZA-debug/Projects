# Authorized demonstration corpus

All four source adapters produce deterministic synthetic images from local code. Source references are dataset IDs. No adapter contacts a platform or a live website. The default General Scan processes 25 items per category.

| Source | Fixture content |
|---|---|
| Surface web | The first PNG is the byte-exact probe. Other items use the altered background image. |
| Social media | The first JPEG adds a small overlay and JPEG compression. It contains synthetic camera, editing software, modification time and GPS tags. Other items use the altered background image. |
| Deep web | Unrelated variants of the inverted probe. |
| Dark web | Unrelated variants of the inverted probe. |

The probe and edited JPEG test exact and near-copy behavior and metadata handling. They are graphic fixtures and do not measure classifier accuracy on genuine portraits or face swaps. No ground-truth claim about the classifier is inferred from these two images. A `<category>.disabled` file in this directory makes the corresponding dataset unavailable for a controlled demonstration. Results separately record source availability and the number of qualifying matches.

The worker recreates candidate image bytes from the source and item index. Rank workers calculate fingerprints on these bytes. GPU export and evidence review regenerate the same bytes and check them against the scan digest. Regenerate a scan after changing versions of image encoders if the bytes change.

The optional Instagram collection uses authorized encrypted vault uploads belonging to the signed-in account. Its descriptors carry the immutable source ID and optional permalink. The worker reads the local copy and computes its fingerprints. [Photo fixtures and licenses](photo_demo/README.md)
