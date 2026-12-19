# TabZ for Windows

A desktop controller for PokémonZ Tabs. Watch the game, pick a destination and training plan, or take over with **F8**. The mouse and keyboard locks are independent and start off.

## Play the beta

1. Download the **TabZ Windows ZIP** from [Releases](https://github.com/Fear1377/PokemonZ-TabZ-Client/releases). Choose the file ending in `-win64.zip`. GitHub's source archives omit the launcher and bundled engine runtime.
2. Use Windows 10 or 11 x64 with BYOND, your own account, .NET Framework 4.8 and Python 3.11 or newer with Tk. The original PokémonZ Tabs launcher is unsigned.
3. Extract the whole ZIP to a writable folder. Run **start-dashboard.cmd**. Click **Open game** if needed, sign in and load one character. Keep Live view on and turn the original trainer and Combat AI off.
4. For a short run, start in Tiny Pueblo and choose **One wild battle** and **Mellow Meadow**. Press **Start**. Keep an eye on the run. Battles and travel can affect your character.
5. Press **F8** to stop the trainer and release both locks. For manual play, use the original game window. Resume starts a new plan from the current game state.

**Recording** is optional. Install OpenCV and NumPy in the dashboard Python with `python -m pip install opencv-python numpy`. Enable **Record run** before starting. Videos and activity logs stay in the local `recordings` folder. Review recordings before sharing.

**If the game goes black**, check the connection in the original game. After a failed BYOND handshake, reopen the tab and sign back in. Wait for terrain and your character to load before restarting.

## What's verified

The recorded run walked from Tiny Pueblo to Mellow Meadow and defeated Rattata and Sentret. The run paused once for a sunlight fix. The game confirmed victory. The dashboard's later victory detection fix was verified on recorded frames. A continuous live run of this build is still pending. See [changes and limitations](CHANGELOG.md).

## Update or share

The title bar shows the version. Include that version and the selected plan when reporting a problem. Each Windows package also contains its exact Git commit in `REVISION.txt`. Use the link for a specific release to share a reproducible version with authorized testers. Private links require repository access. For a tester who only needs the client, share the Windows ZIP directly when you have permission to distribute its contents.

For source setup, tests and the release process, see [Development](DEVELOPMENT.md).
