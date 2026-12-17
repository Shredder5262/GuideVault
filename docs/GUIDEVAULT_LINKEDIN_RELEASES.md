# GuideVault LinkedIn release banners

The existing announcement workflow now generates a 1200 × 628 PNG using only the product's own GuideVault wordmark on a navy/blue wallpaper. The same artwork is generated for every stable release; there is no version number, release message, website address, or other text on the image. The actual release URL stays in the post text. LinkedIn receives the image as attached media instead of the default GitHub link-preview card.

## Preview locally (no network or social post)

On Windows, from the repository root, use Python 3.12+ and Pillow:

```powershell
python -m pip show Pillow # install a compatible Pillow only if missing
python .github/scripts/linkedin_banner.py v1.5.1 --output "$env:TEMP\guidevault-release-banner.png"
python .github/scripts/test_linkedin_release.py
```

The generator uses the existing repository wordmark and needs no fonts. The local preview can be generated with any numeric stable version; the image does not depend on it. The GitHub Actions preview still requires an existing published stable GitHub release, just as before: dispatch `linkedin-release.yml` with `release_tag=v1.5.0` (or another existing stable tag) and `mode=preview`. Download the generated PNG from the run's Artifacts section; message text is in the run summary. Preview does not send anything to LinkedIn.

## Publishing

Publishing a stable GitHub release still triggers the existing announcement automatically. It verifies the token and member identity, registers a synchronous LinkedIn image upload, uploads the PNG, reserves the release with the existing pending marker, then publishes a public image post. If image registration or upload fails, no text-only post is published, and no pending marker is set. If the post request itself fails or times out after reservation, inspect LinkedIn before clearing the existing pending marker or attempting manual publish. Duplicate posted/pending markers are still respected.

The workflow uses the current `LINKEDIN_ACCESS_TOKEN` and `LINKEDIN_PERSON_URN` secrets. The existing Share on LinkedIn permission (`w_member_social`) and image-upload access are required. No new secrets are added. The live member token and actual image upload were not tested by the patch author. If the member app does not accept synchronous uploads, the workflow stops rather than publishing a potentially incomplete announcement. Verify the first actual release run. Do not log token or signed upload URLs.

The automated tests only exercise real local PNG rendering and mocked GitHub/LinkedIn API calls. No actual release or social post is created.
