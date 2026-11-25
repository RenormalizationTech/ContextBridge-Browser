# ContextBridge Browser

ContextBridge Browser lets you ask your installed Codex, Claude Code, Antigravity or GitHub Copilot CLI about the current tab in Chrome or Microsoft Edge on macOS. The side panel streams the answer and keeps follow-up questions in the same chat. Each CLI uses its usual sign-in.

**Ask** is the current mode. The **Agent** dropdown selects the CLI for this chat. A separate action-taking Agent mode is planned for interactive sites, starting with Overleaf, followed by Google Colab and online forms. [Roadmap](plan.md#roadmap)

## Set up the demo

1. Open `chrome://extensions` or `edge://extensions`, enable **Developer mode**, choose **Load unpacked**, and select this repository’s `extension/` folder. For an existing installation, click **Reload** and reopen the panel.
2. If the browser already uses the helper from this checkout, open a page and try Ask. On a new machine, install Python 3.9 or later and sign in to the CLI you want to use in your terminal.
3. For first-time helper registration with Codex on PATH, run the following from the repository root. This registers the helper for both Chrome and Edge.

```sh
python3 -B native/register.py
```

For a setup without Codex, specify an installed provider, for example `python3 -B native/register.py --claude "$(command -v claude)"`. Registration accepts explicit standalone macOS executable paths via `--codex`, `--claude`, `--agy` and `--copilot`. It saves the terminal PATH for the browser launcher. The helper also searches for Claude, Antigravity and Copilot in `~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin`. Copilot uses its own CLI sign-in. Codex can optionally use the earlier file-backed setup via `--auth-file`.

If browser access to the checkout is restricted, add `--install-helper-copy` to the registration command. This installs a private snapshot under `~/Library/Application Support/ContextBridge Browser/helper-releases/`. Rerun the same command after helper updates to refresh the snapshot. Direct registrations use the checkout on the next connection.

## How Ask runs

Each conversation starts in a private working directory under `~/.ContextBridge_temp/`. The helper requests each provider’s chat controls. The CLI keeps its native configuration and OS permissions.

| CLI | Ask interface |
| --- | --- |
| Codex | App-server with read-only threads and approvals disabled |
| Claude Code | Streaming JSON with a request to disable built-in tools |
| Antigravity | Agent Client Protocol (ACP) with a custom Ask agent that can read and search local files |
| GitHub Copilot | ACP with restrictions on shell, writing and tool use |

## Use the panel

1. Open an HTTP or HTTPS page and click **ContextBridge** in the browser’s extensions menu or toolbar to grant access to the active tab.
2. Use the **Agent** menu at the top to pick a provider. Expand **Model & effort** to see the choices reported by the selected CLI. Claude Code, Antigravity and Copilot apply your selections when a chat starts. Use **New chat** to change them. Codex also supports changing settings mid-chat and saves its preferences in the browser profile.
3. Select a paragraph if you want to send an excerpt. The preview above the question box updates as you select or clear text.
4. To include a file, use **Choose project folder**, then **@file**. You can remove the selected file before sending.
5. Click **Send** or press **Enter**, **⌘+Enter**, or **Ctrl+Enter** to share your question, page context, and any selected file with the current agent. For Claude Code, Antigravity, and GitHub Copilot, the first send on each chat connection grants consent after the helper confirms the provider protocol. Ask uses the installed CLI whenever it supports the required chat interface. Use **Shift+Enter** for a new line, **Cancel** to stop a response, or **New chat** to start over.

Reloading a web page on the same origin keeps the conversation and updates the preview automatically. Switching tabs or navigating to a different origin starts a new conversation. Click the toolbar icon on the new page if the panel asks for access.

## What the panel shares

Each send reads the current tab again and shares your question, the page title and origin, and up to 24,000 characters of text with the selected provider. **Selection** shows a short preview of the selected text. **Page text** displays the page title and sends rendered text from the top-level page, including text below the fold when the page has rendered it. For a Google results page, this can include results, snippets, and navigation labels. Images, iframe content, linked pages, browser settings pages, and unselected local files are outside this capture. You can explicitly attach one `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json`, or `.tex` file. It must contain valid UTF-8 text without binary control characters and be at most 16 KiB. A UTF-8 byte-order mark is preserved in the shared text and counts toward that limit. The file is sent with that message; its contents may remain in conversation context for follow-ups until **New chat**, a tab switch, or an origin change. An unsent file attachment is cleared when the page begins loading, including on reload. The attachment contains the file name and text. The file handle and relative path stay in the panel. Attachment sends require the receiving chat connection to confirm support. If an older helper lacks attachment support, update the helper and reload the extension, then start a new chat. Older Codex helpers may still support attachment-free chats.

The browser uses the selected project folder only to choose explicit attachments. Antigravity’s read tools and the CLIs’ own settings can affect which other files are accessible. The default working folder does not enforce filesystem isolation.

**Overleaf.** Page text can include the source lines Overleaf has rendered near the editor’s viewport along with surrounding interface text. Full `.tex` files and editor-managed selections are outside the current capture. If highlighting a paragraph in the editor leaves the preview on **Page text**, copy the excerpt and paste it into the question box, which accepts up to 4,000 characters. Reading the active editor file or selection is planned with [editor support](plan.md#roadmap).

## Verify locally

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_*.mjs
python3 -B tests/smoke.py --sandbox-only
```

The first two commands run focused unit tests without a CLI login (the second requires Node.js). The third tests macOS confinement with a temporary marker file. A separate opt-in command, `python3 -B tests/smoke.py`, uses your ChatGPT login and sends model requests to exercise Native Messaging, model and effort selection, attachments, streaming, follow-ups, cancellation, and an instruction in page text that asks Codex to read that marker. The smoke tests use temporary directories. Use the same `--codex` and `--auth-file` options as registration if needed. Restrictive parent sandboxes may prevent the macOS sandbox checks from starting.

The [project-reader notes](native/experimental/PROJECT_READER.md#opt-in-sandbox-fixture-probe) describe a separate opt-in fixture-only sandbox test. The [Copilot Edge probe notes](tests/EDGE_COPILOT_BROWSER.md) record a retired SDK experiment. They describe a different authentication path from the current CLI bridge.

For a manual browser check, send a question with a paragraph selected, clear the selection and ask about another part of the page, then reload the page and send a follow-up. Open **Model & effort** for each provider before its first message. Check that switching models updates the effort choices. For Codex, also try changing settings mid-conversation. Switch to a tab where you have never clicked the toolbar icon and confirm that the panel asks for access. Switch providers and confirm the project and pending attachment clear. Repeat in Chrome and Edge.

Each Codex browser connection starts an app-server in a fresh working folder with read-only thread permissions. Run the normal Codex CLI to sign in or renew your login, then reopen the panel.
