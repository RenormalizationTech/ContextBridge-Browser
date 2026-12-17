# ContextBridge verification

[Overview](README.md) · [User guide](GUIDE.md) · [Roadmap](plan.md)

## macOS installation check

Use a disposable macOS account with Python 3.9+ and one signed-in standalone CLI. Download and extract the ZIP through a browser to exercise Finder’s handling of an unsigned download.

1. Run `python3 -B native/register.py --install-helper-copy` from the extracted folder. Confirm setup lists the available CLI and both browsers. Repeat once. Separately record any Finder warning for the optional unsigned scripts.
2. Load the extracted `extension/` in Chrome and Edge. Choose the detected agent in each browser and ask about a harmless selection.
3. Close both panels. Run `python3 -B native/register.py --uninstall` from the extracted folder. It removes both registrations without confirmation. Verify that both browsers lose the helper and the CLI still works in Terminal. Remove the unpacked extensions separately.

## Browser checks

| Workflow | Observed result |
| --- | --- |
| Gmail in Chrome | Selected draft text, empty drafts, reply and forward boundaries, copy suggestions and received-message selections. Replies sometimes required manual selection. |
| Outlook in Edge | Draft capture, suggestions, copying, quote and signature exclusion, and stale capture checks. |
| Colab | Captured the code cell and its text output. An approved `print("Hello, world!")` run reported completion and displayed `Hello, world!`. |
| Overleaf | Captured full and selected `main.tex` source and visible diagnostics. An approved recompile reported three compile errors, matching Overleaf’s own announcement. |
| Local workshop form | Synthetic providers passed the reviewed batch-fill fixture in Chrome and Edge. Claude Code in Edge matched fictional facts and filled six reviewed answers. The fixture recorded zero submission attempts. |

The Overleaf and Colab checks used Edge with one Overleaf project and one Colab Drive notebook. The local fixtures exercise stale approvals, unchanged output or logs, unavailable status signals, and rich-editor capture with synthetic Gmail and Outlook markup.

## Verify locally

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_*.mjs
python3 -B tests/smoke.py --sandbox-only
```

The first two commands run focused unit tests without a CLI login (the second requires Node.js). The third tests macOS confinement with a temporary marker file. A separate opt-in command, `python3 -B tests/smoke.py`, uses your ChatGPT login and sends model requests to exercise Native Messaging, model and effort selection, attachments, streaming, follow-ups, cancellation, and an instruction in page text that asks Codex to read that marker. The smoke tests use temporary directories. Use the same `--codex` and `--auth-file` options as registration if needed. Restrictive parent sandboxes may prevent the macOS sandbox checks from starting.

### Rebuilding the reply renderer

The unpacked extension includes the generated assets in `extension/vendor/` and requires no install step. To regenerate them with Node.js 22 or later, run `npm ci --ignore-scripts` and `npm run build` from `tools/render/`. The build bundles Markdown-it, the VS Code math plugin, KaTeX and a subset of highlight.js languages. It also copies WOFF2 fonts and dependency licenses. Check the generated diff alongside any dependency changes.

### Site access, provider and mail verification

Run `node tests/verify_browser.mjs` on macOS to exercise Chrome and Edge with disposable profiles, a local page and a synthetic Native Messaging host. Each suite reports results in the terminal. A failed suite gives the runner a nonzero exit code. The default run uses no provider login or mailbox.

- **Site access** — The disposable extension has a preapproved localhost host pattern. The fixture switches between this site, a tab with a toolbar grant and an unauthorized tab. It checks independent same-site chats, follow-ups on the original connection, tab-local reset and navigation cleanup. Browser consent dialogs require a separate manual check.
- **Providers** — Codex, Claude Code, Antigravity and Copilot each receive a random selection and a synthetic text file. The picker supplies a test file. The real panel reads it and negotiates the connection. The fixture checks model and effort settings, follow-up context, streaming, cancellation, recovery, provider switches, isolated edits and rejected handshakes. Once per browser, the Codex fixture also checks diagram previews, blocked SVG features, copying and download contents without saving files.
- **Mail** — Synthetic threads check reply targeting, message removal, hidden content, stale replies and the exact payload sent to the helper. Gmail and Outlook fixtures share checks for selected text, signature and quote exclusion, review, rejection after manual edits and one-time application. Gmail covers blank and cleared drafts, multiline changes and browser undo. Outlook simulates both ignored and handled paste events. Live mailbox verification is recorded in the [roadmap](plan.md#rich-editor-rollout). Provider-side history needs separate checks.

For signed-in verification, explicitly run `node tests/verify_browser.mjs --live`. This uses the production helper and sends up to **24 synthetic requests** using the installed CLIs and their normal sign-ins. Each combination asks for the two random values, asks for them in reverse order alongside a fresh value from the updated page without reattaching the file, then cancels a long response after streaming starts. It selects an alternative model and effort where available. Inspect the reported settings and failures before recording a live pass. A completed reply that arrives before cancellation does not pass the cancellation check.

### Individual browser suites

Chrome is the default. To use Edge, pass its absolute executable path after the options. You can also pass an absolute Python path as the second positional argument. The default field suite includes mail. The two form modes cover single-field edits and reviewed batch filling.

```sh
node tests/field_browser.mjs --access
node tests/field_browser.mjs
node tests/field_browser.mjs --providers
node tests/field_browser.mjs --mail
node tests/field_browser.mjs --forms
node tests/field_browser.mjs --batch-forms
node tests/field_browser.mjs --batch-forms '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'
```

For a single signed-in provider run, use `node tests/field_browser.mjs --live-provider codex` or substitute `claude`, `agy` or `copilot`. `--live-provider` locates the installed CLI automatically. For signed-in field or form tests, supply the executable path with `--live-claude /absolute/path/to/claude` to use the production helper and your existing Claude Code login. The field test sends synthetic field text. The batch-form test sends fictional questions and facts and verifies all six reviewed answers on the local fixture.

The [project-reader notes](native/experimental/PROJECT_READER.md#opt-in-sandbox-fixture-probe) describe a separate opt-in fixture-only sandbox test. The [Copilot Edge probe notes](tests/EDGE_COPILOT_BROWSER.md) record a retired SDK experiment. They describe a different authentication path from the current CLI bridge.

For a manual browser check, send a question with a paragraph selected, clear the selection and ask about another part of the page, then reload the page and send a follow-up. Check model and effort in the agent menu for each provider before its first message. Check that switching models updates the effort choices. For Codex, also try changing settings mid-conversation. With access set to **Temporary access**, open a fresh tab and confirm the panel asks for access. Click the toolbar, remember the site and approve the prompt. Open a second tab on that site and verify the preview updates automatically. Revoke the site and verify a fresh tab requires a click. In a disposable profile, repeat with **Allow all websites**, checking both denial and approval across two sites. Switch providers and confirm the project and pending attachment clear. Repeat in Chrome and Edge.

Each Codex browser connection starts an app-server in a fresh working folder with read-only thread permissions. Run the normal Codex CLI to sign in or renew your login, then reopen the panel.
