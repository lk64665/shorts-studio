const crypto=require('node:crypto');
const S=require('../lib/security');
const BASE=process.env.APP_URL;
const SCOPES=['openid','email','https://www.googleapis.com/auth/drive.readonly','https://www.googleapis.com/auth/youtube.upload','https://www.googleapis.com/auth/youtube.readonly'];
async function db(body){const r=await fetch(process.env.BRIDGE_URL,{method:'POST',headers:{Authorization:'Bearer '+process.env.BRIDGE_KEY,'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(18000)});if(!r.ok)throw Error('Database request failed');const t=await r.text();return t?JSON.parse(t):null}
async function setting(id){const rows=await db({op:'setting_get',id});return rows?.[0]?.value}
async function save(id,value){return db({op:'setting_set',id,value})}
async function googleConfig(){const v=await setting('google_config');return v?S.open(v):null}
async function token(){const saved=await setting('google_token');if(!saved)throw Error('Connect Google first');const t=S.open(saved);if(t.expires_at>Date.now()+90000)return t.access_token;const c=await googleConfig();const r=await fetch('https://oauth2.googleapis.com/token',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({client_id:c.client_id,client_secret:c.client_secret,refresh_token:t.refresh_token,grant_type:'refresh_token'}),signal:AbortSignal.timeout(15000)});if(!r.ok)throw Error('Google connection expired; reconnect');const data=await r.json();await save('google_token',S.seal({...t,...data,expires_at:Date.now()+data.expires_in*1000}));return data.access_token}
let githubKeys;
async function worker(req){const {jwtVerify,createRemoteJWKSet}=await import('jose');githubKeys ||= createRemoteJWKSet(new URL('https://token.actions.githubusercontent.com/.well-known/jwks'));const {payload}=await jwtVerify(String(req.headers.authorization||'').replace(/^Bearer /,''),githubKeys,{issuer:'https://token.actions.githubusercontent.com',audience:BASE,algorithms:['RS256']});if(!S.validWorkerClaims(payload))throw Error('Untrusted worker');return payload}
function body(req){return typeof req.body==='string'?JSON.parse(req.body):req.body||{}}
function folders(items){if(!Array.isArray(items)||!items.length||items.length>10)throw Error('Provide 1–10 folder links');return items.map(x=>{const id=String(x).trim().split('/folders/').pop().split(/[?\/]/)[0];if(!/^[A-Za-z0-9_-]{10,}$/.test(id))throw Error('Invalid Drive folder');return id})}
module.exports=async(req,res)=>{
 res.setHeader('Cache-Control','no-store');
 res.setHeader('Referrer-Policy','no-referrer');
 const action=String(req.query.action||'status');
 try{
  if(action==='health')return res.json({ok:true});
  if(action==='login'&&req.method==='POST'){
   if(!S.equal(body(req).key,process.env.ADMIN_KEY))return res.status(401).json({error:'Invalid access key'});
   res.setHeader('Set-Cookie',S.cookieValue('studio',S.seal({exp:Date.now()+7*86400000,csrf:crypto.randomBytes(24).toString('hex')}),7*86400));return res.json({ok:true});
  }
  if(action==='callback'){
   const state=S.open(S.cookie(req,'oauth'));if(state.exp<Date.now()||!S.equal(state.state,req.query.state)||!S.session(req))throw Error('Sign-in expired. Start again from the dashboard.');
   const c=await googleConfig();
   const r=await fetch('https://oauth2.googleapis.com/token',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({code:String(req.query.code||''),client_id:c.client_id,client_secret:c.client_secret,redirect_uri:BASE+'/api/studio?action=callback',grant_type:'authorization_code',code_verifier:state.verifier}),signal:AbortSignal.timeout(15000)});
   if(!r.ok)throw Error('Google sign-in failed');const t=await r.json();
   const {jwtVerify,createRemoteJWKSet}=await import('jose');const {payload}=await jwtVerify(t.id_token,createRemoteJWKSet(new URL('https://www.googleapis.com/oauth2/v3/certs')),{issuer:['https://accounts.google.com','accounts.google.com'],audience:c.client_id});
   if(payload.email!==process.env.OWNER_EMAIL||!payload.email_verified)throw Error('Use the owner Google account');
   const granted=new Set(String(t.scope||'').split(' '));if(SCOPES.filter(x=>x.startsWith('https://')).some(x=>!granted.has(x)))throw Error('Approve Drive and YouTube permissions to continue');
   const cr=await fetch('https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true',{headers:{Authorization:'Bearer '+t.access_token},signal:AbortSignal.timeout(15000)});if(!cr.ok)throw Error('Could not verify YouTube channel');const channels=(await cr.json()).items;if(channels?.length!==1)throw Error('Select one YouTube channel during sign-in');
   if(!t.refresh_token)throw Error('No offline permission received. Reconnect with consent.');
   await save('google_token',S.seal({...t,expires_at:Date.now()+t.expires_in*1000}));
   const config=await setting('config');await save('config',{...config,enabled:false,channel_id:channels[0].id,channel_name:channels[0].snippet.title});
   await save('scan',{folders:config.folders.map(id=>({id,page:null})),visited:[],done:false});
   res.setHeader('Set-Cookie',S.cookieValue('oauth','',0));return res.redirect(303,'/');
  }
  if(action.startsWith('worker-')){
   if(req.method!=='POST')return res.status(405).end();const claims=await worker(req);const b=body(req);
   const config=await setting('config');
   if(action==='worker-start'){await save('heartbeat',{at:new Date().toISOString(),run_id:claims.run_id});return res.json({config,connected:!!(await setting('google_token')),scan:await setting('scan')});}
   if(action==='worker-token')return res.json({access_token:await token()});
   if(action==='worker-index'){
    if(!Array.isArray(b.rows)||b.rows.length>1000)throw Error('Invalid index batch');
    const rows=b.rows.map(x=>{if(!/^[A-Za-z0-9_-]+$/.test(x.id)||typeof x.name!=='string')throw Error('Invalid file');return {id:x.id,name:x.name.slice(0,500),title:x.name.replace(/\.[^.]+$/,'').replace(/[_-]+/g,' ').replace(/[<>]/g,'').slice(0,100)||'Short',md5:x.md5||x.id};});
    if(rows.length)await db({op:'add',rows});
    if(b.scan)await save('scan',b.scan);return res.json({ok:true});
   }
   if(action==='worker-claim')return res.json({job:(await db({op:'claim',run_id:claims.run_id}))?.[0]||null});
   if(action==='worker-update'){
    const row=(await db({op:'get',id:b.id}))?.[0];if(!row||row.run_id!==claims.run_id)throw Error('Job lease mismatch');
    const allowed={processing:['held','uploading'],uploading:['uploaded','uncertain']};if(!allowed[row.state]?.includes(b.state))throw Error('Invalid transition');
    const values={state:b.state,error:String(b.error||'').slice(0,300)};
    if(b.state==='uploading'){if(!config.enabled)throw Error('Uploads paused');if(!/^[a-f0-9]{64}$/.test(b.sha256))throw Error('Missing fingerprint');values.sha256=b.sha256;values.title=String(b.title||row.title).replace(/[<>]/g,'').slice(0,100);values.duration=Number(b.duration);values.has_audio=!!b.has_audio;}
    if(b.state==='uploaded'){if(!/^[A-Za-z0-9_-]{11}$/.test(b.youtube_id))throw Error('Invalid upload response');values.youtube_id=b.youtube_id;values.uploaded_at=new Date().toISOString();}
    await db({op:'patch',id:b.id,values});if(b.state==='uncertain')await save('config',{...config,enabled:false});return res.json({ok:true});
   }
   return res.status(404).end();
  }
  const s=S.session(req);if(!s)return res.status(401).json({locked:true});
  if(req.method==='POST'&&(!S.equal(req.headers['x-csrf-token'],s.csrf)||req.headers.origin!==BASE))return res.status(403).json({error:'Refresh the dashboard and try again'});
  if(action==='status'){
   const [config,rows,counts,heartbeat,c,connected,scan]=await Promise.all([setting('config'),db({op:'list'}),db({op:'counts'}),setting('heartbeat'),googleConfig(),setting('google_token'),setting('scan')]);
   return res.json({config,rows,counts:counts.reduce((a,x)=>(a[x.state]=(a[x.state]||0)+1,a),{}),heartbeat,google_configured:!!c,connected:!!connected,scan,csrf:s.csrf,callback:BASE+'/api/studio?action=callback'});
  }
  if(action==='google-config'&&req.method==='POST'){
   const b=body(req);const c=b.web||b;if(!c.client_id?.endsWith('.apps.googleusercontent.com')||typeof c.client_secret!=='string'||c.client_secret.length<10)throw Error('Paste a Google Web application OAuth client JSON');
   await save('google_config',S.seal({client_id:c.client_id,client_secret:c.client_secret}));return res.json({ok:true});
  }
  if(action==='google-connect'&&req.method==='POST'){
   const c=await googleConfig();if(!c)throw Error('Complete Google app setup first');
   const state=crypto.randomBytes(24).toString('hex'),verifier=crypto.randomBytes(32).toString('base64url');
   res.setHeader('Set-Cookie',S.cookieValue('oauth',S.seal({state,verifier,exp:Date.now()+600000}),600));
   const params=new URLSearchParams({client_id:c.client_id,redirect_uri:BASE+'/api/studio?action=callback',response_type:'code',scope:SCOPES.join(' '),access_type:'offline',prompt:'consent',state,code_challenge:crypto.createHash('sha256').update(verifier).digest('base64url'),code_challenge_method:'S256'});
   return res.json({url:'https://accounts.google.com/o/oauth2/v2/auth?'+params});
  }
  if(action==='settings'&&req.method==='POST'){
   const b=body(req),config=await setting('config');
   if(b.enabled&&(!b.rights||!(await setting('google_token'))))throw Error('Connect Google and confirm publishing permission first');
   if(!['private','unlisted','public'].includes(b.privacy))throw Error('Invalid privacy setting');
   const ids=folders(b.folders);
   await save('config',{...config,folders:ids,enabled:!!b.enabled,rights:!!b.rights,privacy:b.privacy,captions:!!b.captions,kids:!!b.kids,synthetic:!!b.synthetic,hook:String(b.hook||'').slice(0,100)});
   if(JSON.stringify(ids)!==JSON.stringify(config.folders))await save('scan',{folders:ids.map(id=>({id,page:null})),visited:[],done:false});
   return res.json({ok:true});
  }
  if(action==='pause'&&req.method==='POST'){await save('config',{...await setting('config'),enabled:false});return res.json({ok:true});}
  if(action==='resolve'&&req.method==='POST'){
   const b=body(req),row=(await db({op:'get',id:b.id}))?.[0];if(!row||!['processing','uploading','uncertain','held'].includes(row.state))throw Error('Item is not held');
   if(row.reserved_at&&Date.now()-Date.parse(row.reserved_at)<50*60000)throw Error('Wait for the current worker to finish before resolving this item');
   // Resolve without re-queueing: unknown remote success must never create a duplicate.
   await db({op:'patch',id:b.id,values:{state:'skipped',error:'Owner resolved this item after reviewing YouTube Studio.'}});return res.json({ok:true});
  }
  return res.status(404).end();
 }catch(e){return res.status(400).json({error:e.message?.startsWith('Database')?'Database temporarily unavailable. Try again shortly.':String(e.message||'Request failed').slice(0,200)});}
};
