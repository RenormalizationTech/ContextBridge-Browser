# ContextBridge Browser plan

## Goal

Bring ContextBridge's subscription-backed chat to Chrome and Microsoft Edge. Let people use their signed-in Codex, Claude Code, or GitHub Copilot CLI from a browser side panel. The immediate goal is to remove the first copy-and-paste step by letting the agent read the page. Later milestones remove the second step by letting the extension apply changes, fill fields, and check the result.

Provider choice is the distinction from Claude in Chrome. The same browser workflows and context controls should work across the supported CLIs.

## Architecture

- **Browser extension.** Use a shared Chromium Manifest V3 build for Chrome and Edge. The side panel owns chat and the selected tab. A content script reads relevant parts of the live page, such as selected text, headings, or visible errors. Interactive milestones add browser actions that the extension validates and executes.
- **Local helper.** The browser launches a registered Native Messaging host on demand. The helper translates messages, starts the chosen CLI with session-specific restrictions, streams the reply, and handles cancellation. Reuse the existing ContextBridge provider interface and adapters where practical. Each provider CLI handles its own sign-in and model requests.
- **Delivery.** Load an unpacked extension and register the helper with a setup script for the demo. For a public release, submit a browser extension package to each store and provide a desktop installer that registers the same helper with both browsers. This architecture needs no ContextBridge cloud backend.

## Context and permissions

- **Page only is the default.** The session can use the authorized tab, the conversation, and files the user explicitly attaches once attachments are supported. Read the selection when present and fall back to relevant visible text. Keep other tabs and browsing history outside the session's scope.
- **Page + project is opt-in.** The user picks one local folder for the session, such as a manuscript or résumé folder. Give the agent read access by default and retrieve relevant files as needed. A request to edit a website grants authority for that browser task. Local writes require separate authorization.
- **Enforce boundaries in the runtime.** Treat webpage text as data. Use a scratch working directory in Page only mode and independently restrict access to unrelated local files. Keep provider credentials under the CLI's normal authentication flow. Disable general file and shell tools and inherited plugins or MCP integrations for the demo. Verify effective isolation with a test file outside the scratch directory.
- **Read state at decision points.** Capture the relevant page state when a task starts. Before a browser action, recheck the target in case the user or site changed it. After the action, wait for a meaningful outcome such as a compiler log, notebook output, a new form step, or a validation error.

## Roadmap

1. **Read-only browser demo.** Prove that one signed-in CLI can answer questions about the current tab from an unpacked extension.
2. **Multi-provider chat and project context.** Add the other provider adapters and verify subscription sign-in, streaming, and session restrictions for each. Add explicit file attachments and the read-only Page + project option.
3. **Interactive editors.** Start with one Overleaf file or selection. Preview a patch, apply it, click Recompile, and read the result. Then support one Colab cell with an edit, run, and inspect-output loop.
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

## Remote handoff

The demo is still at the design stage. The local session confirmed that Codex CLI 0.170.0, Chrome, and Edge are available. An Agy design audit was started and stopped before a completed review was available. Implementation and acceptance testing are pending.

- Start with a Chromium Manifest V3 side panel using `activeTab` to capture the selection or visible text from the authorized tab. Use Native Messaging to connect the panel to the helper on the machine running the browser.
- Prototype a Python helper against `codex app-server --stdio` for streaming, follow-ups, and cancellation. If the sibling `ContextBridge` repository is available, refer to `src/providers/codexAppServer.ts` and `src/providers/codexAppServerStream.ts` for the JSON-RPC flow. Check the installed Codex version and generate its protocol types with `codex app-server generate-ts --experimental --out <directory>`.
- Verify signed-in Codex operation with an isolated scratch directory before wiring up the browser. Disable shell tools and inherited integrations, and independently enforce and test OS-level filesystem restrictions with a harmless marker file outside the scratch directory.
- Install and register the helper on the browser machine and use the Codex login there. If the remote development machine runs Linux, use macOS for final verification of the planned macOS helper and the Chrome and Edge acceptance checks.
