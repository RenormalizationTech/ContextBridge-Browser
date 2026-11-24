// Synthetic no-token trigger for sdk_proxy_tls_probe.py. Not a provider bridge.
import { CopilotClient, RuntimeConnection } from '@microsoft/copilot-sdk';
import fs from 'node:fs';
import path from 'node:path';

const [base, runtime, port, scheme, mode] = process.argv.slice(2);
const ca = path.join(base, 'ca.pem');
const [home, state, work, cache] = ['home', 'state', 'work', 'cache'].map(x => path.join(base, x));
for (const dir of [home, state, work, cache]) fs.mkdirSync(dir, {recursive:true, mode:0o700});
const env = {HOME:home, COPILOT_HOME:state, COPILOT_CACHE_HOME:cache, TMPDIR:base,
  PATH:'/usr/bin:/bin', LANG:'en_US.UTF-8', COPILOT_AUTO_UPDATE:'false',
  COPILOT_TELEMETRY_DISABLED:'true', COPILOT_DISABLE_LOGIN_SHELL_ENV:'1',
  HTTPS_PROXY:`${scheme}://127.0.0.1:${port}`, HTTP_PROXY:`${scheme}://127.0.0.1:${port}`};
if (mode === 'node' || mode === 'both') env.NODE_EXTRA_CA_CERTS = ca;
if (mode === 'ssl' || mode === 'both') env.SSL_CERT_FILE = ca;
const options = {mode:'empty', github:{useLoggedInUser:false}, observability:{logLevel:'none'},
  runtime:RuntimeConnection.forSpawnedStdio({baseDirectory:state, workingDirectory:work, path:runtime, env})};
if (mode === 'internal') options.internalTestOptions = {caCertificatePath:ca};
const client = new CopilotClient(options);
const out = text => process.stdout.write(text+'\n');
const timer = setTimeout(() => process.exit(3), 28000);
try {
  await client.start();
  const status = await client.getStatus();
  if (status.version !== '1.0.114' || status.protocolVersion !== 4) throw Error();
  out('started');
  const session = await client.createSession({workingDirectory:work, tools:{availableTools:[]},
    enableConfigDiscovery:false, mcp:{servers:{fixture:{type:'http', url:'https://fixture.invalid/mcp', tools:['*'], timeout:3000}}},
    permissions:{onRequest:async()=>({kind:'denied-interactively-by-user'})}});
  out('session');
  await session.rpc.tools.initializeAndValidate();
  out('tools');
  await new Promise(resolve => setTimeout(resolve, 4000));
} catch { out('operation_failed'); }
finally {
  try { await client.forceStop(); } catch { out('stop_failed'); }
  clearTimeout(timer);
}
