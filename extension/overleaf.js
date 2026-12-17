export function isOverleafProject(url) {
  try {
    const page = new URL(url);
    return ["https://www.overleaf.com", "https://overleaf.com"].includes(page.origin) &&
      /^\/project\/[A-Za-z0-9_-]+\/?$/.test(page.pathname);
  } catch {
    return false;
  }
}

const captureMessages = Object.freeze({
  store: "Overleaf editor store unavailable. Reload the project page, wait for the editor, and capture again.",
  ready: "Overleaf reports that the editor is still loading. Wait for the file to open, then capture again.",
  ready_unknown: "Overleaf editor readiness could not be confirmed. Reopen the .tex file in Code mode and capture again.",
  visual: "Overleaf reports Visual mode. Switch to Code in the editor toolbar and capture again.",
  mode_unknown: "Overleaf editor mode could not be confirmed. Select Code in the editor toolbar and capture again.",
  doc: "Overleaf active file identity unavailable. Reopen the .tex file from the project tree and capture again.",
  file_type: "Overleaf capture requires an active .tex file. Open one in the project tree and capture again.",
  view: "Overleaf CodeMirror view unavailable. Reopen the file in Code mode and capture again.",
  hidden: "Overleaf CodeMirror view is hidden. Show the source pane in Code mode and capture again.",
  model: "Overleaf source model unavailable. Wait for the file to load, then capture again.",
  selection: "Overleaf selection is unavailable or has multiple ranges. Click in the Code editor or select one continuous range, then capture again.",
  limit: "Overleaf source exceeds 120,000 characters. Select a shorter range and capture again.",
  text: "Overleaf returned unsupported source text. Try a different selection.",
  edit_limit: "Select up to 24,000 characters in a file of at most 120,000 characters to edit.",
  read_only: "Overleaf source is read-only or cannot be verified as editable.",
  edit_mode: "Overleaf Editing mode could not be confirmed. Use the editor’s Editing mode, then capture again.",
  stale: "The Overleaf file, editor, or selection changed. Capture it again.",
  replacement: "The replacement is unsupported or would exceed Overleaf’s field editing limit.",
  filtered: "Overleaf did not accept the exact replacement. No transaction was sent.",
  diagnostics: "Open Logs and output files in Overleaf, then capture diagnostics again.",
  diagnostics_limit: "The visible compiler diagnostics exceed 24,000 characters. Select a narrower log tab in Overleaf.",
  compile_control: "A unique, enabled Recompile button could not be verified. Show the PDF pane and wait for any current compile to finish.",
  compile_result: "Overleaf finished compiling, but a fresh result could not be verified. Open All logs before reviewing another compile.",
  compile_action: "The Overleaf Recompile control could not be invoked. Check the project before trying again.",
  unverified: "The approved edit could not be verified. Check the Overleaf file before trying again.",
});

export function overleafCaptureMessage(issue) {
  return typeof issue === "string" && Object.hasOwn(captureMessages, issue) ? captureMessages[issue] :
    "Overleaf editor could not be read. Reload the project page and capture again.";
}

// Serialized into the top-level MAIN world. Ask leaves no state on the page.
// Keep this URL gate alongside isOverleafProject, which guards injection.
export function overleafEditorOperation(expectedURL, action = "read", token, replacement) {
  if (window !== window.top || location.href !== expectedURL ||
      !["https://www.overleaf.com", "https://overleaf.com"].includes(location.origin) ||
      !/^\/project\/[A-Za-z0-9_-]+\/?$/.test(location.pathname) ||
      (action !== "release" && document.visibilityState !== "visible")) return null;

  const editing = (action === "reference" && Boolean(token)) ||
    ["capture", "verify", "apply", "release", "prepareRun", "run", "runStatus"].includes(action);
  if (!["read", "reference", "diagnostics"].includes(action) && (!editing || typeof token !== "string" || !token)) return null;
  const key = "__contextBridgeOverleafEdit";
  const pending = editing ? globalThis[key] : undefined;
  if (action === "release") {
    if (pending?.token === token) pending.close();
    return null;
  }
  if (action === "capture") pending?.close();
  if (editing && action !== "capture") {
    if (pending?.token !== token || (pending.observeCompile && action !== "runStatus")) return { issue: "stale" };
    if (action === "apply") pending.close();
  }

  try {
    const store = window.overleaf?.unstable?.store;
    const items = store?.items;
    if (typeof store?.get !== "function" && typeof items?.get !== "function") return { issue: "store" };
    // Overleaf's store interface returns values directly. Some deployments also
    // expose the underlying map, whose entries wrap the actual values.
    const get = key => (typeof store.get === "function" ? store.get(key) : undefined) ??
      (typeof items?.get === "function" ? items.get(key)?.value : undefined);
    const ready = get("editor.ready");
    const visual = get("editor.showVisual");
    const explicitlyReady = ready === true || ready === "true";
    const explicitlyCode = visual === false || visual === "false";
    if (ready === false || ready === "false") return { issue: "ready" };
    if (visual === true || visual === "true") return { issue: "visual" };

    const docId = get("editor.open_doc_id");
    const name = get("editor.open_doc_name");
    if (typeof docId !== "string" || !/^[A-Za-z0-9_-]{1,128}$/.test(docId) ||
        typeof name !== "string" || !name || name.length > 255 || !name.isWellFormed() ||
        /[\/\\\p{Cc}\p{Cf}]/u.test(name)) return { issue: "doc" };
    if (!/\.tex$/i.test(name)) return { issue: "file_type" };

    const view = get("editor.view");
    // Visual mode can leave the source view mounted in a hidden container.
    const dom = view?.dom;
    if (!(dom instanceof HTMLElement) || dom.getRootNode() !== document || !dom.isConnected) {
      return { issue: "view" };
    }
    const visible = node => !node.closest('[hidden],[inert],[aria-hidden="true"]') &&
      node.getClientRects().length > 0 && getComputedStyle(node).visibility === "visible";
    if (!visible(dom)) return { issue: "hidden" };
    let content;
    if (editing || !explicitlyReady || !explicitlyCode) {
      content = view.contentDOM;
      // Confirm the mounted source surface of this exact store view. DOM
      // structure is only a mode/readiness signal. Read text from the model.
      const sourceVisible = dom.matches(".cm-editor") && content instanceof HTMLElement &&
        dom.contains(content) && content.matches(".cm-content") && visible(content);
      if (!sourceVisible) return {
        issue: !explicitlyReady ? "ready_unknown" : !explicitlyCode ? "mode_unknown" : "view",
      };
    }

    const state = view.state;
    const doc = state?.doc;
    const length = doc?.length;
    if (!Number.isSafeInteger(length) || length < 0 || typeof doc.sliceString !== "function") {
      return { issue: "model" };
    }
    const selection = state?.selection;
    if (!Array.isArray(selection?.ranges) || selection.ranges.length !== 1) return { issue: "selection" };
    const { anchor, head } = selection.main ?? {};
    if (!Number.isSafeInteger(anchor) || !Number.isSafeInteger(head) ||
        anchor < 0 || head < 0 || anchor > length || head > length) return { issue: "selection" };

    const editingMode = () => {
      const switches = document.querySelectorAll("button.review-mode-switcher-toggle-button");
      return switches.length === 1 && visible(switches[0]) &&
        switches[0].matches(".editing:not(.reviewing):not(.viewing)");
    };
    if (editing) {
      if (state.readOnly !== false || !content.isContentEditable ||
          content.closest('[aria-readonly="true"],[aria-disabled="true"]') ||
          view.composing || typeof state.update !== "function" || typeof view.dispatch !== "function") {
        return { issue: "read_only" };
      }
      if (!editingMode()) return { issue: "edit_mode" };
    }

    const selected = anchor !== head;
    const from = selected ? Math.min(anchor, head) : 0;
    const to = selected ? Math.max(anchor, head) : length;
    if (editing && (length > 120000 || to - from > 24000)) return { issue: "edit_limit" };
    if (to - from > 120000) {
      return { issue: "limit" };
    }
    // Keep the full edit check local to the page. Only return the previewed slice.
    const original = editing ? doc.sliceString(0, length) : undefined;
    if (editing && (typeof original !== "string" || original.length !== length || !original.isWellFormed())) {
      return { issue: "text" };
    }
    const text = editing ? original.slice(from, to) : doc.sliceString(from, to);
    if (typeof text !== "string" || text.length !== to - from || !text.isWellFormed()) return { issue: "text" };
    const pdfPane = () => {
      const candidates = [...document.querySelectorAll(".pdf")].filter(visible);
      return candidates.length === 1 ? candidates[0] : undefined;
    };
    function diagnostics(pane, requireVisible) {
      const panes = pane?.querySelectorAll(".new-logs-pane");
      if (panes?.length !== 1 || (requireVisible && !visible(panes[0]))) return { issue: "diagnostics" };
      const entries = [];
      let size = 0;
      const selectors = [".log-entry-header-text-error", ".log-entry-header-text-warning",
        ".log-entry-header-text-info", ".log-entry-header-text-success"];
      for (const header of panes[0].querySelectorAll(selectors.join(", "))) {
        if (requireVisible && !visible(header)) continue;
        const kind = ["error", "warning", "info", "success"][selectors.findIndex(selector => header.matches(selector))];
        const location = header.parentElement?.querySelector(".log-entry-location")?.textContent?.trim();
        const message = header.textContent.trim();
        if (!message) continue;
        const text = location ? `${message} · ${location}` : message;
        size += text.length + 1;
        if (size > 24000 || !text.isWellFormed()) return { issue: "diagnostics_limit" };
        const id = /^compile-log-entry-(\d{1,12})$/.exec(
          header.closest(".log-entry")?.getAttribute("data-log-entry-id") ?? ""
        );
        entries.push({ kind, text, id: id ? Number(id[1]) : undefined });
      }
      // React may remount a filtered log pane. Track its active filter before
      // comparing the current entries to a previous compile.
      const filter = panes[0].querySelector?.(".error-logs-tab-header.active");
      return { entries, filter: filter?.getAttribute("id") || filter?.getAttribute("aria-controls") || null };
    }
    const snapshot = { docId, name, length, anchor, head, text };
    if (action === "reference") {
      if (!selected || text.length > 24000 || length > 120000) return { issue: "limit" };
      if (editing && !pending.matches({ view, doc, docId, name, anchor, head, original })) {
        return { issue: "stale" };
      }
      const before = editing ? original.slice(0, from) : doc.sliceString(0, from);
      const after = editing ? original.slice(to) : doc.sliceString(to, length);
      if (before.length !== from || after.length !== length - to ||
          !before.isWellFormed() || !after.isWellFormed()) return { issue: "text" };
      return { ...snapshot, before, after };
    }
    if (action === "diagnostics") {
      const result = diagnostics(pdfPane(), true);
      if (result.issue) return result;
      return { ...snapshot, diagnostics: {
        state: result.entries.some(entry => entry.kind === "error") ? "error" : result.entries.length ? "text" : "empty",
        text: result.entries.map(entry => entry.text).join("\n"),
      } };
    }
    if (action === "capture") {
      const timer = setTimeout(close, 15 * 60 * 1000);
      function close() {
        clearTimeout(timer);
        window.removeEventListener("pagehide", close);
        if (globalThis[key]?.token === token) {
          globalThis[key].stopCompile?.();
          delete globalThis[key];
        }
      }
      window.addEventListener("pagehide", close, { once: true });
      globalThis[key] = { token, close, matches(current) {
        return current.view === view && current.doc === doc && current.docId === docId && current.name === name &&
          current.anchor === anchor && current.head === head && current.original === original;
      } };
    } else if (action !== "read") {
      if (!pending.matches({ view, doc, docId, name, anchor, head, original })) {
        return { issue: "stale" };
      }
      if (action === "verify") return { ok: true };
      if (action === "runStatus") return pending.observeCompile?.() ?? { issue: "stale" };
      if (action === "prepareRun" || action === "run") {
        const pane = pdfPane();
        const matches = (button, pattern) => [button.getAttribute("aria-label"), button.title, button.textContent]
          .some(value => typeof value === "string" && pattern.test(value.trim()));
        const idleLabel = /^Recompile(?: the PDF)?$/i;
        const runningLabel = /^(?:compiling|stop compilation|stop compile)(?:…|\.\.\.)?$/i;
        const busySelector = '.compiling,.is-compiling,[aria-busy="true"],[aria-disabled="true"],:disabled';
        const belongsToToolbar = button => !button.closest(".new-logs-pane") && visible(button);
        const running = () => [...pane.querySelectorAll("button")].some(button => belongsToToolbar(button) &&
          (matches(button, runningLabel) || (matches(button, idleLabel) && button.matches(busySelector))));
        const controls = pane ? [...pane.querySelectorAll("button")].filter(button =>
          belongsToToolbar(button) && matches(button, idleLabel) &&
          !button.matches(busySelector) && !button.matches('[aria-haspopup="true"]')) : [];
        if (controls.length !== 1 || running()) return { issue: "compile_control" };
        const [control] = controls;
        if (action === "prepareRun") {
          pending.compilePane = pane;
          pending.compileControl = control;
          return { text: original };
        }
        if (pending.compilePane !== pane || pending.compileControl !== control || pending.observeCompile) {
          return { issue: "stale" };
        }
        pending.compilePane = pending.compileControl = undefined;
        let beforeLogs = diagnostics(pane, false);
        const pdfJsViewer = pane.querySelector(".pdf-viewer .pdfViewer");
        const beforeFirstPage = pdfJsViewer?.querySelector('.page[data-page-number="1"]');
        const beforePdf = pane.querySelector('.pdf-viewer iframe[title="PDF Preview"]')?.getAttribute("src");
        const hadPdf = !pane.matches(".pdf-empty");
        let sawRunning = false;
        let idleSince;
        const progress = records => {
          sawRunning ||= running() || records.some(record => {
            if (record.target !== control && !control.contains(record.target)) return false;
            return (typeof record.oldValue === "string" && runningLabel.test(record.oldValue.trim())) ||
              (record.target === control && (
                ((record.attributeName === "aria-busy" || record.attributeName === "aria-disabled") && record.oldValue === "true") ||
                (record.attributeName === "disabled" && record.oldValue !== null) ||
                (record.attributeName === "class" && /(?:^|\s)(?:compiling|is-compiling)(?:\s|$)/.test(record.oldValue ?? ""))
              )) ||
              Array.from(record.removedNodes ?? []).some(node => runningLabel.test(node.textContent?.trim() ?? ""));
          });
        };
        const observer = new MutationObserver(progress);
        const liveSelector = '[role="status"],[role="alert"],[aria-live="polite"],[aria-live="assertive"]';
        const statusBaseline = new WeakSet();
        const previousCounts = new WeakMap();
        const errorCount = node => {
          const text = node?.textContent;
          if (typeof text !== "string" || text.length > 160) return 0;
          return Number(/^Compile finished with ([1-9]\d{0,5}) errors?(?: and \d{1,6} warnings?)?\.?$/i.exec(
            text.trim().replace(/\s+/g, " ")
          )?.[1] ?? 0);
        };
        for (const region of document.querySelectorAll(liveSelector)) {
          statusBaseline.add(region);
          previousCounts.set(region, errorCount(region));
          for (const node of region.childNodes) statusBaseline.add(node);
        }
        const changedCount = region => {
          const count = errorCount(region);
          return count !== previousCounts.get(region) ? count : 0;
        };
        let invoked = false;
        let reportedErrors = 0;
        const observeAnnouncements = records => {
          if (!invoked) return;
          for (const record of records) {
            const element = record.target.nodeType === 1 ? record.target : record.target.parentElement;
            const region = element?.closest(liveSelector);
            if (record.type === "characterData" && region?.isConnected &&
                record.oldValue !== record.target.textContent) {
              reportedErrors ||= errorCount(record.target) || changedCount(region);
            }
            for (const node of record.addedNodes ?? []) {
              if (statusBaseline.has(node) || !node.isConnected) continue;
              const container = region ?? (node.nodeType === 1 ? node.closest(liveSelector) : node.parentElement?.closest(liveSelector));
              if (container?.isConnected) {
                reportedErrors ||= errorCount(node) || changedCount(container);
              }
            }
          }
        };
        const announcementObserver = new MutationObserver(observeAnnouncements);
        pending.stopCompile = () => {
          observer.disconnect();
          announcementObserver.disconnect();
        };
        observer.observe(control, { attributes: true, subtree: true, childList: true,
          attributeFilter: ["aria-label", "aria-busy", "aria-disabled", "disabled", "class", "title"], attributeOldValue: true,
          characterData: true, characterDataOldValue: true,
        });
        if (document.body) announcementObserver.observe(document.body, {
          subtree: true, childList: true, characterData: true, characterDataOldValue: true,
        });
        pending.observeCompile = () => {
          if (!pane.isConnected || pdfPane() !== pane) return { issue: "stale" };
          progress(observer.takeRecords());
          observeAnnouncements(announcementObserver.takeRecords());
          if (idleSince !== undefined && running()) return { completed: true, issue: "compile_result" };
          if (!sawRunning || running()) {
            // If the pane mounts while we are still waiting or compiling, take
            // a conservative baseline. A first mount after completion alone
            // cannot distinguish old logs from this compile.
            if (!beforeLogs.entries) beforeLogs = diagnostics(pane, false);
            return { state: sawRunning ? "running" : "waiting" };
          }
          idleSince ??= Date.now();
          const after = diagnostics(pane, true);
          // Overleaf assigns increasing compile-log-entry IDs whenever it
          // parses the compiler output, even when the diagnostic text repeats.
          let fresh = [];
          if (beforeLogs.entries && after.entries && beforeLogs.filter === after.filter) {
            const previousText = new Set(beforeLogs.entries.map(entry => entry.kind + "\n" + entry.text));
            const lastId = Math.max(0, ...beforeLogs.entries.map(entry => entry.id ?? 0));
            fresh = after.entries.filter(entry =>
              (entry.id && lastId > 0 && entry.id > lastId) || !previousText.has(entry.kind + "\n" + entry.text));
          }
          const freshError = fresh.some(entry => entry.kind === "error");
          if (freshError || (reportedErrors && Date.now() - idleSince >= 5000)) {
            return { completed: true, state: "error", text: fresh.map(entry => entry.text).join("\n"),
              ...(reportedErrors ? { errorCount: reportedErrors } : {}) };
          }
          const afterPdf = pane.querySelector('.pdf-viewer iframe[title="PDF Preview"]')?.getAttribute("src");
          // Overleaf's PDF.js wrapper calls setDocument() for a new PDF. It
          // rebuilds page containers, while zoom and repaint reuse the page.
          const firstPage = pdfJsViewer?.querySelector('.page[data-page-number="1"]');
          const rebuiltPdfJs = beforeFirstPage && !beforeFirstPage.isConnected && firstPage !== beforeFirstPage &&
            pdfJsViewer === pane.querySelector(".pdf-viewer .pdfViewer") && firstPage?.querySelector("canvas");
          const freshPdf = (!hadPdf && !pane.matches(".pdf-empty")) || (afterPdf && afterPdf !== beforePdf) || rebuiltPdfJs;
          // PDF generation and parsing the compiler log are separate in Overleaf.
          // In particular, a build can produce a PDF and still report TeX errors.
          if (Date.now() - idleSince < 5000) return {
            state: "settling", pdfProduced: Boolean(freshPdf), ...(reportedErrors ? { errorCount: reportedErrors } : {}),
          };
          if (freshPdf) return { completed: true, state: "pdf_unverified", text: fresh.map(entry => entry.text).join("\n") };
          if (fresh.length) return { completed: true, state: "diagnostics", text: fresh.map(entry => entry.text).join("\n") };
          return { completed: true, issue: "compile_result" };
        };
        try {
          if (location.href !== expectedURL || document.visibilityState !== "visible" || view.state !== state ||
              get("editor.view") !== view || get("editor.open_doc_id") !== docId || get("editor.open_doc_name") !== name ||
              pdfPane() !== pane || !control.isConnected || running()) {
            pending.close();
            return { issue: "stale" };
          }
          invoked = true;
          control.click();
        } catch {
          pending.close();
          return { issue: "compile_action" };
        }
        return { state: "waiting" };
      }
      if (typeof replacement !== "string" || replacement.length > 24000 ||
          replacement.length + length - (to - from) > 120000 ||
          !replacement.isWellFormed() || /[\u0000-\u0008\u000b-\u001f\u007f]/.test(replacement)) {
        return { issue: "replacement" };
      }
      const expected = original.slice(0, from) + replacement + original.slice(to);
      const sameDocument = () => location.href === expectedURL && get("editor.view") === view &&
        get("editor.open_doc_id") === docId && get("editor.open_doc_name") === name;
      const transaction = state.update({ changes: { from, to, insert: replacement }, userEvent: "input" });
      if (transaction.startState !== state || view.state !== state ||
          transaction.newDoc?.length !== expected.length ||
          transaction.newDoc.sliceString(0, expected.length) !== expected) return { issue: "filtered" };
      if (!sameDocument() || document.visibilityState !== "visible" || !editingMode()) return { issue: "stale" };
      try {
        view.dispatch(transaction);
        const result = view.state.doc;
        if (sameDocument() && result.length === expected.length &&
            result.sliceString(0, expected.length) === expected) return { applied: true, retained: true };
      } catch {
        // The transaction may have reached Overleaf before the error. Never retry.
      }
      return { issue: "unverified" };
    }
    return snapshot;
  } catch {
    return { issue: "read" };
  }
}

export function sameOverleafSnapshot(before, after) {
  return Boolean(after && !after.issue &&
    ["docId", "name", "length", "anchor", "head", "text"].every(key => before[key] === after[key]));
}
