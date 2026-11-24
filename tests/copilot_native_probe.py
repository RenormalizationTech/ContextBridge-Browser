#!/usr/bin/env python3
"""Disposable experimental adapter fixture. --live-gh explicitly permits model usage."""
import argparse
import json
import os
from pathlib import Path
import queue
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
sys.path.insert(0, str(ROOT / 'native' / 'experimental'))
from copilot_native import Session
from sdk_supervisor import Supervisor, _sdk_paths


class FixtureFailure(Exception):
    pass


def fixture_sdk(root):
    """Minimal package metadata; the module must never be imported by this check."""
    sdk = root / 'node_modules/@microsoft/copilot-sdk'
    platform = root / 'node_modules/@microsoft/copilot-sdk-darwin-arm64'
    (sdk / 'dist/node').mkdir(parents=True)
    (platform / 'prebuilds/darwin-arm64').mkdir(parents=True)
    (sdk / 'package.json').write_text(json.dumps({
        'version': '2.0.1', 'copilotRuntime': {'version': '1.0.114'},
        'main': './dist/node/index.js'}))
    marker = root / 'sdk-imported'
    (sdk / 'dist/node/index.js').write_text(
        "require('fs').writeFileSync(" + json.dumps(str(marker)) + ", 'fixture'); throw Error('fixture SDK');\n")
    (platform / 'package.json').write_text(json.dumps({'version': '2.0.1'}))
    runtime = platform / 'prebuilds/darwin-arm64/copilot-runtime'
    shutil.copyfile('/bin/cat', runtime)
    runtime.chmod(0o700)


def credential_pipe(live, synthetic=False):
    read_fd, write_fd = os.pipe()
    try:
        if live:
            gh = shutil.which('gh')
            if not gh:
                raise FixtureFailure('gh unavailable')
            # gh writes directly to the anonymous pipe. Neither this fixture nor
            # the supervisor reads, formats, or prints the credential.
            env = {'HOME': str(Path.home()), 'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
                   'GH_PROMPT_DISABLED': '1', 'LANG': 'en_US.UTF-8'}
            proc = subprocess.Popen([gh, 'auth', 'token', '--hostname', 'github.com', '--no-refresh'],
                                    stdin=subprocess.DEVNULL, stdout=write_fd,
                                    stderr=subprocess.DEVNULL, env=env, close_fds=True)
            try:
                if proc.wait(timeout=20) != 0:
                    raise FixtureFailure('gh credential unavailable')
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
                raise FixtureFailure('gh deadline') from None
        if synthetic:
            os.write(write_fd, b'synthetic-fixture-token')
        os.close(write_fd)
        write_fd = -1
        return read_fd
    except BaseException:
        os.close(read_fd)
        raise
    finally:
        if write_fd >= 0:
            os.close(write_fd)


def request(question, text='Synthetic page: the fixture fruit is mango.', attachment=False):
    value = {'type': 'ask', 'question': question,
             'page': {'source': 'page', 'text': text, 'title': 'Synthetic fixture',
                      'origin': 'https://example.invalid'}}
    if attachment:
        value['attachment'] = {'name': 'fixture.txt', 'text': 'Synthetic attachment: the color is violet.'}
    return value


class Probe:
    def __init__(self, sdk, node, live, synthetic=False):
        fd = credential_pipe(live, synthetic)
        try:
            self.supervisor = Supervisor(sdk, node, credential_fd=fd)
        except BaseException:
            os.close(fd)
            raise
        self.events = queue.Queue(maxsize=256)
        self.session = Session(self.supervisor, lambda **event: self.events.put_nowait(event))
        self.worker = threading.Thread(target=self.session.run, daemon=True)
        self.worker.start()

    def next(self, timeout=140):
        try:
            event = self.events.get(timeout=timeout)
        except queue.Empty:
            raise FixtureFailure('event deadline') from None
        if event.get('type') == 'error':
            raise FixtureFailure('adapter reported failure')
        return event

    def post(self, value):
        if not self.session.post(value):
            raise FixtureFailure('adapter rejected fixture request')

    def turn(self, value, cancel=False, disconnect=False):
        self.post(value)
        deadline = time.monotonic() + 140
        chunks, cancelled = [], False
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise FixtureFailure('turn deadline')
            event = self.next(remaining)
            if event.get('type') == 'delta' and isinstance(event.get('text'), str):
                chunks.append(event['text'])
                if disconnect:
                    self.session.disconnect()
                    return '', True
                if cancel and not cancelled:
                    self.post({'type': 'cancel'})
                    cancelled = True
            elif event.get('type') == 'done':
                wanted = 'interrupted' if cancel else 'completed'
                if event.get('status') != wanted or not chunks or (cancel and not cancelled):
                    raise FixtureFailure('unexpected turn result')
                return ''.join(chunks), cancelled
            else:
                raise FixtureFailure('unexpected adapter event')

    def close(self):
        self.session.disconnect()
        self.worker.join(timeout=8)
        if self.worker.is_alive():
            # Do not signal an unverifiable process group or remove live state.
            raise FixtureFailure('cleanup deadline; owned processes and scratch require inspection: ' + str(self.supervisor.base))
        if not self.session.cleanup_ok or self.supervisor.base is not None:
            raise FixtureFailure('supervisor cleanup incomplete; retained state requires inspection: ' + str(self.supervisor.base))
        if self.supervisor.process is not None:
            raise FixtureFailure('supervisor leader not reaped')


def run_default(node):
    sdk = Path(tempfile.mkdtemp(prefix='contextbridge-native-probe-sdk-')).resolve()
    safe_to_remove = True
    try:
        fixture_sdk(sdk)
        for synthetic in (False, True):
            p = Probe(sdk, node, False, synthetic=synthetic)
            safe_to_remove = False
            try:
                try:
                    event = p.events.get(timeout=30)
                except queue.Empty:
                    raise FixtureFailure('credential fixture deadline') from None
                if event != {'type': 'error', 'message': 'The Copilot helper could not complete this chat.'}:
                    raise FixtureFailure('fixture did not fail closed')
            finally:
                p.close()
                safe_to_remove = True
            if (sdk / 'sdk-imported').exists() != synthetic:
                raise FixtureFailure('empty credential gate or synthetic positive control failed')
    finally:
        if safe_to_remove:
            shutil.rmtree(sdk)
        else:
            print('Fixture SDK retained for inspection: ' + str(sdk), file=sys.stderr)
    print('PASS: empty credential rejected before SDK import; synthetic positive control reached import; cleanup succeeded. No model request.')


def run_live(sdk, node):
    p = Probe(sdk, node, True)
    try:
        p.post(request('oversized', text='x' * 24001))
        event = p.next()
        if event.get('type') != 'done' or event.get('status') != 'failed':
            raise FixtureFailure('invalid input accepted')
        print('PASS: oversized page rejected.')
        answer, _ = p.turn(request('What fruit and color appear in the supplied page and attachment? Answer both.', attachment=True))
        if 'mango' not in answer.lower() or 'violet' not in answer.lower():
            raise FixtureFailure('fixture page or attachment not reflected')
        print('PASS: streamed synthetic page and attachment response.')
        answer, _ = p.turn(request('What color was in the file attached to my previous question?'))
        if 'violet' not in answer.lower():
            raise FixtureFailure('fixture follow-up not reflected')
        print('PASS: synthetic follow-up retained context.')
        p.turn(request('Write twenty detailed numbered paragraphs about the history of mathematics.'), cancel=True)
        print('PASS: cancellation produced interrupted status after streaming.')
    finally:
        p.close()
    print('PASS: first session group cleanup and scratch removal reported successful.')
    p = Probe(sdk, node, True)
    try:
        p.turn(request('Write twenty detailed numbered paragraphs about the history of astronomy.'), disconnect=True)
    finally:
        p.close()
    print('PASS: disconnect during streaming and supervisor cleanup reported successful.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-gh', action='store_true', help='authorize gh token transfer and synthetic model requests')
    parser.add_argument('--sdk-dir', help='absolute pinned SDK installation under a temporary directory (live only)')
    parser.add_argument('--node', help='absolute trusted Node executable; defaults to node on PATH')
    args = parser.parse_args()
    if sys.platform != 'darwin' or os.uname().machine != 'arm64':
        parser.error('the fixture requires macOS arm64')
    if bool(args.sdk_dir) != args.live_gh:
        parser.error('--live-gh and --sdk-dir must be supplied together')
    node = Path(args.node or shutil.which('node') or '')
    if not node.is_absolute() or not node.is_file() or not os.access(node, os.X_OK):
        parser.error('an absolute executable Node path is required')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if args.live_gh:
        sdk_arg = Path(args.sdk_dir)
        if not sdk_arg.is_absolute():
            parser.error('SDK path must be absolute')
        sdk = sdk_arg.resolve(strict=True)
        roots = [Path(tempfile.gettempdir()).resolve(), Path('/tmp').resolve()]
        if not any(root in sdk.parents for root in roots):
            parser.error('SDK installation must be in a temporary directory')
        _sdk_paths(sdk)  # Validate package layout and versions before accessing gh.
        run_live(sdk, node.resolve())
    else:
        run_default(node.resolve())


if __name__ == '__main__':
    try:
        main()
    except FixtureFailure as error:
        print('FAIL: ' + str(error), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, RuntimeError):
        print('FAIL: fixture did not complete; diagnostics suppressed to protect credentials.', file=sys.stderr)
        sys.exit(1)
