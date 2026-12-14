const crypto=require('node:crypto');
function key(){return Buffer.from(process.env.SESSION_KEY,'hex')}
function seal(value){const iv=crypto.randomBytes(12);const c=crypto.createCipheriv('aes-256-gcm',key(),iv);const data=Buffer.concat([c.update(JSON.stringify(value)),c.final()]);return Buffer.concat([iv,c.getAuthTag(),data]).toString('base64url')}
function open(value){const b=Buffer.from(value,'base64url');const c=crypto.createDecipheriv('aes-256-gcm',key(),b.subarray(0,12));c.setAuthTag(b.subarray(12,28));return JSON.parse(Buffer.concat([c.update(b.subarray(28)),c.final()]).toString())}
function equal(a,b){const h=x=>crypto.createHash('sha256').update(String(x||'')).digest();return crypto.timingSafeEqual(h(a),h(b))}
function cookie(req,name){return (req.headers.cookie||'').split(';').map(x=>x.trim()).find(x=>x.startsWith(name+'='))?.slice(name.length+1)}
function session(req){try{const s=open(cookie(req,'studio'));return s.exp>Date.now()?s:null}catch{return null}}
function cookieValue(name,value,seconds){return `${name}=${value}; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=${seconds}`}
function validWorkerClaims(p){return p.repository_id===process.env.WORKER_REPO_ID && p.repository_owner_id===process.env.WORKER_OWNER_ID && p.ref==='refs/heads/main' && ['schedule','workflow_dispatch'].includes(p.event_name) && p.workflow_ref===process.env.WORKER_REPO+'/.github/workflows/publish.yml@refs/heads/main'}
function selectOAuthChannel(identity, channels, {ownerEmail, expectedChannelId}={}){
 // Google ID token signature/audience, dashboard session, state and PKCE are checked by the callback before invoking this policy.
 if(identity?.email_verified!==true||typeof identity.email!=='string'||!identity.email)throw Error('Google did not verify this account email');
 const pinned=String(expectedChannelId||'').trim();
 if(pinned&&!/^UC[A-Za-z0-9_-]{22}$/.test(pinned))throw Error('Expected YouTube channel ID is invalid');
 if(!pinned&&identity.email!==ownerEmail)throw Error('Use the configured owner Google account');
 if(!Array.isArray(channels)||channels.length!==1)throw Error('Select one YouTube channel during sign-in');
 const channel=channels[0];
 if(!/^UC[A-Za-z0-9_-]{22}$/.test(channel?.id||'')||!channel.snippet?.title)throw Error('Could not verify YouTube channel identity');
 if(pinned&&channel.id!==pinned)throw Error('Select the channel configured for this dashboard');
 return channel;
}
module.exports={selectOAuthChannel,seal,open,equal,cookie,session,cookieValue,validWorkerClaims};
