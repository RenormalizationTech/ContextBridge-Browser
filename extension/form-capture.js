// Runs in the top-level isolated world. Provider responses never reach this
// function directly. All writes use captured element references and local IDs.
export function formOperation(action, token, url, approvals) {
  const key = "contextBridgeForm";
  const previous = globalThis[key];
  if (action === "release") {
    if (previous?.token === token) previous.close();
    return null;
  }
  const stale = {stale: true, error: "The form changed. Capture it again before applying answers."};
  if (window !== window.top || location.href !== url || !["http:", "https:"].includes(location.protocol) ||
      document.visibilityState !== "visible") return stale;

  const privateMarker = '[hidden],[inert],[aria-hidden="true"],[data-private],[data-sensitive],[data-attestation]';
  const sensitive = /password|passcode|passphrase|one time|\b(?:pin|otp|cvv|cvc|ssn|secret|credentials?|token|passport|attest(?:ation)?|consent|certify|certification|affirm|declare|declaration|swear|signature|agree|authorize|birthdate)\b|credit card|bank account|security code|social security|terms (?:and )?conditions|date of birth/i;
  const privateText = value => sensitive.test(value.replace(/[_\s-]+/g, " "));
  const autocomplete = new Set(["", "on", "off", "name", "given-name", "additional-name", "family-name",
    "honorific-prefix", "honorific-suffix", "organization", "organization-title", "email"]);
  function labelText(node, form) {
    if (!node || node.closest("form") !== form || node.closest(privateMarker)) return "";
    let parts = "";
    function append(child) {
      if (parts.length > 1000) return;
      if (child.nodeType === Node.TEXT_NODE) parts += child.textContent;
      if (child.nodeType !== Node.ELEMENT_NODE ||
          child.matches(`input,textarea,select,button,script,style,template,${privateMarker}`)) return;
      const style = getComputedStyle(child);
      if (style.display === "none" || style.visibility !== "visible" || style.opacity === "0") return;
      for (const item of child.childNodes) append(item);
    }
    append(node);
    const text = parts.replace(/\s+/g, " ").trim();
    return text.length <= 300 && text.isWellFormed() ? text : "";
  }

  function label(element, form) {
    const by = (element.getAttribute("aria-labelledby") ?? "").trim().split(/\s+/).filter(Boolean);
    const named = by.map(id => {
      const node = document.getElementById(id);
      return labelText(node, form);
    }).filter(Boolean).join(" ");
    const explicit = element.getAttribute("aria-label")?.trim();
    const native = Array.from(element.labels ?? [], node => labelText(node, form))
      .filter(Boolean).join(" ");
    const question = named || explicit || native;
    return question && question.length <= 300 && question.isWellFormed() && !/[\u0000-\u001f\u007f]/.test(question) ?
      question : "";
  }

  function eligible(element, form, question) {
    if (element.form !== form || element.closest("form") !== form || element.getRootNode() !== document ||
        element.matches(':disabled,[readonly],[aria-disabled="true"],[aria-readonly="true"]') ||
        element.closest(privateMarker) || !element.getClientRects().length) return false;
    const style = getComputedStyle(element);
    if (style.visibility !== "visible" || style.opacity === "0" ||
        (style.webkitTextSecurity && style.webkitTextSecurity !== "none")) return false;
    for (let parent = element.parentElement; parent; parent = parent.parentElement) {
      if (getComputedStyle(parent).opacity === "0") return false;
    }
    const hints = [question, element.name, element.id, element.getAttribute("placeholder"), element.title].join(" ");
    return !privateText(hints) &&
      autocomplete.has((element.getAttribute("autocomplete") ?? "").toLowerCase().trim()) &&
      autocomplete.has((form.getAttribute("autocomplete") ?? "").toLowerCase().trim());
  }

  function describe(element, form) {
    if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement ||
        element instanceof HTMLSelectElement)) return;
    const kind = element instanceof HTMLInputElement ? element.type :
      element instanceof HTMLTextAreaElement ? "textarea" : "select";
    if (!["text", "email", "textarea", "radio", "select"].includes(kind) || element.multiple ||
        element.hasAttribute("is")) return;
    let question = label(element, form);
    if (!question || !eligible(element, form, question)) return;
    let controls = [element];
    let options;
    if (kind === "radio") {
      const group = element.closest("fieldset");
      question = labelText(group?.querySelector(":scope > legend"), form);
      if (!element.name || !group || !question || privateText(question)) return;
      controls = Array.from(form.elements).filter(item => item instanceof HTMLInputElement &&
        item.type === "radio" && item.name === element.name);
      if (controls.length < 2 || controls.length > 60 || controls.some(item =>
        item.closest("fieldset") !== group || !label(item, form) ||
        !eligible(item, form, question + " " + label(item, form)))) return;
      options = controls.map(item => ({element: item, label: label(item, form), value: item.value}));
    } else if (kind === "select") {
      if (element.options.length > 60 || element.querySelector(":scope > button")) return;
      options = Array.from(element.options).filter(option => !option.disabled &&
        !option.closest("optgroup:disabled,[hidden],[data-private],[data-sensitive],[data-attestation]"))
        .map(option => ({element: option, label: option.label.trim(), value: option.value}));
      if (!options.length) return;
    }
    if (options?.some(option => !option.label || option.label.length > 300 || privateText(option.label) ||
      option.value.length > 4000 || !option.value.isWellFormed() || !option.label.isWellFormed())) return;

    const current = kind === "radio" ? controls.map(item => item.checked) :
      kind === "select" ? element.selectedIndex : element.value;
    if (typeof current === "string" && (current.length > 4000 || !current.isWellFormed())) return;
    const required = controls.some(item => item.required);
    const constraints = controls.map(item => ["pattern", "minlength", "maxlength", "type", "name"].map(
      name => item.getAttribute(name)));
    return {kind, question, controls, options, current, required, constraints};
  }

  function missingRequired(field) {
    return field.required && field.controls.some(item => !item.validity.valid);
  }

  if (action === "capture") {
    previous?.close();
    const form = document.activeElement?.closest("form");
    if (!(form instanceof HTMLFormElement) || form.getRootNode() !== document || form.closest(privateMarker) ||
        document.activeElement === form || document.activeElement?.form !== form) {
      return {error: "Focus a control inside the form you want to capture, then try again."};
    }
    if (form.elements.length > 240) return {error: "This form has too many controls."};
    const members = Array.from(form.elements);
    const fields = [];
    const seen = new Set();
    for (const element of members) {
      if (seen.has(element)) continue;
      const field = describe(element, form);
      if (!field) continue;
      for (const control of field.controls) seen.add(control);
      field.id = crypto.randomUUID();
      for (const option of field.options ?? []) option.id = crypto.randomUUID();
      fields.push(field);
      if (fields.length > 24) return {error: "This form has more than 24 supported questions."};
    }
    if (!fields.length) return {error: "No supported, labelled questions were found in this form."};

    const signature = JSON.stringify([form.action, form.method, form.target, form.enctype]);
    const changed = new Set();
    function noteMutations(records) {
      for (const record of records) {
        const target = record.target.nodeType === Node.ELEMENT_NODE ? record.target : record.target.parentElement;
        for (const field of fields) {
          const affected = field.controls.some(control =>
            Array.from(record.removedNodes).some(node => node.contains(control)) ||
            (record.type === "attributes" && target === control &&
              (record.attributeName !== "value" || field.kind === "radio")) ||
            (field.kind === "select" && control.contains(target)));
          if (affected) changed.add(field);
        }
      }
    }
    const observer = new MutationObserver(noteMutations);
    observer.observe(form, {subtree: true, childList: true, characterData: true, attributes: true,
      attributeFilter: ["type", "name", "form", "autocomplete", "required", "disabled", "readonly", "pattern",
        "minlength", "maxlength", "multiple", "hidden", "inert", "data-private", "data-sensitive", "data-attestation",
        "aria-hidden", "aria-label", "aria-labelledby", "aria-readonly", "aria-disabled", "label", "value"]});
    let ownEvent;
    function onEvent(event) {
      if (event === ownEvent) return;
      if (event.type === "reset" && event.target === form) {
        fields.forEach(field => changed.add(field));
      } else {
        const field = fields.find(item => item.controls.includes(event.target));
        if (field) changed.add(field);
      }
    }
    const events = ["beforeinput", "input", "change", "reset"];
    for (const event of events) window.addEventListener(event, onEvent, true);
    const timer = setTimeout(close, 15 * 60 * 1000);
    function close() {
      observer.disconnect();
      clearTimeout(timer);
      for (const event of events) window.removeEventListener(event, onEvent, true);
      window.removeEventListener("pagehide", close);
      if (globalThis[key]?.token === token) delete globalThis[key];
    }
    window.addEventListener("pagehide", close, {once: true});
    const capture = {token, close, valid(field, current = field?.current) {
      const focused = document.activeElement?.form;
      if (location.href !== url || document.visibilityState !== "visible" || !form.isConnected ||
          (focused && focused !== form) || form.closest(privateMarker) ||
          signature !== JSON.stringify([form.action, form.method, form.target, form.enctype])) return false;
      if (!field) return form.elements.length === members.length &&
        members.every((element, index) => form.elements[index] === element);
      noteMutations(observer.takeRecords());
      if (changed.has(field)) return false;
      const now = describe(field.controls[0], form);
      return now?.kind === field.kind && now.question === field.question && now.required === field.required &&
        JSON.stringify(now.current) === JSON.stringify(current) &&
        JSON.stringify(now.constraints) === JSON.stringify(field.constraints) &&
        now.controls.length === field.controls.length && now.controls.every((item, i) => item === field.controls[i]) &&
        now.options?.length === field.options?.length && (!now.options || now.options.every((option, i) =>
          option.element === field.options[i].element && option.value === field.options[i].value &&
          option.label === field.options[i].label));
    }, fields, notify(element, stillValid) {
      ownEvent = new Event("input", {bubbles: true, composed: true});
      element.dispatchEvent(ownEvent);
      if (stillValid()) {
        ownEvent = new Event("change", {bubbles: true});
        element.dispatchEvent(ownEvent);
      }
      ownEvent = undefined;
    }};
    globalThis[key] = capture;
    return {fields: fields.map(field => ({
      id: field.id, kind: field.kind, question: field.question, required: field.required,
      needsValue: missingRequired(field),
      ...(field.options ? {options: field.options.map(({id, label}) => ({id, label}))} : {}),
    }))};
  }

  if (previous?.token !== token || !previous.valid()) return stale;
  if (action === "verify") return previous.fields.every(field => previous.valid(field)) ? {ok: true} : stale;
  if (action !== "apply" || !Array.isArray(approvals) || !approvals.length ||
      approvals.length > previous.fields.length) return {error: "Select the answers you want to apply."};
  const plan = [];
  const seen = new Set();
  for (const approval of approvals) {
    if (!Array.isArray(approval) || approval.length !== 2) return {error: "The approval is invalid."};
    const [id, value] = approval;
    const field = previous.fields.find(item => item.id === id);
    if (!field || seen.has(id) || typeof value !== "string") return {error: "The approval is invalid."};
    seen.add(id);
    if (!previous.valid(field)) return stale;
    const option = field.options?.find(item => item.id === value);
    if (field.options && (!option || (field.required && field.kind === "select" && !option.value))) {
      return {error: "Choose an available answer.", id};
    }
    const element = field.controls[0];
    if (!field.options) {
      const candidate = element.cloneNode(false);
      candidate.value = value;
      if (value.length > 4000 || !value.isWellFormed() || candidate.value !== value ||
          /[\u0000-\u0008\u000b-\u001f\u007f]/.test(value) ||
          (candidate.maxLength >= 0 && value.length > candidate.maxLength) ||
          (value && candidate.minLength > value.length) || !candidate.validity.valid) {
        return {error: candidate.validationMessage || "Enter a value that meets the field’s format and length requirements.", id};
      }
    }
    plan.push({field, option, value});
  }

  // Consume before writing. Each target is checked again because prior site
  // input/change listeners may update or remove later controls synchronously.
  delete globalThis[key];
  const completed = [];
  function report(outcome = previous.valid() ? {} : stale) {
    const retained = completed.filter(({field, expected}) => previous.valid(field, expected) &&
      field.controls.every(control => control.validity.valid));
    return {
      ...(retained.length !== completed.length ? {error: "The site changed an answer during Apply. Review the form."} : {}),
      ...outcome,
      applied: retained.map(({field}) => field.id),
      remainingRequired: previous.fields.filter(field => missingRequired(field)).map(field => field.id),
    };
  }
  let attempted;
  try {
    for (const {field, option, value} of plan) {
      if (!previous.valid() || !previous.valid(field)) return report({...stale, id: field.id});
      const {kind, controls} = field;
      const element = option && kind === "radio" ? option.element : controls[0];
      const property = kind === "radio" ? "checked" : kind === "select" ? "selectedIndex" : "value";
      const prototype = kind === "select" ? HTMLSelectElement.prototype :
        kind === "textarea" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const expected = kind === "radio" ? true : kind === "select" ?
        Array.from(element.options).indexOf(option.element) : value;
      const expectedState = kind === "radio" ? controls.map(control => control === element) : expected;
      const stillValid = () => previous.valid(field, expectedState) && element.validity.valid;
      if (element[property] !== expected) {
        attempted = field.id;
        Object.getOwnPropertyDescriptor(prototype, property).set.call(element, expected);
        previous.notify(element, stillValid);
      }
      if (!stillValid()) {
        return report({error: element.validationMessage || "The site changed or rejected the answer.", id: field.id});
      }
      completed.push({field, expected: expectedState});
      attempted = undefined;
    }
    return report();
  } catch {
    return report({error: "The last attempted answer could not be verified. Review the form.", id: attempted});
  } finally {
    previous.close();
  }
}
