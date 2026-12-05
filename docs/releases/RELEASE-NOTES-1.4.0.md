# GuideVault v1.4.0

A major library-management and reading experience update since v1.3.1.

## Library and hardware documentation
- Game Manuals (formerly Manuals), Hardware Manuals, Strategy Guides and Magazines.
- Hardware manuals grouped by platform and System Hardware, Controller Hardware or Accessory Hardware; empty groups are hidden.
- Independent hardware naming rules and metadata; hardware documents excluded from game matching.
- Faster initial library loading, cached library views and lazy-loaded cover images.

## LaunchBox and metadata
- Improved platform-specific catalog imports, preview and connection feedback.
- Matching review, platform coverage, manual recovery and game relationship refinements.
- Separate manual and game identities, clearer manual publisher and game metadata fields.
- Microsoft MS-DOS canonical naming with legacy aliases.
- Magazine cover, featured and mentioned game relationships; experimental local recognition and table-of-contents analysis. Recognition accuracy varies by scan and layout; no claim of fully automated accuracy.

## Reader and library tools
- Embedded reader and navigation refinements, reading profiles and background management.
- Metadata Manager, JSON Write-Back, Organize Files and Format Conversion usability improvements.
- Independent naming templates and live path examples.
- PDF/CBZ conversion with optional original-file cleanup, disabled by default. Original retention on failed validation; conversion may lose PDF text, bookmarks or embedded content.

## Settings and administration
- Refined integration panels, single connection result notifications and compact logging controls.
- Improved Users, General, Account and Preferences layouts.
- Scrollable events and reading preset lists, responsive background gallery and Hardware Manuals preferences.

## Installation and upgrade
- Docker image: `ghcr.io/shredder5262/guidevault:1.4.0`.
- New installs use an empty data volume; users configure their own library paths and integrations.
- Existing installations: back up your persistent data before upgrading; retain the existing mounted data volume.
- See the repository README for installation instructions.
