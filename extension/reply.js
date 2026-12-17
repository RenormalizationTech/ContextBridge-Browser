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
  const token = tokens[i];
  token.attrSet("target", "_blank");
  token.attrSet("rel", "noopener noreferrer");
  token.attrSet("title", token.attrGet("href"));
  return renderer.renderToken(tokens, i, options);
};
md.renderer.rules.image = (tokens, i) => escape("[Image: " + (tokens[i].content || "preview unavailable") + "]");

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

function copyButton(kind, label, text) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = kind;
  button.textContent = label;
  button.setAttribute("aria-live", "polite");
  button.addEventListener("click", async () => {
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
      block.className = "code-block";
      const header = document.createElement("div");
      header.className = "code-header";
      const language = document.createElement("span");
      language.textContent = code.className.replace(/^language-/, "") || "Code";
      header.append(language, copyButton("copy-code", "Copy code", code.textContent));
      pre.replaceWith(block);
      block.append(header, pre);
    }
  } catch {
    body.replaceChildren(paragraph.cloneNode(true));
    body.firstChild.style.whiteSpace = "pre-wrap";
  }
  body.append(copyButton("copy-reply", "Copy reply", source));
  paragraph.replaceWith(body);
}
