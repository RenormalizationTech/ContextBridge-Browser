# ContextBridge user guide

[Overview](README.md) · [Installation](#installation) · [Troubleshooting](#troubleshooting) · [Site access](#site-access) · [Email](#reply-with-context-in-gmail-and-outlook) · [Forms](#fill-a-form-with-supplied-facts) · [Overleaf and Colab](#overleaf-and-google-colab) · [Data sharing](#what-the-panel-shares)

## Installation

1. On macOS, install Python 3.9+ and sign in to a supported standalone CLI. Extract the [v0.3.1 source ZIP](https://github.com/RenormalizationTech/ContextBridge-Browser/archive/refs/tags/v0.3.1.zip) somewhere permanent.
2. In Terminal, type `cd` followed by a space, drag the extracted folder containing `native/` into the window and press Return. Run this once to register a shared helper for Chrome and Edge.

   ```sh
   python3 -B native/register.py --install-helper-copy
   ```

   **macOS warning** — Finder may say “Apple could not verify” when you open the optional, unsigned `Install.command`. You can skip that script. Use the Terminal command above after checking that you trust the source.

3. Open `chrome://extensions` or `edge://extensions`. Enable **Developer mode**, choose **Load unpacked** and select `extension/`. Keep that folder in place.

### Terminal setup

The recommended command copies the helper to `~/Library/Application Support/ContextBridge Browser/`. Keep the extracted folder for the unpacked extension and removal tools. Setup detects installed agents without installing them or checking sign-in.

For development, run `python3 -B native/register.py` to use the helper directly from your checkout.

The helper looks for `codex`, `claude`, `agy` and `copilot` on the PATH saved at registration and in `~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin`. A new chat can detect a CLI added to those directories later. For a new PATH, repeat setup from your terminal.

To specify a standalone executable, append `--codex`, `--claude`, `--agy` or `--copilot` followed by its absolute path. Combine flags as needed. Codex optionally accepts `--auth-file` for file-backed sign-in. Setup keeps valid configured paths. If a saved CLI moves, setup reports it and tries discovery again. Copied installations also keep previously registered PATH directories. Add `--reset-options` to discard them and return to discovery. This leaves the files themselves alone.

### Updates and removal

- **Update** the files in place, rerun `python3 -B native/register.py --install-helper-copy`, then reload the extension. A copied helper does not update automatically. Direct registrations use the checkout on the next connection.
- **Remove** the shared helper before deleting the folder. Close both panels and run `python3 -B native/register.py --uninstall` from the extracted folder. **This runs without confirmation for both browsers.** Remove the extension separately in each browser.

The optional `Uninstall.command` asks for confirmation and may trigger the same macOS warning. Both methods remove matching registrations, the launcher and recognized snapshots. They preserve CLI installations, sign-ins and project files. Removal stops for unrecognized registrations or launchers and leaves unknown snapshot layouts in place.

### Troubleshooting

If the steps below don’t help, [check existing issues](https://github.com/RenormalizationTech/ContextBridge-Browser/issues) or report the problem using a fictional example.

| Symptom | What to try |
| --- | --- |
| Setup script won’t open | Check that Python 3.9+ is installed and use the [installation command](#installation). |
| No access | On an HTTP or HTTPS page, click the extension toolbar icon. Browser settings pages are excluded. |
| Helper missing or disconnected | Run registration again from the repository root, reload the unpacked extension and start a new chat. If macOS blocks the checkout, register with `--install-helper-copy`. |
| CLI unavailable | Sign in from your terminal and pass the absolute path to a standalone executable. A shell alias or package wrapper may not work. |
| Selection changed | Refocus the editor, select the intended passage and capture it again. |
| Context too large | Shorten the selection, uncheck full-file context or remove an attachment. For multi-file work use the CLI directly. |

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

**Plain fields.** Focus a supported text input, textarea or simple editable and choose **Capture field**. Optionally select a passage first. **Send** shares the preview, field type, site origin, question and any attachment. **Suggest edit** opens a review. **Apply once** rechecks the target before writing.

The full field must fit within 24,000 UTF-16 units. Frames, shadow roots, nested editors and recognizable private, read-only or disabled fields are excluded. Page selections touching a field or private region are also blocked.

### Reply with context in Gmail and Outlook

1. Open the message you want to answer. Expand any earlier messages you want to include. Start an inline reply, focus the draft and click **Capture field**. Select the words you want to replace if the draft already contains text.
2. Choose **Reply target** to preview the message you’re answering or **Visible thread** for expanded messages in that conversation. Opening a draft or remembering website access does not request conversation history.
3. Expand each message to review the sender and text. Use **Remove** to exclude it or **Clear context** to return to draft editing. Check for sensitive details in the text, including unmarked signatures. ContextBridge skips recognized signatures, quotations, attachment controls and collapsed messages. It never expands trimmed content.
4. Enter instructions and choose **Draft reply**. This sends the captured draft or selection and the listed messages to the selected provider in a single isolated request. File attachments are unavailable in this mode. The panel keeps these messages out of ordinary chat. Codex requests an ephemeral thread and Claude Code disables session persistence. Local retention by Antigravity and GitHub Copilot is unverified. Provider data policies still apply.
5. Review the proposed text. Use **Copy suggestion** for empty replies. **Apply once** is available for supported selections after the panel rechecks the draft and thread. You send the email yourself.

The extension recognizes English inline reply layouts with a clear link to the source message. Other languages and layouts may require manual selection. A sender label containing an email address appears as **Sender**.

The panel reserves space for the reply target and draft, then fits nearby whole messages within 24,000 characters including JSON formatting. It reports omissions. For very long or ambiguous conversations, multiple open composers, pop-outs or unsupported layouts, select a passage manually and use **Send**. On supported mail hosts, ordinary page questions require a selection. A changed draft or conversation may require recapture.

**Drafts in Gmail and Outlook**

1. Select the text you wrote and click **Capture field**. For a new empty draft, click inside the body first. If the extension recognizes a quote or signature boundary, it can also capture the text above it. Otherwise, select your own text manually. Check the preview before sending.
2. Describe the change and press **Enter** or click **Suggest edit**. **Shift+Enter** inserts a line break. To ask a question instead, click **Send to chat**.
3. Review the proposed replacement. Choose **Apply once** where available, **Copy suggestion** for manual paste, or **Discard**. Each suggestion uses a separate provider session and stays out of the panel transcript. Each new rich capture starts a fresh conversation. **Back to page** ends that conversation and preserves the visible transcript.

**Outlook drafts.** Select a passage and review the suggestion. **Apply once** asks Outlook to paste the replacement as plain text. Press **⌘Z** in the draft to undo. If the panel cannot confirm the edit, check the draft before using **Copy suggestion** and pasting manually.

**Gmail drafts.** **Apply once** replaces the selected text or inserts a suggestion into a blank draft, including a cleared draft containing only supported blank formatting. Gmail may autosave immediately. If the selection or draft changed, capture it again. Empty replies and drafts with only a signature require manual paste.

For multiline suggestions, select complete paragraphs from the first character through the last punctuation mark. You can include blank lines and change the number of paragraphs. Links, complex formatting, automatic whole-draft captures and unfamiliar editor layouts may only offer copying. The browser inserts plain text and may use the formatting at the start of the selection.

Check formatting, signatures and quoted text after applying. Use **⌘Z** in the draft to undo. Sites control autosave, validation and later edits. See [live editor checks](plan.md#rich-editor-rollout).

## Fill a form with supplied facts

1. On the page, focus a control inside the form. In the composer, choose **+** → **Fill form**.
2. Enter one fact per line as `Label: value`. JSON-quoted strings allow multiline values using `\n`. Click **Preview questions and facts**. The preview is the exact context sent by **Send for matching**, including the captured questions, displayed choice labels, and supplied facts. Existing answers, internal option values, and other page or project content stay local.
3. Review each question, answer, and source. A missing fact leaves the row unchecked. You can omit any row or enter your own answer and select that row. **Apply selected answers once** writes the selected values to the captured form. The panel reports invalid answers, captured required fields that still need attention, and any verified writes if a site change interrupts Apply. Review the page and submit it yourself.

Supported controls include labelled text and email inputs, textareas, radio groups and single-choice menus. Limits are 24 questions, 60 options per question, 24 facts and 24,000 UTF-16 units of context.

Review the preview for sensitive details. The panel skips recognized private and attestation fields, frames, custom widgets and unsupported controls. Detection depends on site markup. Sites can autosave each write. If the form changes during Apply, check for partial changes before retrying. Handle uploads, attestations and submission yourself.

## What the panel shares

| Preview | What goes to the agent with your question |
| --- | --- |
| **Selection** | Selected text, page title and site origin. The preview is abbreviated. |
| **Page text** | Title, origin and up to 24,000 characters of rendered text, including navigation and content below the fold. Images, frames and linked pages are excluded. |
| **Capture field** | The captured passage or field and its label and origin. Explicitly enabled file or mail context can add more. |
| **Attach file** | One filename and its UTF-8 text, up to 16 KiB including any byte-order mark. The file handle and relative path stay local. |

Ordinary page sends read the active tab again. Check the current selection before sending. Attachments support `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json` and `.tex` without binary controls. Navigation clears pending attachments. Sent contents may remain in a live chat across tab switches. Older helpers may need updating before they can accept attachments.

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

**Overleaf diagnostics and recompile.** Open **Logs and output files** → **All logs**. Capture the active TeX file and choose **Capture diagnostics** to preview visible entries. To compile, capture an editable file or selection within the edit limits, choose **Review recompile**, check the destination and click **Recompile once**. Overleaf compiles the whole project. A new PDF can coexist with errors. If the panel cannot verify the result, check the logs.

**Colab.** In a Drive notebook, click in a code cell and choose **Capture field**. Check the whole cell or selection before sending. For editing, the full cell must fit within 24,000 UTF-16 units. Review the replacement before **Apply once**. Colab may autosave changes.

- **Review cell run** shows the full source. **Run once** executes the whole cell after rechecking the target.
- **Capture cell output** previews visible plain text. Hidden, framed and rich output are unavailable. The panel withholds identical output if it cannot verify a fresh run.

**Stop watching** ends panel observation. Use the site’s own controls to interrupt execution. Run and compile results stay local until you explicitly capture and send output or diagnostics.
