import { diagramSource } from "./diagram.js";
import { MarkdownIt, mathPlugin, katex, hljs } from "./vendor/render.js";

// Only parser-generated markup reaches the DOM. No raw HTML or automatic image loads.
const md = new MarkdownIt({ html: false, breaks: true, maxNesting: 20 }).use(mathPlugin);
const escape = md.utils.escapeHtml;
const maxFormulaLength = 4096;
md.validateLink = href => {
  if (!/^https?:\/\//i.test(href)) return false;
  try {
    const url = new URL(href);
    return !url.username && !url.password;
  } catch {
    return false;
  }
};
md.renderer.rules.link_open = (tokens, i, options, env, renderer) => {
  env.inLink = true;
  const token = tokens[i];
  token.attrSet("target", "_blank");
  token.attrSet("rel", "noopener noreferrer");
  token.attrSet("title", token.attrGet("href"));
  return renderer.renderToken(tokens, i, options);
};
md.renderer.rules.link_close = (tokens, i, options, env) => {
  env.inLink = false;
  return "</a>";
};
md.renderer.rules.image = (tokens, i, options, env) => {
  const label = escape(tokens[i].content || "Image");
  const href = tokens[i].attrGet("src");
  // A linked thumbnail already has an enclosing destination.
  if (env.inLink || !md.validateLink(href)) return label;
  const url = escape(href);
  return '<a target="_blank" rel="noopener noreferrer" href="' + url + '" title="' + url + '">' + label + '</a>';
};

// Also accept the delimiters commonly emitted by assistants. Markdown handles code
// spans and fenced blocks first, so their backslashes stay literal.
md.inline.ruler.before("escape", "delimited_math", (state, silent) => {
  const start = state.pos;
  if (state.src[start] !== "\\") return false;
  const open = state.src[start + 1];
  if (open !== "(" && open !== "[") return false;
  const close = open === "(" ? ")" : "]";
  const limit = Math.min(start + 2 + maxFormulaLength + 1, state.posMax - 1);
  let end = start + 2;
  for (; end < limit; end++) {
    if (state.src[end] !== "\\") continue;
    if (state.src[end + 1] === close) break;
    end++;
  }
  if (end >= limit || end === start + 2) return false;
  if (!silent) {
    const token = state.push(open === "(" ? "math_inline" : "math_inline_block", "math", 0);
    token.content = state.src.slice(start + 2, end);
  }
  state.pos = end + 2;
  return true;
});

function formula(tokens, i, options, env) {
  const { content, type } = tokens[i];
  const displayMode = type !== "math_inline";
  if (content.length <= maxFormulaLength && ++env.formulas <= 64) {
    try {
      const math = katex.renderToString(content, {
        displayMode, trust: false, strict: "ignore", maxExpand: 200, maxSize: 20,
      });
      return '<span class="math-' + (displayMode ? "display" : "inline") + '">' + math + '</span>';
    } catch {
      // Preserve malformed TeX as readable source.
    }
  }
  return "<code>" + escape(content) + "</code>";
}
for (const type of ["math_inline", "math_block", "math_inline_block"]) md.renderer.rules[type] = formula;

md.options.highlight = (code, language) => {
  if (!language || code.length > 16000 || !hljs.getLanguage(language)) return "";
  return hljs.highlight(code, { language, ignoreIllegals: true }).value;
};

export function replyMarkup(source) {
  return md.render(source, { formulas: 0 });
}

const extensions = new Map(Object.entries({
  python: "py", py: "py", julia: "jl", jl: "jl", latex: "tex", tex: "tex",
  csv: "csv", json: "json", markdown: "md", md: "md", yaml: "yaml", yml: "yml", sql: "sql", css: "css",
  cpp: "cpp", c: "c", java: "java", rust: "rs", go: "go", r: "r",
}));

function action(label, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", handler);
  return button;
}

function downloadButton(blob, filename) {
  const button = action("Download", () => {
    const link = document.createElement("a");
    link.download = filename;
    link.href = URL.createObjectURL(blob);
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  });
  button.title = "Download " + filename;
  return button;
}

function diagramImage(blob, title) {
  const img = new Image();
  img.alt = title;
  const url = URL.createObjectURL(blob);
  img.onload = img.onerror = () => URL.revokeObjectURL(url);
  img.src = url;
  return img;
}

function showDiagram(block, header, actions, pre, {source, title}) {
  const blob = new Blob([source], {type: "image/svg+xml"});
  const expand = () => {
    const dialog = document.createElement("dialog");
    dialog.className = "diagram-viewer";
    dialog.setAttribute("aria-label", "Expanded diagram");
    dialog.append(action("Close", () => dialog.close()), diagramImage(blob, title));
    dialog.addEventListener("close", () => dialog.remove());
    // Keep the viewer tied to this turn so clearing chat removes it too.
    block.append(dialog);
    dialog.showModal();
  };
  const preview = action("", expand);
  preview.className = "diagram-preview";
  preview.setAttribute("aria-label", "Expand " + title);
  preview.append(diagramImage(blob, title));
  const toggle = action("Source", () => {
    pre.hidden = !pre.hidden;
    preview.hidden = !pre.hidden;
    toggle.textContent = pre.hidden ? "Source" : "Preview";
    copy.hidden = pre.hidden;
  });
  const copy = copyButton("copy-code", "Copy code", pre.textContent);
  copy.hidden = pre.hidden = true;
  actions.append(toggle, copy, action("Expand", expand), downloadButton(blob, "diagram.svg"));
  block.append(preview, pre, header);
}

function copyButton(kind, label, text) {
  const button = action(label, async () => {
    if (button.ariaDisabled === "true") return;
    button.ariaDisabled = "true";
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed";
    }
    setTimeout(() => {
      button.textContent = label;
      button.ariaDisabled = "false";
    }, 1600);
  });
  button.className = kind;
  button.setAttribute("aria-live", "polite");
  return button;
}

export function formatReply(paragraph) {
  const source = paragraph.textContent;
  const body = document.createElement("div");
  body.className = "rich-reply";
  try {
    if (source.length > 64000) throw new RangeError();
    body.innerHTML = replyMarkup(source);
    for (const link of body.querySelectorAll("a")) {
      // The browser adds a trailing slash to bare origins.
      if (link.textContent !== link.href && link.textContent + "/" !== link.href) {
        const host = document.createElement("bdi");
        host.className = "link-host";
        host.textContent = " (" + link.host + ")";
        link.after(host);
      }
    }
    for (const table of body.querySelectorAll("table")) {
      const wrap = document.createElement("div");
      wrap.className = "table-wrap";
      table.replaceWith(wrap);
      wrap.append(table);
    }
    for (const pre of body.querySelectorAll("pre")) {
      const code = pre.querySelector("code");
      const block = document.createElement("div");
      const header = document.createElement("div");
      header.className = "code-header";
      const language = document.createElement("span");
      language.textContent = code.className.replace(/^language-/, "") || "Code";
      const actions = document.createElement("div");
      actions.className = "reply-actions";
      header.append(language, actions);
      pre.replaceWith(block);
      const lang = language.textContent.toLowerCase();
      const svg = lang === "svg" && diagramSource(code.textContent);
      block.className = svg ? "diagram" : "code-block";
      if (svg) {
        showDiagram(block, header, actions, pre, svg);
      } else {
        if (lang === "svg") language.textContent = "SVG · Preview unavailable";
        const file = new Blob([code.textContent], {type: "text/plain;charset=utf-8"});
        actions.append(copyButton("copy-code", "Copy code", code.textContent),
          downloadButton(file, "snippet." + (extensions.get(lang) || "txt")));
        block.append(header, pre);
      }
    }
  } catch {
    body.replaceChildren(paragraph.cloneNode(true));
    body.firstChild.style.whiteSpace = "pre-wrap";
  }
  body.append(copyButton("copy-reply", "Copy reply", source));
  paragraph.replaceWith(body);
}
