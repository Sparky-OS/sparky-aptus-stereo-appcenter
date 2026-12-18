
The shared zram action activates dev-zram0.swap immediately after installation.
It stops the swap before its setup service and removes the package only after both stops succeed.
The complete operation runs under the shared problems engine so a failed start, stop or package change retains the same repair until it succeeds.
A restart is mentioned only when systemd is not running, with that reason.

Removal checks the setup service’s Result and the device’s disksize, because systemctl stop can succeed when ExecStop fails.
A failed reset leaves the package installed and a repair in the engine.
The explicit repair retries Debian’s device reset only after swap is inactive, then removes the package.

Removal temporarily masks the swap unit at runtime while APT runs: its logind inhibitor can otherwise pull the stopped swap back in. Existing runtime masks are retained; only the action’s own mask is released, including on failure. Final swap inactivity is checked after APT.
The mask is installed only after swapoff and setup reset have completed. Reloading a mask on an active generated swap can remove the ordering that keeps reset behind swapoff.

The start page lists edition packages from sparky-os/lists in the 3D emulation, stereo tools and VR sections.
Package actions read the generated /etc/apt/preferences.d/sparky-stereo-only-ours policy supplied by sparky-stereo-apt.
Only names covered for the native architecture require a trusted Sparky Stereo OS candidate.
Other names use APT's candidate from the configured signed archives; unavailable names are omitted from the page.
Only-ours names stay visible with their retained failure and Repair when the edition candidate is missing.
Installation requests the exact candidate version and explicitly refuses unauthenticated packages.
An unavailable edition candidate is a retained problem, never a request for Debian's replacement.
The system Flathub remote supplies SlimeVR; this package never adds a remote.
The SlimeVR OpenVR Driver ZIP is offered as a verified download in /var/cache/sparky-aptus-stereo-appcenter.
It is marked Downloaded, not Installed: SlimeVR's linked instructions explain registration in the person's SteamVR installation.
The checksum is pinned to the v6.0.0 release asset digest from GitHub's release API.
Hardware Setup owns the NVIDIA and AMD choices.
CODESYS 4 is a store link, of the kind `store` since 0.1.15 (ORDER 10): a link to the vendor's own store page and nothing else.
Every recognized changing action runs under the existing problems engine, with a fixed repair command.
All other URIs and extra arguments pass to Paweł's installed handler unchanged.

An entry that is not installed shows, beside its button, the install-time downloads it brings: the packages apt would install for it (python-apt marks them in memory, nothing changes) whose control file declares Sparky-Install-Download-Size and Sparky-Install-Download-Source, with the size and the source, on a metered connection (NetworkManager says yes or guess-yes) and also, said, when NetworkManager cannot be read.
The declaration, the metered test, the setting Sparky::Install-Downloads::Announce and the words in the nine languages are those of sparky-stereo-apt's reader (/usr/lib/sparky-stereo-apt/sparky_install_downloads.py), the same one apt's own notice uses: one declaration, one reader, two front ends. A package that cannot be read is an error the page shows, never a missing note.
FlightGear is an entry since 0.1.4: its data downloader, flightgear-data-installer, declares 1.75 GiB from SourceForge.

An entry's tools arrive with the entry (0.1.9).
A program an entry offers may need packages to run: Vinci needs podman, distrobox, fuse3 and bsdextrautils, KamLynk needs fuse3, a Flatpak entry needs flatpak.
The entry declares them (`tools` in its row; `KIND_TOOLS` in tools.py for a whole kind), and the package never depends on them, so a system that never installs the entry never gets them.
tools.py is the one mechanism: `plan` reads `apt-get -s` for the tools that are missing (the packages apt would install, their download and disk sizes, their archive) and refuses with apt's reason when one cannot be installed; `lines` says it on the entry's page and in the action's output before anything starts; `download` hands the same plan to sparky-stereo-apt's reader, so the metered notice names the program's download and the tools' together; `ensure` downloads every archive, then installs; `release` runs when the entry is removed.
The order of an AppImage entry is: plan and say, download the program and verify it, the tools, then the placement; a failure at any step is said and leaves no application.
Tools that are already installed are left alone: no reinstall, no upgrade, no notice.
Only a mark changes: a declared tool that apt had installed automatically is marked manual while the entry is installed, because apt's autoremove could otherwise take it from under the program.
Removing an entry removes no tool: the ones the entry brought or marked (recorded in /var/lib/sparky-aptus-stereo-appcenter/tools) are marked as automatically installed unless another installed entry declares them, and apt's own rule decides from there; the entry names the ones it brought.
An installation that fails after its tools arrived does the same.

PJeOffice Pro is an entry of Office, Documents since 0.1.13 (ORDER 18), the first package entry of a main page (`kind: apt`, `section: main`, `sizes: true`, `problem_key: install`).
It installs sparky-pjeoffice, whose setup fetches CNJ's program from CNJ's own address; the package declares that download (`Sparky-Install-Download-Size`, `Sparky-Install-Download-Source`), so the card says before the button, whatever the metered setting is, its size and address (`declared_lines`), then apt's sizes for the package and what it depends on and recommends (OpenSC, pcscd and libccid come with it as the package's Recommends: the app center package depends on none of them), then the shared metered notice when the setting asks for it.
`actions/entry status ID` answers for it (installed, tools, download, declared) and the page reads that. A failed setup shows the engine's own sentence for the package (`kept_problem`, the row's `problem_key`) after apt's exit status.
Paweł's page carries the link (`aptus://offdoc_pjeoffice`) in both trees.

DisplayCAL is an entry of the Tools and utilities section since 0.1.10 (ORDER 575).
It is offered and not installed: nothing on the image depends on it, because its colour measuring needs calibrator hardware (a colorimeter or a spectrophotometer), which the card says beside the button.
The row is `"sizes": true`: tools.py simulates the entry's own program the way the action installs it (Debian's displaycal with its Recommends, and what it depends on, ArgyllCMS among it) and the card and the action say apt's sizes first.
`actions/entry status ID` answers for one entry without the cost of the whole page; the Info Centre's Stereo 3D and Deep Colour page asks it for DisplayCAL and runs `pkexec actions/entry displaycal install` from its button.
An install that fails says why in the person's language: apt busy (the lock is held), no network, a package the sources do not offer, or apt's exit status with its own lines above.

## The store-link kind (`kind: store`, 0.1.15, ORDER 10)

For a vendor who allows exactly a link: nothing of theirs is fetched, installed, mirrored or hosted, and the app center's Depends do not change.
A row carries `vendor`, `store` (the store's name), `domain` (the vendor's own domain), `url` (https, on that domain or a subdomain, no credentials, no port) and `note` (the key of one plain sentence on what the program is); storelink.py checks the address at the click and tests/store.py checks it in the data.
The card says, before the button and in the ten languages: what the program is, who makes it and that the names are theirs, that the button opens the store in the person's web browser, that the person registers there if it asks and downloads under the vendor's own licence agreement, that Stereo APTus installs and downloads nothing, and the address as text.
The button is `aptus://stereo_entry_ID_open` (a stereo section) or `aptus://storeopen_ID` (a main page's entry); the handler opens the address with `xdg-open`, as the person: run as administrator (the app center starts through pkexec), it drops to the user named by PKEXEC_UID with setpriv and never opens a browser as root. A failure, or a system without xdg-open, is said in a window with the address to open by hand.
The page makes no request of its own: the address is text, never a link.
To place the entry on another page, change the row's `section` (one of the five stereo sections); to put it on one of Paweł's pages, move the row to `main-entries.json` with `"section": "main"`, `page` and `key`, and add the link `aptus://KEY_ID` to his page in both trees, as PJeOffice Pro's.
The next vendor is one row and one sentence in the ten languages.

## The maker kind (`kind: maker`, 0.1.25, row 776): a tool that releases often and updates itself

Daniel, 2026-12-13, on 0.1.24's pinned Codex CLI: "what's the point of a pinned version like this? never requested this. no no"; and, 2026-11-21, for a program the person chooses: "keep vibe behaviour, we don't ship it installed".
So nothing of such a tool is in this package: no version, no size, no checksum, and no step of ours refreshes one.
makers.py is the one mechanism; a row names its maker's way (`maker`: codex, claude), its `command`, its `tools` (the verifier) and four sentences (`note`, `update_note`, `verify_note`, `removal_note`).
When the card opens, the person's side reads the maker's current release and the card says its version and size, read just now, with the shared metered notice.
Install, in this order: the tools as root through tools.py; then, as the person (setpriv to the user pkexec names, never root): the release read again, a new private folder in their home, every file fetched and checked against the maker's record, the release verified against what the maker signs at that moment, the files placed where the maker's own installer places them, the tool asked its version.
Codex CLI: the package archive of OpenAI's latest release, read from OpenAI's own release host as OpenAI's installer reads it (`https://releases.openai.com/codex/channels/latest`, then a HEAD for each file's size, which that record does not carry; no request to GitHub's API, which allows an address without a sign-in 60 requests an hour), checked against the Sigstore bundle OpenAI's tagged `rust-release.yml` workflow signed for it (cosign) and against `codex-package_SHA256SUMS`; placed in `~/.codex/packages/standalone/releases/VERSION-TARGET` with `current`, `auto-update-version` and `~/.local/bin/codex`, as https://chatgpt.com/codex/install.sh places it, because Codex recognises only that place as its own installation and updates itself there (`codex update`; a copy elsewhere answers "Could not detect the Codex installation method").
Claude Code: Anthropic's latest release; `manifest.json` checked against Anthropic's detached OpenPGP signature (gpgv; the key is fetched from Anthropic at that moment and must have the fingerprint in the row's `signer`, the one Anthropic's setup page names), the program against the manifest, then placed by the verified program's own `claude install`, as https://claude.ai/install.sh has it do (`~/.local/share/claude/versions`, `~/.local/bin/claude`; `claude update` works there).
The card shows the version as the tool answers it ("Installed for you · …") and Uninstall; removal takes what the maker's way placed and leaves the person's settings and sign-in (`~/.codex`, `~/.claude`, `~/.claude.json`), and says so.
Each failure is said in the person's language and leaves nothing of the tool: no network, no release for this computer (the host answers 404), the host refusing or limiting this address (403, 429; with the time to try again when the host names one), the host failing (500 and above), any other answer by its number, a certificate this computer does not trust, a host that gives no size, a download that does not match what the maker signed, a verifier that cannot be installed (tools.py), no room in the home folder, a command place that holds something the maker's way did not put there, the maker's program unable to place itself, the tool not answering after its placement (it is removed again).
The action carries the person to the engine's command as `--person UID`, so a repair from the one engine installs for the same person.
The page link is `aptus://accbot_codex` and `aptus://accbot_claude-code` in tree 9's Accessories, Chatbot.

## The Receita's yearly program (`maker: receita`, 0.1.28, row 892): IRPF, and the programs that follow it

The Receita Federal's programs are yearly: a new edition each March, corrections inside the season, and the program updates itself from the Receita's own record (latest.xml).
So, as for the other makers, nothing of the program is pinned here: no year, version, size or checksum.
When the card opens, the person's side reads the Receita's own download page (`source_page` of the row), takes the newest year's Linux file (`IRPF<year>Linux-x86_64v<version>.sh.bin`, or `.bin` before 2023) on the Receita's download host and asks that host for its size (a HEAD).
Install, as the person, never as root: the file is fetched within that size into a private folder beside the place, run with its own unattended mode (`-q -dir`, which shows no window and no terms screen; the installer brings its own Java 17, so no Java is installed), and checked: SERPRO's signature on the launcher archive `irpf.jar` (receitajar.py: the PKCS#7 chains to a root the computer trusts, its subject is SERPRO, every digest of the manifest and the signature file matches, and no file is outside the signature).
The Receita publishes no checksum for the installer and signs only that archive; the card says so, and a failure of any step deletes everything the installer put down.

The new edition is tested before it takes any place: it is installed in a work folder beside the base folder, its signature on `irpf.jar` is checked there, and its own Java and the libraries of its window are tried there. A failure at any of those steps changes nothing the person had, and says so. Only then does it take the place of the year's edition, in one rename of the kernel (`renameat2` with `RENAME_EXCHANGE`, so the old edition lands in the work folder, which is deleted); where the file system refuses the exchange, two renames in a row with the signals held, the old edition going back if the second fails. The record (`.aptus-receita`, key=value lines), the lock (`.aptus-lock`) and the work-folder name (`.aptus.*`) are the ones SparkyLinux's own app center uses, which this package depends on, so both can install, read, reinstall and remove the same folder. Where the two-rename swap is cut between its renames, or its give-back fails, the old edition stays in the work folder as `previous` and the next install or removal puts it back where its year has no folder. What the entry did not place is the person's: the list of placed files (`.aptus-placed`) is the one SparkyLinux's app center writes and reads, and a reinstall, a removal and the clean-up of a work folder delete by it only, carrying the person's files into the new edition or leaving them with a mark (`.aptus-kept`); the program's saved options (its Java preferences node) are cleared by a reinstall and a removal. A lock on a file in the base folder lets one installation or removal run at a time (a second says so and changes nothing); a work folder left by a killed run is deleted by the next install, under the lock. The check of the signature is told apart from its failure: no `openssl` or no certificate store says that it could not be checked (which says nothing about the file), a signature that does not match says that it does not. The signature's date and revocation are not checked: the card says so.
Then the folder `~/.local/share/receita-federal/IRPF<year>` and the menu entry `receita-irpf<year>.desktop` are in place, and the program's own Java is asked `-version` and its window's libraries are looked up.
A year is a folder of its own: this year's edition beside last year's, which stays for a rectification; the card of an installed program asks the Receita and, when it lists a year the person lacks, says so and offers Install again.
Uninstall takes every folder and menu entry this entry placed (a folder that carries no mark of this entry is never taken) and nothing else: the declarations (`~/ProgramasRFB`) and the program's records (`~/.rfb`, `~/.irpf`, `~/.receitanet`, `~/.java`) are never read or touched.
The next of the Receita's programs (GCAP, the rural activity ledger, ITR) is a row, a page link and the strings; the way is `Receita`'s `INDEX`, `LINK` and name of the launcher.

## Tests

`python3 tests/entries.py`, `tools.py`, `displaycal.py`, `zram.py`, `pjeoffice.py` and `store.py` run with no package manager and no network; run them where python3-apt is installed (a container).
What the package gets from elsewhere is found by `tests/layout.py`: the reader of the install-time download declaration (sparky-stereo-apt) from `SPARKY_INSTALL_DOWNLOADS_LIB`, the edition's build tree beside this folder, or the installed package, and Paweł's pages (`main/`), which it lays down from the tracked tree `9/` with `package_main.py` into a folder removed at exit.
When one of them is missing the test stops and names it.
The ten required languages hold every key of English; the eleven older page languages hold the sentences of the older versions and read the rest in English.

Phone as a camera is an entry of Graphics, Others since 0.1.16 (ORDER 25), beside Kamoso and Webcamoid (`kind: apt`, `section: main`, `sizes: true`).
It installs sparky-stereo-phone-camera, which brings DroidCam's client, scrcpy (its camera mode, the fully open way), adb and the virtual camera module (v4l2loopback-dkms) as its own Depends; the app center depends on none of them.
The card says in the ten languages what each program is and what the phone needs (the DroidCam app from the phone's own store, or USB debugging and Android 12 or newer for scrcpy), that scrcpy's package fetches its small phone-side server from the project's release page and checks its SHA-256, and that the phone appears as the camera "Phone camera".
The page is the row's `page` and `key` and Paweł's link in both trees: moving the entry to another page is those two fields and the two link lines.

### The npm way (`maker: npm`, row 809): a maker that publishes its tool on npm's registry

DeepSeek Harness (`@deepseek-ai/dsh`), Gemini CLI (`@google/gemini-cli`), Kimi Code CLI (`@moonshot-ai/kimi-code`) and Qwen Code (`@qwen-code/qwen-code`), on Accessories, Chatbot.
Each maker publishes the tool on npm's registry under its own name, and the tool's own update installs the newest release with npm into the same place (Gemini CLI's automatic update, `qwen update`; `kimi update` names the npm command; DeepSeek Harness has none and npm's own command does it).
So the copy goes where the person's own `npm install --global` puts a package: the prefix their `~/.npmrc` names, or `~/.local`, which the entry then writes to `~/.npmrc` (npm's documented way to install without the administrator) and says so on the card and after the install; the line stays when the program is removed.
A row names the package, its command, the tools (Node.js, npm and openssl from Debian, and cosign where the maker signs build provenance) and the maker's repository whose release workflow must have signed it (`provenance`).
The card reads the maker's current release and the whole tree npm will install from the registry's own abbreviated records (npmtree.py: npm's ranges and its choice of versions, one record per package name, a one-byte ranged GET for each tarball's length), and says the download, the count of packages and the unpacked size before anything is fetched; the maker's own Node.js requirement (`engines.node`) is checked against the Node.js installed or offered by apt, and a Node.js too old is said with the maker's range and the version found.
Install, as the person: the tarball fetched and checked against the SHA-512 the registry records, the registry's ECDSA signature of `NAME@VERSION:INTEGRITY` checked with openssl against the key the registry lists, the SLSA provenance checked with cosign (a workflow under the maker's repository, GitHub's issuer, the tarball's digest) where the row names it; then npm installs it into a private folder with no install script run and a private cache and configuration, `npm audit signatures` checks every package npm brought; only then is the package's folder moved into the prefix and its commands linked as npm links them, and the tool asked its version.
Removal takes what `npm uninstall --global` takes (the package's folder and the command links into it) and leaves the person's settings (`.dsh`, `.gemini`, `.kimi-code`, `.qwen`).
A command name that another program of the system already has (Debian's `dsh`, the distributed shell) is said on the card.

Anthropic's Agent Skills is an entry of Accessories, Chatbot since row 808, beside Codex CLI and Claude Code (`kind: apt`, `section: main`, `sizes: true`, `aptus://accbot_anthropic-agent-skills` in tree 9).
It installs the edition's package anthropic-agent-skills: 14 skills of Anthropic's public collection, unchanged from one commit, after a licence table per skill and per bundled part (five left out for a part that states no licence).
The card says in the ten languages what they are, that they are Anthropic's work under the Apache License 2.0 with fonts under the SIL Open Font License, which partner programs find them from the next login (sparky-stereo-skills links them, the person's own skill of a name always winning), and the command that links them at once; apt's sizes come before the button.
The app center depends on nothing of it.

A removal that could delete nothing (the list of placed files is missing) is a failure that says where the program is; its menu entry and saved options stay. An earlier edition kept in a work folder because its list is missing is deleted only by its list, never as a whole folder.

OpenLogi is an entry of the kind "signed-deb" on Accessories, Devices (row 793, 0.1.29; first made in ORDER 27, 0.1.18, with a pinned release).
Nothing of its release is written in this package: no version, no size, no checksum. `makers.py` (class OpenLogi) reads, as an account with no rights, the page the maker's own installer reads (https://github.com/AprilNEA/OpenLogi/releases/latest, where it redirects) and the three sizes from the host; no code host API is used, so its hourly limit does not apply, and every HTTP answer is said for what it is.
`signeddeb.py` copies the three files (the package, its minisign signature, the release's SHA256SUMS) into a folder no one else can enter, verifies the copies as the maker's installer does (the signature against the maker's key, written in the row as its "signer", then exactly one valid SHA256SUMS entry), and installs the verified copy with `apt-get --no-remove`.
minisign comes at install time (the row's tools; the app center depends on none of them): it is fetched from apt's authenticated archives with the libraries it needs, extracted privately and run from there; it is never installed (since 0.1.30; `dpkg -s minisign` says not installed after the install, a row on an image without it), so a rejected package leaves the packages and dpkg's log as they were and an accepted one leaves only the program.
A copy the maker's own update put there, newer than the release found, is left as it is and said. Removal is apt's; the person's OpenLogi settings stay.
Since 0.1.30 (row 793, continuation 1): the root copy of each fetched file opens it without following a link and without waiting on a pipe, and reads only a regular file, at most its announced size plus one byte; a latest-release answer that is not a redirect to a release page of the maker, or whose tag is not a version number, is said as what it is (`maker_moved`, `maker_tag`, ten languages: English until translated) and nothing is installed; the OpenLogi card sits in the Devices table's row (a stray row after the table's body was removed from the pages of Sparky 8 and 9); the tests that said "nothing pinned" now read the rule (no version number, no digest, no byte count in the row, the maker's class or the strings) and a control shows the rule can fail.
Since 0.1.31 (row 793, continuation 2): a failure of the signature checker (it was not found, a library is missing, it crashed, or minisign stopped on an error before any check: statuses other than 1) is told as that, with the checker's own first line and "nothing was installed, this says nothing about the package"; only minisign's status 1 ("Signature verification failed") says the package does not match its signature, and a SHA-256 that does not match SHA256SUMS has its own sentence; a package whose own Version is not the release's version (equal, or followed by -, + or ~) is refused with both versions said (SHA256SUMS is not signed, so an older signed release under a newer name would pass); the staged checker is extracted from the plan's archives only (a cache file that is not in the plan is not read), apt's cache keeps the two archives (`apt-get clean` empties it), and a folder of root's left by a killed install (`aptus-verifier-*`, `aptus-signed-deb-*`, no running process holds it) is removed at the next install, in one line.
`actions/entry size openlogi` says the size from the maker now (Hardware Setup shows it in its plan); `actions/entry openlogi install` is the one implementation of the verified download that Hardware Setup uses.
