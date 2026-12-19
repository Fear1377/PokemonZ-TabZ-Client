# Development

Use one checkout for this project. The Git history contains the client, trainer, route planner, test fixtures and project references. The original Windows host executable and Python environment are verified separately and shipped with Windows releases. The custom host adapters in site-packages are tracked.

## Set up a new checkout

Install Git for Windows, Python 3.11+ with Tk and BYOND. Clone the private repository with an authorized account. For a small initial checkout use `git clone --depth 1 https://github.com/Fear1377/PokemonZ-TabZ-Client.git`. Download a matching Windows ZIP from Releases. Run these in the repository root, replacing the ZIP path as needed.

```powershell
python -B release.py restore "$HOME\Downloads\TabZ-v0.1.0-beta.1-win64.zip"
python -B release.py test
.\start-dashboard.cmd
```

Restore verifies the embedded runtime and launcher hashes before copying missing files. It leaves tracked code and existing data in place. Keep the bundled interpreter separate from your system Python. Use system Python for Tk and optional recording packages. The test command exercises Windows hooks on a separate desktop and does not drive a live game.

## Work in one folder

Close the trainer before updating. Use `git status -sb`, then `git pull --ff-only` on a clean main branch. Make changes on a branch, run the tests, review `git diff`, stage specific paths, and check `git diff --cached` before committing. Push the branch and merge it after review. A tag gives you a named point in history without copying the project folder.

- `ui/` contains the dashboard, recorder, input guard and session handling.
- `review/PokemonZ-Tabs-2.6.1/PokemonZ-Tabs-2.6.1/` contains the original layout expected by the launcher. The engine lives in `bot/level-run` and `bot/levels`.
- `review/Attacks`, the move workbook and the world map are source references. They stay out of the Windows download.
- Avoid committing recordings, credentials, new session captures, personal state, dependency folders and release ZIPs. Inspect any new reference image for chat and identifiers before tracking it.

## Publish from the maintainer's PC

After building and tagging the release, run `publish-version.cmd`. It previews the files before publishing. Sign in as the repository owner in Git Credential Manager when prompted. The helper verifies the private destination, pushes main and the tag without force, and checks uploaded SHA-256 digests before releasing the draft. The first beta also uses the edited Mellow Meadow demo from the maintainer's recordings folder. To publish without the video, use `python -B publish.py --publish` with Git already signed in. Run `python -B publish.py` for a local file check.

## Prepare a version or publish manually

1. Update `VERSION` and `CHANGELOG.md`, run `python -B release.py test`, and commit the reviewed changes on main.
2. Run `python -B release.py build` from a clean checkout. It builds from HEAD, checks the extracted package and runs all suites with clean fixtures. The temporary checkout is removed on completion. Keep only the release packages you need in `dist`.
3. Create an annotated tag matching the file, such as `git tag -a v0.1.0-beta.1 -m "TabZ Windows beta"`. Push main and the tag with `git push --atomic origin main v0.1.0-beta.1`. Never reuse a published tag.
4. Create a GitHub release for that tag, mark pre-release builds accordingly, and attach the Windows ZIP and its SHA-256 file. Include known limitations. Verify the uploaded size and checksum. Use the release page for downloads.

Repository access includes the source and reference files. Keep access private unless the owner decides otherwise. No new license for the game or third-party assets is granted here.
