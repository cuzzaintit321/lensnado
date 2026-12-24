# Security Policy

## Supported Versions

Security fixes are applied to the active `main` branch and the current `1.1.x` release line.

| Version | Supported |
| --- | --- |
| `1.1.x` (`main`) | Yes |
| `< 1.1.0` | No |

## Security Model & Safeguards

LensNado is a local-only desktop image viewer with no network client code, background daemon, or external API server. Key defensive controls include:

- **Input & Decoder Limits**:
  - Only regular files (`stat.S_ISREG`) within `MAX_FILE_BYTES` (256 MiB) are opened.
  - Pre-decode header checks (`QImageReader.supportsOption(Size)`) and post-decode assertions enforce `MAX_IMAGE_DIMENSION` (65,535 px) and `MAX_IMAGE_PIXELS` (100,000,000 px), rejecting malformed `<= 0` or invalid `QSize` metadata before allocating pixel buffers.
  - `.svg` and `.svgz` files are bounded to `MAX_SVG_UNCOMPRESSED_BYTES` (32 MiB) to mitigate compressed XML expansion bombs.
- **Filesystem & Symlink Safety**:
  - Folder scans (`os.scandir`) reject broken/cyclic symlinks, non-regular targets, and symlinks resolving outside the scanned directory.
  - PNG exports (`write_copy`) write and `fsync` a temporary file in the destination directory and atomically link it into place via `os.link` (or `O_CREAT | O_EXCL | O_NOFOLLOW` fallback), never overwriting existing files or following dangling symlinks.
- **Drag-and-Drop & UI Safety**:
  - Drop events only accept local `file://` URLs with empty hosts whose target paths exist on disk, capped at `MAX_DROP_URLS` (1,000).
  - Status labels and error/info dialogs enforce `Qt.PlainText` to prevent HTML/rich-text injection from untrusted filenames or decoder error strings.

## Reporting a Vulnerability

Please **do not** disclose security vulnerabilities in public GitHub issues or pull requests.

Report suspected vulnerabilities privately via one of:

1. GitHub Private Vulnerability Reporting / Security Advisories on `cuzzaintit321/lensnado` (if enabled).
2. Contacting the copyright holder directly via [https://jasonpauledwards.com/](https://jasonpauledwards.com/).

Include reproduction steps, affected version/commit, and sample input characteristics where possible.
