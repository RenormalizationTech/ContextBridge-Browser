# ContextBridge Browser plan

## Goal

Bring ContextBridge's subscription-backed chat to Chrome and Microsoft Edge. Let people use their signed-in Codex, Claude Code, or GitHub Copilot CLI from a browser side panel. The immediate goal is to remove the first copy-and-paste step by letting the agent read the page. Later milestones remove the second step by letting the extension apply changes, fill fields, and check the result.

Provider choice is the distinction from Claude in Chrome. The same browser workflows and context controls should work across the supported CLIs.

## Architecture

- **Browser extension.** Use a shared Chromium Manifest V3 build for Chrome and Edge. The side panel owns chat and the selected tab. A content script reads relevant parts of the live page, such as selected text, headings, or visible errors. Interactive milestones add browser actions that the extension validates and executes.
- **Local helper.** The browser launches a registered Native Messaging host on demand. The helper translates messages, starts the chosen CLI with session-specific restrictions, streams the reply, and handles cancellation. Reuse the existing ContextBridge provider interface and adapters where practical. Each provider CLI handles its own sign-in and model requests.
- **Delivery.** Load an unpacked extension and register the helper with a setup script for the demo. For a public release, submit a browser extension package to each store and provide a desktop installer that registers the same helper with both browsers. This architecture needs no ContextBridge cloud backend.

## Context and permissions

- **Page only is the default.** The session can use the authorized tab, the conversation, and files the user explicitly attaches. Read the selection when present and fall back to relevant visible text. Keep other tabs and browsing history outside the session's scope.
- **Page + project is opt-in.** The user picks one local folder for the session, such as a manuscript or résumé folder. Give the agent read access by default and retrieve relevant files as needed. A request to edit a website grants authority for that browser task. Local writes require separate authorization.
- **Enforce boundaries in the runtime.** Treat webpage and attachment text as untrusted data. Use a scratch working directory in Page only mode and independently restrict access to unrelated local files. Keep provider credentials under the CLI's normal authentication flow. Disable general file and shell tools and inherited plugins or MCP integrations for the demo. Verify effective isolation with a test file outside the scratch directory.
- **Read state at decision points.** Capture the relevant page state when a task starts. Before a browser action, recheck the target in case the user or site changed it. After the action, wait for a meaningful outcome such as a compiler log, notebook output, a new form step, or a validation error.

## Roadmap

1. **Read-only browser demo.** Prove that one signed-in CLI can answer questions about the current tab from an unpacked extension.
2. **Multi-provider chat and project context.** Add the other provider adapters and verify subscription sign-in, streaming, and session restrictions for each. Add explicit file attachments and the read-only Page + project option.
3. **Interactive editors.** Start by reading the active Overleaf source file or editor selection. Then preview a patch, apply it, click Recompile, and read the result. Follow with one Colab cell and an edit, run, and inspect-output loop.
4. **Guided job applications.** Start with one portal. Preview fields mapped from user-provided facts, fill them, and advance through supported steps. Pause for missing information or attestations. Leave final submission to the applicant.
5. **Public distribution.** Package the helper, test installation and updates in both browsers, and verify the supported authentication and distribution path with each provider before advertising it.

## First demo milestone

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

- **Attachment slice implemented.** The panel accepts one explicitly selected UTF-8 text file of up to 16 KiB per message; readable page context is still required. The extension sends the file contents rather than a path, and the helper validates the attachment without changing the sandbox. An attachment send requires an explicit capability acknowledgement on its receiving chat connection. The file is sent on the selected turn, but its contents can remain in conversation context for follow-ups until the chat is reset. [Usage and limits](README.md#what-the-panel-shares)
- **Verification so far.** Unit tests cover attachment validation and the capability check. The live Codex smoke test answered from an attachment and passed the existing confinement and cancellation checks. A disposable headless Chrome test exercised picking, removal, one-turn inclusion, reset including a delayed file read, tab and URL changes, and a helper that did not acknowledge support; it used mocked extension APIs and Native Messaging.
- **Browser and helper verification.** Disposable Chrome 157 and Edge 158 profiles loaded the unpacked extension and used temporary Native Messaging registrations with the real helper and signed-in Codex. Both passed attachment send, follow-up, removal, reset, tab switch, and cross-origin navigation. A navigation test exposed a hidden-URL case; pending attachments now clear when page loading starts. Separately, disposable Chrome 157 and Edge 158 profiles used temporary registrations for the previous committed helper (9b98c0e). Both refused attachment sends, retained the selected file, and completed an attachment-free chat. These checks used the real old helper, in addition to the earlier mocked Native Messaging test.
- **Mixed-version connection check.** In disposable Chrome and Edge profiles, an old helper kept an existing chat open while a new helper answered a separate capability request. The panel refused to send the attachment on the old connection and retained it; attachment-free follow-up worked, and a new chat negotiated with the new helper and sent the attachment.
- **Copilot experiment.** An existing `gh` login enabled a sandboxed Copilot ACP session using an authorized in-memory token transfer; basic streaming, follow-up, and cancellation passed. The client remains quarantined and unintegrated: fail-closed tool, MCP, plugin, and hook controls are not established, a configured synthetic MCP endpoint received connection attempts, and synthetic HTTP hooks were contacted despite `disableAllHooks` in the test configuration. [Experimental evidence](native/experimental/README.md)
- **Copilot SDK candidate.** Disposable clean-home SDK fixtures with a trusted unsandboxed harness and sandboxed runtime showed an empty tool catalog, a streamed authenticated turn and follow-up, and no requests to outside synthetic hooks or MCP endpoints. Positive controls activated those fixtures when exposed. The tested SDK 1.0.24 is deprecated, and the tests do not prove complete hook, network, credential, or process isolation. No SDK provider is integrated. [Versions, controls, and limits](native/experimental/README.md#sdk-clean-home-candidate)
- **Project-reader experiment.** A descriptor-relative reader and an opt-in macOS sandbox fixture probe remain quarantined experiments, not shipped project access. Fixture checks exercised selected paths, symlinks, moved directories, and outside-file restrictions; they do not prove complete isolation or eliminate filesystem races. [Limitations](native/experimental/PROJECT_READER.md)
- **Remaining milestone work.** Claude Code and GitHub Copilot provider integration and verified confinement, plus opt-in read-only Page + project access, remain unfinished. Provider authentication and distribution support must be verified before making subscription-backed claims. Milestone 2 is not complete.
