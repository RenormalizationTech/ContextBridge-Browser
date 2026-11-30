"""Browser Ask transport for the installed GitHub Copilot CLI."""
from pathlib import Path
import subprocess

from agy_demo import BufferedClient, launch_group, run_acp
from runtime import chat_environment


class CopilotClient(BufferedClient):
    read_tool_kinds = ()

    def _login_failed(self, error):
        message = error.get('message')
        return super()._login_failed(error) or (
            isinstance(message, str) and message.strip().lower().partition('.')[0]
            == 'no authentication information found'
        )


def launch(executable, scratch, *, stderr=subprocess.DEVNULL):
    executable = Path(executable).resolve(strict=True)
    env = chat_environment(scratch)
    command = [str(executable), '--acp',
               '--no-auto-update', '--disable-builtin-mcps', '--disable-mcp-server', 'computer-use',
               '--no-custom-instructions', '--no-ask-user', '--log-dir', str(scratch),
               '--deny-tool', 'shell', 'write', '--available-tools']
    return launch_group(command, scratch, env, stderr=stderr)


def run(first, read, send, executable, *, output_fd=None):
    run_acp(first, read, send, executable, output_fd=output_fd, provider='copilot',
            label='Copilot', protocol='copilot-cli-acp-v2', consent_key='copilot-cli-v2',
            launcher=launch, client_type=CopilotClient)
