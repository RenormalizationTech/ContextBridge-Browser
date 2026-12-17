# ContextBridge Browser roadmap

**Current position.** [v0.3.1](#v031--macos-setup) adds a shared installer and uninstaller. Per-tab conversations and Overleaf full-file context passed user verification. The [website and interactive demo](https://renormalizationtech.github.io/ContextBridge-Browser/) and [user guide](GUIDE.md) are public. Supervised application portal testing remains open.

The product goal is to help users decide exactly what to share with an interactive website. **Capture field** and **Suggest edit** work across ordinary inputs, Overleaf TeX, Colab code, and supported rich editors. Rich editors offer **Copy suggestion** and, for supported writes, **Apply once**. The VS Code extension is the reference for CLI launch, sign-in, and chat behavior.

## Roadmap

1. **Read-only foundation (complete).** The Codex demo verifies current-tab capture, streaming, follow-ups and cancel. Explicit text attachments and the first project file picker build on that foundation.
2. **Multi-provider Ask (complete).** Verify each installed CLI with its native sign-in in Chrome and Edge. Cover streaming, follow-ups, cancellation, model and effort selection, and explicit file context. Check that switching providers starts a fresh session and that a failed provider handshake prevents context transfer. [Verification status](#current-milestone-and-verification)
3. **Overleaf.** Ask captures up to 120,000 UTF-16 units of explicit TeX source and reuses large captures on the same live connection. Ask and Suggest edit can optionally include the active file as read-only context for a selected passage. Selection edits remain bounded to 24,000 units. Visible structured diagnostics are captured separately. Suggest edit supports reviewed replacements and a separately approved project recompile. The panel distinguishes fresh errors from a PDF whose compile status is unverified.
4. **Google Colab.** Ask captures the active code cell, its selection, or its visible plain-text output. Suggest edit supports reviewed replacements and a separately approved run of the captured cell. The panel reports output when execution and output freshness can be verified.
5. **Online forms and job applications.** Reviewed batch filling is implemented for supported native HTML controls and exercised on a local workshop fixture. It previews questions and supplied facts, shows the source of each proposed value, and allows edits and omissions before Apply. Missing facts and validation failures are surfaced. Verify one real portal under supervision, including portal-specific fields, reviewed uploads, and recognized intermediate steps. The applicant completes attestations and submits the final application directly on the site.
6. **Tab switching and chat continuity.** v0.2.0 covers optional website access, automatic page preview on authorized tabs, permission management and Chrome and Edge regression checks. v0.3.0 adds [bounded, in-memory conversations](GUIDE.md#conversations-by-tab) with Chrome and Edge fixture coverage for same-site isolation, follow-ups, reset and navigation. Persistent restoration and background generation are deferred.
7. **Public distribution.** The [macOS developer preview](https://github.com/RenormalizationTech/ContextBridge-Browser/releases/latest) is public. Track setup and compatibility feedback in [GitHub Issues](https://github.com/RenormalizationTech/ContextBridge-Browser/issues). Browser store distribution remains future work.
8. **Rich replies (complete).** The panel renders Markdown, code, tables, LaTeX and static SVG diagrams locally. Users can copy replies and download diagrams or code. External images remain links. Running simulations and retrieving local files from reply paths are outside scope.

## v0.3.1 — macOS setup

- **Install.command** detects installed CLI agents and registers one shared helper copy. Terminal registration also supports automatic discovery without Codex.
- **Uninstall.command** confirms removal of the shared helper. [Setup and removal instructions](GUIDE.md#installation)
- Use [Terminal setup](GUIDE.md#installation) for downloaded ZIPs. The unsigned Finder scripts are optional. Python 3.9+ and one signed-in standalone CLI remain prerequisites.

## v0.3.0 — Tab conversations and Overleaf

- Return to an authorized tab to resume its [Ask conversation](GUIDE.md#conversations-by-tab). The panel keeps five chats in memory and up to three live connections. Switching tabs stops unfinished replies.
- [Capture Overleaf source](GUIDE.md#overleaf-and-google-colab) up to 120,000 UTF-16 units. For a selection up to 24,000 units, optionally include the rest of the active file as context. Reviewed edits affect only the selection.
- Reload the unpacked extension and start a new chat. If you installed a helper copy, rerun your registration command with `--install-helper-copy`. Direct registrations pick up the changes automatically. No new browser permissions are required.

## v0.2.2 — Redesigned chat and rich replies

- The Soft Emerald panel gives conversations more space. Choose an agent, model and effort from the header. Settings include light and dark themes, compact spacing and site access.
- Completed replies render Markdown, LaTeX, tables and highlighted code. Copy the original reply or individual code blocks.
- Preview, expand and download basic SVG diagrams. Save code snippets directly from the reply. External images stay links, and the renderer never runs generated code.

This update adds no browser permissions. In v0.2.2, tab switches start a fresh chat. See [diagrams and downloads](GUIDE.md#diagrams-and-downloads) for supported formats and limits.

## Current milestone and verification

**v0.3.1 local checks.** 142 JavaScript and 276 Python tests passed, including the opt-in supervisor test. The sandbox smoke test and Chrome and Edge fixtures passed. An extracted local ZIP in a temporary home verified both registrations, repeat installation, discovery of a later CLI, cancellation and removal. A user reported that Finder blocked the unsigned Install.command from the downloaded ZIP with an “Apple could not verify” warning.

**v0.3.0 release checks.** All 142 JavaScript and 271 Python tests passed, including the opt-in macOS supervisor check. The sandbox smoke test passed. A clean offline build reproduced the bundled renderer, fonts and licenses byte for byte.

**Local regression coverage.** `node tests/verify_browser.mjs` passed both site-access checks, all eight provider combinations and all four mail combinations in Chrome 159 and Edge 159. The disposable profiles use simulated providers and editors. Tests check per-tab isolation and reset, selection, file context, follow-up continuity, model and effort routing, cancellation and recovery, provider changes, rejected handshakes and separate edit sessions. Shared Gmail and Outlook checks cover review, protected content, stale drafts and one-time application. [Browser test commands](TESTING.md#site-access-provider-and-mail-verification)

**v0.2.0 permission checks.** The browser fixture preapproves localhost and checks preview changes across authorized and unauthorized tabs. In separate disposable profiles for Chrome 159.0.8154.60 and Edge 159.0.4402.55, the native prompts passed denial, approval and revocation for one host and all websites. A fresh tab on a different test host required a toolbar click with only the first host remembered. The browser regression suite passed twice after waiting for page visibility before field selection.

**Milestone 2 closed on 2026-12-15.** The three new signed-in runs in each browser used Chrome 159.0.8154.59 and Edge 159.0.4402.55. Each verified a selection and text attachment, a follow-up recalling both values and reading a new page value, streaming and cancellation. Provider isolation and failed handshakes are covered by local fixtures. Repeat individual checks with `--live-provider` or all four with `node tests/verify_browser.mjs --live`.

| Area | Verification evidence |
| --- | --- |
| Codex | Carried forward from earlier Chrome and Edge checks covering page text, selections, streaming, follow-ups, cancellation and explicit attachments. |
| Claude Code | Passed both with `opus`, low effort, after handling repeated session headers and thinking-token progress events. |
| Antigravity | Passed both with `gemini-4-carbon`, low effort. |
| GitHub Copilot | Passed both with `claude-sonnet-5`, low effort. |
| Model and effort controls | Chrome and Edge exercised model and effort selection for Claude, Antigravity and Copilot. Codex settings can also change between turns. |
| File attachments | All four adapters accept the common attachment format. The panel tests cover explicit selection, provider negotiation, and context clearing. |

| Workflow | Browser evidence |
| --- | --- |
| Overleaf | In Edge, captured full and selected `main.tex` source and structured diagnostics from **All logs**. One approved recompile reported three compile errors, matching the site. |
| Google Colab | In Edge, captured the active code cell and its `Hello, world!` output. One approved run reported completion and displayed the same output. |
| Local workshop form | Synthetic providers passed the reviewed batch-fill fixture in Chrome and Edge. Claude Code in Edge matched fictional facts and filled six reviewed answers. The fixture recorded zero submission attempts. |

The live editor checks cover one test project and one Drive notebook. Local fixtures cover stale targets and approvals, missing or ambiguous transitions, changed or identical results, cancellation of observation, and timeouts. Colab iframe, hidden, and rich output remains outside capture. Overleaf reports a PDF without verified compiler status as unverified. **Stop watching** ends panel observation, while interruption remains in the site's own controls. [Panel instructions and verification](GUIDE.md#overleaf-and-google-colab)

## Email reply with context (v0.2.1)

Opt-in reply target and visible thread capture share the existing isolated edit workflow. The draft and approved reference messages travel as structured field text. The panel requires a selection for ordinary page questions on supported mail hosts. Empty contextual replies use manual paste.

On 2026-12-17, Gmail and Outlook in Edge each passed Reply target and Visible thread preview for a single-message test conversation. Codex generated a copy-only suggestion for each empty reply. Neither draft was modified or sent. Multi-message selection, removal and earlier reply targets were tested with synthetic conversations in Chrome and Edge.

## Rich editor rollout

1. **Synthetic checks complete.** Chrome and Edge fixtures covered exact selection, quote and signature cutoffs, empty drafts, and stale captures. The panel test verifies that **Copy suggestion** calls the clipboard with the reviewed text.
2. **Mail capture verified in Gmail on Chrome and Outlook on Edge.** Manual checks covered selected text, suggestions, copying, empty drafts, replies, forwards, signature exclusion and stale captures after switching drafts, changing tabs or modifying text. Gmail replies sometimes required manual selection. Gmail also passed read-only capture of selected received-message text.
3. **Gmail selected-text editing verified in Chrome and Edge.** Both passed replacement, multiline editing, native undo, surrounding formatting, autosave after reload and stale-draft rejection. Edge also passed the expanded multi-paragraph workflow and insertion into a new blank Gmail compose window. Eligible suggestions offer **Apply once** alongside **Copy suggestion**. Automatic whole-draft captures and empty replies with history remain copy-only.
   - **Cleared Gmail drafts.** Live capture and insertion passed after clearing an existing draft. Synthetic tests cover blank formatting, nonbreaking spaces and invisible characters.
   - **Outlook replacement and undo.** The user verified that Outlook handled the replacement and one undo restored only the selected text. **Apply once** uses this plain-text paste path. The previous browser insertion method stays disabled because undo could remove the entire draft in both browsers. The user confirmed the remaining Outlook checks are complete. Browser-specific results were not recorded.
4. **Live editor verification complete.** Confirmed by the user. Automatic Gmail reply boundaries remain a potential improvement.
5. **History retention.** Check whether Antigravity and Copilot retain isolated edit sessions. Codex requests ephemeral threads and Claude Code disables session persistence.

## Architecture

- **Browser extension.** Use a shared Chromium Manifest V3 build for Chrome and Edge. The side panel owns the session, context selection and approvals. Site-specific interactions expose the active editor, notebook cell or form fields and their results. The extension validates and performs supported browser actions on the active tab.
- **Local helper.** The browser launches a registered Native Messaging host on demand. The helper translates messages, starts the chosen CLI with session-specific restrictions, streams the reply, and handles cancellation. Reuse the existing ContextBridge provider interface and adapters where practical. Each provider CLI handles its own sign-in and model requests.
- **Delivery.** Load an unpacked extension and register the helper with a setup script for the demo. For a public release, submit a browser extension package to each store and provide a desktop installer that registers the same helper with both browsers. This architecture needs no ContextBridge cloud backend.

## Context and permissions

- **Ask and attachments.** Use the authorized tab, conversation, and explicitly selected attachments. A captured field supplies its exact previewed value or range. Attach file can work on its own or within an optional read-only project folder. A project attachment's relative path stays in the panel. The provider receives the file basename and contents.
- **Field capture.** Bind captures to the top-level document, active tab, URL, and focused target. Rich capture reads the exact selection, a clearly bounded authored prefix in recognized mail composers, or an unambiguous empty editor. Quote dividers can mark a boundary that includes following siblings. Isolate each rich capture's provider scope and keep the visible Ask transcript when returning to page context. Exercise supported DOM shapes with synthetic browser fixtures and verify rich write, undo, and autosave on live sites before enabling Apply.
- **Review and approval.** Suggest edit sends the previewed context and instruction in a separate provider conversation. Review names the destination and exact text for direct Apply. Rich suggestions can be copied for manual paste. Forms preview supplied facts and captured questions, then let users review and apply individual answers. Site handlers may receive or autosave values immediately. The applicant completes attestations and submits any final application on the site.
- **Browser workspace.** Ask starts each installed CLI in a fresh working folder under the private `~/.ContextBridge_temp/` directory, with its normal sign-in and configuration. The helper requests provider-specific Ask tool restrictions and cleans up the working folder on normal exit. The CLI retains its normal OS permissions.
- **Project workspace.** Show the selected folder and start a fresh conversation when the user chooses, changes, or leaves it. Keep the folder handle in the panel and the provider in its scratch directory. Clear the folder when the panel closes or the tab, site, or provider changes. Future workflows that access project files will need separately enforced project permissions for the helper, provider, and child processes, including protection against symlinks outside the folder.
- **Provider behavior.** Use the installed CLI and its normal sign-in where practical. Verify the tools and integrations each provider can use, along with streaming, follow-ups and cancellation. Keep other tabs and browsing history outside browser capture.
- **Read state at decision points.** Capture the relevant page state when a task starts. Before an approved action, recheck the tab, origin, target and relevant state. If anything material changed, discard the approval and show a fresh preview. After acting, report the observed result, such as a compiler log, notebook output, new form step or validation error.
