# ContextBridge Browser

ContextBridge puts Codex chat beside the active page in Chrome and Microsoft Edge. The read-only macOS demo reads selected or rendered text from the active tab, streams replies, and keeps the conversation in memory while the panel is open on that tab. The [project plan](plan.md) records the verified milestone and the roadmap.

The shipped demo supports Codex and one explicit text attachment per message. Claude Code, Copilot, and read-only project-folder access are not integrated. The [Copilot](native/experimental/README.md) and [project-reader](native/experimental/PROJECT_READER.md) work is quarantined experimental code and fixture evidence, not a supported feature.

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

Open `chrome://extensions` or `edge://extensions`, turn on **Developer mode**, and choose **Load unpacked**. Select this repository’s `extension/` directory. If the extension is already installed, click **Reload** on its card after updating the checkout.

## Use the panel

1. Open an HTTP or HTTPS page and click **ContextBridge** in the browser’s extensions menu or toolbar to grant access to the active tab.
2. Select a paragraph if you want to send an excerpt. The preview above the question box updates as you select or clear text.
3. Optionally choose one UTF-8 text file (up to 16 KiB) for this message. Remove it before sending if needed.
4. Choose a **Model** and supported reasoning **Effort** for the next message. The choices come from the signed-in Codex CLI and are saved in the current browser profile. The **Default** options use the demo’s isolated Codex configuration.
5. Press **Enter**, **⌘+Enter**, or **Ctrl+Enter** to send. Use **Shift+Enter** for a new line. Use **Cancel** to stop a response or **New chat** to start over.

Reloading a web page on the same origin keeps the conversation and updates the preview automatically. Switching tabs or navigating to a different origin starts a new conversation. Click the toolbar icon on the new page if the panel asks for access.

## What the panel shares

Each send reads the current tab again and shares your question, the page title and origin, and up to 24,000 characters of text with Codex. **Selection** shows a short preview of the selected text. **Page text** displays the page title and sends rendered text from the top-level page, including text below the fold when the page has rendered it. For a Google results page, this can include results, snippets, and navigation labels. Images, iframe content, linked pages, browser settings pages, and unselected local files are outside this capture. You can explicitly attach one `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json`, or `.tex` file. It must contain valid UTF-8 text without binary control characters and be at most 16 KiB. A UTF-8 byte-order mark is preserved in the shared text and counts toward that limit. The file is sent with that message; its contents may remain in conversation context for follow-ups until **New chat**, a tab switch, or an origin change. An unsent file attachment is cleared when the page begins loading, including on reload. The helper does not get access to the file or its folder. Attachment sends require the receiving chat connection to confirm support. If an existing chat uses an older helper, update and reload the extension and start a new chat to attach a file; attachment-free chat can continue with the old helper.

**Overleaf.** Page text can include the source lines Overleaf has rendered near the editor’s viewport along with surrounding interface text. Full `.tex` files and editor-managed selections are outside the current capture. If highlighting a paragraph in the editor leaves the preview on **Page text**, copy the excerpt and paste it into the question box, which accepts up to 4,000 characters. Reading the active editor file or selection is planned with [editor support](plan.md#roadmap).

## Verify locally

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_attachment.mjs tests/test_panel_capabilities.mjs
python3 -B tests/smoke.py --sandbox-only
python3 -B tests/smoke.py
```

The first two commands run focused unit tests without a CLI login (the second requires Node.js). The third tests macOS confinement with a temporary marker file. The fourth also uses your ChatGPT login and sends model requests to exercise Native Messaging, model and effort selection, attachments, streaming, follow-ups, cancellation, and an instruction in page text that asks Codex to read that marker. The smoke tests use temporary directories. Use the same `--codex` and `--auth-file` options as registration if needed. Restrictive parent sandboxes may prevent the macOS sandbox checks from starting.

The [project-reader notes](native/experimental/PROJECT_READER.md#opt-in-sandbox-fixture-probe) describe a separate opt-in fixture-only sandbox test. The [Copilot notes](native/experimental/README.md#opt-in-live-fixture-probe) describe an opt-in live probe that uses a `gh` token and may incur model usage; it is not part of the unit suite. The SDK fixture scripts described there were temporary and are not available as repository commands.

For a manual browser check, send a question with a paragraph selected, clear the selection and ask about another part of the page, then reload the page and send a follow-up. Try changing the model and effort mid-conversation. Switch to a tab where you have never clicked the toolbar icon and confirm that the panel asks for access. Repeat in Chrome and Edge.

Each browser connection launches an isolated Codex app-server with a fresh home and working directory. It reuses the login file through a read-only filesystem allowance. If login renewal fails, renew the login with the normal Codex CLI and reopen the panel.
