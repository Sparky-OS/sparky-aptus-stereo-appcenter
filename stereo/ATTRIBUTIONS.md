Credits
=======

Sparky APTus AppCenter is by Paweł "pavroo" Pijanowski and Piotr "MoroS" Mrożek.
The edition keeps a copy of the main pages and scripts in its own package namespace, alongside the stereo tabs.
The installed original provides shared system helper programs.

The systemd project's zram-generator is by Zbigniew Jędrzejewski-Szmek, Igor Raits and наб, under the MIT license.
Debian packaging credits Debian Rust Maintainers, Clay Stan, Ben Westover and Arnaud Ferraris.
These names come from systemd-zram-generator 1.2.1-2+b2's /usr/share/doc/systemd-zram-generator/copyright.

zram-tools and its Debian packaging are by Jonathan Carter, under the ISC license.
This name comes from zram-tools 0.3.7-1's /usr/share/doc/zram-tools/copyright.
This entry installs Debian's systemd-zram-generator; zram-tools remains the person's independent choice.

Sparky Stereo OS, Daniel Ramos's edition of SparkyLinux (by Paweł "pavroo" Pijanowski).

SlimeVR Server and SlimeVR OpenVR Driver are SlimeVR projects.
The server is offered through its Flathub application dev.slimevr.SlimeVR.
The Linux driver archive is downloaded from SlimeVR's GitHub release, with its published SHA-256 digest checked before it is exposed to the person.
See https://slimevr.dev/ and https://github.com/SlimeVR/SlimeVR-OpenVR-Driver.

CODESYS 4 and the CODESYS Store are provided by CODESYS GmbH, who allowed the edition to list CODESYS 4 as a link to their store.
This entry only opens their store page; registration, terms and downloads remain with CODESYS, and nothing of theirs is hosted or installed here.
Their names and trademarks are theirs and are used only to name the program.
See https://store.codesys.com/en/codesys-4.html.

Vinci is by Dionatan Simioni, under GPL-3.0-or-later.
This entry downloads his unmodified AppImage from https://github.com/dionatansimioni/vinci/releases and checks the release asset's SHA-256 digest.
DaVinci Resolve is a trademark of Blackmagic Design Pty. Ltd.
Vinci is an independent project and is not affiliated with Blackmagic Design.
Resolve itself is not distributed by this package.

KamLynk is by Dionatan Simioni, under the MIT licence.
The AppImage includes Sony Camera Remote SDK libraries under Sony’s licence.
This entry downloads KamLynk from https://github.com/dionatansimioni/KamLynk/releases and checks the pinned SHA-256 before execution.

DisplayCAL is offered, never installed by default: this entry installs Debian's displaycal package (source displaycal-py3, https://github.com/eoyilmaz/displaycal-py3).
The names come from that package's /usr/share/doc/displaycal/copyright (3.9.19-3): Florian Höch (DisplayCAL, 2008-2018), Erkan Ozgur Yilmaz (the Python 3 continuation, 2022-2026) and Patrick Zwerschke, under GPL-3.
It drives ArgyllCMS by Graeme W. Gill (https://www.argyllcms.com/; Debian's argyll package), which Debian's package depends on.
DisplayCAL requires calibrator hardware, a colorimeter or a spectrophotometer; this entry says so beside its button.
The install action in the Info Centre's Stereo 3D and Deep Colour page is this entry's own action; the tools mechanism it reports sizes with is ORDER 565's.

[La Sarraz](https://huggingface.co/datasets/mini99/Gaussian-Splat/blob/3421ab991d9635a6e0003a52c3cfebdc070ee2ef/README.md) by mini99 is available unchanged under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The scene comes from the publisher on request for Harry Chen’s Spirula Studio.

[Codex CLI](https://github.com/openai/codex) by OpenAI, Apache-2.0.
The Chatbot page installs OpenAI's current release on request, read from OpenAI's own release host (releases.openai.com), for the person who asked, where OpenAI's own installer puts it, so that Codex CLI updates itself there.
Each time, the package archive is checked against the Sigstore bundle OpenAI's tagged rust-release.yml workflow signed for it and against the release's SHA-256 list.
Nothing of Codex CLI is pinned or carried in this package.

[Claude Code](https://code.claude.com/docs/en/setup) by Anthropic, under Anthropic's own terms (© Anthropic PBC, all rights reserved).
The Chatbot page installs Anthropic's current release on request, for the person who asked: the release's manifest.json is checked against Anthropic's OpenPGP signature (the key whose fingerprint Anthropic's setup page names), the program against the manifest, and the verified program places itself with its own `claude install`, as Anthropic's installer has it do.
Nothing of Claude Code is pinned or carried in this package, and nothing in it accepts Anthropic's terms or touches a sign-in.

Four agent harnesses published by the makers of the models they drive, each on npm's registry under the maker's own name, are offered on the same page through the npm way of the maker kind (row 809).
For each, the Chatbot page installs the maker's current release on request, for the person who asked, where the person's own `npm install --global` puts a package, so that the tool's own update reaches it; nothing of them is pinned or carried in this package, and nothing in it accepts a maker's terms or touches a sign-in.
Each time, the package is checked against the SHA-512 npm's registry records for it and the registry's signature of that record, against the SLSA build provenance its maker's GitHub workflow signed where the maker publishes one, and every package npm brings with it by `npm audit signatures`, with no install script run.

- [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) (`@deepseek-ai/dsh`) by DeepSeek and its contributors, MIT; a developer preview, as DeepSeek says, with its own [safety notice](https://github.com/deepseek-ai/deepseek-harness/blob/master/SAFETY.md) and [third-party notices](https://github.com/deepseek-ai/deepseek-harness/blob/master/THIRD_PARTY_NOTICES.md); built on Cordis by the cordiverse project.
- [Gemini CLI](https://github.com/google-gemini/gemini-cli) (`@google/gemini-cli`) by Google LLC and its contributors, Apache-2.0.
- [Kimi Code CLI](https://github.com/MoonshotAI/kimi-code) (`@moonshot-ai/kimi-code`) by Moonshot AI and its contributors, MIT; build provenance from MoonshotAI/kimi-code's release workflow.
- [Qwen Code](https://github.com/QwenLM/qwen-code) (`@qwen-code/qwen-code`) by the Qwen team (Alibaba) and its contributors, Apache-2.0; build provenance from QwenLM/qwen-code's release workflow.

The tree a card counts before the download is read the way npm reads it, by npm's rules for ranges ([node-semver](https://github.com/npm/node-semver), ISC) and for choosing a version ([npm-pick-manifest](https://github.com/npm/npm-pick-manifest), ISC); no code of either is carried.

[IRPF](https://www.gov.br/receitafederal/pt-br/centrais-de-conteudo/download/pgd/dirpf), the Brazilian personal income tax program, is the Receita Federal's own program, made by Serpro (Serviço Federal de Processamento de Dados).
The Receita's terms are those of its download page ("the programs developed by Serpro for the Receita Federal are the intellectual property of the Union and are licensed to the taxpayer for the purposes they are meant for"); the entry quotes them on its card and accepts nothing in the person's name.
The entry installs the newest year's Linux installer from the Receita's own host (downloadirpf.receita.fazenda.gov.br), for the person who asked, with the installer's own unattended mode; nothing of the program is carried in this package, and nothing opens a declaration, signs in to gov.br or sends data.
Other ways to install it were measured before this one and are credited for their ideas: the Flathub package br.gov.fazenda.receita.irpf2026 (kept by guihkx, with Fábio Rodrigues Ribeiro and Bart Piotrowski), Arch Linux's AUR package irpf (maintained by Daniel Bermond, with afterSt0rm and Márcio Sousa Rocha) and MestreLion's irpf installer (https://github.com/MestreLion/irpf), whose checksum list and per-user installation were read.
The check of the launcher archive's signature (receitajar.py) follows what jarsigner -verify reads.

OpenLogi is by AprilNEA and its contributors, under MIT OR Apache-2.0; its brand artwork is separately reserved (https://github.com/AprilNEA/OpenLogi).
This entry carries none of it: it downloads the maker's unmodified Debian package from the maker's own release page at the moment the person asks.
The public key it checks the signature against is the one written in the maker's own packaging/linux/install.sh, and the way it finds and checks the release follows that script.
The entry was first made by the GPT lane of 2026-11-18 (ORDER 27: the verifier staged from apt's authenticated archives, the apt lock fix, the ten-language Solaar advice), carried onto the current master and redone without a pinned release by the Claude lane of row 793.
Solaar is by Daniel Pavel and contributors, maintained also by Peter F. Patel-Schneider; its Debian packaging credits Stephen Kitt.
minisign is by Frank Denis.
