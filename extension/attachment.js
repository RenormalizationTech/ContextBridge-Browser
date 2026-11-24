const MAX_BYTES = 16 * 1024;
const EXTENSIONS = /\.(txt|md|markdown|csv|tsv|json|tex)$/i;
const BAD_CONTROLS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u;

export async function readAttachment(file) {
  if (!file || !EXTENSIONS.test(file.name) || file.name.length > 200 || !file.name.isWellFormed() ||
      /[/\\]/u.test(file.name) || BAD_CONTROLS.test(file.name)) {
    throw new Error("Choose a .txt, .md, .markdown, .csv, .tsv, .json, or .tex file with a valid name.");
  }
  if (file.size === 0 || file.size > MAX_BYTES) throw new Error("Choose a nonempty file of at most 16 KiB.");
  let text;
  try {
    // Preserve a UTF-8 BOM as U+FEFF, including it in the 16 KiB byte limit.
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error("The file must be valid UTF-8 text.");
  }
  if (!text.trim() || BAD_CONTROLS.test(text)) throw new Error("The file must contain text without binary control characters.");
  return { name: file.name, text };
}

export function fitsNativeMessage(message) {
  return new TextEncoder().encode(JSON.stringify(message)).length <= 256 * 1024;
}

export async function requireAttachmentSupport(send) {
  let capability;
  try { capability = await send(); }
  catch { throw new Error("The helper does not confirm attachment support. Update and reload the helper."); }
  if (capability?.type !== "capabilities" || capability.attachment !== "utf8-text-v1") {
    throw new Error("The helper does not confirm attachment support. Update and reload the helper.");
  }
}
