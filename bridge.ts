// This backend authenticates its caller itself; the platform JWT gate is disabled.
// BRIDGE_SHA256 is generated at deployment. The matching secret is only in Vercel.
const expected = '__BRIDGE_SHA256__';
Deno.serve(async (req: Request) => {
 try {
  if(req.method!=='POST') return new Response('Method not allowed',{status:405});
  const secret=(req.headers.get('authorization')||'').replace(/^Bearer /,'');
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(secret)))).map(n=>n.toString(16).padStart(2,'0')).join('');
  if(digest!==expected) return new Response('Unauthorized',{status:401});
  const b=await req.json();
  let path='', method='GET', body:unknown=undefined;
  const headers:Record<string,string>={'apikey':Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!, 'Authorization':'Bearer '+Deno.env.get('SUPABASE_SERVICE_ROLE_KEY'), 'Content-Type':'application/json','Prefer':'return=representation'};
  if(b.op==='setting_get') path='studio_settings?id=eq.'+encodeURIComponent(b.id)+'&select=value';
  else if(b.op==='setting_set') {path='studio_settings';method='POST';body={id:b.id,value:b.value};headers.Prefer='resolution=merge-duplicates,return=representation';}
  else if(b.op==='list') path='studio_jobs?select=*&order=created_at.desc&limit=50';
  else if(b.op==='counts') path='studio_jobs?select=state&limit=10000';
  else if(b.op==='get') path='studio_jobs?id=eq.'+encodeURIComponent(b.id)+'&select=*';
  else if(b.op==='add') {path='studio_jobs?on_conflict=md5';method='POST';body=b.rows;headers.Prefer='resolution=ignore-duplicates,return=minimal';}
  else if(b.op==='patch') {path='studio_jobs?id=eq.'+encodeURIComponent(b.id);method='PATCH';body=b.values;}
  else if(b.op==='claim') {path='rpc/studio_claim';method='POST';body={p_run_id:b.run_id};}
  else return new Response('Invalid operation',{status:400});
  const r=await fetch(Deno.env.get('SUPABASE_URL')+'/rest/v1/'+path,{method,headers,body:body===undefined?undefined:JSON.stringify(body)});
  return new Response(await r.text(),{status:r.status,headers:{'Content-Type':'application/json','Cache-Control':'no-store'}});
 } catch {return new Response('{"error":"Backend unavailable"}',{status:500,headers:{'Content-Type':'application/json'}});}
});
