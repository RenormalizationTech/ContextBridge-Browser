// SVG is untrusted even when it appears in an assistant's code fence. Rebuild
// static drawings only. Unknown elements or attributes leave the source intact.
const svgNS = "http://www.w3.org/2000/svg";
const tags = new Set("g title desc rect circle ellipse line polyline polygon path text tspan".split(" "));
const numbers = new Set("x y dx dy cx cy r rx ry x1 x2 y1 y2 width height stroke-width font-size opacity fill-opacity stroke-opacity".split(" "));
const choices = new Map([
  ["text-anchor", /^(start|middle|end)$/],
  ["font-family", /^(sans-serif|serif|monospace|Arial|Helvetica|Verdana)$/i],
  ["font-weight", /^(normal|bold|[1-9]00)$/],
  ["stroke-linecap", /^(round|square|butt)$/],
  ["stroke-linejoin", /^(round|bevel|miter)$/],
  ["dominant-baseline", /^(middle|central|auto|hanging|alphabetic)$/],
]);

function bounded(value, max = 4096) {
  return /^[-+]?(?:\d+\.?\d*|\.\d+)$/.test(value) && Math.abs(Number(value)) <= max;
}

function allowed(key, value) {
  if (numbers.has(key)) {
    if (key.endsWith("opacity")) return bounded(value, 1) && +value >= 0;
    if (/^(r|rx|ry|width|height|stroke-width|font-size)$/.test(key) && +value < 0) return false;
    const max = key === "stroke-width" ? 64 : key === "font-size" ? 256 : 4096;
    return bounded(value, max);
  }
  if (key === "fill" || key === "stroke") {
    const rgb = /^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$/i.exec(value);
    if (rgb) return rgb.slice(1).every(channel => Number(channel) <= 255);
    return /^(?:[a-z]{1,24}|#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8}))$/i.test(value);
  }
  if (key === "points" || key === "stroke-dasharray") {
    return value.length <= 4096 && value.split(/[,\s]+/).every(n => bounded(n));
  }
  if (key === "d") {
    return value.length <= 4096 && /^[Mm][MmZzLlHhVvCcSsQqTtAa\d.,+\s-]*$/.test(value) &&
      (value.match(/[\d.]+/g) || []).every(n => bounded(n));
  }
  if (key === "transform") {
    const match = /^(translate|rotate)\(([\d.,+\s-]+)\)$/.exec(value);
    if (!match) return false;
    const args = match[2].trim().split(/[,\s]+/);
    return (args.length === 1 || args.length === (match[1] === "rotate" ? 3 : 2)) &&
      args.every(n => bounded(n));
  }
  return choices.get(key)?.test(value);
}

export function diagramSource(source) {
  if (source.length > 24000 || /<!(?!--)|<\?/.test(source)) return null;
  const root = new DOMParser().parseFromString(source, "image/svg+xml").documentElement;
  if (root.nodeName !== "svg" || (root.namespaceURI && root.namespaceURI !== svgNS)) return null;
  let count = 0;
  function rebuild(node, depth) {
    if (++count > 300 || depth > 12 || node.namespaceURI !== root.namespaceURI ||
        (depth && !tags.has(node.nodeName))) return null;
    const clean = document.createElementNS(svgNS, node.nodeName);
    for (const attr of node.attributes) {
      const key = attr.name;
      let value = attr.value.trim();
      if (numbers.has(key)) value = value.replace(/px$/, "");
      if (key === "font-family") {
        const fonts = value.split(",").map(font => font.trim().replace(/^(['"])(.*)\1$/, "$2"));
        value = fonts.find(font => choices.get(key).test(font)) || "";
      }
      if (!depth && key === "xmlns") continue;
      if (!depth && key === "viewBox") {
        const box = value.split(/[,\s]+/);
        if (box.length !== 4 || !box.every(n => bounded(n)) || +box[2] < 1 || +box[3] < 1) return null;
      } else if (!allowed(key, value)) return null;
      clean.setAttribute(key, value);
    }
    for (const child of node.childNodes) {
      if (child.nodeType === Node.COMMENT_NODE) continue;
      if (child.nodeType === Node.TEXT_NODE) {
        clean.append(child.data);
      } else {
        if (child.nodeType !== Node.ELEMENT_NODE) return null;
        const element = rebuild(child, depth + 1);
        if (!element) return null;
        clean.append(element);
      }
    }
    return clean;
  }
  const svg = rebuild(root, 0);
  if (!svg) return null;
  if (!svg.hasAttribute("viewBox")) {
    const width = Number(svg.getAttribute("width"));
    const height = Number(svg.getAttribute("height"));
    if (width < 1 || height < 1) return null;
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  }
  return {
    source: new XMLSerializer().serializeToString(svg),
    title: svg.querySelector("title")?.textContent.trim().slice(0, 120) || "Generated diagram",
  };
}
