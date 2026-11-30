const providers = {
  codex: { label: "Codex", login: "codex login" },
  claude: { label: "Claude Code", login: "claude" },
  agy: { label: "Antigravity", login: "agy acp --login" },
  copilot: { label: "GitHub Copilot", login: "copilot login" },
};

export function providerError(name, diagnostic) {
  const { label, login } = providers[name];
  if (diagnostic === "cli_not_found") {
    return `${label} CLI not found. Install ${name}, or register the helper with --${name} and the path to its executable.`;
  }
  if (diagnostic === "login_failed") {
    return `${label} login failed. Run ${login} in a terminal to sign in, then retry.`;
  }
  if (diagnostic === "version_rejected") return `This ${label} CLI version is unsupported by the helper.`;
}
