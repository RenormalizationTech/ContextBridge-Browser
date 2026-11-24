// Allowlisted UI categories only; never return status or transcript text.
export function inspectPanel(marker, doc=globalThis.document) {
  const status=doc.querySelector('#status')?.textContent || '';
  const answer=Array.from(doc.querySelectorAll('#transcript article[data-role="Copilot"]')).at(-1)?.querySelector('p')?.textContent || '';
  let completion='other';
  if(status==='Answer complete.') completion='completed';
  else if(status==='Cancelled.') completion='cancelled';
  else if(status.includes('responding') || status.startsWith('Waiting for ') || status==='Preparing your question…') completion='pending';
  let helper='none';
  if(status==='Copilot sign-in is unavailable. Check your gh login.') helper='sign_in_unavailable';
  else if(status==='Copilot sign-in timed out. Check your gh login and try again.') helper='sign_in_timeout';
  else if(status==='The Copilot helper could not start.') helper='start_failed';
  else if(status==='The Copilot helper could not complete this chat.') helper='chat_failed';
  else if(status==='The Copilot helper could not be cleaned up.') helper='cleanup_failed';
  else if(status==='This helper cannot confirm Copilot support and consent. Enable the experimental helper and start a new chat.') helper='negotiation_failed';
  else if(status==='Helper disconnected.' || status.startsWith('Helper:')) helper='connection_failed';
  else if(completion==='other') helper='unknown';
  return {completion,helper,marker:answer.toLowerCase().includes(marker.toLowerCase())?'present':'absent'};
}
