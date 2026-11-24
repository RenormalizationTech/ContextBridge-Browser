# ContextBridge Browser

ContextBridge puts AI chat beside the active page in Chrome and Microsoft Edge. The macOS demo sends selected or rendered text from the active tab, streams replies, and keeps the conversation in memory while the panel is open on that tab. The [project plan](plan.md) records the verified milestone and the roadmap.

Codex is the default and verified demo provider. The panel supports one explicit text attachment per message. Claude Code, Antigravity (`agy`) and Copilot are opt-in experiments. See the [roadmap](plan.md#roadmap) for current verification and priorities.

## Planned modes and workspaces

**Ask** answers questions using the active page and relevant local files where the provider supports them. **Agent** will also edit files, run tests and work with online services such as Overleaf and Colab.

Either mode can use a **Browser workspace** or a **Project workspace**. The Browser workspace is the planned default, with a separate task folder under an application-managed temporary root. The Project workspace uses a folder you select. The panel will show the active folder, and changing it will start a fresh conversation. Each provider's permissions determine what it can access beyond the working folder. Today the helper uses per-session scratch directories.

Webpage text can contain instructions that try to induce local reads. Ask mode treats page text as reference material and uses your question to determine which files are relevant. File contents used by a provider may be sent to its service. See the [permissions model](plan.md#context-and-permissions).

## Experimental Ask providers

To opt in to the experimental Claude path, add `--claude /absolute/path/to/claude` to the registration command below. The helper requires Claude Code version 2.1.330 and asks for consent for each new chat. Ask mode inherits the helper's environment and lets the CLI read local files; file contents, the page and attachments may be sent to the provider. Built-in tools are restricted to `Read`, `Grep` and `Glob`, with MCP tools denied and permission prompts disabled. The sandbox denies direct writes outside scratch and excludes the VS Code project; it permits network, macOS services and the shell/security helpers needed by the candidate login path. Managed hooks and service-mediated effects are not fully ruled out, and tool-event rejection cannot undo actions already taken. Restricting writes may prevent normal CLI login refresh or session persistence, and the inherited environment can select a different login. The new Ask configuration has only synthetic verification and may not start a real session. Usage may be charged, and process-group cleanup cannot prove escaped descendants stopped. This is an experimental local demo, not a public-release security claim. See [Claude experiment notes](native/experimental/CLAUDE_STREAM.md).

To opt in to the experimental Antigravity path, add `--agy /absolute/path/to/agy` to registration. Each new chat requires consent. Ask mode inherits the helper environment and uses the CLI's normal state paths; it may read local files and send their contents to the provider. It requests a scratch-defined read-oriented agent and accepts only the CLI's ACP-advertised version 1.5.12, the Ask build identified by the VS Code reference. The locally installed CLI reported 1.5.15 and therefore will not pass that gate; 1.5.14 was not available for verification. Direct writes outside scratch, fork and unrelated execution are denied, which may prevent login, normal state updates or session startup. Managed tools, MCP, plugins and hooks are not proven disabled, and service-mediated access is not fully constrained. The new Ask configuration has only synthetic verification and may not start a real chat. See [Antigravity experiment notes](native/experimental/AGY_ACP.md).

## Set up the demo

Install Python 3.9 or later and a standalone macOS Codex executable. The first demo was tested with Codex CLI 0.170.0. The current panel and model controls were verified with 0.171.0. The helper uses a file-backed ChatGPT login. Use your existing login if `~/.codex/auth.json` already exists.

If your existing login uses the Keychain, create a separate CLI login for the demo. Then pass its credential path to the registration script.

```sh
CODEX_HOME="$HOME/.contextbridge-browser-codex" codex -c 'cli_auth_credentials_store="file"' login
python3 -B native/register.py --auth-file "$HOME/.contextbridge-browser-codex/auth.json"
```

With the default file-backed login, run this from the repository root.

```sh
python3 -B native/register.py
```

The script registers a per-user Native Messaging host in both browsers and prints the expected extension ID. Use `--codex /absolute/path/to/codex` if your command on PATH is a package-manager wrapper. Register again if you move the checkout.

If a browser cannot read the helper from the checkout (for example, because the checkout is in Documents), opt in to an installed helper snapshot:

```sh
python3 -B native/register.py --install-helper-copy
```

This copies a fixed set of helper files into a private, versioned directory under `~/Library/Application Support/ContextBridge Browser/helper-releases` and atomically updates the launcher after the copy completes. Re-run the command after updating the checkout; existing conversations can continue using their earlier snapshot. Old and incomplete snapshots are retained rather than automatically deleted. Add `--install-helper-copy` to the registration command with the Copilot options below to use the same arrangement for Copilot. The checkout, Python interpreter, CLI executables, SDK and authentication files remain trusted inputs; the installer does not verify package integrity or protect against another process running as the same user. A disposable Edge profile could access a temporary Application Support snapshot through provider selection; the actual registered installation and authenticated browser flow at that location have not been tested and may still require OS permissions. This option does not change the runtime sandbox.

Open `chrome://extensions` or `edge://extensions`, turn on **Developer mode**, and choose **Load unpacked**. Select this repository’s `extension/` directory. If the extension is already installed, click **Reload** on its card after updating the checkout.

### Opt in to experimental Copilot

On macOS arm64, install Node.js 22.12 or newer and GitHub CLI, with an existing `github.com` gh login. Install the pinned Microsoft SDK 2.0.1 and its bundled runtime 1.0.114 in a dedicated trusted directory, then register the helper with all three absolute paths. For example, from this checkout:

```sh
sdk_dir="$HOME/.contextbridge-browser-copilot"
mkdir -p "$sdk_dir"
cp native/experimental/sdk_bridge/package.json native/experimental/sdk_bridge/package-lock.json "$sdk_dir/"
npm ci --ignore-scripts --prefix "$sdk_dir"
python3 -B native/register.py --copilot-sdk-dir "$sdk_dir" --copilot-node "$(command -v node)" --copilot-gh "$(command -v gh)"
```

The normal Codex executable and file-backed login remain required for registration. Use `--codex` and `--auth-file` as above if needed. The SDK installation and Node/gh executables are trusted local code; version checks do not verify package integrity. Re-register without the three Copilot options to disable it. Select **Copilot (experimental)** in the panel and explicitly approve the consent prompt for each new chat. A helper without Copilot support fails closed and does not receive the page or attachment.

After consent the helper obtains a credential from `gh` without prompting or refresh, passes it through an anonymous pipe to the SDK, and the SDK supplies it to the runtime environment. The trusted helper/SDK, process memory, runtime environment, OS facilities and temporary state may expose or retain credential material. The runtime has outbound network access, and requests may incur usage. A clean private SDK home, empty tool catalog and macOS filesystem/process restrictions reduce exposure, but tests do not establish suppression of every plugin, MCP source or policy hook, complete descendant cleanup, or an egress boundary. If the session worker stalls, disconnect can leave its child group or temporary state behind; [shutdown limitations](native/experimental/COPILOT_NATIVE.md) describe the evidence. Do not use this experimental path where those limitations are unacceptable.

## Use the panel

1. Open an HTTP or HTTPS page and click **ContextBridge** in the browser’s extensions menu or toolbar to grant access to the active tab.
2. Select a paragraph if you want to send an excerpt. The preview above the question box updates as you select or clear text.
3. Optionally choose one UTF-8 text file (up to 16 KiB) for this message. Remove it before sending if needed.
4. Choose a provider. Codex's **Model** and **Effort** choices come from its CLI and are saved in the browser profile; the experimental providers use their CLI defaults and require consent for each new chat.
5. Press **Enter**, **⌘+Enter**, or **Ctrl+Enter** to send. Use **Shift+Enter** for a new line. Use **Cancel** to stop a response or **New chat** to start over.

Reloading a web page on the same origin keeps the conversation and updates the preview automatically. Switching tabs or navigating to a different origin starts a new conversation. Click the toolbar icon on the new page if the panel asks for access.

## What the panel shares

Each send reads the current tab again and shares your question, the page title and origin, and up to 24,000 characters of text with the selected provider. **Selection** shows a short preview of the selected text. **Page text** displays the page title and sends rendered text from the top-level page, including text below the fold when the page has rendered it. For a Google results page, this can include results, snippets, and navigation labels. Images, iframe content, linked pages, browser settings pages, and unselected local files are outside this capture. You can explicitly attach one `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json`, or `.tex` file. It must contain valid UTF-8 text without binary control characters and be at most 16 KiB. A UTF-8 byte-order mark is preserved in the shared text and counts toward that limit. The file is sent with that message; its contents may remain in conversation context for follow-ups until **New chat**, a tab switch, or an origin change. An unsent file attachment is cleared when the page begins loading, including on reload. The attachment mechanism sends the text, not a file handle or folder access. Attachment sends require the receiving chat connection to confirm support. If an existing chat uses an older helper, update and reload the extension and start a new chat to attach a file; attachment-free chat can continue with the old helper.

The experimental Claude and Antigravity Ask providers can separately read local files using their requested tools; those files are outside the browser's page capture but may be included in the provider conversation. Other providers retain their own documented boundaries.

**Overleaf.** Page text can include the source lines Overleaf has rendered near the editor’s viewport along with surrounding interface text. Full `.tex` files and editor-managed selections are outside the current capture. If highlighting a paragraph in the editor leaves the preview on **Page text**, copy the excerpt and paste it into the question box, which accepts up to 4,000 characters. Reading the active editor file or selection is planned with [editor support](plan.md#roadmap).

## Verify locally

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_*.mjs
python3 -B tests/smoke.py --sandbox-only
python3 -B tests/smoke.py
```

The first two commands run focused unit tests without a CLI login (the second requires Node.js). The third tests macOS confinement with a temporary marker file. The fourth also uses your ChatGPT login and sends model requests to exercise Native Messaging, model and effort selection, attachments, streaming, follow-ups, cancellation, and an instruction in page text that asks Codex to read that marker. The smoke tests use temporary directories. Use the same `--codex` and `--auth-file` options as registration if needed. Restrictive parent sandboxes may prevent the macOS sandbox checks from starting.

The [project-reader notes](native/experimental/PROJECT_READER.md#opt-in-sandbox-fixture-probe) describe a separate opt-in fixture-only sandbox test. The [Copilot notes](native/experimental/README.md#opt-in-live-fixture-probe) describe an opt-in live probe that uses a `gh` token and may incur model usage; it is not part of the unit suite. The [Edge probe notes](tests/EDGE_COPILOT_BROWSER.md) document the separate disposable browser fixture.

For a manual browser check, send a question with a paragraph selected, clear the selection and ask about another part of the page, then reload the page and send a follow-up. Try changing the model and effort mid-conversation. Switch to a tab where you have never clicked the toolbar icon and confirm that the panel asks for access. Repeat in Chrome and Edge.

Each Codex browser connection launches an isolated app-server with a fresh home and working directory. It reuses the login file through a read-only filesystem allowance. If login renewal fails, renew the login with the normal Codex CLI and reopen the panel.
