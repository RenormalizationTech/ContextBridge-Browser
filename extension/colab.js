export function isColabSite(url) {
  try {
    return new URL(url).origin === "https://colab.research.google.com";
  } catch {
    return false;
  }
}

export function isColabNotebook(url) {
  return isColabSite(url) && /^\/drive\/[A-Za-z0-9_-]+\/?$/.test(new URL(url).pathname);
}

const messages = Object.freeze({
  colab_scope: "Open a Google Colab Drive notebook in this tab and capture again.",
  colab_access: "Click the ContextBridge toolbar icon on the notebook tab, then capture again.",
  colab_focus: "Click inside a notebook code editor and capture again.",
  colab_cell: "Focus a notebook code cell. Markdown, cell output, and sidebar editors are unavailable.",
  colab_notebook: "Select the notebook tab, click inside its code cell, and capture again.",
  colab_monaco_missing: "Colab’s Monaco editor is unavailable. Reload the notebook and try again.",
  colab_editor_registry: "Colab’s editors are still unavailable. Wait for the notebook to load and try again.",
  colab_editor_binding: "The focused code editor could not be identified. Click inside one code cell and try again.",
  colab_editability: "This code cell is read-only or its editability could not be verified.",
  colab_model: "Colab’s code cell model is unavailable. Reopen the notebook and try again.",
  colab_selection: "Select one continuous range or place the caret inside a code cell, then capture again.",
  colab_limit: "Colab context exceeds 24,000 characters. Select a shorter range and capture again.",
  colab_edit_limit: "Colab field editing requires a full cell of at most 24,000 characters.",
  colab_normalization: "The code cell’s line endings could not be verified. Capture another cell or use Ask.",
  colab_stale: "The Colab code cell or selection changed. Capture it again.",
  colab_replacement: "The replacement is unsupported or would exceed the Colab field editing limit.",
  colab_rejected: "Monaco rejected the approved edit. Check the cell and capture it again.",
  colab_unverified: "The approved Colab edit could not be verified. Check the cell before trying again.",
  colab_output_unavailable: "This cell’s output is hidden, inside a frame, or in an unsupported format.",
  colab_output_limit: "This cell’s output exceeds the 24,000-character capture limit.",
  colab_run_control: "A unique, enabled Run cell control could not be verified for this cell.",
  colab_run_action: "Colab’s Run control could not be invoked. Check the cell before trying again.",
  colab_run_result: "Colab finished the run, but the displayed output did not refresh. Check the cell for the result.",
  colab_read: "The Colab code cell could not be read. Click inside the code editor and capture again.",
});

export function colabMessage(issue) {
  return typeof issue === "string" && Object.hasOwn(messages, issue) ? messages[issue] : messages.colab_read;
}

// Runs in the top-level MAIN world. Only a Monaco model bound to the focused
// notebook code cell may supply source. Output is read only on explicit request.
export function colabOperation(url, action, token, replacement) {
  if (window !== window.top || location.href !== url || location.origin !== "https://colab.research.google.com" ||
      !/^\/drive\/[A-Za-z0-9_-]+\/?$/.test(location.pathname) ||
      (action !== "release" && document.visibilityState !== "visible")) return { issue: "colab_scope" };
  if (!["capture", "captureEdit", "verify", "apply", "release", "output", "prepareRun", "run", "runStatus"].includes(action) || typeof token !== "string" || !token) {
    return { issue: "colab_scope" };
  }
  const key = "__contextBridgeColabCapture";
  const previous = globalThis[key];
  if (action === "release") {
    if (previous?.token === token) previous.close();
    return null;
  }
  const capturing = action === "capture" || action === "captureEdit";
  const editing = action === "captureEdit" || (!capturing && previous?.editing === true);
  if (capturing) previous?.close();
  else if (previous?.token !== token || (previous.observeRun && action !== "runStatus") ||
      (["apply", "prepareRun", "run", "runStatus"].includes(action) && !editing)) return { issue: "colab_stale" };
  if (action === "apply") previous.close();

  try {
    const parent = node => node.parentElement ?? node.getRootNode().host;
    const chain = [];
    let focused = document.activeElement;
    for (let depth = 0; focused?.shadowRoot?.activeElement && depth < 12; depth++) {
      focused = focused.shadowRoot.activeElement;
    }
    for (let node = focused; node && chain.length < 64; node = parent(node)) chain.push(node);
    if (action === "runStatus") return previous.observeRun?.(chain) ?? { issue: "colab_stale" };
    if (!chain.some(node => node.matches(".monaco-editor"))) return { issue: "colab_focus" };
    const cellIndex = chain.findIndex(node => node.matches("colab-code-cell, .cell.code, .cell.codecell"));
    if (cellIndex < 0) return { issue: "colab_cell" };
    const cell = chain[cellIndex];
    const ancestors = chain.slice(cellIndex + 1);
    const notebookTab = ancestors.find(node => node.matches("colab-tab.notebook-tab-content"));
    const selectedTab = ancestors.find(node => node.matches("colab-tab.notebook-tab-content.selected-tab"));
    if ((notebookTab && !selectedTab) || (editing && !selectedTab) ||
        (!selectedTab && !ancestors.some(node => node.matches("colab-notebook, #notebook")))) {
      return { issue: "colab_notebook" };
    }
    if (chain.some(node => node.matches(
      'colab-markdown-cell, .cell.text, .cell.markdown, colab-output, .output, aside, [role="complementary"]'
    ))) return { issue: "colab_cell" };

    const api = window.monaco?.editor;
    if (typeof api?.getEditors !== "function") return { issue: "colab_monaco_missing" };
    const editors = api.getEditors();
    if (!Array.isArray(editors) || !editors.length || editors.length > 4096) return { issue: "colab_editor_registry" };
    // Inspect DOM identity only. Do not ask sibling or sidebar editors for a model.
    function belongsToCell(root) {
      for (let node = root, depth = 0; node && depth < 64; node = parent(node), depth++) {
        if (node === cell) return true;
      }
      return false;
    }
    let cellEditors = 0;
    const matches = [];
    for (const editor of editors) {
      const root = editor?.getDomNode?.();
      if (!root?.isConnected || !root.matches(".monaco-editor")) continue;
      if (editing && belongsToCell(root)) cellEditors++;
      const index = chain.indexOf(root);
      if (index >= 0 && index < cellIndex) matches.push({ editor, root });
    }
    if (matches.length !== 1 || (editing && cellEditors !== 1)) return { issue: "colab_editor_binding" };
    const { editor, root } = matches[0];
    const readOnlyOption = api.EditorOption?.readOnly;
    if (!Number.isInteger(readOnlyOption) || editor.getOption?.(readOnlyOption) !== false ||
        chain.some(node => node.matches('[inert],[aria-readonly="true"],[aria-hidden="true"],[hidden]'))) {
      return { issue: "colab_editability" };
    }

    const model = editor.getModel?.();
    const version = model?.getVersionId?.();
    const length = model?.getValueLength?.();
    if (!model || model.isDisposed?.() || !Number.isSafeInteger(version) || version < 1 ||
        !Number.isSafeInteger(length) || length < 0 || typeof model.getOffsetAt !== "function" ||
        typeof model.getPositionAt !== "function" || typeof model.getValue !== "function" ||
        typeof model.getValueInRange !== "function") return { issue: "colab_model" };
    if (!capturing && !previous.sameTarget(cell, root, editor, model, version)) {
      return { issue: "colab_stale" };
    }

    const ranges = editor.getSelections?.();
    if (!Array.isArray(ranges) || ranges.length !== 1 || !ranges[0]) return { issue: "colab_selection" };
    const range = ranges[0];
    function offset(lineNumber, column) {
      if (!Number.isSafeInteger(lineNumber) || lineNumber < 1 || !Number.isSafeInteger(column) || column < 1) return -1;
      const index = model.getOffsetAt({ lineNumber, column });
      if (!Number.isSafeInteger(index) || index < 0 || index > length) return -1;
      const actual = model.getPositionAt(index);
      return actual?.lineNumber === lineNumber && actual.column === column ? index : -1;
    }
    const anchor = offset(range.selectionStartLineNumber, range.selectionStartColumn);
    const head = offset(range.positionLineNumber, range.positionColumn);
    if (anchor < 0 || head < 0) return { issue: "colab_selection" };
    if (!capturing && (anchor !== previous.anchor || head !== previous.head)) return { issue: "colab_stale" };
    if (editing && length > 24000) return { issue: "colab_edit_limit" };
    const eol = editing ? model.getEOL?.() : undefined;
    if (editing && (!["\n", "\r\n"].includes(eol) || typeof editor.executeEdits !== "function")) {
      return { issue: "colab_normalization" };
    }

    const selected = anchor !== head;
    const from = selected ? Math.min(anchor, head) : 0;
    const to = selected ? Math.max(anchor, head) : length;
    if (to - from > 24000) return { issue: "colab_limit" };
    const start = model.getPositionAt(from);
    const end = model.getPositionAt(to);
    const editRange = {
      startLineNumber: start.lineNumber, startColumn: start.column,
      endLineNumber: end.lineNumber, endColumn: end.column,
    };
    const original = editing ? model.getValue() : undefined;
    if (editing && (typeof original !== "string" || original.length !== length || !original.isWellFormed())) {
      return { issue: "colab_read" };
    }
    if (editing && !capturing && !previous.sameText(original, eol)) return { issue: "colab_stale" };
    const text = editing ? original.slice(from, to) : selected ? model.getValueInRange(editRange) : model.getValue();
    if (typeof text !== "string" || text.length !== to - from || !text.isWellFormed() ||
        model.getVersionId() !== version || editor.getModel() !== model) return { issue: "colab_read" };

    function cellElements(selector) {
      return [...cell.querySelectorAll(selector), ...(cell.shadowRoot?.querySelectorAll(selector) ?? [])]
        .filter(node => {
          for (let ancestor = parent(node); ancestor; ancestor = parent(ancestor)) {
            if (ancestor === cell) return true;
            if (ancestor.matches("colab-code-cell, .cell")) return false;
          }
          return false;
        });
    }

    function output() {
      const hosts = cellElements("colab-output, colab-output-renderer, .output");
      const containers = hosts.filter(node => !hosts.some(other => other !== node && other.contains(node)));
      if (!containers.length) return { state: "empty", text: "", nodes: [] };
      const leaves = [];
      let error = false;
      const hidden = '[hidden],[aria-hidden="true"],[inert]';
      for (const container of containers) {
        const tree = container.shadowRoot ?? container;
        if (container.closest(hidden) || !container.getClientRects().length || getComputedStyle(container).visibility !== "visible" ||
            tree.querySelector("iframe, embed, object, canvas, img, video, audio, colab-output-renderer")) {
          return { issue: "colab_output_unavailable" };
        }
        const candidates = [...tree.querySelectorAll("pre, .output_text, .output_error")];
        for (const node of candidates.filter(candidate => !candidates.some(other => other !== candidate && other.contains(candidate)))) {
          if (node.closest(hidden) || !node.getClientRects().length || getComputedStyle(node).visibility !== "visible" ||
              node.querySelector("input, textarea, button, select, [contenteditable]")) {
            return { issue: "colab_output_unavailable" };
          }
          leaves.push(node);
          error ||= node.matches(".output_error") || Boolean(node.closest(".output_error")) ||
            Boolean(node.querySelector(".output_error"));
        }
        if (!candidates.length && (tree.children.length || tree.textContent?.trim())) {
          return { issue: "colab_output_unavailable" };
        }
      }
      let text = "";
      for (const node of leaves) {
        const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        if (text) text += "\n";
        for (let part = walker.nextNode(); part; part = walker.nextNode()) {
          if (part.parentElement.closest(hidden) || getComputedStyle(part.parentElement).visibility !== "visible") {
            return { issue: "colab_output_unavailable" };
          }
          if (part.data.length + text.length > 24000) return { issue: "colab_output_limit" };
          text += part.data;
        }
      }
      if (!text.isWellFormed()) return { issue: "colab_output_unavailable" };
      return { state: error ? "error" : text ? "text" : "empty", text, nodes: leaves };
    }

    function outputResult(result) {
      return result.issue ? { issue: result.issue } : { state: result.state, text: result.text };
    }

    if (action === "output") return outputResult(output());

    if (action === "prepareRun" || action === "run") {
      const controls = cellElements("colab-run-button").filter(node =>
        node.closest(".cell-execution-container") &&
        !node.closest("colab-output, colab-output-renderer, .output"));
      const control = controls.length === 1 ? controls[0] : undefined;
      const buttons = control?.shadowRoot?.querySelectorAll("button, .cell-execution-indicator");
      const targets = buttons ? [...buttons].filter(node => ![...buttons].some(other => other !== node && other.contains(node))) : [];
      const button = targets.length === 1 ? targets[0] : undefined;
      // Accept only fixed command names and optional keyboard hints.
      const command = value => (value ?? "").trim().replace(
        /\s*\((?:Ctrl|Control|Alt|Option|Shift|Command|Cmd|Meta|⌘|⌥|⇧|⌃)[A-Za-z0-9 +/⌘⌥⇧⌃↵]*\)$/, ""
      );
      const labels = () => [control, button].filter(Boolean).map(node => command(node.getAttribute("aria-label")));
      const runningLabels = ["Stop cell", "Stop execution", "Interrupt execution", "Cancel execution", "Cancel cell execution", "Running cell"];
      const running = () => labels().some(label => runningLabels.includes(label)) ||
        [control, button].some(node => node?.getAttribute("aria-busy") === "true");
      const idle = () => labels().includes("Run cell") && !running();
      if (!control?.isConnected || !idle() ||
          !control.getClientRects().length ||
          control.closest('[inert],[hidden],[aria-hidden="true"],[aria-disabled="true"],[disabled]') ||
          !button?.isConnected || button.closest('[inert],[hidden],[aria-disabled="true"],[disabled]') ||
          !button.getClientRects().length || typeof button.click !== "function") return { issue: "colab_run_control" };
      if (action === "prepareRun") {
        previous.runControl = control;
        previous.runButton = button;
        return { text: original };
      }
      if (previous.runControl !== control || previous.runButton !== button || previous.observeRun) {
        return { issue: "colab_stale" };
      }
      // Consume the approval before invoking the site's own cell-specific control.
      previous.runControl = previous.runButton = undefined;
      const readCount = () => {
        const counts = [...new Set([
          ...cellElements(".execution-count"), ...(control.shadowRoot?.querySelectorAll(".execution-count") ?? []),
        ])];
        if (counts.length !== 1) return undefined;
        const match = /^(?:\[(\d{1,9})\]|(\d{1,9}))$/.exec(counts[0].textContent.trim());
        return match ? Number(match[1] ?? match[2]) : undefined;
      };
      const before = output();
      const beforeCount = readCount();
      let sawRunning = false;
      let outputUpdated = false;
      let finishedAt;
      const recordProgress = records => {
        sawRunning ||= running() || records.some(record =>
          record.attributeName === "aria-busy" ? record.oldValue === "true" :
            runningLabels.includes(command(record.oldValue)));
      };
      const observer = new MutationObserver(recordProgress);
      for (const node of [control, button]) observer.observe(node, {
        attributes: true, attributeFilter: ["aria-label", "aria-busy"], attributeOldValue: true,
      });
      const outputObserver = new MutationObserver(records => { outputUpdated ||= records.length > 0; });
      for (const node of before.nodes ?? []) outputObserver.observe(node, {
        subtree: true, childList: true, characterData: true,
      });
      previous.stopRun = () => {
        observer.disconnect();
        outputObserver.disconnect();
      };
      previous.observeRun = focusChain => {
        const panelFocus = document.activeElement === document.body && !document.hasFocus();
        let notebook = parent(cell);
        for (let depth = 0; notebook && notebook !== selectedTab && depth < 64; depth++) notebook = parent(notebook);
        if ((!focusChain.includes(cell) && !panelFocus) || notebook !== selectedTab ||
            !selectedTab.matches("colab-tab.notebook-tab-content.selected-tab") ||
            !cell.isConnected || !control.isConnected ||
            editor.getDomNode() !== root || editor.getModel() !== model || model.getVersionId() !== version ||
            model.getValue() !== original) return { issue: "colab_stale" };
        recordProgress(observer.takeRecords());
        if (finishedAt !== undefined && !idle()) return { completed: true, issue: "colab_run_result" };
        if (!idle()) return { state: sawRunning ? "running" : "waiting" };
        const count = readCount();
        outputUpdated ||= outputObserver.takeRecords().length > 0;
        const after = output();
        const freshOutput = !after.issue && !before.issue && (outputUpdated || after.text !== before.text ||
          after.nodes.length !== before.nodes.length || after.nodes.some((node, i) => node !== before.nodes[i]));
        const executed = count > 0 && count !== beforeCount &&
          ((beforeCount !== undefined && count > beforeCount) || freshOutput);
        if (!sawRunning && !executed) return { state: "waiting" };
        finishedAt ??= Date.now();
        if (after.issue === "colab_output_unavailable") return { state: "settling", pendingIssue: after.issue };
        if (!freshOutput && !after.issue && after.text) {
          if (Date.now() - finishedAt < 1500) return { state: "running" };
          return { completed: true, issue: "colab_run_result" };
        }
        if (after.state === "empty" && Date.now() - finishedAt < 1500) return { state: "running" };
        return { ...outputResult(after), completed: true };
      };
      if (location.href !== url || document.visibilityState !== "visible" ||
          editor.getDomNode() !== root || editor.getModel() !== model || model.getVersionId() !== version ||
          !idle()) {
        previous.close();
        return { issue: "colab_stale" };
      }
      try {
        button.click();
      } catch {
        previous.close();
        return { issue: "colab_run_action" };
      }
      return { state: "waiting" };
    }

    if (action === "apply") {
      if (typeof replacement !== "string" || replacement.length + length - (to - from) > 24000 ||
          !replacement.isWellFormed() || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(replacement) ||
          replacement.replaceAll(eol, "").match(/[\r\n]/)) return { issue: "colab_replacement" };
      const expected = original.slice(0, from) + replacement + original.slice(to);
      if (!expected.isWellFormed()) return { issue: "colab_replacement" };
      if (location.href !== url || document.visibilityState !== "visible" ||
          !cell.isConnected || !root.isConnected || editor.getModel() !== model ||
          root !== editor.getDomNode() || editor.getOption(readOnlyOption) !== false ||
          model.getVersionId() !== version) return { issue: "colab_stale" };
      try {
        if (editor.executeEdits("contextbridge", [{ range: editRange, text: replacement }]) !== true) {
          return { issue: "colab_rejected" };
        }
        if (location.href === url && cell.isConnected && root.isConnected &&
            editor.getDomNode() === root && editor.getModel() === model &&
            model.getValueLength() === expected.length && model.getValue() === expected) {
          return { applied: true, retained: true };
        }
      } catch {
        // The editor may already have applied the change. Never retry.
      }
      return { issue: "colab_unverified" };
    }

    if (capturing) {
      const timer = setTimeout(close, 15 * 60 * 1000);
      function close() {
        clearTimeout(timer);
        window.removeEventListener("pagehide", close);
        if (globalThis[key]?.token === token) {
          globalThis[key].stopRun?.();
          delete globalThis[key];
        }
      }
      window.addEventListener("pagehide", close, { once: true });
      globalThis[key] = { token, close, editing, anchor, head,
        sameTarget: (currentCell, currentRoot, currentEditor, currentModel, currentVersion) =>
          cell === currentCell && root === currentRoot && editor === currentEditor &&
          model === currentModel && version === currentVersion,
        sameText: (currentText, currentEol) => original === currentText && eol === currentEol,
      };
    }
    return editing ? { text, anchor, head, version, eol } : { text, anchor, head, version };
  } catch {
    return { issue: "colab_read" };
  }
}
