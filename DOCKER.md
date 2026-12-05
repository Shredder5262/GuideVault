# GuideVault Docker container

See the [Docker installation and update guide](docs/INSTALL_DOCKER.md) for current instructions, including generic host paths, persistent application data and library mounts.

See the [example Compose file](compose.example.yaml) for a ready-to-adapt configuration.

The published image includes Poppler (`pdftoppm`, `pdftocairo`) for PDF conversion and Tesseract for OCR. For local builds, see the [development instructions](README.md#development), including the ImageSharp license requirement.
