# ContextBridge Browser

ContextBridge Browser lets you ask your installed Codex, Claude Code, Antigravity or GitHub Copilot CLI about the current tab in Chrome or Microsoft Edge on macOS. The side panel streams the answer and keeps follow-up questions in the same chat. Each CLI uses its usual sign-in.

**Ask** answers questions about page text, a selection, or an explicitly captured field. Completed replies support [diagrams and downloads](#diagrams-and-downloads). **Suggest edit** prepares a reviewed replacement for a captured field. **Fill form** matches supplied facts to supported form questions for review. The Overleaf and Google Colab adapters also support explicitly reviewed recompile and run actions. [Release notes for v0.3.0](plan.md#v030--tab-conversations-and-overleaf) · [Roadmap](plan.md#roadmap)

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
2. Click the agent name at the top to choose an agent, model or reasoning effort. Switching agents starts a new chat. You can leave the model and effort at their defaults. Claude Code, Antigravity and Copilot apply your selections when a chat starts. Use **New chat** to change them. Codex also supports changing settings mid-chat and saves its preferences in the browser profile.
3. Select a paragraph if you want to send an excerpt. The preview above the question box updates as you select or clear text.
4. To include a file, click the paperclip (**Attach file**). If you use **+** → **Choose project folder** first, the attachment must come from that folder. You can remove the file before sending.
5. Click **Send** or press **Enter**, **⌘+Enter**, or **Ctrl+Enter** to share your question, page context, and any selected file with the current agent. For Claude Code, Antigravity, and GitHub Copilot, the first send on each chat connection grants consent after the helper confirms the provider protocol. Ask uses the installed CLI whenever it supports the required chat interface. Use **Shift+Enter** for a new line, **Cancel** to stop a response, or **New chat** to start over.

If the selected CLI cannot be found, the panel shows its name and the helper registration option for its executable. If a provider reports a login failure, the panel shows its terminal sign-in command. Sign in, then retry the question or reopen the agent menu.

### Conversations by tab

Return to an authorized tab to resume its Ask chat and agent. New tabs use the agent you last chose explicitly. **New chat** resets only the current tab.

The panel keeps five recent chats in memory and displays the latest 20 exchanges in each. A live agent may remember earlier messages. Closing the panel clears its history. Provider and CLI retention settings still apply.

Up to three agent connections can stay open. After 15 minutes of inactivity or when another connection needs the slot, a chat can lose its connection. You can still read its transcript until the chat leaves the history. The panel warns you when the next question will start fresh. It never resends the transcript automatically.

- Switching tabs stops unfinished replies and clears unsent text, pending attachments, captures and approvals. Recapture a field to continue a field chat. Switching discards chats involving rich drafts or a local project folder.
- Closing a tab, moving it to another window or revoking access clears its chat. A browser replacement of the tab also clears it.
- Ordinary page chats survive navigation within the same origin. Mail chats reset when the URL changes, including the fragment. Colab and Overleaf chats reset when the origin or path changes. Content changes at an unchanged URL cannot be distinguished this way.
- Reloading or navigating clears a captured field or form and its conversation. Click the toolbar icon if the panel asks for access.

Use the sliders in the header to choose **System**, **Light** or **Dark** and toggle **Compact spacing**. The browser profile remembers these choices.

### Reading replies

Answers stream as plain text. When an answer finishes, the panel formats Markdown headings, lists, quotes, tables, links, code blocks and LaTeX equations. Use `$...$` or `\(...\)` for inline math and `$$...$$` or `\[...\]` for display math. Scroll wide code blocks, tables and equations horizontally. **Copy code** copies the code alone. **Copy reply** copies the original text including Markdown and LaTeX.

Cancelled answers, errors, edit previews and replies over 64,000 characters stay plain text. Rendering uses bundled libraries and fonts. Markdown images with HTTP(S) addresses become links. The panel never fetches those images automatically or opens local file paths from a reply.

### Diagrams and downloads

For an inline diagram, try this prompt.

> Draw a three-step flowchart in a fenced code block labeled `svg`. Use a viewBox, rectangles, lines and text. Set fill and stroke directly on the shapes. Avoid stylesheets, markers and external references.

- Click the diagram or **Expand** to enlarge it. Press **Esc** or **Close** to return.
- **Source** shows the original SVG. **Download** saves the rebuilt static drawing as `diagram.svg`.
- **SVG · Preview unavailable** means the drawing could not be rendered. Ask for simpler shapes or download the source as `snippet.txt`. The preview supports basic shapes and text, with limits of 24,000 characters and 300 elements. Scripts, styles and external resources are excluded.

For other code blocks, **Download** saves the code shown in the reply. The language label determines the filename, such as `snippet.py`, `snippet.jl`, `snippet.tex`, `snippet.csv` or `snippet.json`. HTML, shell scripts and unknown formats use `snippet.txt`. The renderer does not execute code. Review snippets before running them.

### Site access

Click the lock and access label beside the page preview or the sliders in the header. The label shows what access the extension has for the current page.

- **No access** means the panel has no access to the current page. On a supported website, click the extension toolbar icon to grant **Temporary access** to this tab. Clicking the label itself only opens settings.
- **Remember** followed by the hostname saves access for the current protocol and hostname across tabs. The label changes to **Site remembered**. If the browser hides the address, click the toolbar icon first. For example, allowing `https://mail.google.com` covers other Gmail tabs. Other Google hosts require their own permission.
- **Allow all websites** requests access to all supported HTTP and HTTPS sites. The label changes to **All sites allowed**. Browser settings pages and other protected pages remain unavailable.

Choose **Revoke** beside a saved permission to remove it. The browser can keep a separate temporary toolbar grant until you close that tab or leave its origin. While the panel is open, switching to an authorized tab updates the preview automatically. The preview stays local until you send a request.

## Ask about a field or suggest an edit

**Received messages and other page text.** Highlight a passage to preview it in **Selection**. **Send** asks about the current selection. To keep the exact passage for review, click **Capture field**. If the selection changes before sending, capture it again. **Back to page** restores automatic previews.

### Reply with context in Gmail and Outlook

1. Open the message you want to answer. Expand any earlier messages you want to include. Start an inline reply, focus the draft and click **Capture field**. Select the words you want to replace if the draft already contains text.
2. Choose **Reply target** to preview the message you’re answering or **Visible thread** for expanded messages in that conversation. Opening a draft or remembering website access does not request conversation history.
3. Expand each message to review the sender and text. Use **Remove** to exclude it or **Clear context** to return to draft editing. Check for sensitive details in the text, including unmarked signatures. ContextBridge skips recognized signatures, quotations, attachment controls and collapsed messages. It never expands trimmed content.
4. Enter instructions and choose **Draft reply**. This sends the captured draft or selection and the listed messages to the selected provider in a single isolated request. File attachments are unavailable in this mode. The panel keeps these messages out of ordinary chat. Codex requests an ephemeral thread and Claude Code disables session persistence. Local retention by Antigravity and GitHub Copilot is unverified. Provider data policies still apply.
5. Review the proposed text. Use **Copy suggestion** for empty replies. **Apply once** is available for supported selections after the panel rechecks the draft and thread. You send the email yourself.

The first release recognizes English inline reply layouts with a clear link to the source message. Other languages and layouts may require manual selection. A sender label containing an email address appears as **Sender**.

The panel reserves space for the reply target and draft, then fits nearby whole messages within 24,000 characters including JSON formatting. It reports omissions. For very long or ambiguous conversations, multiple open composers, pop-outs or unsupported layouts, select a passage manually and use **Send**. On supported mail hosts, ordinary page questions require a selection. A changed draft or conversation may require recapture.

**Drafts in Gmail and Outlook**

1. Select the text you wrote and click **Capture field**. For a new empty draft, click inside the body first. If the extension recognizes a quote or signature boundary, it can also capture the text above it. Otherwise, select your own text manually. Check the preview before sending.
2. Describe the change and press **Enter** or click **Suggest edit**. **Shift+Enter** inserts a line break. To ask a question instead, click **Send to chat**.
3. Review the proposed replacement. Choose **Apply once** where available, **Copy suggestion** for manual paste, or **Discard**. Each suggestion uses a separate provider session and stays out of the panel transcript. Each new rich capture starts a fresh conversation. **Back to page** ends that conversation and preserves the visible transcript.

**Plain fields, Overleaf and Colab.** Focus the field, optionally select text, then click **Capture field**. **Send** shares the previewed text, field type, site origin, question and any attachment. Choose **Suggest edit** to review the original and replacement. **Apply once** rechecks the tab, document and target before writing. **View captured text** reopens the preview after a completed turn.

Plain fields include top-level text and search inputs, textareas, and simple editables with a single text node or no children outside rich composer contexts. The full plain field must fit within 24,000 UTF-16 code units. Field capture blocks frames, shadow-root controls, nested editables, and recognizable private, read-only, or disabled controls. Ordinary page selections touching a field or private region are also blocked.

**Outlook drafts.** Select a passage and review the suggestion. **Apply once** asks Outlook to paste the replacement as plain text. Press **⌘Z** in the draft to undo. If the panel cannot confirm the edit, check the draft before using **Copy suggestion** and pasting manually.

**Gmail drafts.** **Apply once** replaces the selected text or inserts a suggestion into a blank draft, including a cleared draft containing only supported blank formatting. Gmail may autosave immediately. If the selection or draft changed, capture it again. Empty replies and drafts with only a signature require manual paste.

For multiline suggestions, select complete paragraphs from the first character through the last punctuation mark. You can include blank lines and change the number of paragraphs. Links, complex formatting, automatic whole-draft captures and unfamiliar editor layouts may only offer copying. The browser inserts plain text and may use the formatting at the start of the selection.

Check that nearby formatting, signatures and quoted messages stay intact. With focus in the draft, press **⌘Z** to confirm undo. Repeat the edit, wait for the site to save, then reopen the draft after a reload to check persistence. See the [rich editor rollout](plan.md#rich-editor-rollout) for live test coverage.

For plain fields, the extension writes literal text and dispatches an input event so controlled fields can update. It checks the value again after the event and its microtasks. Site-specific undo, validation, and later asynchronous changes are controlled by the site. Scripted value changes that restore the exact value and selection without DOM mutations or input events are invisible to the extension.

## Fill a form with supplied facts

1. On the page, focus a control inside the form. In the composer, choose **+** → **Fill form**.
2. Enter one fact per line as `Label: value`. JSON-quoted strings allow multiline values using `\n`. Click **Preview questions and facts**. The preview is the exact context sent by **Send for matching**, including the captured questions, displayed choice labels, and supplied facts. Existing answers, internal option values, and other page or project content stay local.
3. Review each question, answer, and source. A missing fact leaves the row unchecked. You can omit any row or enter your own answer and select that row. **Apply selected answers once** writes the selected values to the captured form. The panel reports invalid answers, captured required fields that still need attention, and any verified writes if a site change interrupts Apply. Review the page and submit it yourself.

This supports top-level HTML forms with explicitly labelled text and email inputs, textareas, radio groups with a fieldset and legend, and single selects. A choice must match exactly one displayed label. The limits are 24 captured questions, 60 options per question, 24 facts, and 24,000 UTF-16 code units of sent context. Oversized option lists, external controls, custom widgets, iframe and shadow-root forms, and recognizable private, hidden, password, and attestation controls are skipped. Exclusion uses HTML metadata, visibility, and recognizable labels. Inspect the preview for site-specific sensitive questions. Uploads, final submission, and navigation through form steps are outside this workflow.

The extension checks the document, ordered form controls, and captured targets at Send. It checks form membership and the selected targets again before Apply and before each write, including whether the site added a control that was excluded from capture. Providers must return strict JSON mappings. Questions must be labelled by the native form or local ARIA markup. Site input and change handlers can receive approved values immediately, autosave, or change other fields. Apply may stop after some writes. The panel checks the result during Apply, and the site can still change it later. Script-only state changes that are restored without observable events or tracked mutations can escape detection.

## What the panel shares

Ordinary page sends read the current tab again and share your question, the page title and origin, and up to 24,000 characters of text with the selected provider. Explicit field sends use the previewed field context described above. **Selection** shows a short preview of the selected text. **Page text** displays the page title and sends rendered text from the top-level page, including text below the fold when the page has rendered it. For a Google results page, this can include results, snippets, and navigation labels. Images, iframe content, linked pages, browser settings pages, and unselected local files are outside this capture.

You can explicitly attach one `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json`, or `.tex` file. It must contain valid UTF-8 text without binary control characters and be at most 16 KiB. A UTF-8 byte-order mark is preserved in the shared text and counts toward that limit. The file is sent with that message. Its contents may remain in the live conversation across tab switches until **New chat** or the session ends. An unsent file attachment is cleared when the page begins loading, including on reload. The attachment contains the file name and text. The file handle and relative path stay in the panel. Attachment sends require the receiving chat connection to confirm support. If an older helper lacks attachment support, update the helper and reload the extension, then start a new chat. Older Codex helpers may still support attachment-free chats.

A selected project folder limits which files can be attached. The attachment itself is shared only when you send it. Antigravity’s read tools and the CLIs’ own settings can affect which other files are accessible. The default working folder does not enforce filesystem isolation.

## Overleaf and Google Colab

**Overleaf.** Ordinary **Page text** can mix rendered editor text, the file tree and PDF text. For exact LaTeX source, open a `.tex` file in **Code** mode. Click in the editor without selecting text for the whole active file, or select one passage. Choose **Capture field** and check the filename, character count and preview. The editor model includes lines outside the viewport. Other project files are excluded.

| Overleaf operation | Limit in UTF-16 code units |
| --- | --- |
| Ask about a full file or selection | 120,000 captured |
| Include full file as context | 24,000 selected within a 120,000-unit file |
| Edit a selection | 24,000 selected and 24,000 replacement, file up to 120,000 before and after |
| Edit a whole file | 24,000 before and after |

**Include full file as context** starts unchecked on every capture. Check it to preview the active file locally, including TeX comments. **Send** or **Suggest edit** then shares the surrounding text as read-only background. Above 24,000 units the panel warns about token usage. Enter also sends.

**Follow-ups.** After a successful Ask, the same capture on the same live connection reuses large sources and optional background. **Suggest edit** runs separately and sends the background each time the box is checked. Unchecking stops sending surrounding text. To start without previously shared context, choose **New chat** and recapture the passage.

**Editing.** In **Editing** mode, select a passage, choose **Capture field**, describe the change and choose **Suggest edit**. Only the selection can be replaced, even with full-file context enabled. **Apply once** rechecks the entire source locally and rejects changes elsewhere in the file, including collaborator edits. Overleaf handles autosave and collaboration.

The encoded request must fit the 256 KiB helper limit and the provider’s own limits. If it is too large, uncheck full-file context, select a shorter passage or use the CLI in a local project folder. Older helpers require an update and a new chat.

In Ask, open **Logs and output files** and select **All logs**. Capture the active TeX file, then choose **Capture diagnostics** to preview the visible structured entries before sending. To compile, capture an editable file or selection within the edit limits, choose **Review recompile**, review the file and destination, then click **Recompile once**. Overleaf compiles the whole project with its current settings. The approval is bound to the captured active file and editor state. The panel waits for a new compile transition, then reports fresh diagnostics or a fresh compiler error announcement. A new PDF can coexist with errors. If the PDF updates and the panel cannot verify the compiler status, it explicitly marks the status unverified. Open **All logs** before review so the panel can compare new entries with the prior result.

**Colab.** On a Drive notebook at `colab.research.google.com`, click inside a code cell, then choose **Capture field**. In Ask, preview the whole cell or the exact selection before sending. To propose an edit, capture the code cell, describe the change, and click **Suggest edit**. The whole cell must fit within 24,000 UTF-16 code units, even when sharing only a selection. Review the exact replacement, then use **Apply once**. The extension rechecks the editor and cell, applies one Monaco edit, and verifies the resulting source. Colab may save the changed notebook through its usual mechanisms. To run an existing cell, capture the cell, and choose **Review cell run**. Review the full source, then click **Run once**. The extension clicks the approved cell’s own Run control after rechecking the editor, source, selection, and model version. In Ask, capture a cell and choose **Capture cell output** to preview its visible text output as the next message’s context. Hidden output, iframe output, and rich output are unavailable. Run results depend on fresh execution evidence, such as a supported busy transition or a new execution count. The panel withholds identical output when it cannot verify that the output refreshed.

**Stop watching** ends panel observation. Use the site’s own controls to interrupt execution. Run and compile results stay local until you explicitly capture and send output or diagnostics.

### Browser checks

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
