# ContextBridge Browser

Ask questions about a webpage or review a suggested edit without leaving your tab. ContextBridge connects a Chrome or Edge side panel to **Codex, Claude Code, Antigravity or GitHub Copilot** through the CLI you already use.

**macOS developer preview · [Website and demo](https://renormalizationtech.github.io/ContextBridge-Browser/) · [Latest release](https://github.com/RenormalizationTech/ContextBridge-Browser/releases/latest)** · [User guide](GUIDE.md) · [Troubleshooting](GUIDE.md#troubleshooting) · [Verification](TESTING.md)

## Try it

1. On macOS, install Python 3.9+ and sign in to one supported standalone CLI. Extract the [v0.3.1 source ZIP](https://github.com/RenormalizationTech/ContextBridge-Browser/archive/refs/tags/v0.3.1.zip) to a folder you’ll keep.
2. Open Terminal in the extracted folder containing `native/`. Run this once to register a shared helper for Chrome and Edge.

   ```sh
   python3 -B native/register.py --install-helper-copy
   ```

   **macOS warning** — Finder may say “Apple could not verify” when you open the optional, unsigned `Install.command`. You can skip that script. Use the Terminal command above after checking that you trust the source.

3. Open `chrome://extensions` or `edge://extensions`. Enable **Developer mode**, choose **Load unpacked** and select the extracted `extension/` folder.
4. Open the [practice page](https://renormalizationtech.github.io/ContextBridge-Browser/#setup). Click the extension icon to grant temporary access to that tab. Choose an agent, highlight the sample passage and check the **Selection** preview. Ask “Does this support a causal claim?” and press **Send**.

## What you can do

| Workflow | What you control |
| --- | --- |
| [Ask and follow up](GUIDE.md#conversations-by-tab) | Choose a selection or page text. Resume up to five chats while the panel stays open. |
| [Gmail and Outlook](GUIDE.md#reply-with-context-in-gmail-and-outlook) | Pick visible messages, review a draft and send the email yourself. |
| [Overleaf and Colab](GUIDE.md#overleaf-and-google-colab) | Capture source, optionally share the active TeX file for context and review edits. Recompile and cell execution require separate approval. |
| [Forms](GUIDE.md#fill-a-form-with-supplied-facts) | Supply facts, review each proposed answer and submit the form yourself. |

<p align="center">
  <img src="docs/assets/answer.png" width="310" alt="A selected study excerpt and a reply comparing water retention in two plots">
  <img src="docs/assets/review.png" width="310" alt="An original claim and its proposed replacement awaiting approval">
</p>

*Actual extension panels with fictional study data and simulated replies.*

## Before you share

The preview stays local until you send a request. **Page text** can include material below the fold. To send a passage, check that the preview says **Selection**. Applying an edit may trigger immediate site autosave.

The CLI can send data to its provider and retains its OS permissions. Antigravity can read local files. Closing the panel clears its in-memory chats, but provider and CLI history may remain. Read [what the panel shares](GUIDE.md#what-the-panel-shares) and [provider controls](GUIDE.md#how-ask-runs).

## Feedback and contact

[Open a GitHub issue](https://github.com/RenormalizationTech/ContextBridge-Browser/issues) for bugs, questions or feature requests. For bugs, include your browser, macOS version, agent and steps to reproduce using fictional data. Keep private messages, documents, credentials and security details out of public issues.

[Release notes and roadmap](plan.md) · [Apache 2.0](LICENSE) · [Third-party licenses](extension/vendor/LICENSES.txt)
