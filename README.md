# ContextBridge Browser

ContextBridge Browser lets you ask your installed Codex, Claude Code, Antigravity or GitHub Copilot CLI about the current tab in Chrome or Microsoft Edge on macOS. The side panel streams the answer and keeps follow-up questions in the same chat. Each CLI uses its usual sign-in.

**Ask** answers questions about page text, a selection, or an explicitly captured field. The provider dropdown selects the CLI. **Field editing** lets you review and apply a replacement or fill supported form questions using supplied facts. The Overleaf and Google Colab adapters also support explicitly reviewed recompile and run actions. [Roadmap](plan.md#roadmap)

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

If the selected CLI cannot be found, the panel shows its name and the helper registration option for its executable. If a provider reports a login failure, the panel shows its terminal sign-in command. Sign in, then retry the question or reopen **Model & effort**.

Reloading a web page on the same origin keeps the conversation and updates the preview automatically. Switching tabs or navigating to a different origin starts a new conversation. Click the toolbar icon on the new page if the panel asks for access.

## Ask about a field or propose an edit

1. Open the panel from the tab’s ContextBridge toolbar icon. Focus a field on the page and optionally select text inside it. Click **Capture focused field**. The panel shows the field label locally and previews the exact selected text or whole field, including empty text. **Send** shares the previewed field text, a generic field type, the site origin, and your question. **Use page context** returns to ordinary Ask. These controls change the context for your next message while keeping the transcript and provider session on the same tab and origin. Earlier messages remain part of the conversation. If capture is blocked, capture a supported field or explicitly return to page context before sending.
2. To propose a change, choose a read-only project folder, click **Field editing**, and review the consent for the named folder, site, and provider. Capture the target again, describe the edit, and click **Propose edit**. Field editing uses the selected provider’s existing Ask connection protocol and keeps the CLI in its usual scratch workspace. The proposal request contains the captured field and instruction. The folder establishes consent scope.
3. Review the destination, target, exact original text and proposed replacement. **Discard** clears the proposal. **Apply once** rechecks the active tab and document, field identity, value, range, and observed edits before writing. A change or navigation requires a fresh capture. Switching provider, changing project, or returning to Ask clears the proposal and field editing consent. Filling a field can expose the new value to the site immediately through its input listener.

Supported targets are top-level text and search inputs, textareas, and plain contenteditables containing a single text node or no children. The full field must fit within 24,000 UTF-16 code units. Rich editors, frames, shadow-root controls, passwords, fields with sensitive autofill hints, and read-only or disabled controls are unavailable. Field capture fails closed. Ordinary page selections touching an excluded field or private region are also blocked.

The extension writes literal text and dispatches an input event so controlled fields can update. It checks the value again after the event and its microtasks. Site-specific undo, validation, and later asynchronous changes are controlled by the site. Scripted value changes that restore the exact value and selection without DOM mutations or input events are invisible to the extension.

## Fill a form with supplied facts

1. On the page, focus a control inside the form. In the panel, choose a project folder, enable **Field editing**, and click **Capture focused form**.
2. Enter one fact per line as `Label: value`. JSON-quoted strings allow multiline values using `\n`. Click **Preview questions and facts**. The preview is the exact context sent by **Send for matching**, including the captured questions, displayed choice labels, and supplied facts. Existing answers, internal option values, and other page or project content stay local.
3. Review each question, answer, and source. A missing fact leaves the row unchecked. You can omit any row or enter your own answer and select that row. **Apply selected answers once** writes the selected values to the captured form. The panel reports invalid answers, captured required fields that still need attention, and any verified writes if a site change interrupts Apply. Review the page and submit it yourself.

This supports top-level HTML forms with explicitly labelled text and email inputs, textareas, radio groups with a fieldset and legend, and single selects. A choice must match exactly one displayed label. The limits are 24 captured questions, 60 options per question, 24 facts, and 24,000 UTF-16 code units of sent context. Oversized option lists, external controls, custom widgets, iframe and shadow-root forms, and recognizable private, hidden, password, and attestation controls are skipped. Exclusion uses HTML metadata, visibility, and recognizable labels. Inspect the preview for site-specific sensitive questions. Uploads, final submission, and navigation through form steps are outside this workflow.

The extension checks the document, ordered form controls, and captured targets at Send. It checks form membership and the selected targets again before Apply and before each write, including whether the site added a control that was excluded from capture. Providers must return strict JSON mappings. Questions must be labelled by the native form or local ARIA markup. Site input and change handlers can receive approved values immediately, autosave, or change other fields. Apply may stop after some writes. The panel checks the result during Apply, and the site can still change it later. Script-only state changes that are restored without observable events or tracked mutations can escape detection.

## What the panel shares

Ordinary page sends read the current tab again and share your question, the page title and origin, and up to 24,000 characters of text with the selected provider. Explicit field sends use the previewed field context described above. **Selection** shows a short preview of the selected text. **Page text** displays the page title and sends rendered text from the top-level page, including text below the fold when the page has rendered it. For a Google results page, this can include results, snippets, and navigation labels. Images, iframe content, linked pages, browser settings pages, and unselected local files are outside this capture. You can explicitly attach one `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json`, or `.tex` file. It must contain valid UTF-8 text without binary control characters and be at most 16 KiB. A UTF-8 byte-order mark is preserved in the shared text and counts toward that limit. The file is sent with that message; its contents may remain in conversation context for follow-ups until **New chat**, a tab switch, or an origin change. An unsent file attachment is cleared when the page begins loading, including on reload. The attachment contains the file name and text. The file handle and relative path stay in the panel. Attachment sends require the receiving chat connection to confirm support. If an older helper lacks attachment support, update the helper and reload the extension, then start a new chat. Older Codex helpers may still support attachment-free chats.

The browser uses the selected project folder to scope field editing consent and to choose explicit attachments in Ask. Antigravity’s read tools and the CLIs’ own settings can affect which other files are accessible. The default working folder does not enforce filesystem isolation.

## Overleaf and Google Colab

**Overleaf.** Open a `.tex` file in the **Code** editor on `overleaf.com` or `www.overleaf.com`, then open the extension from its toolbar icon. In **Ask**, select a range in the editor or leave the selection collapsed for the whole active file, then click **Capture focused field**. Review the exact text before **Send**. Capture reads the editor model, including lines outside the viewport, and rejects selections or files over 24,000 UTF-16 code units. For larger files, select a shorter range. If the active file, selection, or captured text changes, capture again. Ask uses the active file or selection as the next turn’s context in the existing conversation.

To propose an Overleaf edit, choose a project folder and enable **Field editing** for the site and provider. Open the active `.tex` file in **Code** and confirm the Overleaf mode switcher shows **Editing**. Capture the file or selection, click **Propose edit**, then review and **Apply once**. The whole file must fit within 24,000 UTF-16 code units, even when sharing just a selection. The edit requires a visible, writable editor with a recognizable Editing mode. If the mode switcher is unavailable or Overleaf is in Reviewing or Viewing, the extension blocks the edit. **Apply once** changes the CodeMirror document. Overleaf handles its normal autosave and collaboration behavior.

In Ask, open **Logs and output files** and select **All logs**. Capture the active TeX file, then choose **Capture diagnostics** to preview the visible structured entries before sending. To compile, capture the active file in **Field editing**, choose **Review recompile**, review the file and destination, then click **Recompile once**. Overleaf compiles the whole project with its current settings. The approval is bound to the captured active file and editor state. The panel waits for a new compile transition, then reports fresh diagnostics or a fresh compiler error announcement. A new PDF can coexist with errors. If the PDF updates and the panel cannot verify the compiler status, it explicitly marks the status unverified. Open **All logs** before review so the panel can compare new entries with the prior result.

**Colab.** On a Drive notebook at `colab.research.google.com`, click inside a code cell, then choose **Capture focused field**. In Ask, preview the whole cell or the exact selection before sending. To propose an edit, choose a project folder, enable **Field editing**, and capture the cell again. The whole cell must fit within 24,000 UTF-16 code units, even when sharing only a selection. Review the exact replacement, then use **Apply once**. The extension rechecks the editor and cell, applies one Monaco edit, and verifies the resulting source. Colab may save the changed notebook through its usual mechanisms. To run an existing cell, stay in **Field editing**, capture the cell, and choose **Review cell run**. Review the full source, then click **Run once**. The extension clicks the approved cell’s own Run control after rechecking the editor, source, selection, and model version. In Ask, capture a cell and choose **Capture cell output** to preview its visible text output as the next message’s context. Hidden output, iframe output, and rich output are unavailable. Run results depend on fresh execution evidence, such as a supported busy transition or a new execution count. The panel withholds identical output when it cannot verify that the output refreshed.

**Stop watching** ends panel observation. Use the site’s own controls to interrupt execution. Run and compile results stay local until you explicitly capture and send output or diagnostics.

### Browser checks

| Workflow | Observed result |
| --- | --- |
| Colab | Captured the code cell and its text output. An approved `print("Hello, world!")` run reported completion and displayed `Hello, world!`. |
| Overleaf | Captured full and selected `main.tex` source and visible diagnostics. An approved recompile reported three compile errors, matching Overleaf’s own announcement. |
| Local workshop form | Synthetic providers passed the reviewed batch-fill fixture in Chrome and Edge. Claude Code in Edge matched fictional facts and filled six reviewed answers. The fixture recorded zero submission attempts. |

The live editor checks used Edge with one Overleaf project and one Colab Drive notebook. The local fixtures cover stale approvals, unchanged output or logs, and unavailable status signals.

## Verify locally

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_*.mjs
python3 -B tests/smoke.py --sandbox-only
```

The first two commands run focused unit tests without a CLI login (the second requires Node.js). The third tests macOS confinement with a temporary marker file. A separate opt-in command, `python3 -B tests/smoke.py`, uses your ChatGPT login and sends model requests to exercise Native Messaging, model and effort selection, attachments, streaming, follow-ups, cancellation, and an instruction in page text that asks Codex to read that marker. The smoke tests use temporary directories. Use the same `--codex` and `--auth-file` options as registration if needed. Restrictive parent sandboxes may prevent the macOS sandbox checks from starting.

The browser fixture runs on macOS in a disposable profile with a loopback page, synthetic Native Messaging host, and test folder picker. Chrome is the default. To use another Chromium browser, pass its absolute executable path and optionally an absolute Python path.

```sh
node tests/field_browser.mjs
node tests/field_browser.mjs --batch-forms
node tests/field_browser.mjs --batch-forms '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'
```

Add `--live-claude /absolute/path/to/claude` to use the production helper and your existing Claude Code login. The field test sends synthetic field text. The batch-form test sends fictional questions and facts and verifies all six reviewed answers on the local fixture.

The [project-reader notes](native/experimental/PROJECT_READER.md#opt-in-sandbox-fixture-probe) describe a separate opt-in fixture-only sandbox test. The [Copilot Edge probe notes](tests/EDGE_COPILOT_BROWSER.md) record a retired SDK experiment. They describe a different authentication path from the current CLI bridge.

For a manual browser check, send a question with a paragraph selected, clear the selection and ask about another part of the page, then reload the page and send a follow-up. Open **Model & effort** for each provider before its first message. Check that switching models updates the effort choices. For Codex, also try changing settings mid-conversation. Switch to a tab where you have never clicked the toolbar icon and confirm that the panel asks for access. Switch providers and confirm the project and pending attachment clear. Repeat in Chrome and Edge.

Each Codex browser connection starts an app-server in a fresh working folder with read-only thread permissions. Run the normal Codex CLI to sign in or renew your login, then reopen the panel.
