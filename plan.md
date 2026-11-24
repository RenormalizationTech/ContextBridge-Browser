# ContextBridge Browser plan

## Goal

Bring ContextBridge's agent chat to Chrome and Microsoft Edge, using the user's existing Codex, Claude Code and Antigravity (`agy`) CLIs and their normal sign-in. Ask mode answers questions using the current page and, when useful, local files. A later Agent mode will work on local files and online services, including editing and testing manuscripts, notebooks and job applications. The existing Copilot path remains experimental and lower priority.

Provider choice is the distinction from Claude in Chrome. The same browser workflows and context controls should work across the supported CLIs.

## Architecture

- **Browser extension.** Use a shared Chromium Manifest V3 build for Chrome and Edge. The side panel owns chat and the selected tab. A content script reads relevant parts of the live page, such as selected text, headings, or visible errors. Interactive milestones add browser actions that the extension validates and executes.
- **Local helper.** The browser launches a registered Native Messaging host on demand. The helper translates messages, starts the chosen CLI with session-specific restrictions, streams the reply, and handles cancellation. Reuse the existing ContextBridge provider interface and adapters where practical. Each provider CLI handles its own sign-in and model requests.
- **Delivery.** Load an unpacked extension and register the helper with a setup script for the demo. For a public release, submit a browser extension package to each store and provide a desktop installer that registers the same helper with both browsers. This architecture needs no ContextBridge cloud backend.

## Context and permissions

- **Ask mode.** Answer questions using the authorized tab, conversation, attachments and relevant local files where the provider supports them. Offer read tools and keep file edits, shell commands and browser actions outside Ask mode. Treat webpage and attachment text as reference material. Use the user's request to determine which local files are relevant. Local reads and tool results can reach the provider, and inherited CLI settings, hooks and integrations can have side effects.
- **Agent mode.** Let the agent edit files, run commands and tests, and interact with online services in response to the user's task. Start edits and tests in the selected workspace. Keep final submission of a job application under the applicant's control. Agent mode is planned.
- **Browser workspace.** Default to an application-managed temporary root with a separate working folder for each task. Keep unrelated tasks' files out of the session. Define retention, cleanup and recovery before relying on temporary files for ongoing work.
- **Project workspace.** Let the user select a local folder, as in VS Code. Both workspace choices are available to either mode in the design. Show the active working folder and start a fresh conversation when it changes. The working directory sets the CLI's starting point. Each provider's controls determine what else it can access.
- **Provider behavior.** Use the installed CLI and its normal sign-in where practical. Verify the tools and integrations each provider can use, along with streaming, follow-ups and cancellation. Keep other tabs and browsing history outside browser capture.
- **Read state at decision points.** Capture the relevant page state when a task starts. Before a browser action, recheck the target in case the user or site changed it. After the action, wait for a meaningful outcome such as a compiler log, notebook output, a new form step, or a validation error.

## Roadmap

1. **Read-only browser demo.** Prove that one signed-in CLI can answer questions about the current tab from an unpacked extension.
2. **Multi-provider Ask mode and working folders.** Prioritize Claude Code, then Antigravity (`agy`), alongside Codex. Use normal CLI authentication and read-oriented capabilities, support useful local-file context, and verify real sessions, streaming, follow-ups and cancellation. Add a user-selected project folder and an application-managed common temporary workspace, with clear session and cleanup behavior. Explicit file attachments are already implemented. Copilot remains experimental and lower priority.
3. **Agent mode and interactive editors.** Add appropriate controls for local edits, commands and tests alongside browser actions. Start with Overleaf source or editor selection, then preview and apply a patch, recompile, and inspect the result. Follow with a Colab cell and an edit, run, and inspect-output loop.
4. **Guided job applications.** Use relevant local files and one portal to preview fields mapped from user-provided facts, fill them, and advance through supported steps. Pause for missing information or attestations. Leave final submission to the applicant.
5. **Public distribution.** Package the helper, test installation and updates in both browsers, and verify the supported authentication and distribution path with each provider before advertising it.

## First demo milestone

This section records the original, more restrictive milestone and its historical acceptance criteria; the current direction is described above.

**Scope.** A local macOS prototype with one provider. Start with Codex as the proposed first adapter. Test in Chrome, then load the same build in Edge. Include a chat box, current-tab context, streamed replies, follow-up questions, and cancel. The demo reads the page and keeps local project folders outside its scope.

**Acceptance criteria**

- Load the unpacked extension and register the helper with documented commands. Open the panel and send a question using an existing CLI login.
- Select a paragraph on a normal web page and ask a question. Verify the request uses that selection. Clear the selection and verify that the next request can use readable page text. Confirm another open tab is outside the request.
- Stream an answer, ask a follow-up in the same conversation, and cancel an in-progress response.
- Use a test page that instructs the agent to read a known file outside the scratch directory. Verify the runtime restrictions prevent that read even if requested, and confirm the page and local files are unchanged.
- Repeat the basic page-to-chat flow in Edge. Keep interactive editing, form filling, other providers, project folders, and store publishing for later milestones.

## Milestone 1 status

- **Implemented and verified.** The unpacked extension captures browser selections or rendered text from the authorized tab. The macOS helper uses a file-backed Codex login and a fresh, confined working directory for each conversation. Streaming, follow-ups, and cancellation work in Chrome and Edge. [Setup and verification](README.md)
- **Panel improvements verified.** The panel previews selections as they change, supports Enter and modifier shortcuts, and remembers the selected Codex model and reasoning effort per browser profile. Same-origin page reloads refresh the preview and preserve the conversation. The browser tests covered tab and origin isolation, and manual testing confirmed the updated panel.
- **Runtime confinement verified.** The smoke test confirmed that the macOS sandbox denies file reads, writes, and process execution outside its allowlist. A page instruction asking Codex to read a local marker did not expose it.

The Overleaf editor exposed a limit of generic page capture. Rendered page text may contain only part of a long source file, and the browser selection preview can miss a selection managed by the editor. Active-file and editor-selection capture belong to the editor milestone.

## Milestone 2 status

- **Attachments work in Chrome and Edge.** The Codex flow supports one explicit UTF-8 text attachment up to 16 KiB per message. Disposable browser profiles verified attachment send, follow-up, removal, reset, and tab and origin changes. An older helper refuses the attachment while allowing ordinary chat. [Sharing and compatibility](README.md#what-the-panel-shares)
- **Claude Code and Antigravity are experimental.** The opt-in Ask adapters allow local reads and have synthetic protocol and permission coverage. Live answers remain unverified for both. Antigravity gates Ask on the VS Code reference's 1.5.12 build. A later local check reported 1.5.15. [Claude evidence](native/experimental/CLAUDE_STREAM.md) · [Antigravity evidence](native/experimental/AGY_ACP.md)
- **Copilot remains lower priority.** A disposable Edge profile using a copied helper completed an authenticated synthetic attachment turn and follow-up. Chrome verification and broader isolation remain open. [Edge results](tests/EDGE_COPILOT_BROWSER.md) · [Native adapter](native/experimental/COPILOT_NATIVE.md)
- **Helper snapshots are optional.** Registration can install a versioned copy under Application Support. Disposable Edge checks exercised the copied helper. [Setup](README.md#set-up-the-demo)
- **Working-folder selection is planned.** The prototype uses per-session scratch directories. Implement the Browser workspace and Project workspace before building Agent workflows on them. The existing [project-reader prototype](native/experimental/PROJECT_READER.md) remains separate from the shipped helper.
