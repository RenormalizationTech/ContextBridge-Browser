const MAX_BYTES = 16 * 1024;
export const TEXT_EXTENSIONS = [".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".tex"];
const BAD_CONTROLS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u;
const isRestrictedName = name => name.startsWith(".") ||
  /^(?:node_modules|credentials?|secrets?|id_(?:rsa|ed25519|ecdsa|dsa))(?:[._-]|$)/i.test(name);

export async function readAttachment(file) {
  if (!file || !TEXT_EXTENSIONS.some((extension) => file.name.toLowerCase().endsWith(extension)) ||
      file.name.length > 200 || !file.name.isWellFormed() ||
      /[/\\]/u.test(file.name) || BAD_CONTROLS.test(file.name)) {
    throw new Error("Choose a .txt, .md, .markdown, .csv, .tsv, .json, or .tex file with a valid name.");
  }
  if (isRestrictedName(file.name)) throw new Error("Choose a non-hidden, non-credential text file.");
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

export async function readProjectAttachment(directory, handle) {
  const parts = await directory.resolve(handle);
  if (!parts?.length || parts.some((part) => !part || isRestrictedName(part) ||
      /[/\\]/u.test(part) || BAD_CONTROLS.test(part) || !part.isWellFormed())) {
    throw new Error("Choose a non-hidden, non-credential text file inside the selected project.");
  }
  const file = await handle.getFile();
  const attachment = await readAttachment(file);
  return { attachment, label: parts.join("/"), size: file.size };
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
