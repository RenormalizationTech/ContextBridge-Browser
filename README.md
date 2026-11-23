# ContextBridge Browser

ContextBridge puts Codex chat beside the active page in Chrome and Microsoft Edge. The read-only macOS demo reads selected or rendered text from the active tab, streams replies, and keeps the conversation in memory while the panel is open on that tab. The [project plan](plan.md) records the verified milestone and the roadmap.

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
3. Choose a **Model** and supported reasoning **Effort** for the next message. The choices come from the signed-in Codex CLI and are saved in the current browser profile. The **Default** options use the demo’s isolated Codex configuration.
4. Press **Enter**, **⌘+Enter**, or **Ctrl+Enter** to send. Use **Shift+Enter** for a new line. Use **Cancel** to stop a response or **New chat** to start over.

Reloading a web page on the same origin keeps the conversation and updates the preview automatically. Switching tabs or navigating to a different origin starts a new conversation. Click the toolbar icon on the new page if the panel asks for access.

## What the panel shares

Each send reads the current tab again and shares your question, the page title and origin, and up to 24,000 characters of text with Codex. **Selection** shows a short preview of the selected text. **Page text** displays the page title and sends rendered text from the top-level page, including text below the fold when the page has rendered it. For a Google results page, this can include results, snippets, and navigation labels. Images, iframe content, linked pages, browser settings pages, and local files are outside this capture.

**Overleaf.** Page text can include the source lines Overleaf has rendered near the editor’s viewport along with surrounding interface text. Full `.tex` files and editor-managed selections are outside the current capture. If highlighting a paragraph in the editor leaves the preview on **Page text**, copy the excerpt and paste it into the question box, which accepts up to 4,000 characters. Reading the active editor file or selection is planned with [editor support](plan.md#roadmap).

## Verify locally

```sh
python3 -B tests/smoke.py --sandbox-only
python3 -B tests/smoke.py
```

The first command tests macOS confinement with a temporary marker file. The second also uses your ChatGPT login to exercise Native Messaging, model and effort selection, streaming, follow-ups, cancellation, and an instruction in page text that asks Codex to read that marker. Both commands use temporary directories. Use the same `--codex` and `--auth-file` options as registration if needed.

For a manual browser check, send a question with a paragraph selected, clear the selection and ask about another part of the page, then reload the page and send a follow-up. Try changing the model and effort mid-conversation. Switch to a tab where you have never clicked the toolbar icon and confirm that the panel asks for access. Repeat in Chrome and Edge.

Each browser connection launches an isolated Codex app-server with a fresh home and working directory. It reuses the login file through a read-only filesystem allowance. If login renewal fails, renew the login with the normal Codex CLI and reopen the panel.
