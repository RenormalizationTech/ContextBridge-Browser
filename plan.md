# ContextBridge Browser roadmap

**Current position.** The local prototype includes multi-provider Ask, reviewed field editing, and reviewed batch form filling. Supervised Edge checks cover Overleaf diagnostics and recompile, Colab text output and cell execution, and a local workshop form. Remaining work includes a supervised application portal, provider and browser coverage, and public distribution.

The product goal is to help users decide exactly what to share with an interactive website. Ask answers questions. The Field editing workflow lets users review and apply proposed replacements in supported fields. The VS Code extension is the reference for CLI launch, sign-in and chat behavior. Browser-specific work centers on capturing the active editor or form and approving what goes back to the site.

## Roadmap

1. **Read-only foundation (complete).** The Codex demo verifies current-tab capture, streaming, follow-ups and cancel. Explicit text attachments and the first project file picker build on that foundation.
2. **Multi-provider Ask (verification in progress).** Verify each installed CLI with its native sign-in in Chrome and Edge. Cover streaming, follow-ups, cancellation, model and effort selection, and explicit file context. Check that switching providers starts a fresh session and that a failed provider handshake prevents context transfer. [Verification status](#current-milestone-and-verification)
3. **Overleaf.** Ask captures the active TeX file, its selection, or visible structured compiler diagnostics. Field editing supports reviewed replacements and a separately approved project recompile. The panel distinguishes fresh errors from a PDF whose compile status is unverified.
4. **Google Colab.** Ask captures the active code cell, its selection, or its visible plain-text output. Field editing supports reviewed replacements and a separately approved run of the captured cell. The panel reports output when execution and output freshness can be verified.
5. **Online forms and job applications.** Reviewed batch filling is implemented for supported native HTML controls and exercised on a local workshop fixture. It previews questions and supplied facts, shows the source of each proposed value, and allows edits and omissions before Apply. Missing facts and validation failures are surfaced. Verify one real portal under supervision, including portal-specific fields, reviewed uploads, and recognized intermediate steps. The applicant completes attestations and submits the final application directly on the site.
6. **Public distribution.** Package the helper and verify install, updates and each supported workflow in Chrome and Edge before public distribution.

## Current milestone and verification

Close milestone 2 by recording the remaining Chrome and Edge results for each provider. Carry forward verified checks. For the gaps, send a selected excerpt and an explicit project file, ask a follow-up, then cancel a streaming reply. Use a non-default model and effort where offered. Record the browser, provider, outcome and any reproducible failure.

| Area | Evidence |
| --- | --- |
| Codex | Chrome and Edge checks covered page text, selections, streaming, follow-ups, cancellation and explicit attachments. Earlier macOS confinement tests used the optional file-backed login. |
| Claude Code | Manual browser use returned a correct answer. A signed-in native-helper check confirmed a streamed answer, a rate-limit notification and successful completion. Regression tests cover notifications around completion and follow-up turns. |
| Antigravity and GitHub Copilot | Manual browser use returned answers. Native-helper checks retrieved the CLI catalogs and opened ACP sessions with a selected model and effort. Earlier Copilot SDK results use a different transport. |
| Model and effort controls | Chrome panel checks exercised model selection and model-specific effort lists for Claude, Antigravity and Copilot. Codex settings can also change between turns. |
| Project files | All four adapters accept the common attachment format. The panel tests cover explicit selection, provider negotiation and context clearing. |

| Workflow | Browser evidence |
| --- | --- |
| Overleaf | In Edge, captured full and selected `main.tex` source and structured diagnostics from **All logs**. One approved recompile reported three compile errors, matching the site. |
| Google Colab | In Edge, captured the active code cell and its `Hello, world!` output. One approved run reported completion and displayed the same output. |
| Local workshop form | Synthetic providers passed the reviewed batch-fill fixture in Chrome and Edge. Claude Code in Edge matched fictional facts and filled six reviewed answers. The fixture recorded zero submission attempts. |

The live editor checks cover one test project and one Drive notebook. Local fixtures cover stale targets and approvals, missing or ambiguous transitions, changed or identical results, cancellation of observation, and timeouts. Colab iframe, hidden, and rich output remains outside capture. Overleaf reports a PDF without verified compiler status as unverified. **Stop watching** ends panel observation, while interruption remains in the site's own controls. [Panel instructions and verification](README.md#overleaf-and-google-colab)

## Architecture

- **Browser extension.** Use a shared Chromium Manifest V3 build for Chrome and Edge. The side panel owns the session, context selection and approvals. Site-specific interactions expose the active editor, notebook cell or form fields and their results. The extension validates and performs supported browser actions on the active tab.
- **Local helper.** The browser launches a registered Native Messaging host on demand. The helper translates messages, starts the chosen CLI with session-specific restrictions, streams the reply, and handles cancellation. Reuse the existing ContextBridge provider interface and adapters where practical. Each provider CLI handles its own sign-in and model requests.
- **Delivery.** Load an unpacked extension and register the helper with a setup script for the demo. For a public release, submit a browser extension package to each store and provide a desktop installer that registers the same helper with both browsers. This architecture needs no ContextBridge cloud backend.

## Context and permissions

- **Ask mode.** Answer questions using the authorized tab, conversation and explicit attachments. A captured field supplies its exact bounded value or range as field-only context. The panel supplies project file contents only when the user picks a file. With a Project workspace, the panel uses a read-only browser folder handle and a separate user gesture to pick a file with **@file**. Confirm the file belongs to the selected folder before reading, show its relative path locally, and send only its basename and contents through the attachment protocol. Treat page and attachment text as reference material. The browser provides no editing, command execution or browser actions in Ask and requests the provider's Ask tool restrictions.
- **Agent mode.** Field editing is available for native text fields, simple plain editables, and supported Overleaf and Colab editors. It requires an explicit switch, a selected Project workspace, and consent that names the folder, active site and AI provider. Explain that online content may influence actions on local files and that project content may reach the provider. Require separate approval before running commands, making destructive changes or sending project content to a website. Renew consent if the project folder or site changes. Keep final submission of a job application under the applicant's control.
- **Provider context and website disclosure.** For interactive workflows, let the user review the captured editor or form context and selected attachments before sending them to the AI provider. In Agent mode, the extension requires a separate approval that names the destination site, target and exact text, field values or file to be written or uploaded. Filling a field can expose its value to the site immediately, so get approval before filling. The provider proposes actions and the extension enforces approval before executing them.
- **Browser workspace.** Ask starts each installed CLI in a fresh working folder under the private `~/.ContextBridge_temp/` directory, with its normal sign-in and configuration. The helper requests provider-specific Ask tool restrictions and cleans up the working folder on normal exit. The CLI retains its normal OS permissions.
- **Project workspace.** Show the selected folder and start a fresh conversation when the workspace or mode changes. In Ask, keep the folder handle in the panel and keep the provider in scratch. Clear the folder when the panel closes or the tab, site or provider changes. Future Agent workflows that access project files will need separately enforced project permissions for the helper, provider and child processes, including protection against symlinks outside the folder.
- **Provider behavior.** Use the installed CLI and its normal sign-in where practical. Verify the tools and integrations each provider can use, along with streaming, follow-ups and cancellation. Keep other tabs and browsing history outside browser capture.
- **Read state at decision points.** Capture the relevant page state when a task starts. Before an approved action, recheck the tab, origin, target and relevant state. If anything material changed, discard the approval and show a fresh preview. After acting, report the observed result, such as a compiler log, notebook output, new form step or validation error.
