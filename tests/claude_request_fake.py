"""Validate a synthetic candidate request, without starting Claude."""
import json
import sys

args = sys.argv[1:]
required = ['-p', '--input-format', 'stream-json', '--output-format', 'stream-json',
            '--verbose', '--include-partial-messages', '--bare', '--tools', '',
            '--strict-mcp-config', '--permission-prompts', 'none', '--append-system-prompt']
assert args[:len(required)] == required
assert len(args) in (len(required) + 1, len(required) + 3)
if len(args) == len(required) + 3:
    assert args[-2:] == ['--resume', '220e8400-e29b-41d4-a716-446655440000']
lines = sys.stdin.buffer.read(512 * 1024 + 1).splitlines()
assert len(lines) == 1
event = json.loads(lines[0])
assert event['type'] == 'user' and event['message']['role'] == 'user'
payload = json.loads(event['message']['content'])
assert payload['page']['text'] == 'synthetic page'
assert payload['attachment']['text'] == '\ufeffsynthetic attachment'
print('fixture-ok')
